"""Importar un seed cifrado con validación de identidad.

Orden fijo de rechazo (fail-fast, sin override)::

    cert → environment → CUIT → schema → integrity

El CUIT se valida en tres vías cuando hay DB: **sello == certificado ==
seed**. Ningún fetch a ARCA ni wipe del registro ocurre hasta que este
módulo acepta el envelope. El seed restaura config (emisores, clientes, UI).
El registro lo reconstruye ``restore.reconstruct`` cuando el certificado ya está
(o, en otra PC, cuando se lo carga después). ``apply_seed`` sobrescribe
la config de emisor/UI del perfil con la del seed.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict, cast

from ..backup.seed_backup import (
    CLAVE_CLIENTES,
    CLAVE_ES_DEFAULT,
    FLAG_DEFAULT,
    FLAG_NO_DEFAULT,
    SEED_FORMAT,
    SEED_FORMAT_VERSION,
    SEED_FORMAT_VERSION_SIN_CLIENTES,
    ClientSeed,
    ListedClientSeed,
    SeedBackupError,
    SeedDocument,
    SeedEnvelope,
    SeedManifest,
    assert_seed_has_no_secrets,
    decrypt_with_identity,
    seed_checksum,
)
from ..certificates.certificate import CertificateError, load_certificate_metadata
from ..certificates.fiscal_identity import (
    FiscalIdentityError,
    get_sealed_fiscal_cuit,
    resolve_profile_fiscal_cuit,
)
from ..runtime.profile import EnvironmentProfile
from ..runtime.setup import SetupState, is_ready, reconcile_setup_state
from ..storage import repo
from ..storage.emisor_settings import (
    ACTIVE_EMISOR_KEY,
    BACKUP_PREFIX_DEFAULT,
    CONDICION_IVA_DEFAULT,
)
from ..storage.migrations import latest_version
from ..storage.repo._common import now


class SeedIdentityError(SeedBackupError):
    """El seed no coincide con la identidad del perfil (sin escape hatch)."""


def envelope_from_plaintext(plaintext: bytes) -> SeedEnvelope:
    """Parsea el JSON en claro. No lo loguea."""
    try:
        envelope = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SeedBackupError(
            "El plaintext del seed no es un envelope JSON válido."
        ) from exc
    if not isinstance(envelope, dict):
        raise SeedBackupError("Envelope inválido: se esperaba un objeto JSON.")
    return cast(SeedEnvelope, envelope)


def load_envelope_from_age(
    ciphertext_path: Path,
    identity_path: Path,
    *,
    age_bin: str = "age",
) -> SeedEnvelope:
    """Descifra ``seed.age`` y parsea el envelope JSON."""
    if not ciphertext_path.is_file():
        raise SeedBackupError(f"No existe el seed: {ciphertext_path}")
    if not identity_path.is_file():
        raise SeedBackupError(f"No existe la identidad age: {identity_path}")
    plaintext = decrypt_with_identity(
        ciphertext_path.read_bytes(), identity_path, age_bin=age_bin
    )
    return envelope_from_plaintext(plaintext)


def parse_envelope(
    envelope: SeedEnvelope,
) -> tuple[SeedDocument, SeedManifest]:
    """Valida forma/formato del envelope; no chequea identidad del perfil."""
    assert_seed_has_no_secrets(envelope)
    if envelope.get("format") != SEED_FORMAT:
        raise SeedBackupError(
            f"Formato de seed desconocido: {envelope.get('format')!r}."
        )
    try:
        format_version = int(envelope["format_version"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SeedBackupError("format_version inválido en el seed.") from exc
    if (
        format_version < SEED_FORMAT_VERSION_SIN_CLIENTES
        or format_version > SEED_FORMAT_VERSION
    ):
        raise SeedBackupError(
            f"Versión de formato de seed no soportada: {format_version}."
        )
    try:
        raw_seed = envelope["seed"]
        raw_manifest = envelope["manifest"]
    except KeyError as exc:
        raise SeedBackupError(
            f"Envelope incompleto: falta la clave {exc.args[0]!r}."
        ) from exc
    if not isinstance(raw_seed, Mapping) or not isinstance(raw_manifest, Mapping):
        raise SeedBackupError("Envelope inválido: seed/manifest deben ser objetos.")
    return cast(SeedDocument, dict(raw_seed)), cast(SeedManifest, dict(raw_manifest))


def assert_profile_ready(
    profile: EnvironmentProfile, conn: sqlite3.Connection
) -> SetupState:
    """Exige setup ``ready`` antes de rebuild/catch-up."""
    state = reconcile_setup_state(profile, conn)
    if not is_ready(state):
        raise SeedIdentityError(
            f"El perfil aún no completó el setup (paso: {state.value}). "
            "Completar certificado, emisor y punto de venta antes de "
            "restaurar o sincronizar desde ARCA."
        )
    return state


def validate_seed_identity(
    seed: SeedDocument,
    manifest: SeedManifest,
    profile: EnvironmentProfile,
    *,
    conn: sqlite3.Connection | None = None,
    require_certificate: bool = True,
) -> str:
    """Validación cert → env → CUIT → schema → integrity.

    Devuelve el CUIT fiscal aceptado (sello == cert == seed cuando ``conn``
    está presente y el perfil está listo).
    """
    # 1. Certificado instalado (identidad de la máquina).
    meta = load_certificate_metadata(profile)
    if require_certificate and meta is None:
        raise SeedIdentityError(
            "Falta el certificado del perfil (cert → …). "
            "Instalar el par cert/key antes de restaurar el seed."
        )
    if meta is not None and meta.environment != profile.environment:
        raise SeedIdentityError(
            f"El certificado es de ambiente {meta.environment.value}, "
            f"pero el perfil es {profile.environment.value}."
        )

    # 2. Ambiente del seed vs perfil.
    seed_env = str(seed.get("environment", "")).strip().lower()
    if seed_env not in ("homo", "prod"):
        raise SeedIdentityError(
            f"Ambiente del seed inválido: {seed.get('environment')!r}."
        )
    if seed_env != profile.environment.value:
        raise SeedIdentityError(
            f"Seed de ambiente {seed_env} no se puede importar en un perfil "
            f"{profile.environment.value} (sin override)."
        )

    # 3. CUIT: seed vs cert; con conn, también vs sello (tres vías).
    seed_cuit = str(seed.get("fiscal_cuit") or "").strip()
    if not seed_cuit.isdigit() or len(seed_cuit) != 11:
        raise SeedIdentityError(
            f"CUIT fiscal del seed inválido: {seed.get('fiscal_cuit')!r}."
        )
    if meta is not None and meta.cuit != seed_cuit:
        raise SeedIdentityError(
            f"CUIT del seed ({seed_cuit}) no coincide con el certificado "
            f"({meta.cuit}). Sin override."
        )
    accepted = seed_cuit
    if conn is not None:
        try:
            profile_cuit = resolve_profile_fiscal_cuit(conn, profile)
        except (FiscalIdentityError, CertificateError) as exc:
            raise SeedIdentityError(str(exc)) from exc
        if profile_cuit != seed_cuit:
            raise SeedIdentityError(
                f"CUIT del seed ({seed_cuit}) no coincide con el CUIT "
                f"sellado/certificado del perfil ({profile_cuit}). "
                "Sin override."
            )
        accepted = profile_cuit

    # 4. Schema: el seed no puede ser más nuevo que esta app.
    try:
        seed_schema = int(seed["schema_version"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SeedIdentityError("schema_version del seed inválido.") from exc
    app_schema = latest_version()
    if seed_schema < 1:
        raise SeedIdentityError(f"schema_version del seed inválido: {seed_schema}.")
    if seed_schema > app_schema:
        raise SeedIdentityError(
            f"El seed pide schema_version={seed_schema} pero esta app solo "
            f"conoce hasta {app_schema}. Actualizar la app antes de restaurar."
        )
    try:
        manifest_schema = int(manifest["schema_version"])
    except (KeyError, TypeError, ValueError) as exc:
        raise SeedIdentityError("schema_version del manifiesto inválido.") from exc
    if manifest_schema != seed_schema:
        raise SeedIdentityError(
            f"schema_version del manifiesto ({manifest_schema}) no coincide "
            f"con el del seed ({seed_schema})."
        )

    # 5. Integridad: checksum del cuerpo del seed.
    expected = str(manifest.get("checksum") or "").strip()
    if not expected.startswith("sha256:") or len(expected) != len("sha256:") + 64:
        raise SeedIdentityError("checksum del manifiesto inválido.")
    actual = seed_checksum(seed)
    if actual != expected:
        raise SeedIdentityError(
            "checksum del seed no coincide con el manifiesto (integridad fallida)."
        )
    return accepted


class ImportedClient(TypedDict):
    """Fila de ``clients`` que escribe la restauración."""

    razon_social: str
    domicilio: str
    pais_dst: int
    cuit_pais: int
    id_impositivo: str
    moneda_default: str
    incoterms_default: str
    idioma_default: int
    forma_pago_default: str
    descripcion_default: str
    cuenta_recaudadora: str | None
    is_default: int


_CAMPOS_CLIENTE = (
    "razon_social",
    "domicilio",
    "pais_dst",
    "cuit_pais",
    "id_impositivo",
    "moneda_default",
    "incoterms_default",
    "idioma_default",
    "forma_pago_default",
    "descripcion_default",
    "cuenta_recaudadora",
    "is_default",
)


def _payload_cliente(
    client: ClientSeed | ListedClientSeed, *, es_default: int
) -> ImportedClient:
    if not isinstance(client, Mapping):
        raise SeedBackupError("seed: cliente inválido.")
    return {
        "razon_social": str(client["razon_social"]),
        "domicilio": str(client.get("domicilio") or ""),
        "pais_dst": int(client["pais_dst"]),
        "cuit_pais": int(client["cuit_pais"]),
        "id_impositivo": str(client.get("id_impositivo") or ""),
        "moneda_default": str(client.get("moneda_default") or "DOL"),
        "incoterms_default": str(client.get("incoterms_default") or ""),
        "idioma_default": int(client.get("idioma_default") or 1),
        "forma_pago_default": str(client.get("forma_pago_default") or ""),
        "descripcion_default": str(client.get("descripcion_default") or ""),
        # Opcional: los seeds anteriores no la traen.
        "cuenta_recaudadora": (
            str(client.get("cuenta_recaudadora") or "").strip() or None
        ),
        "is_default": es_default,
    }


def _guardar_cliente(
    conn: sqlite3.Connection,
    client: ClientSeed | ListedClientSeed,
    ts: str,
    *,
    es_default: int,
) -> str:
    client_id = str(client["id"])
    payload: Mapping[str, object] = _payload_cliente(client, es_default=es_default)
    existing = repo.get_client(conn, client_id)
    if existing is None:
        conn.execute(
            f"INSERT INTO clients (id, {', '.join(_CAMPOS_CLIENTE)},"
            " created_at, updated_at)"
            f" VALUES (?{', ?' * len(_CAMPOS_CLIENTE)}, ?, ?)",
            (client_id, *(payload[campo] for campo in _CAMPOS_CLIENTE), ts, ts),
        )
    else:
        asignaciones = ", ".join(f"{campo} = ?" for campo in _CAMPOS_CLIENTE)
        conn.execute(
            f"UPDATE clients SET {asignaciones}, updated_at = ? WHERE id = ?",
            (*(payload[campo] for campo in _CAMPOS_CLIENTE), ts, client_id),
        )
    return client_id


def _borrar_clientes_fuera_de(conn: sqlite3.Connection, ids: list[str]) -> None:
    """Deja solo los clientes del seed.

    Si una factura apuntaba a otro, suelta el vínculo: el registro se
    reconstruye desde ARCA al cargar el certificado.
    """
    if not ids:
        conn.execute("UPDATE invoices SET client_id = NULL WHERE client_id IS NOT NULL")
        conn.execute("DELETE FROM clients")
        return
    marcas = ",".join("?" * len(ids))
    conn.execute(
        f"UPDATE invoices SET client_id = NULL WHERE client_id NOT IN ({marcas})",
        ids,
    )
    conn.execute(f"DELETE FROM clients WHERE id NOT IN ({marcas})", ids)


def _aplicar_cliente_default(
    conn: sqlite3.Connection, seed: SeedDocument, ts: str
) -> None:
    """Seed viejo: solo el cliente default, sin borrar el resto."""
    conn.execute("UPDATE clients SET is_default = 0")
    client = seed.get("default_client")
    if client is None:
        return
    _guardar_cliente(conn, client, ts, es_default=FLAG_DEFAULT)


def _aplicar_lista_clientes(
    conn: sqlite3.Connection, seed: SeedDocument, ts: str
) -> None:
    clientes = seed.get(CLAVE_CLIENTES)
    if not isinstance(clientes, list):
        raise SeedBackupError("seed.clients inválido.")
    conn.execute("UPDATE clients SET is_default = 0")
    ids: list[str] = []
    for cliente in clientes:
        if not isinstance(cliente, Mapping):
            raise SeedBackupError("seed.clients contiene una entrada inválida.")
        flag = cliente.get(CLAVE_ES_DEFAULT, FLAG_NO_DEFAULT)
        if flag not in (FLAG_NO_DEFAULT, FLAG_DEFAULT):
            raise SeedBackupError("seed.clients: is_default inválido.")
        ids.append(_guardar_cliente(conn, cliente, ts, es_default=int(flag)))
    _borrar_clientes_fuera_de(conn, ids)


def _reemplazar_emisores(
    conn: sqlite3.Connection, seed: SeedDocument, env: str, ts: str
) -> None:
    """Reemplaza los emisores. Suelta el vínculo de las facturas para que el
    DELETE no choque con la clave foránea, y lo devuelve si ese id vuelve."""
    enlaces = [
        (str(row["id"]), str(row["emisor_id"]))
        for row in conn.execute(
            "SELECT id, emisor_id FROM invoices WHERE emisor_id IS NOT NULL"
        )
    ]
    conn.execute("UPDATE invoices SET emisor_id = NULL WHERE emisor_id IS NOT NULL")
    conn.execute("DELETE FROM emisores")
    quedaron: set[str] = set()
    for emisor in seed.get("emisores") or []:
        if not isinstance(emisor, Mapping):
            raise SeedBackupError("seed.emisores contiene una entrada inválida.")
        puntos = emisor.get("puntos_venta") or [1]
        if not isinstance(puntos, list) or not puntos:
            puntos = [1]
        clean_pv = [int(v) for v in puntos if isinstance(v, int) and v >= 1]
        if not clean_pv:
            clean_pv = [1]
        emisor_id = str(emisor["id"])
        conn.execute(
            "INSERT INTO emisores ("
            "  id, razon_social, domicilio, iibb, inicio_actividades,"
            "  condicion_iva, ambiente, puntos_venta, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                emisor_id,
                str(emisor.get("razon_social") or ""),
                str(emisor.get("domicilio") or ""),
                str(emisor.get("iibb") or ""),
                str(emisor.get("inicio_actividades") or ""),
                str(emisor.get("condicion_iva") or CONDICION_IVA_DEFAULT),
                str(emisor.get("ambiente") or env),
                json.dumps(clean_pv),
                ts,
                ts,
            ),
        )
        quedaron.add(emisor_id)
    for invoice_id, emisor_id in enlaces:
        if emisor_id in quedaron:
            conn.execute(
                "UPDATE invoices SET emisor_id = ? WHERE id = ?",
                (emisor_id, invoice_id),
            )


def apply_seed(conn: sqlite3.Connection, seed: SeedDocument) -> None:
    """Reemplaza config del perfil con el seed (emisores / settings / cliente).

    No borra facturas ni ``arca_params``. No sella el CUIT: el perfil debe
    estar ``ready`` (CUIT ya sellado y validado en pre-flight). Seguro dentro
    de una transacción corta (sin ``with conn:`` interno).
    """
    env = str(seed["environment"]).strip().lower()
    seed_cuit = str(seed["fiscal_cuit"]).strip()
    sealed = get_sealed_fiscal_cuit(conn)
    if sealed is None:
        raise SeedIdentityError(
            "Perfil sin CUIT fiscal sellado; completar el setup antes de "
            "aplicar el seed."
        )
    if sealed != seed_cuit:
        raise SeedIdentityError(
            f"CUIT del seed ({seed_cuit}) no coincide con el sello del "
            f"perfil ({sealed}). Sin override."
        )

    ts = now()
    _reemplazar_emisores(conn, seed, env, ts)

    active = seed.get("active_emisor_id")
    settings_rows = {
        ACTIVE_EMISOR_KEY: str(active) if active else "",
        "backup_s3_bucket": "",
        "backup_s3_prefix": BACKUP_PREFIX_DEFAULT,
    }
    ui = seed.get("ui") or {}
    if isinstance(ui, Mapping):
        settings_rows["backup_s3_bucket"] = str(
            ui.get("backup_s3_bucket") or ""
        ).strip()
        prefix = str(ui.get("backup_s3_prefix") or "").strip()
        settings_rows["backup_s3_prefix"] = prefix or BACKUP_PREFIX_DEFAULT

    for key, value in settings_rows.items():
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    if CLAVE_CLIENTES in seed:
        _aplicar_lista_clientes(conn, seed, ts)
    else:
        _aplicar_cliente_default(conn, seed, ts)


def import_seed_envelope(
    conn: sqlite3.Connection,
    envelope: SeedEnvelope,
    profile: EnvironmentProfile,
    *,
    require_certificate: bool = True,
) -> SeedDocument:
    """Parse + validate identity + apply. Devuelve el seed aceptado."""
    seed, manifest = parse_envelope(envelope)
    try:
        validate_seed_identity(
            seed,
            manifest,
            profile,
            conn=conn,
            require_certificate=require_certificate,
        )
    except CertificateError as exc:
        raise SeedIdentityError(str(exc)) from exc
    apply_seed(conn, seed)
    return seed
