"""Validación del par certificado/clave ARCA y lectura de su metadata.

Servicio de backend sin UI: valida el par PEM y solo expone metadata segura
(CUIT, subject, vigencia, ambiente). El guardado vive en ``store.py``. El
contenido de la clave privada nunca entra en logs, respuestas ni mensajes de
error.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.x509.oid import NameOID

from ..constants import ArcaEnvironment
from ..runtime.profile import EnvironmentProfile

# Subject ARCA: serialNumber=CUIT <11 dígitos> (así lo emite WSASS / portal).
_CUIT_IN_SUBJECT = re.compile(r"CUIT\s+(\d{11})", re.IGNORECASE)


class CertificateError(ValueError):
    """Par certificado/clave inválido. El mensaje nunca incluye material PEM."""


@dataclass(frozen=True)
class CertificateMetadata:
    """Metadata segura del certificado instalado o validado."""

    cuit: str
    subject: str
    not_valid_before: dt.datetime
    not_valid_after: dt.datetime
    environment: ArcaEnvironment

    def __repr__(self) -> str:
        return (
            "CertificateMetadata("
            f"cuit={self.cuit!r}, "
            f"subject={self.subject!r}, "
            f"not_valid_before={self.not_valid_before.isoformat()!r}, "
            f"not_valid_after={self.not_valid_after.isoformat()!r}, "
            f"environment={self.environment.value!r})"
        )


def validate_certificate_pair(
    cert_pem: bytes | str,
    key_pem: bytes | str,
    *,
    environment: ArcaEnvironment,
    now: dt.datetime | None = None,
) -> CertificateMetadata:
    """Valida el par y devuelve metadata segura. No escribe archivos."""
    cert_bytes = as_pem_bytes(cert_pem, label="certificado")
    key_bytes = as_pem_bytes(key_pem, label="clave privada")

    cert = _load_certificate(cert_bytes)
    key = _load_private_key(key_bytes)
    _assert_supported_key_type(key)
    _assert_key_matches_certificate(cert, key)

    cuit = _cuit_from_subject(cert)
    not_before = cert.not_valid_before_utc
    not_after = cert.not_valid_after_utc
    _assert_validity_window(not_before, not_after, now=now)

    return CertificateMetadata(
        cuit=cuit,
        subject=cert.subject.rfc4514_string(),
        not_valid_before=not_before,
        not_valid_after=not_after,
        environment=environment,
    )


def load_certificate_metadata(
    profile: EnvironmentProfile,
) -> CertificateMetadata | None:
    """Lee metadata del certificado instalado (sin tocar la clave privada).

    Devuelve ``None`` si aún no hay certificado. Si el archivo existe pero no
    es un PEM ARCA parseable, levanta ``CertificateError``. No revalida la
    ventana de vigencia: sirve para mostrar metadata (incluido vencido).
    """
    cert_path = profile.paths.cert
    if not cert_path.is_file():
        return None
    try:
        cert_bytes = cert_path.read_bytes()
    except OSError as exc:
        raise CertificateError("No se pudo leer el certificado del perfil.") from exc
    cert = _load_certificate(cert_bytes)
    cuit = _cuit_from_subject(cert)
    return CertificateMetadata(
        cuit=cuit,
        subject=cert.subject.rfc4514_string(),
        not_valid_before=cert.not_valid_before_utc,
        not_valid_after=cert.not_valid_after_utc,
        environment=profile.environment,
    )


def as_pem_bytes(value: bytes | str, *, label: str) -> bytes:
    """PEM como bytes; rechaza vacío. ``label`` nombra la pieza en el error."""
    if isinstance(value, str):
        value = value.encode("utf-8")
    if not value or not value.strip():
        raise CertificateError(f"El {label} está vacío.")
    return value


def _load_certificate(cert_pem: bytes) -> x509.Certificate:
    try:
        return x509.load_pem_x509_certificate(cert_pem)
    except ValueError as exc:
        raise CertificateError("El certificado no es un PEM X.509 válido.") from exc


def _load_private_key(key_pem: bytes):
    try:
        return load_pem_private_key(key_pem, password=None)
    except TypeError as exc:
        # cryptography pide password cuando la key está cifrada.
        raise CertificateError("La clave privada no debe tener passphrase.") from exc
    except ValueError as exc:
        raise CertificateError("La clave privada no es un PEM válido.") from exc


def _assert_supported_key_type(key) -> None:
    # Misma restricción que sign_tra_cms (WSAA): solo RSA o EC firman el CMS.
    if not isinstance(key, rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey):
        raise CertificateError(
            "La clave privada debe ser RSA o EC (requerido para firmar el CMS de WSAA)."
        )


def _assert_key_matches_certificate(cert: x509.Certificate, key) -> None:
    cert_pub = cert.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    key_pub = key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    if cert_pub != key_pub:
        raise CertificateError("La clave privada no corresponde al certificado.")


def _cuit_from_subject(cert: x509.Certificate) -> str:
    attrs = cert.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER)
    for attr in attrs:
        match = _CUIT_IN_SUBJECT.search(str(attr.value))
        if match is not None:
            return match.group(1)
    raise CertificateError(
        "El subject del certificado debe incluir serialNumber=CUIT "
        "<11 dígitos> (formato ARCA)."
    )


def _assert_validity_window(
    not_before: dt.datetime,
    not_after: dt.datetime,
    *,
    now: dt.datetime | None,
) -> None:
    instant = now or dt.datetime.now(dt.UTC)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=dt.UTC)
    else:
        instant = instant.astimezone(dt.UTC)
    if instant < not_before:
        raise CertificateError(
            "El certificado todavía no es válido "
            f"(vigente desde {not_before.date().isoformat()})."
        )
    if instant > not_after:
        raise CertificateError(
            f"El certificado está vencido (vencía el {not_after.date().isoformat()})."
        )
