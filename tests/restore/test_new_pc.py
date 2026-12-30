"""Restaurar en otra PC: clientes en el seed, fase sin certificado, clave efímera."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import httpx
import pytest

from facturador.arca.wsfex import WsfexClient
from facturador.backup.age_identity import (
    MachineIdentity,
    generar_clave_recuperacion,
    is_secret_key,
)
from facturador.backup.s3_seed import MemoryObjectStore
from facturador.backup.seed_backup import (
    SEED_FORMAT,
    SEED_FORMAT_VERSION,
    SEED_FORMAT_VERSION_SIN_CLIENTES,
    assemble_seed,
    build_envelope,
    build_manifest,
    create_encrypted_seed,
    ensure_device_id,
    seed_archive_path,
    write_recipients_file,
)
from facturador.certificates.certificate import CertificateError
from facturador.certificates.fiscal_identity import (
    get_sealed_fiscal_cuit,
    seal_fiscal_cuit,
)
from facturador.certificates.store import store_certificate_pair
from facturador.constants import ArcaEnvironment
from facturador.restore.new_pc import (
    AjustesS3,
    DatosS3,
    RestaurarError,
    abrir_semilla,
    aplicar_semilla,
    bajar_semilla_s3,
    perfil_con_datos,
    reconstruir_registro_restaurado,
    restauracion_pendiente,
)
from facturador.restore.seed_import import apply_seed, parse_envelope
from facturador.runtime.config import Config
from facturador.runtime.profile import EnvironmentProfile
from facturador.runtime.setup import SetupState, load_setup_state
from facturador.storage import repo
from facturador.storage.db import connect
from facturador.storage.emisor_settings import BACKUP_S3_BUCKET_KEY
from facturador.storage.repo.settings import RESTORE_PENDING_KEY
from tests.certificates.test_certificate import OTHER_CUIT, _build_pair
from tests.conftest import TEST_CUIT, install_test_cert_pair, seed_params, seed_settings
from tests.support.arca_fake import FakeArca, FakeWsaa

_HAS_AGE = shutil.which("age") is not None and shutil.which("age-keygen") is not None
requires_age = pytest.mark.skipif(
    not _HAS_AGE, reason="age/age-keygen no están en PATH"
)

_CLIENTE = {
    "razon_social": "CLIENTE DEFAULT SA",
    "domicilio": "Montevideo",
    "pais_dst": 225,
    "cuit_pais": 55000002002,
    "id_impositivo": "218888888888",
    "moneda_default": "DOL",
    "incoterms_default": "",
    "idioma_default": 1,
    "forma_pago_default": "WIRE TRANSFER",
    "descripcion_default": "Servicios",
    "is_default": 1,
}


def _otro(**cambios: object) -> dict:
    data = dict(_CLIENTE)
    data.update(cambios)
    return data


def _perfil(root: Path) -> tuple[EnvironmentProfile, sqlite3.Connection]:
    profile = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, root)
    profile.paths.ensure_layout()
    conn = connect(profile.paths.db)
    seal_fiscal_cuit(conn, TEST_CUIT)
    seed_settings(conn)
    return profile, conn


def _clientes(conn: sqlite3.Connection) -> None:
    repo.create_client(conn, _CLIENTE)
    repo.create_client(
        conn,
        _otro(
            razon_social="BETA LLC",
            domicilio="NY",
            id_impositivo="US1",
            is_default=0,
        ),
    )
    repo.create_client(
        conn,
        _otro(
            razon_social="GAMMA GMBH",
            domicilio="Berlin",
            id_impositivo="DE1",
            is_default=0,
            cuenta_recaudadora="DE00",
        ),
    )


def _firmas(conn: sqlite3.Connection) -> list[tuple[str, str, int, str]]:
    return [
        (
            row["razon_social"],
            row["domicilio"],
            int(row["is_default"]),
            row["cuenta_recaudadora"] or "",
        )
        for row in repo.list_clients(conn)
    ]


def _semilla(
    profile: EnvironmentProfile, conn: sqlite3.Connection, publica: str
) -> bytes:
    write_recipients_file(profile.paths, f"# Recuperación\n{publica}\n")
    create_encrypted_seed(conn, profile.paths, environment="homo")
    return seed_archive_path(profile.paths).read_bytes()


def _arbol(root: Path) -> bytes:
    partes: list[bytes] = []
    if not root.exists():
        return b""
    for path in sorted(root.rglob("*")):
        if path.is_file():
            partes.append(path.relative_to(root).as_posix().encode())
            partes.append(path.read_bytes())
    return b"\0".join(partes)


@requires_age
def test_la_lista_de_clientes_viaja_y_vuelve(tmp_path: Path) -> None:
    origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    destino, vacio = _perfil(tmp_path / "destino")
    # El destino arranca con otro cliente: la lista restaurada lo reemplaza.
    repo.create_client(vacio, _otro(razon_social="SOBRANTE", is_default=1))
    clave = generar_clave_recuperacion()
    ciphertext = _semilla(origen, conn, clave.publica)
    abierta = abrir_semilla(ciphertext, clave=clave.privada)
    resultado = aplicar_semilla(
        destino, abierta, confirmacion="Homologación", ajustes=AjustesS3()
    )
    assert resultado.cuit == TEST_CUIT
    assert resultado.emisor == "MI EMPRESA S.R.L."
    assert resultado.puntos_venta == (1,)
    assert _firmas(vacio) == _firmas(conn)
    assert load_setup_state(destino.paths) is SetupState.CERTIFICATE_REQUIRED
    assert restauracion_pendiente(vacio)
    assert not destino.paths.cert.is_file()
    publica = MachineIdentity.for_profile(destino.paths).public_key()
    texto = (destino.paths.backups_dir / "recipients.txt").read_text(encoding="utf-8")
    assert publica in texto
    assert clave.publica in texto
    assert clave.privada not in texto
    conn.close()
    vacio.close()


@requires_age
def test_clave_que_no_abre_no_toca_el_perfil(tmp_path: Path) -> None:
    origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    destino, vacio = _perfil(tmp_path / "destino")
    repo.create_client(vacio, _CLIENTE)
    buena = generar_clave_recuperacion()
    ciphertext = _semilla(origen, conn, buena.publica)
    mala = generar_clave_recuperacion()
    antes = _arbol(destino.paths.root)
    with pytest.raises(RestaurarError, match="no abre"):
        abrir_semilla(ciphertext, clave=mala.privada)
    assert _arbol(destino.paths.root) == antes
    assert not (tmp_path / "copias").exists()
    conn.close()
    vacio.close()


@requires_age
def test_la_clave_pegada_no_queda_en_disco_ni_en_s3(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    clave = generar_clave_recuperacion()
    assert is_secret_key(clave.privada)
    ciphertext = _semilla(origen, conn, clave.publica)
    store = MemoryObjectStore()
    store.objects[("bucket", f"facturador/{TEST_CUIT}/homo/seed.age")] = ciphertext
    store.objects[("bucket", f"facturador/{TEST_CUIT}/homo/recipients.txt")] = (
        f"# Recuperación\n{clave.publica}\n".encode()
    )
    credenciales = tmp_path / "credentials"
    bajado, recipients = bajar_semilla_s3(
        DatosS3(
            bucket="bucket",
            prefix="facturador",
            region="us-east-1",
            cuit=TEST_CUIT,
            environment=ArcaEnvironment.HOMO,
            access_key_id="AKIA" + "A" * 16,
            secret="a" * 20,
            store=store,
        ),
        credentials_path=credenciales,
    )
    destino = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "nueva")
    abierta = abrir_semilla(bajado, clave=clave.privada)
    aplicar_semilla(
        destino,
        abierta,
        confirmacion=None,
        ajustes=AjustesS3(
            bucket="bucket",
            prefix="facturador",
            region="us-east-1",
            recipients=recipients,
            store=store,
        ),
    )
    secreto = clave.privada.encode()
    assert secreto not in credenciales.read_bytes()
    assert secreto not in _arbol(tmp_path)
    for cuerpo in store.objects.values():
        assert secreto not in cuerpo
    assert secreto.decode() not in caplog.text
    import tempfile

    for resto in Path(tempfile.gettempdir()).glob("facturador-restore-*"):
        assert secreto not in resto.read_bytes()
    conn.close()


def test_seed_viejo_sin_lista_restaura_solo_el_default(tmp_path: Path) -> None:
    origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    seed = assemble_seed(conn, environment="homo")
    del seed["clients"]
    paths = origen.paths
    envelope = {
        "format": SEED_FORMAT,
        "format_version": SEED_FORMAT_VERSION_SIN_CLIENTES,
        "seed": seed,
        "manifest": build_manifest(seed, device_id=ensure_device_id(paths)),
    }
    parse_envelope(envelope)
    destino = connect(tmp_path / "destino.db")
    try:
        seal_fiscal_cuit(destino, TEST_CUIT)
        apply_seed(destino, seed)
        destino.commit()
        filas = repo.list_clients(destino)
        assert len(filas) == 1
        assert filas[0]["razon_social"] == "CLIENTE DEFAULT SA"
        assert filas[0]["is_default"] == 1
    finally:
        destino.close()
        conn.close()


def test_formato_actual_incluye_la_lista(tmp_path: Path) -> None:
    _origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    seed = assemble_seed(conn, environment="homo")
    envelope = build_envelope(seed, build_manifest(seed, device_id="device"))
    assert envelope["format_version"] == SEED_FORMAT_VERSION
    assert SEED_FORMAT_VERSION > SEED_FORMAT_VERSION_SIN_CLIENTES
    assert len(seed["clients"]) == 3
    assert sum(item["is_default"] for item in seed["clients"]) == 1
    conn.close()


@requires_age
def test_reemplazar_un_ambiente_con_datos_pide_el_nombre_y_copia(
    tmp_path: Path,
) -> None:
    origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    destino, vacio = _perfil(tmp_path / "destino")
    repo.create_client(vacio, _otro(razon_social="VIEJO", is_default=1))
    clave = generar_clave_recuperacion()
    ciphertext = _semilla(origen, conn, clave.publica)
    abierta = abrir_semilla(ciphertext, clave=clave.privada)
    antes = vacio.execute("SELECT razon_social FROM clients").fetchone()[0]
    with pytest.raises(RestaurarError, match="escribir"):
        aplicar_semilla(destino, abierta, confirmacion="no", ajustes=AjustesS3())
    assert vacio.execute("SELECT razon_social FROM clients").fetchone()[0] == antes
    assert not (tmp_path / "copias").exists()
    aplicar_semilla(destino, abierta, confirmacion="homologación", ajustes=AjustesS3())
    copias = list((tmp_path / "copias").iterdir())
    assert len(copias) == 1
    assert _firmas(vacio) == _firmas(conn)
    conn.close()
    vacio.close()


@requires_age
def test_el_certificado_de_otro_cuit_no_reconstruye(
    tmp_path: Path, test_cert_and_key: tuple[bytes, bytes]
) -> None:
    origen, conn = _perfil(tmp_path / "origen")
    _clientes(conn)
    destino, vacio = _perfil(tmp_path / "destino")
    clave = generar_clave_recuperacion()
    abierta = abrir_semilla(_semilla(origen, conn, clave.publica), clave=clave.privada)
    aplicar_semilla(destino, abierta, confirmacion="Homologación", ajustes=AjustesS3())
    cert_pem, key_pem, _ = _build_pair(cuit=OTHER_CUIT)
    with pytest.raises(CertificateError, match="sellado"):
        store_certificate_pair(
            destino, cert_pem, key_pem, sealed_cuit=get_sealed_fiscal_cuit(vacio)
        )
    assert restauracion_pendiente(vacio)
    assert destino.paths.cert.is_file() is False
    # El par de prueba del CUIT sellado sí habilita la fase 2.
    install_test_cert_pair(destino.paths, *test_cert_and_key)
    arca = FakeArca()
    arca.seed_issued(tipo=19, pv=1, nro=1, imp_total="100.00")
    wsfex = WsfexClient(
        Config(env=ArcaEnvironment.HOMO, paths=destino.paths),
        wsaa=FakeWsaa(),
        http=httpx.Client(transport=httpx.MockTransport(arca.handler)),
    )
    seed_params(vacio)
    report = reconstruir_registro_restaurado(destino, wsfex)
    assert report is not None
    assert report.inserted == 1
    assert report.gaps == []
    assert not restauracion_pendiente(vacio)
    conn.close()
    vacio.close()


@requires_age
def test_archivo_no_pisa_la_lista_de_maquinas_en_s3(tmp_path: Path) -> None:
    """Un seed.age no trae recipients: no se sube una lista inventada."""
    origen, conn = _perfil(tmp_path / "origen")
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, 'bucket') "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (BACKUP_S3_BUCKET_KEY,),
    )
    conn.commit()
    _clientes(conn)
    clave = generar_clave_recuperacion()
    ciphertext = _semilla(origen, conn, clave.publica)
    destino = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "nueva")
    destino.paths.ensure_layout()
    otra = generar_clave_recuperacion()
    write_recipients_file(destino.paths, f"# Otra PC\n{otra.publica}\n")
    store = MemoryObjectStore()
    abierta = abrir_semilla(ciphertext, clave=clave.privada)
    aplicar_semilla(
        destino,
        abierta,
        confirmacion=None,
        ajustes=AjustesS3(store=store),
    )
    texto = (destino.paths.backups_dir / "recipients.txt").read_text(encoding="utf-8")
    assert otra.publica in texto
    assert clave.publica in texto
    subidos = b"".join(store.objects.values())
    assert otra.publica.encode() in subidos

    sola = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "sola")
    store_vacio = MemoryObjectStore()
    aplicar_semilla(
        sola,
        abierta,
        confirmacion=None,
        ajustes=AjustesS3(store=store_vacio),
    )
    assert store_vacio.objects == {}
    local = (sola.paths.backups_dir / "recipients.txt").read_text(encoding="utf-8")
    assert clave.publica in local
    assert (sola.paths.backups_dir / "seed.age").is_file()
    conn.close()


def test_perfil_nuevo_no_tiene_datos(tmp_path: Path) -> None:
    profile = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "nuevo")
    assert perfil_con_datos(profile) is False
    assert not profile.paths.db.is_file()


def test_settings_no_pisa_la_restauracion_pendiente(tmp_path: Path) -> None:
    from facturador.storage.repo.settings import save_settings

    _profile, conn = _perfil(tmp_path / "origen")
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?)",
        (RESTORE_PENDING_KEY, "1"),
    )
    conn.commit()
    with pytest.raises(ValueError, match="identidad fiscal"):
        save_settings(conn, {RESTORE_PENDING_KEY: "0"})
    assert restauracion_pendiente(conn)
    conn.close()
