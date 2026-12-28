"""Credenciales y prueba de conexión de S3, fuera de la base y del seed.

La región vive en los settings del perfil (``InvoiceService.update_backup_settings``).
El secret solo pasa por el archivo de credenciales de AWS.
"""

from __future__ import annotations

import logging
import sqlite3

from ..certificates.fiscal_identity import get_sealed_fiscal_cuit
from ..constants import ArcaEnvironment
from ..storage.emisor_settings import Settings, load_settings
from .aws_credentials import (
    EstadoCredencialesAws,
    estado_credenciales,
    guardar_credenciales,
    perfil_para_cliente,
    quitar_credenciales,
)
from .s3_seed import ErrorConexionS3, S3SeedConfigError, SeedLocation, probar_conexion

logger = logging.getLogger(__name__)


class BackupS3Error(Exception):
    """Dato que falta o el archivo de credenciales no se pudo escribir."""


def estado_aws() -> EstadoCredencialesAws:
    """Pista enmascarada. El secret no sale de acá."""
    return estado_credenciales()


def guardar_credenciales_aws(access_key_id: str, secret: str) -> None:
    """Escribe el perfil ``[facturadore]``. No toca la base ni el seed."""
    try:
        guardar_credenciales(access_key_id, secret)
    except OSError:
        logger.warning("No se pudo escribir el perfil de credenciales AWS.")
        raise BackupS3Error("No se pudieron guardar las credenciales.") from None


def quitar_credenciales_aws() -> None:
    try:
        quitar_credenciales()
    except OSError:
        logger.warning("No se pudo quitar el perfil de credenciales AWS.")
        raise BackupS3Error("No se pudieron quitar las credenciales.") from None


def probar_conexion_s3(
    conn: sqlite3.Connection, environment: ArcaEnvironment | str
) -> None:
    """Escribe, lee y borra un objeto chico. El error de AWS ya viene traducido."""
    settings = load_settings(conn)
    _exigir_listo(conn, settings)
    region = settings.backup_s3_region.strip()
    cuit = get_sealed_fiscal_cuit(conn) or ""
    try:
        location = SeedLocation.from_config(
            bucket=settings.backup_s3_bucket,
            prefix=settings.backup_s3_prefix,
            cuit=cuit,
            environment=environment,
        )
        probar_conexion(
            location,
            region_name=region,
            profile_name=perfil_para_cliente(),
        )
    except ErrorConexionS3:
        raise
    except S3SeedConfigError as exc:
        raise BackupS3Error(str(exc)) from None


def _exigir_listo(conn: sqlite3.Connection, settings: Settings) -> None:
    if not settings.backup_s3_bucket.strip():
        raise BackupS3Error("Falta el bucket para probar la conexión.")
    if not settings.backup_s3_region.strip():
        raise BackupS3Error("Falta la región del bucket.")
    if not get_sealed_fiscal_cuit(conn):
        raise BackupS3Error(
            "Este perfil no tiene CUIT todavía: no se puede armar la ruta de prueba."
        )
