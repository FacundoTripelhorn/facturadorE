"""Identidades ``age``: la de esta máquina y la clave de recuperación.

La de la máquina vive en el app-data, fuera de los perfiles:
``<app-data>/age/key.txt`` (``%LOCALAPPDATA%\\FacturadorE\\age\\key.txt`` en
Windows). Con ella esta máquina puede abrir el seed de cualquier perfil que
la tenga en su ``recipients.txt``. La parte privada nunca sale del archivo:
``MachineIdentity`` no la lee. La crea ``age-keygen -o`` y la clave pública
se obtiene con ``age-keygen -y``. No entra al seed, no sube a S3, no se
loguea ni se muestra.

La clave de recuperación es distinta: ``generar_clave_recuperacion`` corre
``age-keygen`` en memoria (sin ``-o``) y devuelve la privada una sola vez
para mostrarla. Quien llama no la escribe a disco, a la base, a logs, al
seed ni a S3; solo persiste la pública.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..runtime.profile import ProfilePaths, machine_identity_path
from .age_process import run_age

KEYGEN_BIN = "age-keygen"
_KEYGEN_TIMEOUT_S = 30

logger = logging.getLogger(__name__)

# Clave pública X25519 nativa: "age1" + 58 caracteres bech32.
_PUBLIC_KEY = re.compile(r"age1[02-9ac-hj-np-z]{58}")
# Clave privada nativa: mismo payload bech32, en mayúsculas.
_SECRET_KEY = re.compile(r"AGE-SECRET-KEY-1[02-9A-HJ-NP-Z]{58}")
_MARCA_PUBLICA = "# public key:"
# age-keygen anuncia la pública en stderr con este texto, distinto de la
# marca del archivo.
_ANUNCIO_PUBLICA = "Public key:"
_PREFIJO_PRIVADA = "AGE-SECRET-KEY-"


class AgeIdentityError(RuntimeError):
    """No se pudo crear o leer la identidad. El mensaje nunca trae la clave
    privada ni la salida de ``age-keygen``."""


_BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_BECH32_GEN = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)


def _bech32_checksum_ok(key: str) -> bool:
    """Checksum bech32 (BIP-173) de una clave ``age1…`` ya en minúsculas.

    age codifica las claves con bech32 (no bech32m): el polymod sobre el
    HRP expandido más los datos tiene que dar 1. Una tecla cambiada o dos
    caracteres invertidos lo rompen aunque el largo y el alfabeto sigan bien.
    """
    hrp, _, data = key.rpartition("1")
    values = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    values += [_BECH32_CHARSET.index(c) for c in data]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i, gen in enumerate(_BECH32_GEN):
            if (top >> i) & 1:
                chk ^= gen
    return chk == 1


def is_public_key(value: str) -> bool:
    """¿Es una clave pública ``age1…`` nativa (X25519) con checksum válido?

    Sin el checksum, una clave con un typo pasaba la validación, quedaba en
    ``recipients.txt`` y age rechazaba ese recipient: ningún backup se podía
    cifrar, ni para las máquinas que estaban bien.
    """
    key = value.strip().lower()
    return _PUBLIC_KEY.fullmatch(key) is not None and _bech32_checksum_ok(key)


def is_secret_key(value: str) -> bool:
    """¿Es una clave privada ``AGE-SECRET-KEY-1…`` nativa con checksum válido?"""
    key = value.strip()
    return _SECRET_KEY.fullmatch(key) is not None and _bech32_checksum_ok(key.lower())


@dataclass(frozen=True)
class ClaveRecuperacion:
    """Par recién generado. La privada se muestra una vez y no se persiste.

    ``repr`` no incluye la privada: un log accidental de este objeto no la
    filtra. El secreto vive solo en ``privada``.
    """

    publica: str
    privada: str

    def __repr__(self) -> str:
        return f"ClaveRecuperacion(publica={self.publica!r})"

    def __str__(self) -> str:
        return repr(self)


def _identidad_invalida() -> AgeIdentityError:
    return AgeIdentityError("age-keygen no devolvió una identidad válida.")


def _publica_anunciada(stderr: bytes) -> str | None:
    """La pública que age-keygen anuncia en stderr, si viene. No es un secreto."""
    texto = stderr.decode("ascii", errors="replace")
    for linea in texto.splitlines():
        if linea.startswith(_ANUNCIO_PUBLICA):
            return linea.removeprefix(_ANUNCIO_PUBLICA).strip().lower()
    return None


def _parsear_identidad(stdout: bytes, stderr: bytes) -> ClaveRecuperacion:
    """Lee la identidad que ``age-keygen`` imprime por stdout.

    El mensaje de error es fijo: nunca repite la salida, que es la privada.
    """
    try:
        texto = stdout.decode("ascii")
    except UnicodeDecodeError:
        raise _identidad_invalida() from None
    publica: str | None = None
    privada: str | None = None
    for linea in texto.splitlines():
        if linea.startswith(_MARCA_PUBLICA):
            candidata = linea.split(":", 1)[1].strip().lower()
            if publica is not None and publica != candidata:
                raise _identidad_invalida()
            publica = candidata
        elif linea.startswith(_PREFIJO_PRIVADA):
            if privada is not None:
                raise _identidad_invalida()
            privada = linea.strip()
    if (
        publica is None
        or privada is None
        or not is_public_key(publica)
        or not is_secret_key(privada)
    ):
        raise _identidad_invalida()
    anunciada = _publica_anunciada(stderr)
    if anunciada is not None and anunciada != publica:
        raise _identidad_invalida()
    return ClaveRecuperacion(publica=publica, privada=privada)


def generar_clave_recuperacion(*, keygen_bin: str = KEYGEN_BIN) -> ClaveRecuperacion:
    """Genera una identidad age en memoria y devuelve el par.

    ``age-keygen`` sin ``-o`` escribe la identidad por stdout; no se crea
    ningún archivo. La salida no se loguea. Quien llama muestra ``privada``
    una vez y descarta el objeto.
    """
    keygen = _keygen(keygen_bin)
    try:
        completed = run_age(
            [keygen],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=_KEYGEN_TIMEOUT_S,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        raise AgeIdentityError(
            "age-keygen no pudo crear la clave de recuperación."
        ) from None
    return _parsear_identidad(completed.stdout or b"", completed.stderr or b"")


def _keygen(keygen_bin: str) -> str:
    found = shutil.which(keygen_bin)
    if found is None:
        raise AgeIdentityError(
            "No se encontró age-keygen. Viene con el instalador de "
            "FacturadorE; fuera del instalador hay que instalar age."
        )
    return found


def _restringir(path: Path, mode: int) -> None:
    """chmod best-effort. En un bind mount de Docker Desktop sobre Windows el
    filesystem no acepta permisos POSIX: ahí se sigue (age-keygen ya escribe
    la identidad con 600) en vez de dejar la máquina sin identidad. En un
    disco local el chmod del dueño no falla, así que nada cambia."""
    if sys.platform == "win32":
        return
    try:
        path.chmod(mode)
    except OSError:
        logger.warning(
            "El filesystem no acepta permisos POSIX; la identidad age queda "
            "con los permisos que asigne el host."
        )


class MachineIdentity:
    """Identidad ``age`` de la máquina en un path fijo."""

    def __init__(self, path: Path, *, keygen_bin: str = KEYGEN_BIN) -> None:
        self._path = path
        self._keygen_bin = keygen_bin

    @classmethod
    def for_profile(cls, paths: ProfilePaths) -> MachineIdentity:
        return cls(machine_identity_path(paths))

    @property
    def path(self) -> Path:
        return self._path

    def exists(self) -> bool:
        return self._path.is_file()

    def public_key(self) -> str | None:
        """La clave pública, o None si la máquina todavía no tiene identidad."""
        if not self.exists():
            return None
        try:
            completed = run_age(
                [_keygen(self._keygen_bin), "-y", str(self._path)],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=_KEYGEN_TIMEOUT_S,
            )
        except (
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
            OSError,
        ) as exc:
            raise AgeIdentityError(
                "No se pudo leer la identidad de esta máquina."
            ) from exc
        lines = completed.stdout.decode("ascii", errors="replace").split()
        if len(lines) != 1 or not is_public_key(lines[0]):
            raise AgeIdentityError(
                "La identidad de esta máquina no tiene el formato esperado."
            )
        return lines[0].lower()

    def create(self) -> str:
        """Crea la identidad si no existe y devuelve la clave pública.

        Si ya existe no se pisa (ni aunque otro proceso la cree a la vez):
        se genera en un temporal del mismo directorio y se enlaza al destino
        con ``os.link``, que falla si el destino ya está.
        """
        keygen = _keygen(self._keygen_bin)
        folder = self._path.parent
        folder.mkdir(parents=True, exist_ok=True)
        _restringir(folder, 0o700)
        if not self.exists():
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                tmp_key = Path(tmp) / self._path.name
                try:
                    # -o escribe la identidad con permisos 600; la clave
                    # pública sale por stderr, que se descarta.
                    run_age(
                        [keygen, "-o", str(tmp_key)],
                        capture_output=True,
                        stdin=subprocess.DEVNULL,
                        timeout=_KEYGEN_TIMEOUT_S,
                    )
                except (
                    subprocess.CalledProcessError,
                    subprocess.TimeoutExpired,
                    OSError,
                ) as exc:
                    raise AgeIdentityError(
                        "age-keygen no pudo crear la identidad de esta máquina."
                    ) from exc
                _restringir(tmp_key, 0o600)
                try:
                    os.link(tmp_key, self._path)
                except FileExistsError:
                    pass  # otro proceso la creó primero: queda la suya
                except OSError as exc:
                    raise AgeIdentityError(
                        "No se pudo guardar la identidad de esta máquina."
                    ) from exc
        key = self.public_key()
        if key is None:
            raise AgeIdentityError("No se pudo guardar la identidad de esta máquina.")
        return key

    def __repr__(self) -> str:
        return "MachineIdentity(...)"
