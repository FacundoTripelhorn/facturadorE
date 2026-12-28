"""Búsqueda de versión a pedido: no corre sola, y el error no rompe la página."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from facturador.app_version import DEV_VERSION, installed_version
from facturador.constants import ArcaEnvironment
from facturador.runtime.profile import EnvironmentProfile
from facturador.server.pages import Pagina
from facturador.server.setup_guard import is_setup_exempt
from facturador.update_check import (
    CHECK_TIMEOUT_SECONDS,
    RELEASE_URL_PREFIX,
    RELEASES_LATEST_URL,
    UpdateResult,
    UpdateStatus,
    check_update,
    github_client,
)
from facturador.web.view_constants import HEADER_HTMX, HTMX_REQUEST
from tests.runtime.test_setup import _client_for_profile

_TAG = "v0.5.0"
_INSTALADA_VIEJA = "v0.4.0"
_FECHA = "2026-08-01T15:04:05Z"
_URL = f"{RELEASE_URL_PREFIX}{_TAG}"
_SECRETO = "secreto-que-no-se-muestra"
_NOTAS = "Notas que no se muestran."


def _release(
    *,
    tag: str = _TAG,
    published_at: str = _FECHA,
    url: str | None = None,
) -> dict[str, object]:
    return {
        "tag_name": tag,
        "html_url": _URL if url is None else url,
        "published_at": published_at,
        "body": _NOTAS,
        "draft": False,
    }


def _transport(
    *,
    status: int = 200,
    payload: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
    error: Exception | None = None,
    calls: list[str] | None = None,
) -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        if error is not None:
            raise error
        return httpx.Response(status, json=payload, headers=headers)

    return httpx.MockTransport(_handler)


def _check(
    installed: str,
    monkeypatch: pytest.MonkeyPatch,
    transport: httpx.MockTransport,
) -> UpdateResult:
    monkeypatch.setattr("facturador.update_check.installed_version", lambda: installed)
    return check_update(http=httpx.Client(transport=transport))


def _htmx(api: TestClient, path: str) -> httpx.Response:
    return api.get(path, headers={HEADER_HTMX: HTMX_REQUEST})


def _stub_github(
    monkeypatch: pytest.MonkeyPatch, transport: httpx.MockTransport
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.github_client",
        lambda: httpx.Client(transport=transport),
    )


def test_cliente_timeout_corto_sin_redirects_ni_reintentos() -> None:
    client = github_client()
    try:
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(CHECK_TIMEOUT_SECONDS)
        assert client.headers["accept"] == "application/vnd.github+json"
        assert client.headers["user-agent"] == "facturador"
    finally:
        client.close()


def test_fuera_del_exe_es_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("facturador.app_version.build_version", lambda: None)
    assert installed_version() == DEV_VERSION


def test_tag_del_exe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("facturador.app_version.build_version", lambda: "v0.4.0")
    assert installed_version() == "v0.4.0"


@pytest.mark.parametrize("installed", [DEV_VERSION, "dev-ee54723", "dev-ABC"])
def test_build_de_desarrollo_muestra_el_release_sin_comparar(
    installed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    result = _check(
        installed,
        monkeypatch,
        _transport(calls=calls, payload=_release()),
    )
    assert result.status is UpdateStatus.DEVELOPMENT
    assert result.installed == installed
    assert result.published is not None
    assert result.published.tag == _TAG
    assert result.published.url == _URL
    assert calls == [RELEASES_LATEST_URL]


def test_version_mas_nueva_trae_fecha_y_url_sin_notas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = _check(_INSTALADA_VIEJA, monkeypatch, _transport(payload=_release()))
    assert result.status is UpdateStatus.UPDATE_AVAILABLE
    assert result.installed == _INSTALADA_VIEJA
    assert result.published is not None
    assert result.published.tag == _TAG
    expected_date = (
        datetime.fromisoformat(_FECHA.replace("Z", "+00:00"))
        .astimezone()
        .strftime("%d/%m/%Y")
    )
    assert result.published.published_on == expected_date
    assert result.published.url == _URL
    assert not hasattr(result.published, "notes")


def test_comparacion_numerica_no_lexicografica(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _check(
        "v1.2.9",
        monkeypatch,
        _transport(payload=_release(tag="v1.2.10", url=f"{RELEASE_URL_PREFIX}v1.2.10")),
    )
    assert result.status is UpdateStatus.UPDATE_AVAILABLE


@pytest.mark.parametrize("installed", ["v0.5.0", "v0.6.0", "v1.0.0"])
def test_al_dia_cuando_no_hay_una_mas_nueva(
    installed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _check(installed, monkeypatch, _transport(payload=_release()))
    assert result.status is UpdateStatus.UP_TO_DATE
    assert result.published is not None
    assert result.published.tag == _TAG


@pytest.mark.parametrize(
    "installed",
    ["v1.2", "1.2.3", "v1.2.3-rc1", "desconocida", ""],
)
def test_version_instalada_no_comparable_igual_consulta(
    installed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    result = _check(
        installed,
        monkeypatch,
        _transport(calls=calls, payload=_release()),
    )
    assert result.status is UpdateStatus.NOT_COMPARABLE
    assert result.published is not None
    assert calls == [RELEASES_LATEST_URL]


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("dns " + _SECRETO), httpx.ReadTimeout("lento")],
)
def test_sin_conexion_un_solo_intento(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    result = _check(
        _INSTALADA_VIEJA,
        monkeypatch,
        _transport(calls=calls, error=error),
    )
    assert result.status is UpdateStatus.OFFLINE
    assert calls == [RELEASES_LATEST_URL]
    assert result.published is None


def test_limite_por_header_o_por_429(monkeypatch: pytest.MonkeyPatch) -> None:
    por_header = _check(
        _INSTALADA_VIEJA,
        monkeypatch,
        _transport(
            status=403,
            payload={"message": "no"},
            headers={"x-ratelimit-remaining": "0"},
        ),
    )
    por_mensaje = _check(
        _INSTALADA_VIEJA,
        monkeypatch,
        _transport(status=403, payload={"message": "API rate limit exceeded"}),
    )
    por_429 = _check(
        _INSTALADA_VIEJA,
        monkeypatch,
        _transport(status=429, payload={"message": _SECRETO}),
    )
    assert por_header.status is UpdateStatus.RATE_LIMITED
    assert por_mensaje.status is UpdateStatus.RATE_LIMITED
    assert por_429.status is UpdateStatus.RATE_LIMITED


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (403, {"message": _SECRETO}),
        (500, {"message": "boom"}),
        (302, _release()),
        (200, {"tag_name": "no-es-tag"}),
        (200, {"tag_name": _TAG, "html_url": f"https://evil.example/{_SECRETO}"}),
        (200, "no-es-objeto"),
    ],
)
def test_respuesta_inesperada_no_usa_la_url(
    status: int, payload: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    result = _check(_INSTALADA_VIEJA, monkeypatch, httpx.MockTransport(_handler))
    assert result.status is UpdateStatus.UNEXPECTED
    assert result.published is None


def test_json_invalido_es_respuesta_inesperada(monkeypatch: pytest.MonkeyPatch) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"no-json")

    result = _check(_INSTALADA_VIEJA, monkeypatch, httpx.MockTransport(_handler))
    assert result.status is UpdateStatus.UNEXPECTED


# --- página ---


def test_la_pagina_no_consulta_github(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom() -> None:
        raise AssertionError("GitHub")

    monkeypatch.setattr("facturador.web.routes.diagnostico.check_update", _boom)
    monkeypatch.setattr("facturador.update_check.github_client", _boom)
    for path in (
        "/",
        "/diagnostico",
        "/diagnostico?arca=1",
        "/configuracion",
        "/clientes",
        "/setup",
    ):
        response = api.get(path)
        assert response.status_code == 200
        assert 'class="pie-app"' in response.text
        assert DEV_VERSION in response.text
    text = api.get("/diagnostico").text
    assert "Buscar actualizaciones" in text
    assert 'hx-get="/diagnostico/actualizacion"' in text
    assert 'hx-trigger="load"' not in text
    assert "Tenés la última versión" not in text
    assert "Versión de desarrollo" not in text
    assert "github.com" not in text


def test_pie_muestra_dev_con_sha(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.web.routes._comun.installed_version", lambda: "dev-ee54723"
    )
    text = api.get("/diagnostico").text
    assert "dev-ee54723" in text
    assert 'class="pie-app"' in text


def test_boton_en_dev_muestra_el_release(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: DEV_VERSION
    )
    _stub_github(monkeypatch, _transport(payload=_release()))
    response = _htmx(api, Pagina.ACTUALIZACION)
    assert response.status_code == 200
    text = response.text
    assert "Versión de desarrollo." in text
    assert _TAG in text
    assert "Ver la versión nueva" in text
    assert f'href="{_URL}"' in text
    assert _NOTAS not in text
    assert "Buscar actualizaciones" not in text


def test_boton_con_version_vieja_muestra_el_release(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    _stub_github(monkeypatch, _transport(payload=_release()))
    response = _htmx(api, Pagina.ACTUALIZACION)
    assert response.status_code == 200
    text = response.text
    assert "Hay una versión nueva." in text
    assert _TAG in text
    assert _INSTALADA_VIEJA in text
    assert "Ver la versión nueva" in text
    assert f'href="{_URL}"' in text
    assert 'target="_blank"' in text
    assert 'rel="noopener noreferrer"' in text
    assert _NOTAS not in text


def test_boton_al_dia(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("facturador.update_check.installed_version", lambda: _TAG)
    _stub_github(monkeypatch, _transport(payload=_release()))
    text = _htmx(api, Pagina.ACTUALIZACION).text
    assert "Tenés la última versión." in text
    assert _TAG in text
    assert "Ver la versión nueva" not in text
    assert _NOTAS not in text


def test_sin_internet_el_parcial_es_200_y_la_pagina_sigue(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    _stub_github(monkeypatch, _transport(error=httpx.ConnectError("dns " + _SECRETO)))
    response = _htmx(api, Pagina.ACTUALIZACION)
    assert response.status_code == 200
    assert "No hay conexión para consultar GitHub." in response.text
    assert _SECRETO not in response.text
    pagina = api.get("/diagnostico")
    assert pagina.status_code == 200
    assert "Buscar actualizaciones" in pagina.text


def test_url_ajena_no_se_muestra(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    _stub_github(
        monkeypatch,
        _transport(payload=_release(url=f"https://evil.example/{_SECRETO}")),
    )
    text = _htmx(api, Pagina.ACTUALIZACION).text
    assert "GitHub respondió algo inesperado." in text
    assert "evil.example" not in text
    assert _SECRETO not in text
    assert "Ver la versión nueva" not in text


def test_limite_en_la_pagina(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    _stub_github(monkeypatch, _transport(status=429, payload={"message": _SECRETO}))
    text = _htmx(api, Pagina.ACTUALIZACION).text
    assert "GitHub limitó las consultas. Probá más tarde." in text
    assert _SECRETO not in text


def test_sin_htmx_la_pagina_entera_sigue_en_pie(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: DEV_VERSION
    )
    _stub_github(monkeypatch, _transport(payload=_release()))
    response = api.get(Pagina.ACTUALIZACION, follow_redirects=False)
    assert response.status_code == 200
    assert "Buscar actualizaciones" in response.text
    assert "Versión de desarrollo." in response.text
    assert "Verificar ARCA" in response.text
    assert _TAG in response.text


def test_sin_setup_no_redirige_y_explica(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: DEV_VERSION
    )
    _stub_github(monkeypatch, _transport(payload=_release()))
    profile = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "p")
    client = _client_for_profile(profile, seed=False)
    response = client.get(Pagina.ACTUALIZACION, follow_redirects=False)
    assert response.status_code == 200
    assert "No se puede emitir." in response.text
    assert "Versión de desarrollo." in response.text
    assert is_setup_exempt("GET", Pagina.ACTUALIZACION)
