"""Perfil ``[facturadore]`` en el archivo de credenciales de AWS.

El secret no vuelve en el estado, en la respuesta HTTP, en la base ni en el log.
Los demás perfiles del archivo quedan byte a byte.
"""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from facturador.backup.aws_credentials import (
    AWS_CREDENTIALS_DIR,
    AWS_CREDENTIALS_FILENAME,
    AWS_SHARED_CREDENTIALS_FILE,
    PERFIL_AWS,
    EstadoCredencialesAws,
    claves_del_perfil,
    enmascarar_access_key,
    estado_credenciales,
    guardar_credenciales,
    quitar_credenciales,
    ruta_credenciales,
    validar_access_key_id,
    validar_secret,
)
from facturador.backup.seed_backup import assemble_seed
from facturador.web.view_constants import REEMPLAZAR_CREDENCIALES, Accion
from tests.conftest import with_csrf

ACCESS = "AKIAIOSFODNN7EXAMPLE"
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
TOKEN = "sesiondeprueba="
OTRO = """\
# comentario que hay que conservar
[default]
aws_access_key_id = AKIADEFAULT00000000
aws_secret_access_key = othersecretvalue00001

[prod]
# nota del otro perfil
aws_access_key_id = AKIAPROD000000000000
aws_secret_access_key = prodsecretvalue0000001
"""


def test_sin_override_la_ruta_es_el_archivo_compartido(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(AWS_SHARED_CREDENTIALS_FILE, raising=False)
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    assert ruta_credenciales() == home / AWS_CREDENTIALS_DIR / AWS_CREDENTIALS_FILENAME


def test_enmascara_con_los_extremos() -> None:
    assert enmascarar_access_key(ACCESS) == "AKIA…MPLE"
    assert ACCESS not in enmascarar_access_key(ACCESS)


def test_rechaza_access_key_y_secret_mal_formados() -> None:
    with pytest.raises(ValueError, match="AKIA"):
        validar_access_key_id("no-es-una-key")
    with pytest.raises(ValueError, match="secret"):
        validar_secret("con salto\n")
    with pytest.raises(ValueError, match="secret"):
        validar_secret("tiene#comentario")
    with pytest.raises(ValueError, match="secret"):
        validar_secret("corto")


def test_respeta_saltos_de_windows(tmp_path) -> None:
    path = tmp_path / "credentials"
    original = OTRO.replace("\n", "\r\n")
    path.write_bytes(original.encode("utf-8"))
    guardar_credenciales(ACCESS, SECRET, path=path)
    guardar_credenciales(ACCESS, SECRET, path=path)
    texto = path.read_bytes().decode("utf-8")
    assert texto.count(f"[{PERFIL_AWS}]") == 1
    assert original in texto
    assert "\r\n" in texto


def test_encabezado_con_comentario_no_borra_el_otro_perfil(tmp_path) -> None:
    """``[work] # comentario`` es un encabezado válido: no entra en el nuestro."""
    path = tmp_path / "credentials"
    path.write_text(
        f"[{PERFIL_AWS}]\n"
        f"aws_access_key_id = {ACCESS}\n"
        f"aws_secret_access_key = {SECRET}\n"
        "[work] # work account\n"
        "aws_access_key_id = AKIAWORK000000000000\n"
        "aws_secret_access_key = worksecretvalue0000001\n",
        encoding="utf-8",
    )
    guardar_credenciales(ACCESS, SECRET, path=path)
    texto = path.read_text(encoding="utf-8")
    assert "[work] # work account" in texto
    assert "worksecretvalue0000001" in texto
    quitar_credenciales(path=path)
    resto = path.read_text(encoding="utf-8")
    assert resto.startswith("[work] # work account\n")
    assert "worksecretvalue0000001" in resto
    assert SECRET not in resto
    assert f"[{PERFIL_AWS}]" not in resto


def test_guardar_preserva_el_resto_y_reemplaza_solo_el_perfil(tmp_path) -> None:
    path = tmp_path / ".aws" / "credentials"
    path.parent.mkdir()
    path.write_text(OTRO, encoding="utf-8")
    guardar_credenciales(ACCESS, SECRET, path=path)
    texto = path.read_text(encoding="utf-8")
    assert OTRO in texto
    assert f"[{PERFIL_AWS}]" in texto
    assert ACCESS in texto
    assert SECRET in texto
    assert texto.count("othersecretvalue00001") == 1
    assert texto.count("prodsecretvalue0000001") == 1

    reemplazo = f"{ACCESS[:-1]}Z"
    guardar_credenciales(reemplazo, SECRET, path=path)
    de_nuevo = path.read_text(encoding="utf-8")
    assert "AKIADEFAULT00000000" in de_nuevo
    assert "AKIAPROD000000000000" in de_nuevo
    assert de_nuevo.count(f"[{PERFIL_AWS}]") == 1
    assert ACCESS not in de_nuevo
    assert reemplazo in de_nuevo


def test_quitar_borra_solo_el_perfil(tmp_path) -> None:
    path = tmp_path / "credentials"
    path.write_text(OTRO, encoding="utf-8")
    guardar_credenciales(ACCESS, SECRET, path=path)
    quitar_credenciales(path=path)
    assert path.read_text(encoding="utf-8") == OTRO
    assert estado_credenciales(path) == EstadoCredencialesAws(False)


def test_quitar_un_archivo_solo_con_nuestro_perfil_lo_borra(tmp_path) -> None:
    path = tmp_path / "credentials"
    guardar_credenciales(ACCESS, SECRET, path=path)
    assert path.is_file()
    quitar_credenciales(path=path)
    assert not path.exists()


def _perfil_con_token() -> str:
    return (
        f"[{PERFIL_AWS}]\n"
        f"aws_access_key_id = {ACCESS}\n"
        f"aws_secret_access_key = {SECRET}\n"
        f"aws_session_token = {TOKEN}\n"
    )


def test_lee_el_token_de_sesion_y_no_lo_muestra(tmp_path) -> None:
    path = tmp_path / "credentials"
    path.write_text(_perfil_con_token(), encoding="utf-8")
    claves = claves_del_perfil(path)
    assert claves is not None
    assert claves.access_key_id == ACCESS
    assert claves.secret == SECRET
    assert claves.session_token == TOKEN
    assert claves.opciones_de_cliente()["aws_session_token"] == TOKEN
    assert TOKEN not in repr(claves)
    assert SECRET not in repr(claves)
    estado = estado_credenciales(path)
    assert estado.pista == "AKIA…MPLE"
    assert TOKEN not in str(estado)


def test_ignora_el_nombre_viejo_del_token(tmp_path) -> None:
    path = tmp_path / "credentials"
    cuerpo = (
        f"[{PERFIL_AWS}]\n"
        f"aws_access_key_id = {ACCESS}\n"
        f"aws_secret_access_key = {SECRET}\n"
    )
    path.write_text(cuerpo + "aws_security_token = tokendelotro\n", encoding="utf-8")
    claves = claves_del_perfil(path)
    assert claves is not None
    assert claves.session_token == ""
    assert "aws_session_token" not in claves.opciones_de_cliente()
    path.write_text(
        cuerpo + f"aws_security_token = tokendelotro\naws_session_token = {TOKEN}\n",
        encoding="utf-8",
    )
    con_los_dos = claves_del_perfil(path)
    assert con_los_dos is not None
    assert con_los_dos.session_token == TOKEN


def test_reemplazar_credenciales_no_conserva_el_token(tmp_path) -> None:
    path = tmp_path / "credentials"
    path.write_text(
        _perfil_con_token()
        + "[work]\n"
        + "aws_access_key_id = AKIAWORK000000000000\n"
        + "aws_secret_access_key = worksecretvalue0000001\n"
        + "aws_session_token = tokendelotro\n",
        encoding="utf-8",
    )
    guardar_credenciales(ACCESS, SECRET, path=path)
    texto = path.read_text(encoding="utf-8")
    assert TOKEN not in texto
    assert "tokendelotro" in texto
    claves = claves_del_perfil(path)
    assert claves is not None
    assert claves.session_token == ""
    assert "aws_session_token" not in claves.opciones_de_cliente()


def test_estado_no_devuelve_el_secret(tmp_path) -> None:
    path = tmp_path / "credentials"
    guardar_credenciales(ACCESS, SECRET, path=path)
    estado = estado_credenciales(path)
    assert estado.configuradas
    assert estado.pista == "AKIA…MPLE"
    assert SECRET not in str(estado)
    assert ACCESS not in str(estado)


def test_crea_la_carpeta_y_deja_el_archivo_en_600(tmp_path) -> None:
    path = tmp_path / "nuevo" / "credentials"
    guardar_credenciales(ACCESS, SECRET, path=path)
    assert path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_si_el_reemplazo_falla_el_archivo_anterior_queda(tmp_path, monkeypatch) -> None:
    path = tmp_path / "credentials"
    path.write_text(OTRO, encoding="utf-8")

    def explota(*_args: object, **_kwargs: object) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "replace", explota)
    with pytest.raises(OSError, match="disco"):
        guardar_credenciales(ACCESS, SECRET, path=path)
    assert path.read_text(encoding="utf-8") == OTRO
    assert SECRET not in path.read_text(encoding="utf-8")
    assert list(tmp_path.glob(".credentials.*")) == []


def test_un_secret_invalido_no_escribe(tmp_path) -> None:
    path = tmp_path / "credentials"
    with pytest.raises(ValueError):
        guardar_credenciales(ACCESS, "secret con espacio", path=path)
    assert not path.exists()


def _post(api, path: str, data: dict[str, str]):
    return api.post(path, data=with_csrf(api, data), follow_redirects=False)


def test_la_ui_muestra_la_pista_y_no_el_secret(api, tmp_path, caplog) -> None:
    path = tmp_path / "aws-credentials"
    path.write_text(OTRO, encoding="utf-8")
    caplog.set_level(logging.DEBUG)
    respuesta = _post(
        api,
        Accion.CREDENCIALES_AWS,
        {"aws_access_key_id": ACCESS, "aws_secret_access_key": SECRET},
    )
    assert respuesta.status_code == 303
    assert "credenciales" in respuesta.headers["location"]
    assert SECRET not in respuesta.headers["location"]
    assert SECRET not in respuesta.text
    pagina = api.get(respuesta.headers["location"]).text
    assert "Credenciales guardadas." in pagina
    assert "Configuradas · AKIA…MPLE" in pagina
    assert "Reemplazar" in pagina
    assert f'value="{REEMPLAZAR_CREDENCIALES}"' in pagina
    assert Accion.QUITAR_CREDENCIALES_AWS in pagina
    assert Accion.PROBAR_CONEXION_S3 in pagina
    assert "Quitar" in pagina
    assert SECRET not in pagina
    assert ACCESS not in pagina
    assert 'type="password"' not in pagina
    guardado = path.read_text(encoding="utf-8")
    assert OTRO in guardado
    assert SECRET in guardado
    filas = " ".join(
        f"{fila['key']}={fila['value']}"
        for fila in api.conn.execute("SELECT key, value FROM settings")
    )
    assert SECRET not in filas
    assert SECRET not in caplog.text
    seed = assemble_seed(api.conn, environment="homo")
    assert SECRET not in str(seed)
    assert "aws_secret_access_key" not in str(seed)


def test_la_pantalla_no_muestra_el_token_de_sesion(api, tmp_path, caplog) -> None:
    path = tmp_path / "aws-credentials"
    path.write_text(_perfil_con_token(), encoding="utf-8")
    caplog.set_level(logging.DEBUG)
    pagina = api.get("/configuracion?tab=s3").text
    assert "Configuradas · AKIA…MPLE" in pagina
    assert TOKEN not in pagina
    assert SECRET not in pagina
    assert TOKEN not in caplog.text
    seed = assemble_seed(api.conn, environment="homo")
    assert TOKEN not in str(seed)
    assert SECRET not in str(seed)


def test_reemplazar_abre_el_formulario_vacio(api, tmp_path) -> None:
    guardar_credenciales(ACCESS, SECRET, path=tmp_path / "aws-credentials")
    pagina = api.get(f"/configuracion?tab=s3&reemplazar={REEMPLAZAR_CREDENCIALES}").text
    assert 'type="password"' in pagina
    assert f'action="{Accion.CREDENCIALES_AWS}"' in pagina
    assert SECRET not in pagina
    assert ACCESS not in pagina
    assert "Configuradas · AKIA…MPLE" in pagina


def test_datos_invalidos_no_devuelven_el_secret(api) -> None:
    respuesta = _post(
        api,
        Accion.CREDENCIALES_AWS,
        {"aws_access_key_id": "no", "aws_secret_access_key": SECRET},
    )
    assert respuesta.status_code == 422
    assert "AKIA" in respuesta.text
    assert SECRET not in respuesta.text
    assert 'type="password"' in respuesta.text
    assert 'value="' + SECRET not in respuesta.text


def test_region_obligatoria_si_hay_bucket(api) -> None:
    respuesta = _post(
        api,
        "/ui/configuracion/backup",
        {"backup_s3_bucket": "mi-bucket", "backup_s3_prefix": "facturador"},
    )
    assert respuesta.status_code == 422
    assert "región es obligatoria" in respuesta.text
    guardado = api.conn.execute(
        "SELECT value FROM settings WHERE key = 'backup_s3_bucket'"
    ).fetchone()
    assert guardado is None or guardado["value"] == ""


def test_probar_sin_bucket_explica_que_falta(api) -> None:
    respuesta = _post(api, Accion.PROBAR_CONEXION_S3, {})
    assert respuesta.status_code == 422
    assert "Falta el bucket" in respuesta.text


def test_quitar_desde_la_ui_borra_el_perfil(api, tmp_path) -> None:
    path = tmp_path / "aws-credentials"
    path.write_text(OTRO, encoding="utf-8")
    guardar_credenciales(ACCESS, SECRET, path=path)
    respuesta = _post(api, Accion.QUITAR_CREDENCIALES_AWS, {})
    assert respuesta.status_code == 303
    pagina = api.get(respuesta.headers["location"]).text
    assert "Credenciales quitadas." in pagina
    assert "Guardar credenciales" in pagina
    assert SECRET not in pagina
    assert path.read_text(encoding="utf-8") == OTRO
