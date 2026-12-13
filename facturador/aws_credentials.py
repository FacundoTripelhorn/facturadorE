"""Credenciales de S3 en el archivo compartido de AWS.

La app las carga en Configuración → S3 y las escribe en el perfil
``[facturadore]`` de ``~/.aws/credentials`` (o
``AWS_SHARED_CREDENTIALS_FILE``, el mismo archivo que lee la AWS CLI).
No toca los demás perfiles. El secret no entra a la base, al seed, a S3,
a los logs ni a las respuestas: de acá solo sale la pista enmascarada
(``AKIA…XXXX``) para la pantalla.

Si el perfil no existe, el cliente S3 sigue la cadena estándar
(variables de entorno, perfil default).
"""

from __future__ import annotations

import logging
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

PERFIL_AWS = "facturadore"
_ACCESS_KEY_RE = re.compile(r"^(AKIA|ASIA)[A-Z0-9]{16}$")
# configparser acepta ``[perfil] # comentario``. Si no se reconoce ese
# encabezado, el perfil de al lado queda adentro de la sección y se borra.
_HEADER_RE = re.compile(
    r"^\[([^\]\r\n]+)\][ \t]*(?:[#;].*)?\r?$",
    re.MULTILINE,
)
# El parser de credenciales de AWS trata ``#`` y ``;`` como comentario.
_SECRET_RE = re.compile(r"^[A-Za-z0-9/+=]{16,128}$")


@dataclass(frozen=True)
class EstadoCredencialesAws:
    """Lo único que puede llegar a la UI. Nunca el secret."""

    configuradas: bool
    pista: str = ""


def ruta_credenciales() -> Path:
    """El archivo que boto3 lee para un perfil nombrado.

    Por defecto ``~/.aws/credentials`` (en Windows,
    ``%USERPROFILE%\\.aws\\credentials``). Si
    ``AWS_SHARED_CREDENTIALS_FILE`` está definida, esa es la ruta: si
    escribiéramos en otro lado, el cliente no vería el perfil.
    """
    override = os.environ.get("AWS_SHARED_CREDENTIALS_FILE", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".aws" / "credentials"


def validar_access_key_id(valor: str) -> str:
    """Access key ID de IAM: 20 caracteres, empieza con AKIA o ASIA."""
    limpio = valor.strip()
    if not _ACCESS_KEY_RE.fullmatch(limpio):
        raise ValueError(
            "El access key ID tiene que tener 20 caracteres y empezar con AKIA o ASIA."
        )
    return limpio


def validar_secret(valor: str) -> str:
    """Secret de IAM. El mensaje no incluye el valor."""
    if not _SECRET_RE.fullmatch(valor):
        raise ValueError(
            "El secret tiene que ser el de la access key, "
            "sin espacios ni saltos de línea."
        )
    return valor


def enmascarar_access_key(access_key_id: str) -> str:
    """``AKIA…XXXX``: los primeros 4 y los últimos 4."""
    if len(access_key_id) < 8:
        return ""
    return f"{access_key_id[:4]}…{access_key_id[-4:]}"


def estado_credenciales(path: Path | None = None) -> EstadoCredencialesAws:
    """Si el perfil está completo, la pista enmascarada. Nunca el secret."""
    claves = _claves(path)
    if claves is None:
        return EstadoCredencialesAws(False)
    access, _secret = claves
    return EstadoCredencialesAws(True, enmascarar_access_key(access))


def perfil_para_cliente(path: Path | None = None) -> str | None:
    """El nombre del perfil si está cargado; si no, la cadena estándar."""
    if _claves(path) is None:
        return None
    return PERFIL_AWS


def claves_del_perfil(path: Path | None = None) -> tuple[str, str] | None:
    """Access key y secret para armar el cliente. No loguear el resultado.

    Hace falta pasarlas explícitas: en la cadena de boto3 las variables
    de entorno pisan a un perfil nombrado, y las credenciales cargadas
    en la app tienen que ser las que se usan.
    """
    return _claves(path)


def guardar_credenciales(
    access_key_id: str, secret: str, *, path: Path | None = None
) -> None:
    """Crea o reemplaza solo el perfil ``[facturadore]``, de forma atómica."""
    access = validar_access_key_id(access_key_id)
    secreto = validar_secret(secret)
    destino = path or ruta_credenciales()
    actual = _leer(destino)
    _escribir_atomico(destino, _upsert(actual, access, secreto))


def quitar_credenciales(*, path: Path | None = None) -> None:
    """Borra el perfil ``[facturadore]`` y deja el resto del archivo igual."""
    destino = path or ruta_credenciales()
    if not destino.is_file():
        return
    actual = _leer(destino)
    nuevo = _quitar(actual)
    if nuevo == actual:
        return
    if not nuevo.strip():
        destino.unlink()
        return
    _escribir_atomico(destino, nuevo)


def _claves(path: Path | None) -> tuple[str, str] | None:
    destino = path or ruta_credenciales()
    if not destino.is_file():
        return None
    try:
        texto = _leer(destino)
    except OSError:
        logger.warning("No se pudo leer el archivo de credenciales AWS.")
        return None
    valores = _valores_perfil(texto)
    if valores is None:
        return None
    access = valores.get("aws_access_key_id", "")
    secreto = valores.get("aws_secret_access_key", "")
    if not _ACCESS_KEY_RE.fullmatch(access) or not secreto:
        return None
    return access, secreto


def _leer(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        # newline="" conserva CRLF: si no, al reescribir se pisan los
        # saltos del resto del archivo.
        with path.open(encoding="utf-8", newline="") as archivo:
            return archivo.read()
    except UnicodeDecodeError as exc:
        raise OSError("El archivo de credenciales AWS no es texto UTF-8.") from exc


def _spans(texto: str) -> list[tuple[str, int, int]]:
    """(nombre, inicio, fin) de cada sección. ``fin`` es el próximo encabezado."""
    coincidencias = list(_HEADER_RE.finditer(texto))
    tramos: list[tuple[str, int, int]] = []
    for indice, coincidencia in enumerate(coincidencias):
        fin = (
            coincidencias[indice + 1].start()
            if indice + 1 < len(coincidencias)
            else len(texto)
        )
        tramos.append((coincidencia.group(1).strip(), coincidencia.start(), fin))
    return tramos


def _newline(texto: str) -> str:
    return "\r\n" if "\r\n" in texto else "\n"


def _bloque(access: str, secret: str, nl: str) -> str:
    return (
        f"[{PERFIL_AWS}]{nl}"
        f"aws_access_key_id = {access}{nl}"
        f"aws_secret_access_key = {secret}{nl}"
    )


def _upsert(texto: str, access: str, secret: str) -> str:
    nl = _newline(texto)
    bloque = _bloque(access, secret, nl)
    for nombre, inicio, fin in _spans(texto):
        if nombre != PERFIL_AWS:
            continue
        prefijo = texto[:inicio]
        sufijo = texto[fin:]
        if prefijo and not prefijo.endswith(("\n", "\r")):
            prefijo += nl
        return prefijo + bloque + sufijo
    if not texto:
        return bloque
    if not texto.endswith(("\n", "\r")):
        texto += nl
    return texto + bloque


def _quitar(texto: str) -> str:
    for nombre, inicio, fin in _spans(texto):
        if nombre == PERFIL_AWS:
            return texto[:inicio] + texto[fin:]
    return texto


def _valores_perfil(texto: str) -> dict[str, str] | None:
    for nombre, inicio, fin in _spans(texto):
        if nombre != PERFIL_AWS:
            continue
        valores: dict[str, str] = {}
        for linea in texto[inicio:fin].splitlines():
            pelada = linea.strip()
            if not pelada or pelada.startswith(("[", "#", ";")):
                continue
            if "=" not in linea:
                continue
            clave, valor = linea.split("=", 1)
            valores[clave.strip()] = valor.strip()
        return valores
    return None


def _escribir_atomico(path: Path, texto: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(
        dir=path.parent, prefix=".credentials.", suffix=".tmp"
    )
    try:
        _restringir(Path(temporal), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as archivo:
            archivo.write(texto)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, path)
    except Exception:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise
    _restringir(path, 0o600)
    _fsync_directorio(path.parent)


def _restringir(path: Path, mode: int) -> None:
    """chmod best-effort. En Windows el archivo queda en el perfil del
    usuario, que ya es privado; un chmod que no aplica no aborta el guardado."""
    if sys.platform == "win32":
        return
    try:
        path.chmod(mode)
    except OSError:
        logger.warning(
            "El filesystem no acepta permisos POSIX en el archivo de credenciales AWS."
        )


def _fsync_directorio(directorio: Path) -> None:
    if sys.platform == "win32":
        return
    try:
        fd = os.open(directorio, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
