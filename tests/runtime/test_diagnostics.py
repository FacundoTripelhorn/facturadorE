"""Diagnóstico del perfil: ok / aviso / bloquea, local siempre y ARCA a pedido."""

import dataclasses
import datetime as dt
import shutil
import sqlite3

import httpx
import pytest

from facturador.arca.events import record_events
from facturador.backup.age_identity import MachineIdentity
from facturador.backup.seed_backup import recipients_path
from facturador.backup.seed_backup_sync import (
    LAST_ERROR_KEY,
    LAST_SUCCESS_KEY,
    STATUS_KEY,
    _write_settings,
)
from facturador.certificates.certificate import load_certificate_metadata
from facturador.certificates.fiscal_identity import (
    get_sealed_fiscal_cuit,
    seal_fiscal_cuit,
)
from facturador.constants import ArcaEnvironment
from facturador.runtime import diagnostics
from facturador.runtime.diagnostics import Destino, Nivel, diagnosticar_perfil
from facturador.runtime.profile import EnvironmentProfile
from facturador.server.setup_guard import is_setup_exempt
from facturador.storage.emisor_settings import load_settings, save_settings
from facturador.web.routes.configuracion import url_configuracion
from facturador.web.view_constants import TabConfiguracion
from tests.conftest import TEST_CUIT
from tests.runtime.test_setup import _client_for_profile

AGE_KEY = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p"

CLIENTE = {
    "razon_social": "CLIENTE URUGUAY S.A.",
    "domicilio": "Av. Siempreviva 123, Montevideo",
    "pais_dst": 225,
    "cuit_pais": 55000002002,
    "id_impositivo": "RUT 219999830019",
    "descripcion_default": "Servicios de desarrollo de software",
    "is_default": True,
}


def _profile(api) -> EnvironmentProfile:
    return api.app.state.profile


def _chequeo(chequeos, titulo):
    return next(c for c in chequeos if c.titulo == titulo)


requires_age_keygen = pytest.mark.skipif(
    shutil.which("age-keygen") is None,
    reason="age-keygen no está en PATH (CI lo instala; ver workflow)",
)


def _backup_al_dia(
    api, *, con_identidad: bool = False, con_recuperacion: bool = True
) -> None:
    conn = api.conn
    save_settings(
        conn, dataclasses.replace(load_settings(conn), backup_s3_bucket="mi-bucket")
    )
    partes: list[str] = []
    if con_recuperacion:
        partes.append(f"# Recuperación\n{AGE_KEY}\n")
    else:
        partes.append(f"{AGE_KEY}\n")
    if con_identidad:
        clave = MachineIdentity.for_profile(_profile(api).paths).create()
        partes.append(f"{clave}\n")
    recipients_path(_profile(api).paths).write_text("".join(partes), encoding="utf-8")
    _write_settings(
        conn, {STATUS_KEY: "ok", LAST_SUCCESS_KEY: "2026-09-20T10:00:00+00:00"}
    )


# --- página ---


def test_perfil_listo_con_avisos_no_consulta_arca(api, arca):
    r = api.get("/diagnostico")
    assert r.status_code == 200
    assert "Se puede emitir," in r.text  # sin S3: el backup es un aviso
    assert f"CUIT {TEST_CUIT}" in r.text
    assert "Solo local" in r.text
    assert "ARCA todavía no se verificó" in r.text
    assert "Verificar ARCA" in r.text
    assert arca.calls["FEXDummy"] == 0
    assert arca.calls["FEXGetLast_CMP"] == 0


@requires_age_keygen
def test_perfil_listo_sin_avisos(api, arca):
    _backup_al_dia(api, con_identidad=True)
    r = api.get("/diagnostico?arca=1")
    assert r.status_code == 200
    assert "Listo para emitir." in r.text
    assert "Al día. Último backup: 2026-09-20." in r.text


def test_menu_tiene_diagnostico(api):
    assert 'href="/diagnostico"' in api.get("/configuracion").text


def test_funciona_sin_setup_y_explica_que_falta(tmp_path):
    profile = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "p")
    client = _client_for_profile(profile, seed=False)

    r = client.get("/diagnostico", follow_redirects=False)
    assert r.status_code == 200  # no redirige a /setup
    assert "No se puede emitir." in r.text
    assert "No hay certificado instalado." in r.text
    assert "Incompleta: falta el certificado." in r.text
    assert "No hay emisor activo." in r.text
    assert 'href="/setup"' in r.text

    r = client.get("/diagnostico?arca=1")
    assert r.status_code == 200
    assert "No se puede verificar hasta completar" in r.text


def test_diagnostico_es_setup_exempt():
    assert is_setup_exempt("GET", "/diagnostico")
    assert is_setup_exempt("GET", "/diagnostico/actualizacion")


# --- certificado ---


def test_certificado_por_vencer_es_aviso_y_vencido_bloquea(api):
    profile = _profile(api)
    meta = load_certificate_metadata(profile)
    assert meta is not None

    pronto = meta.not_valid_after - dt.timedelta(days=10, hours=1)
    cert = _chequeo(diagnosticar_perfil(profile, api.conn, ahora=pronto), "Certificado")
    assert cert.nivel is Nivel.AVISO
    assert "Quedan 10 días." in cert.detalle

    vencido = meta.not_valid_after + dt.timedelta(days=1)
    cert = _chequeo(
        diagnosticar_perfil(profile, api.conn, ahora=vencido), "Certificado"
    )
    assert cert.nivel is Nivel.BLOQUEA
    assert "Venció el" in cert.detalle
    assert cert.accion is not None and "Generar uno nuevo" in cert.accion.texto


def test_certificado_vigente_es_ok(api):
    cert = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Certificado")
    assert cert.nivel is Nivel.OK
    assert cert.detalle.startswith(f"CUIT {TEST_CUIT}. Vence el ")


# --- base de datos, pendientes, backup, avisos ---


def test_esquema_distinto_bloquea(api, monkeypatch):
    monkeypatch.setattr(diagnostics, "latest_version", lambda: 99)
    db = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Base de datos")
    assert db.nivel is Nivel.BLOQUEA
    assert "espera v99" in db.detalle


def test_comprobante_a_reconciliar_es_aviso(api, arca):
    assert api.post("/clients", json=CLIENTE).status_code == 201
    invoice_id = api.post("/invoices", json={"imp_total": "100.00"}).json()["id"]
    arca.authorize_mode = "timeout"
    api.post(f"/invoices/{invoice_id}/authorize?force_desync=true")

    pend = _chequeo(
        diagnosticar_perfil(_profile(api), api.conn), "Comprobantes a reconciliar"
    )
    assert pend.nivel is Nivel.AVISO
    assert pend.detalle == "1 sin respuesta concluyente de ARCA."


def test_backup_fallido_es_aviso_sin_mostrar_el_error(api):
    _backup_al_dia(api)
    _write_settings(
        api.conn,
        {STATUS_KEY: "failed", LAST_ERROR_KEY: "/ruta/secreta/backups/seed.age"},
    )
    backup = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Backup")
    assert backup.nivel is Nivel.AVISO
    assert "Falló el último intento" in backup.detalle
    assert "/ruta/secreta" not in api.get("/diagnostico").text


def test_sin_s3_la_clave_de_recuperacion_no_avisa(api):
    chequeo = _chequeo(
        diagnosticar_perfil(_profile(api), api.conn), "Clave de recuperación"
    )
    assert chequeo.nivel is Nivel.OK
    assert "Sin backup en S3" in chequeo.detalle


def test_s3_sin_clave_de_recuperacion_es_aviso(api):
    _backup_al_dia(api, con_recuperacion=False)
    chequeo = _chequeo(
        diagnosticar_perfil(_profile(api), api.conn), "Clave de recuperación"
    )
    assert chequeo.nivel is Nivel.AVISO
    assert "no vas a poder abrir el backup" in chequeo.detalle
    assert chequeo.accion is not None
    assert chequeo.accion.destino is Destino.MAQUINAS_CON_ACCESO
    enlace = url_configuracion(TabConfiguracion.MAQUINAS)
    pagina = api.get("/diagnostico")
    assert "Si perdés esta PC, no vas a poder abrir el backup." in pagina.text
    assert f'href="{enlace}"' in pagina.text


def test_s3_con_clave_de_recuperacion_esta_ok(api):
    _backup_al_dia(api)
    chequeo = _chequeo(
        diagnosticar_perfil(_profile(api), api.conn), "Clave de recuperación"
    )
    assert chequeo.nivel is Nivel.OK
    assert "Guardada fuera de esta PC" in chequeo.detalle


def test_backup_sin_recipients_es_aviso(api):
    _backup_al_dia(api)
    recipients_path(_profile(api).paths).unlink()
    backup = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Backup")
    assert backup.nivel is Nivel.AVISO
    assert "No hay claves age válidas en recipients.txt" in backup.detalle


@pytest.mark.parametrize(
    "contenido",
    ["", "# laptop vieja, dada de baja\n\n", "clave-que-no-es-age\n"],
)
def test_recipients_sin_claves_validas_es_aviso_aunque_el_estado_sea_ok(api, contenido):
    """Vacío, solo comentarios o mal formado: el backup real no puede cifrar,
    aunque el último estado guardado diga ok. El error de lectura (con la
    ruta y el contenido) no se muestra."""
    _backup_al_dia(api)
    recipients_path(_profile(api).paths).write_text(contenido, encoding="utf-8")
    backup = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Backup")
    assert backup.nivel is Nivel.AVISO
    assert "No hay claves age válidas en recipients.txt" in backup.detalle
    pagina = api.get("/diagnostico").text
    assert "Al día" not in pagina
    assert "clave-que-no-es-age" not in pagina
    assert str(_profile(api).paths.root) not in pagina


def test_avisos_de_arca_vigentes_son_aviso(api):
    record_events(_profile(api).paths.arca_events, [("12", "Mantenimiento el domingo")])
    avisos = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Avisos de ARCA")
    assert avisos.nivel is Nivel.AVISO
    assert avisos.detalle == "12: Mantenimiento el domingo"


# --- ARCA ---


def test_arca_ok_y_numeracion_alineada(api, arca):
    r = api.get("/diagnostico?arca=1")
    assert r.status_code == 200
    assert "appserver: OK" in r.text
    assert "Numeración PV 1" in r.text
    assert "Último comprobante 0, igual en ARCA." in r.text
    assert "Volver a verificar" in r.text
    assert arca.calls["FEXDummy"] == 1


def test_avisos_en_fexdummy_no_son_una_caida(api, arca):
    """Una respuesta exitosa de FEXDummy puede traer FEXEvents: es un aviso,
    no un servidor caído, y la numeración se sigue chequeando."""
    arca.events = [("12", "Mantenimiento el domingo")]
    r = api.get("/diagnostico?arca=1")
    assert "appserver: OK, authserver: OK, dbserver: OK" in r.text
    assert "fexevents" not in r.text.lower()
    assert "Numeración PV 1" in r.text
    assert arca.calls["FEXGetLast_CMP"] == 1


def test_dummy_devuelve_solo_los_servidores(api, arca):
    arca.events = [("12", "Mantenimiento el domingo")]
    wsfex = api.app.state.service.wsfex
    assert wsfex.dummy() == {"appserver": "OK", "dbserver": "OK", "authserver": "OK"}


def test_arca_adelantado_bloquea_y_ofrece_sincronizar(api, arca):
    arca.last_cmp[(1, 19)] = 5
    r = api.get("/diagnostico?arca=1")
    assert "No se puede emitir." in r.text
    assert "ARCA va por el 5 y el registro local por el 0" in r.text
    assert 'action="/ui/registry/catch-up"' in r.text
    assert 'name="csrf_token" value=""' not in r.text  # el form lleva token


def test_arca_caido_bloquea(api, arca, monkeypatch):
    def caido(body):
        raise httpx.ConnectTimeout("sin conexión")

    monkeypatch.setattr(arca, "_fexdummy", caido)
    r = api.get("/diagnostico?arca=1")
    assert "No se puede emitir." in r.text
    assert "ARCA no responde" in r.text
    assert arca.calls["FEXGetLast_CMP"] == 0


# --- seguridad ---


def test_no_expone_rutas_ni_secretos(api, arca, test_cert_and_key):
    _, key_pem = test_cert_and_key
    raiz = str(_profile(api).paths.root)
    for url in ("/diagnostico", "/diagnostico?arca=1"):
        texto = api.get(url).text
        assert raiz not in texto
        assert "PRIVATE KEY" not in texto
        assert key_pem.decode().splitlines()[1] not in texto
        assert "token" not in texto.lower().replace("csrf_token", "")


def test_arca_con_respuesta_html_bloquea_sin_error_500(api, arca, monkeypatch):
    """Un proxy caído devuelve HTML: la página muestra ARCA caído, no un 500."""
    monkeypatch.setattr(
        arca,
        "_fexdummy",
        lambda body: httpx.Response(
            502, text="<!DOCTYPE html><html>Bad Gateway<br></html>"
        ),
    )
    r = api.get("/diagnostico?arca=1")
    assert r.status_code == 200
    assert "ARCA no responde" in r.text


def test_numeracion_con_respuesta_vacia_bloquea_sin_error_500(api, arca, monkeypatch):
    monkeypatch.setattr(
        arca, "_fexgetlast_cmp", lambda body: httpx.Response(200, text="")
    )
    r = api.get("/diagnostico?arca=1")
    assert r.status_code == 200
    assert "Conexión con ARCA" in r.text
    assert "ARCA no respondió" in r.text


# --- sin efectos secundarios / base dañada ---


def test_abrir_el_diagnostico_no_sella_el_cuit(api, arca):
    """Mirar el diagnóstico no es una operación fiscal: si el certificado
    fuera el equivocado, tiene que poder reemplazarse sin resetear el perfil."""
    assert get_sealed_fiscal_cuit(api.conn) is None
    api.get("/diagnostico")
    api.get("/diagnostico?arca=1")
    assert get_sealed_fiscal_cuit(api.conn) is None


def test_certificado_de_otro_cuit_que_el_sellado_bloquea(api):
    seal_fiscal_cuit(api.conn, "20999999990")
    cert = _chequeo(diagnosticar_perfil(_profile(api), api.conn), "Certificado")
    assert cert.nivel is Nivel.BLOQUEA
    assert f"El certificado es del CUIT {TEST_CUIT}" in cert.detalle
    assert "emite con el CUIT 20999999990" in cert.detalle


def test_base_danada_no_corta_la_pagina(api, monkeypatch):
    """Si una tabla está dañada, los chequeos que la leen se muestran
    bloqueados y la página responde igual (sin 500)."""

    def roto(*args, **kwargs):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(diagnostics.repo, "count_invoices_by_status", roto)
    monkeypatch.setattr(diagnostics, "load_settings", roto)

    r = api.get("/diagnostico")
    assert r.status_code == 200
    assert "No se puede emitir." in r.text
    assert "No se pudo leer la base de datos." in r.text
    assert "malformed" not in r.text

    r = api.get("/diagnostico?arca=1")
    assert r.status_code == 200
    assert "No se pudo leer la base de datos." in r.text
