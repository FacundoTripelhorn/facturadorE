"""Guardado atómico y lectura del par certificado/clave ARCA del perfil.

Escribe el par ya validado (``certificate.validate_certificate_pair``) en el
``secrets/`` del perfil con nombres genéricos (``cert.crt`` / ``cert.key``) y
permisos restrictivos, y lo lee bajo el mismo lock. El contenido de la clave
privada nunca entra en logs, respuestas ni mensajes de error.
"""

from __future__ import annotations

import datetime as dt
import os
import stat
import sys
import tempfile
import threading
from pathlib import Path

from ..runtime.profile import (
    CERT_FILENAME,
    KEY_FILENAME,
    EnvironmentProfile,
    ProfilePaths,
)
from .certificate import (
    CertificateError,
    CertificateMetadata,
    as_pem_bytes,
    validate_certificate_pair,
)
from .fiscal_identity import assert_certificate_matches_profile

_CERT_MODE = 0o644
_KEY_MODE = 0o400
_SECRETS_DIR_MODE = 0o700


# Serializa escritura del par vivo Y lectura conjunta (WSAA firma CMS):
# sin esto un reader puede ver cert nuevo + key vieja entre los dos replace.
_STORE_LOCK = threading.Lock()


def store_certificate_pair(
    profile: EnvironmentProfile,
    cert_pem: bytes | str,
    key_pem: bytes | str,
    *,
    now: dt.datetime | None = None,
    sealed_cuit: str | None = None,
) -> CertificateMetadata:
    """Valida y persiste el par en el perfil de forma atómica.

    Si la validación falla, no toca los archivos vivos. Si la escritura falla
    a mitad de camino, restaura el par anterior (si existía). Temps por
    llamada + lock evitan cruces ante stores concurrentes. Tras un replace
    exitoso se invalida el cache de TA de WSAA del perfil.

    Identidad fiscal: un CUIT distinto al certificado vivo o al
    sello ``sealed_cuit`` se rechaza sin mutar el perfil. Renovar el par
    con el mismo CUIT está permitido.
    """
    cert_bytes = as_pem_bytes(cert_pem, label="certificado")
    key_bytes = as_pem_bytes(key_pem, label="clave privada")
    metadata = validate_certificate_pair(
        cert_bytes,
        key_bytes,
        environment=profile.environment,
        now=now,
    )
    assert_certificate_matches_profile(profile, metadata.cuit, sealed_cuit=sealed_cuit)

    with _STORE_LOCK:
        # Releer bajo lock: otro hilo pudo instalar un CUIT distinto entre
        # la validación y el replace.
        assert_certificate_matches_profile(
            profile, metadata.cuit, sealed_cuit=sealed_cuit
        )
        _persist_validated_pair(profile, cert_bytes, key_bytes)
        # El TA cacheado fue firmado/emitido para el cert anterior; WSFEX
        # arma Auth con el CUIT del cert actual → hay que descartarlo.
        _invalidate_wsaa_ta_cache(profile)
    return metadata


def _persist_validated_pair(
    profile: EnvironmentProfile,
    cert_bytes: bytes,
    key_bytes: bytes,
) -> None:
    """Escribe el par ya validado. Caller debe sostener ``_STORE_LOCK``."""
    paths = profile.paths
    paths.ensure_layout()
    _restrict_secrets_dir(paths.secrets_dir)

    previous_cert = _read_if_file(paths.cert)
    previous_key = _read_if_file(paths.key)
    previous_cert_mode = _mode_if_file(paths.cert)
    previous_key_mode = _mode_if_file(paths.key)

    cert_tmp = _make_private_temp(paths.secrets_dir, CERT_FILENAME)
    key_tmp = _make_private_temp(paths.secrets_dir, KEY_FILENAME)
    cert_replaced = False

    try:
        _write_bytes_restricted(cert_tmp, cert_bytes, _CERT_MODE)
        _write_bytes_restricted(key_tmp, key_bytes, _KEY_MODE)
        os.replace(cert_tmp, paths.cert)
        cert_replaced = True
        os.replace(key_tmp, paths.key)
    except OSError as exc:
        if cert_replaced:
            _restore_previous(
                paths.cert,
                previous_cert,
                previous_cert_mode,
                default_mode=_CERT_MODE,
            )
            _restore_previous(
                paths.key,
                previous_key,
                previous_key_mode,
                default_mode=_KEY_MODE,
            )
        raise CertificateError(
            "No se pudo guardar el par certificado/clave en el perfil."
        ) from exc
    finally:
        cert_tmp.unlink(missing_ok=True)
        key_tmp.unlink(missing_ok=True)

    # Reforzar permisos finales (replace puede heredar umask del FS).
    _chmod_if_posix(paths.cert, _CERT_MODE)
    _chmod_if_posix(paths.key, _KEY_MODE)


def _make_private_temp(secrets_dir: Path, final_name: str) -> Path:
    """Temp único en ``secrets_dir`` (evita colisiones entre llamadas)."""
    fd, name = tempfile.mkstemp(
        prefix=f".{final_name}.",
        suffix=".tmp",
        dir=secrets_dir,
    )
    os.close(fd)
    return Path(name)


def _invalidate_wsaa_ta_cache(profile: EnvironmentProfile) -> None:
    """Borra caches de TA WSAA del perfil tras rotar el par cert/key.

    Incluye ``ta-wsfex.json`` (emisión) y ``ta-wscdc.json`` (constatación
    constatación): ambos quedan inválidos para el certificado anterior.
    """
    for cache in (profile.paths.wsaa_ta_cache, profile.paths.wscdc_ta_cache):
        try:
            cache.unlink(missing_ok=True)
        except OSError as exc:
            raise CertificateError(
                "El par se guardó pero no se pudo invalidar el cache de TA de WSAA."
            ) from exc


def read_live_certificate_pair(paths: ProfilePaths) -> tuple[bytes, bytes]:
    """Lee cert+key bajo el mismo lock que ``store_certificate_pair``.

    Evita que un reader (p.ej. WSAA al firmar el TRA) observe un par a
    medias mientras otro hilo reemplaza los archivos vivos.
    """
    with _STORE_LOCK:
        if not paths.cert.is_file() or not paths.key.is_file():
            raise CertificateError("Falta el par certificado/clave en el perfil.")
        try:
            return paths.cert.read_bytes(), paths.key.read_bytes()
        except OSError as exc:
            raise CertificateError(
                "No se pudo leer el par certificado/clave del perfil."
            ) from exc


def _read_if_file(path: Path) -> bytes | None:
    if not path.is_file():
        return None
    return path.read_bytes()


def _mode_if_file(path: Path) -> int | None:
    if sys.platform == "win32" or not path.is_file():
        return None
    return stat.S_IMODE(path.stat().st_mode)


def _write_bytes_restricted(path: Path, data: bytes, mode: int) -> None:
    path.write_bytes(data)
    _chmod_if_posix(path, mode)


def _chmod_if_posix(path: Path, mode: int) -> None:
    if sys.platform == "win32":
        return
    path.chmod(mode)


def _restrict_secrets_dir(secrets_dir: Path) -> None:
    if sys.platform == "win32":
        return
    secrets_dir.chmod(_SECRETS_DIR_MODE)


def _restore_previous(
    path: Path,
    previous: bytes | None,
    previous_mode: int | None,
    *,
    default_mode: int,
) -> None:
    if previous is None:
        path.unlink(missing_ok=True)
        return
    # La key queda en 0400: hace falta poder reescribir antes de restaurar.
    if path.exists() and sys.platform != "win32":
        path.chmod(stat.S_IWUSR | stat.S_IRUSR)
    path.write_bytes(previous)
    _chmod_if_posix(path, previous_mode if previous_mode is not None else default_mode)
