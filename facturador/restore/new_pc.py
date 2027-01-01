"""Restaurar un perfil en otra PC, en dos fases.

Fase 1 (launcher): descifra el seed y aplica solo la configuración
(emisores, CUIT, puntos de venta, clientes, ajustes). No pide certificado.
Sella el CUIT del seed y deja el setup en el paso de certificado. Si la
clave no abre, o el CUIT no cierra, no se escribe nada.

Fase 2 (app): al instalar un certificado del mismo CUIT, reconstruye el
registro desde ARCA con los puntos de venta y tipos que viajaron en el
seed. Ahí también se anota la identidad de esta PC y se hace un backup.

La clave de recuperación pegada vive en un archivo temporal que se borra
al terminar, incluso si age falla. No entra a la base, a los logs, al
seed ni a S3.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from ..arca.wsfex import WsfexClient
from ..backup.age_identity import (
    AgeIdentityError,
    MachineIdentity,
    is_secret_key,
)
from ..backup.aws_credentials import guardar_credenciales, perfil_para_cliente
from ..backup.machines import (
    NOMBRE_RECUPERACION,
    agregar_maquina,
    clave_de_recuperacion,
    nombre_del_equipo,
    poner_clave_recuperacion,
)
from ..backup.s3_seed import (
    ObjectStore,
    S3SeedAdapter,
    S3SeedConfigError,
    S3SeedError,
    S3SeedNotFoundError,
    SeedLocation,
)
from ..backup.seed_backup import (
    AGE_V1_PREFIX,
    SeedBackupError,
    SeedDocument,
    SeedManifest,
    create_encrypted_seed,
    decrypt_with_identity,
    parse_recipients,
    recipients_path,
    write_recipients_file,
)
from ..backup.seed_backup_sync import SeedBackupCoordinator
from ..certificates.certificate import CertificateError
from ..certificates.fiscal_identity import (
    FiscalIdentityError,
    get_sealed_fiscal_cuit,
    resolve_profile_fiscal_cuit,
    seal_fiscal_cuit,
)
from ..constants import ArcaEnvironment
from ..invoicing.schemas import BackupSettingsIn, CredencialesAwsIn
from ..runtime.profile import EnvironmentProfile
from ..runtime.setup import (
    certificate_pair_is_usable,
    evaluate_setup_state,
    save_setup_state,
)
from ..storage.db import connect
from ..storage.emisor_settings import (
    BACKUP_PREFIX_DEFAULT,
    BACKUP_S3_BUCKET_KEY,
    BACKUP_S3_PREFIX_KEY,
    BACKUP_S3_REGION_KEY,
)
from ..storage.repo.settings import RESTORE_PENDING_KEY, RESTORE_TARGETS_KEY
from .reconstruct import (
    PvTipoTarget,
    ReconstructMode,
    ReconstructReport,
    profile_snapshot_from_conn,
    reconstruct_register,
    targets_from_seed,
)
from .seed_import import (
    SeedIdentityError,
    apply_seed,
    envelope_from_plaintext,
    parse_envelope,
    validate_seed_identity,
)

logger = logging.getLogger(__name__)

PENDIENTE = "1"
COPIAS_DIR = "copias"
PREFIJO_TEMP = "facturador-restore-"
FORMATO_COPIA = "%Y%m%dT%H%M%S%fZ"
CAMPO_PV = "punto_venta"
CAMPO_TIPO = "cbte_tipo"
CAMPO_PUNTOS_VENTA = "puntos_venta"
NOMBRE_ESTA_PC = "Esta PC"
NOMBRE_CLAVE_USADA = "Clave usada"

MENSAJE_CLAVE = "La clave no abre este backup. El perfil no se modificó."
MENSAJE_FORMATO_CLAVE = (
    "La clave de recuperación no tiene el formato esperado. "
    "Tiene que empezar con AGE-SECRET-KEY-1."
)
MENSAJE_IDENTIDAD_NO_ABRE = (
    "La identidad de esta PC no abre este backup. El perfil no se modificó."
)
MENSAJE_SIN_CLAVE = "Falta la clave para abrir el backup."
MENSAJE_COPIA = "No se pudo guardar una copia del perfil. No se reemplazó nada."
MENSAJE_OBJETIVOS = "El perfil no tiene los datos para reconstruir el registro."
MENSAJE_S3_DATOS = "El CUIT, el bucket o el prefijo no son válidos."
MENSAJE_S3_FORM = "Revisá el bucket, el prefijo, la región y las credenciales."
MENSAJE_S3_AUSENTE = "No hay un backup en esa ruta de S3."
MENSAJE_S3 = "No se pudo bajar el backup de S3."
MENSAJE_CREDENCIALES = "No se pudieron guardar las credenciales."
MENSAJE_ARCHIVO = "El archivo no es un backup cifrado."
MENSAJE_ARCHIVO_AUSENTE = "No se encontró el archivo de backup."
MENSAJE_IDENTIDAD = "No se pudo crear la identidad de esta PC."


class RestaurarError(SeedBackupError):
    """La restauración no se aplicó, o no pudo terminar. El mensaje es para la UI."""


@dataclass(frozen=True, repr=False)
class DatosS3:
    """Lo que el usuario cargó para bajar el seed. El secret no sale en ``repr``."""

    bucket: str
    prefix: str
    region: str
    cuit: str
    environment: ArcaEnvironment
    access_key_id: str
    secret: str
    store: ObjectStore | None = None

    def __repr__(self) -> str:
        return f"DatosS3(bucket={self.bucket!r}, region={self.region!r})"

    def __str__(self) -> str:
        return repr(self)


@dataclass(frozen=True, repr=False)
class AjustesS3:
    """Bucket, prefijo y región a dejar en el perfil, y la lista de máquinas."""

    bucket: str = ""
    prefix: str = ""
    region: str = ""
    recipients: str = ""
    store: ObjectStore | None = None

    def __repr__(self) -> str:
        return f"AjustesS3(bucket={self.bucket!r}, region={self.region!r})"

    def __str__(self) -> str:
        return repr(self)


@dataclass(frozen=True, repr=False)
class SemillaAbierta:
    seed: SeedDocument
    manifest: SeedManifest
    publica_recuperacion: str | None

    def __repr__(self) -> str:
        return "SemillaAbierta(...)"

    def __str__(self) -> str:
        return repr(self)


@dataclass(frozen=True)
class ResultadoRestauracion:
    cuit: str
    emisor: str
    puntos_venta: tuple[int, ...]
    ambiente: ArcaEnvironment


def leer_archivo_seed(path: Path) -> bytes:
    if not path.is_file():
        raise RestaurarError(MENSAJE_ARCHIVO_AUSENTE)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise RestaurarError(MENSAJE_ARCHIVO) from exc
    if not data.startswith(AGE_V1_PREFIX):
        raise RestaurarError(MENSAJE_ARCHIVO)
    return data


def bajar_semilla_s3(
    datos: DatosS3, *, credentials_path: Path | None = None
) -> tuple[bytes, str]:
    """Guarda las credenciales, baja ``seed.age`` y ``recipients.txt``."""
    try:
        ajustes = BackupSettingsIn(
            backup_s3_bucket=datos.bucket,
            backup_s3_prefix=datos.prefix,
            backup_s3_region=datos.region,
        )
        cred = CredencialesAwsIn(
            aws_access_key_id=datos.access_key_id,
            aws_secret_access_key=datos.secret,
        )
    except (ValidationError, ValueError):
        raise RestaurarError(MENSAJE_S3_FORM) from None
    try:
        guardar_credenciales(
            cred.aws_access_key_id,
            cred.aws_secret_access_key,
            path=credentials_path,
        )
    except OSError:
        raise RestaurarError(MENSAJE_CREDENCIALES) from None
    try:
        location = SeedLocation.from_config(
            bucket=ajustes.backup_s3_bucket,
            prefix=ajustes.backup_s3_prefix,
            cuit=datos.cuit,
            environment=datos.environment,
        )
    except S3SeedConfigError:
        raise RestaurarError(MENSAJE_S3_DATOS) from None
    perfil = None if datos.store is not None else perfil_para_cliente(credentials_path)
    adapter = S3SeedAdapter(
        location,
        datos.store,
        region_name=ajustes.backup_s3_region,
        profile_name=perfil,
    )
    try:
        ciphertext = adapter.get_seed()
        recipients = adapter.get_recipients(missing_ok=True)
    except S3SeedNotFoundError:
        logger.warning("No está el seed en S3")
        raise RestaurarError(MENSAJE_S3_AUSENTE) from None
    except S3SeedError as exc:
        logger.warning("Falló la descarga del seed (%s)", type(exc).__name__)
        raise RestaurarError(MENSAJE_S3) from None
    return ciphertext, recipients


def abrir_semilla(
    ciphertext: bytes,
    *,
    identity_path: Path | None = None,
    clave: str | None = None,
) -> SemillaAbierta:
    """Descifra y valida la forma del envelope. No toca el perfil."""
    if clave is not None:
        plaintext, publica = _descifrar_clave(ciphertext, clave)
    elif identity_path is not None:
        plaintext = _descifrar_identidad(ciphertext, identity_path)
        publica = None
    else:
        raise RestaurarError(MENSAJE_SIN_CLAVE)
    seed, manifest = parse_envelope(envelope_from_plaintext(plaintext))
    return SemillaAbierta(seed=seed, manifest=manifest, publica_recuperacion=publica)


def perfil_tiene_datos(profile: EnvironmentProfile, conn: sqlite3.Connection) -> bool:
    if get_sealed_fiscal_cuit(conn):
        return True
    if conn.execute("SELECT 1 FROM emisores LIMIT 1").fetchone():
        return True
    if conn.execute("SELECT 1 FROM clients LIMIT 1").fetchone():
        return True
    if conn.execute("SELECT 1 FROM invoices LIMIT 1").fetchone():
        return True
    return profile.paths.cert.is_file() or profile.paths.key.is_file()


def perfil_con_datos(profile: EnvironmentProfile) -> bool:
    """True si ya hay algo que un restore pisaría. No crea la base si no existe."""
    if not profile.paths.db.is_file():
        return False
    conn = connect(profile.paths.db)
    try:
        return perfil_tiene_datos(profile, conn)
    finally:
        conn.close()


def confirmacion_ok(profile: EnvironmentProfile, texto: str | None) -> bool:
    return (texto or "").strip().casefold() == profile.display_name.casefold()


def aplicar_semilla(
    profile: EnvironmentProfile,
    abierta: SemillaAbierta,
    *,
    confirmacion: str | None,
    ajustes: AjustesS3 | None = None,
) -> ResultadoRestauracion:
    """Valida, y solo entonces copia (si hay datos) y escribe la configuración."""
    conn = connect(profile.paths.db)
    try:
        cuit = _validar(abierta, profile, conn)
        _exigir_confirmacion(profile, conn, confirmacion)
        if perfil_tiene_datos(profile, conn):
            copiar_perfil(profile)
        _escribir(conn, abierta, ajustes)
        save_setup_state(profile.paths, evaluate_setup_state(profile, conn))
        _inscribir(profile, conn, abierta, ajustes)
        return _resultado(abierta.seed, profile, cuit)
    finally:
        conn.close()


def restauracion_pendiente(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT value FROM settings WHERE key = ?", (RESTORE_PENDING_KEY,)
    ).fetchone()
    if row is None:
        return False
    return str(row["value"]) == PENDIENTE


def reconstruir_registro_restaurado(
    profile: EnvironmentProfile,
    wsfex: WsfexClient,
) -> ReconstructReport | None:
    """Fase 2 bajo el mismo lock que autorizar, con una conexión propia.

    ``InvoiceService`` ya supera el tope de líneas, así que el lock vive
    acá y no se le agrega un método.
    """
    from ..invoicing.service import _AUTHORIZE_LOCK

    with _AUTHORIZE_LOCK:
        conn = connect(profile.paths.db)
        try:
            return reconstruir_si_pendiente(profile, conn, wsfex)
        finally:
            conn.close()


def reconstruir_si_pendiente(
    profile: EnvironmentProfile,
    conn: sqlite3.Connection,
    wsfex: WsfexClient,
) -> ReconstructReport | None:
    """Fase 2. None si esta PC no quedó a medias de una restauración."""
    targets = _leer_targets(conn)
    if targets is None:
        return None
    if not certificate_pair_is_usable(profile):
        raise RestaurarError("Falta el certificado de esta PC.")
    try:
        cuit = resolve_profile_fiscal_cuit(conn, profile)
    except (FiscalIdentityError, CertificateError) as exc:
        raise SeedIdentityError(str(exc)) from exc
    snapshot = profile_snapshot_from_conn(
        conn, environment=profile.environment.value, cuit_emisor=cuit
    )
    report = reconstruct_register(
        conn,
        wsfex,
        mode=ReconstructMode.FULL,
        targets=targets,
        snapshot=snapshot,
    )
    _borrar_pendiente(conn)
    return report


def copiar_perfil(profile: EnvironmentProfile) -> Path:
    stamp = datetime.now(UTC).strftime(FORMATO_COPIA)
    destino = (
        profile.paths.root.parent / COPIAS_DIR / f"{profile.environment.value}-{stamp}"
    )
    try:
        shutil.copytree(profile.paths.root, destino)
    except OSError as exc:
        raise RestaurarError(MENSAJE_COPIA) from exc
    return destino


def _descifrar_clave(ciphertext: bytes, clave: str) -> tuple[bytes, str]:
    secreto = clave.strip()
    if not is_secret_key(secreto):
        raise RestaurarError(MENSAJE_FORMATO_CLAVE)
    path = _archivo_temporal(secreto)
    try:
        plaintext = _descifrar_o(ciphertext, path, MENSAJE_CLAVE)
        try:
            publica = MachineIdentity(path).public_key()
        except AgeIdentityError:
            raise RestaurarError(MENSAJE_CLAVE) from None
    finally:
        path.unlink(missing_ok=True)
    if publica is None:
        raise RestaurarError(MENSAJE_CLAVE)
    return plaintext, publica


def _descifrar_identidad(ciphertext: bytes, identity_path: Path) -> bytes:
    if not identity_path.is_file():
        raise RestaurarError(MENSAJE_IDENTIDAD_NO_ABRE)
    return _descifrar_o(ciphertext, identity_path, MENSAJE_IDENTIDAD_NO_ABRE)


def _descifrar_o(ciphertext: bytes, identity: Path, mensaje: str) -> bytes:
    try:
        return decrypt_with_identity(ciphertext, identity)
    except SeedBackupError:
        raise RestaurarError(mensaje) from None


def _archivo_temporal(secreto: str) -> Path:
    fd, name = tempfile.mkstemp(prefix=PREFIJO_TEMP, suffix=".txt")
    path = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(secreto + "\n")
        if sys.platform != "win32":
            path.chmod(0o600)
    except OSError:
        path.unlink(missing_ok=True)
        raise RestaurarError(MENSAJE_CLAVE) from None
    return path


def _validar(
    abierta: SemillaAbierta, profile: EnvironmentProfile, conn: sqlite3.Connection
) -> str:
    try:
        cuit = validate_seed_identity(
            abierta.seed,
            abierta.manifest,
            profile,
            conn=None,
            require_certificate=False,
        )
    except CertificateError as exc:
        raise SeedIdentityError(str(exc)) from exc
    sealed = get_sealed_fiscal_cuit(conn)
    if sealed is not None and sealed != cuit:
        raise SeedIdentityError(
            f"CUIT del seed ({cuit}) no coincide con el CUIT "
            f"sellado del perfil ({sealed}). Sin override."
        )
    return cuit


def _exigir_confirmacion(
    profile: EnvironmentProfile, conn: sqlite3.Connection, confirmacion: str | None
) -> None:
    if not perfil_tiene_datos(profile, conn):
        return
    if not confirmacion_ok(profile, confirmacion):
        raise RestaurarError(
            f"Para reemplazar {profile.display_name} hay que escribir ese nombre."
        )


def _escribir(
    conn: sqlite3.Connection,
    abierta: SemillaAbierta,
    ajustes: AjustesS3 | None,
) -> None:
    def _cuerpo(c: sqlite3.Connection) -> None:
        cuit = str(abierta.seed.get("fiscal_cuit") or "")
        seal_fiscal_cuit(c, cuit, commit=False)
        apply_seed(c, abierta.seed)
        _guardar_ubicacion(c, ajustes)
        _guardar_pendiente(c, abierta.seed)

    _txn(conn, _cuerpo)


def _txn(conn: sqlite3.Connection, fn: Callable[[sqlite3.Connection], None]) -> None:
    previous = conn.isolation_level
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            fn(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.isolation_level = previous


def _upsert(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _guardar_ubicacion(conn: sqlite3.Connection, ajustes: AjustesS3 | None) -> None:
    if ajustes is None or not ajustes.bucket.strip():
        return
    prefix = ajustes.prefix.strip() or BACKUP_PREFIX_DEFAULT
    _upsert(conn, BACKUP_S3_BUCKET_KEY, ajustes.bucket.strip())
    _upsert(conn, BACKUP_S3_PREFIX_KEY, prefix)
    _upsert(conn, BACKUP_S3_REGION_KEY, ajustes.region.strip())


def _guardar_pendiente(conn: sqlite3.Connection, seed: Mapping[str, object]) -> None:
    targets = targets_from_seed(seed)
    payload = [{CAMPO_PV: t.punto_venta, CAMPO_TIPO: t.cbte_tipo} for t in targets]
    _upsert(conn, RESTORE_TARGETS_KEY, json.dumps(payload))
    _upsert(conn, RESTORE_PENDING_KEY, PENDIENTE)


def _leer_targets(conn: sqlite3.Connection) -> list[PvTipoTarget] | None:
    if not restauracion_pendiente(conn):
        return None
    row = conn.execute(
        "SELECT value FROM settings WHERE key = ?", (RESTORE_TARGETS_KEY,)
    ).fetchone()
    if row is None:
        raise RestaurarError(MENSAJE_OBJETIVOS)
    return _parse_targets(str(row["value"]))


def _parse_targets(raw_text: str) -> list[PvTipoTarget]:
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RestaurarError(MENSAJE_OBJETIVOS) from exc
    if not isinstance(raw, list) or not raw:
        raise RestaurarError(MENSAJE_OBJETIVOS)
    targets: list[PvTipoTarget] = []
    for item in raw:
        if not isinstance(item, dict) or CAMPO_PV not in item or CAMPO_TIPO not in item:
            raise RestaurarError(MENSAJE_OBJETIVOS)
        targets.append(PvTipoTarget(int(item[CAMPO_PV]), int(item[CAMPO_TIPO])))
    return targets


def _borrar_pendiente(conn: sqlite3.Connection) -> None:
    conn.execute(
        "DELETE FROM settings WHERE key IN (?, ?)",
        (RESTORE_PENDING_KEY, RESTORE_TARGETS_KEY),
    )
    conn.commit()


def _inscribir(
    profile: EnvironmentProfile,
    conn: sqlite3.Connection,
    abierta: SemillaAbierta,
    ajustes: AjustesS3 | None,
) -> None:
    conocidos = _recipients_conocidos(profile, ajustes)
    texto = _con_esta_pc(profile, conocidos, abierta.publica_recuperacion)
    write_recipients_file(profile.paths, texto)
    _hacer_backup(
        profile,
        conn,
        None if ajustes is None else ajustes.store,
        publicar=bool(conocidos.strip()),
    )


def _con_esta_pc(
    profile: EnvironmentProfile, recipients: str, publica_recuperacion: str | None
) -> str:
    try:
        publica = MachineIdentity.for_profile(profile.paths).create()
    except AgeIdentityError:
        raise RestaurarError(MENSAJE_IDENTIDAD) from None
    texto = _con_recuperacion(recipients, publica_recuperacion)
    if publica in parse_recipients(texto):
        return texto
    nombre = nombre_del_equipo() or NOMBRE_ESTA_PC
    if nombre.casefold() == NOMBRE_RECUPERACION.casefold():
        nombre = NOMBRE_ESTA_PC
    return agregar_maquina(texto, nombre=nombre, clave=publica)


def _con_recuperacion(texto: str, publica: str | None) -> str:
    if not publica or publica in parse_recipients(texto):
        return texto
    if clave_de_recuperacion(texto) is None:
        return poner_clave_recuperacion(texto, clave=publica)
    return agregar_maquina(texto, nombre=NOMBRE_CLAVE_USADA, clave=publica)


def _recipients_conocidos(
    profile: EnvironmentProfile, ajustes: AjustesS3 | None
) -> str:
    """La lista que ya existía: la bajada de S3 o la del perfil.

    Un archivo ``seed.age`` no trae ``recipients.txt``. Inventar la lista
    (esta PC y la clave usada) y subirla pisaría en S3 a las otras máquinas.
    """
    if ajustes is not None and ajustes.recipients.strip():
        return ajustes.recipients
    path = recipients_path(profile.paths)
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RestaurarError(
            "No se pudo leer la lista de máquinas con acceso."
        ) from exc


def _hacer_backup(
    profile: EnvironmentProfile,
    conn: sqlite3.Connection,
    store: ObjectStore | None,
    *,
    publicar: bool,
) -> None:
    # Sin recipients no hay backup; el llamador acaba de escribir el archivo.
    if not recipients_path(profile.paths).is_file():
        return
    if not publicar:
        # Queda el seed local. No se sube: no tenemos la lista previa.
        create_encrypted_seed(
            conn, profile.paths, environment=profile.environment.value
        )
        return
    coord = SeedBackupCoordinator(
        conn,
        profile.paths,
        environment=profile.environment.value,
        store=store,
        debounce_s=0,
    )
    try:
        coord.backup_now()
    finally:
        coord.shutdown()


def _resultado(
    seed: Mapping[str, object], profile: EnvironmentProfile, cuit: str
) -> ResultadoRestauracion:
    emisor = _emisor_activo(seed)
    nombre = ""
    pvs: list[int] = []
    if emisor is not None:
        nombre = str(emisor.get("razon_social") or "")
        raw = emisor.get(CAMPO_PUNTOS_VENTA) or []
        if isinstance(raw, list):
            pvs = [int(pv) for pv in raw if isinstance(pv, int) and pv >= 1]
    return ResultadoRestauracion(
        cuit=cuit,
        emisor=nombre,
        puntos_venta=tuple(pvs),
        ambiente=profile.environment,
    )


def _emisor_activo(seed: Mapping[str, object]) -> Mapping[str, object] | None:
    emisores = seed.get("emisores")
    if not isinstance(emisores, list) or not emisores:
        return None
    active = seed.get("active_emisor_id")
    for emisor in emisores:
        if isinstance(emisor, Mapping) and emisor.get("id") == active:
            return emisor
    primero = emisores[0]
    if isinstance(primero, Mapping):
        return primero
    return None
