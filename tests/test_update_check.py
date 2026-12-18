"""Búsqueda de versión a pedido: no corre sola, y el error no rompe la página."""

from __future__ import annotations

import httpx
import pytest

from facturador.api.setup_guard import is_setup_exempt
from facturador.constants import ArcaEnvironment
from facturador.profile import EnvironmentProfile
from facturador.update_check import (
    CHECK_TIMEOUT_SECONDS,
    DEV_VERSION,
    RELEASE_URL_PREFIX,
    RELEASES_LATEST_URL,
    UpdateResult,
    UpdateStatus,
    check_update,
    github_client,
)
from facturador.web.constants import HEADER_HTMX, HTMX_REQUEST, Pagina
from tests.test_setup import _client_for_profile

_TAG = "v0.5.0"
_INSTALADA_VIEJA = "v0.4.0"
_NOTAS = "Notas cortas de la versión."
_FECHA = "2026-08-01T15:04:05Z"
_FECHA_VISIBLE = "01/08/2026"
_URL = f"{RELEASE_URL_PREFIX}{_TAG}"
_SECRETO = "secreto-que-no-se-muestra"


def _release(
    *,
    tag: str = _TAG,
    body: str | None = _NOTAS,
    published_at: str = _FECHA,
    url: str | None = None,
) -> dict[str, object]:
    return {
        "tag_name": tag,
        "html_url": _URL if url is None else url,
        "published_at": published_at,
        "body": body,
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


def test_cliente_timeout_corto_sin_redirects_ni_reintentos():
    client = github_client()
    try:
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(CHECK_TIMEOUT_SECONDS)
        assert client.headers["accept"] == "application/vnd.github+json"
        assert client.headers["user-agent"] == "facturador"
    finally:
        client.close()


def test_fuera_del_exe_es_dev_y_no_consulta(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("facturador.update_check.build_version", lambda: None)

    def _boom() -> httpx.Client:
        raise AssertionError("no debe abrir un cliente")

    monkeypatch.setattr("facturador.update_check.github_client", _boom)
    result = check_update()
    assert result.status is UpdateStatus.DEVELOPMENT
    assert result.installed == DEV_VERSION
    assert result.published is None


@pytest.mark.parametrize("installed", [DEV_VERSION, "dev-ee54723", "dev-ABC"])
def test_build_de_desarrollo_no_se_compara(
    installed: str, monkeypatch: pytest.MonkeyPatch
):
    calls: list[str] = []
    result = _check(
        installed,
        monkeypatch,
        _transport(calls=calls, error=httpx.ConnectError("offline")),
    )
    assert result.status is UpdateStatus.DEVELOPMENT
    assert result.installed == installed
    assert calls == []


def test_tag_del_exe(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("facturador.update_check.build_version", lambda: "v0.4.0")
    from facturador.update_check import installed_version

    assert installed_version() == "v0.4.0"


def test_version_mas_nueva_trae_notas_fecha_y_url(monkeypatch: pytest.MonkeyPatch):
    result = _check(_INSTALADA_VIEJA, monkeypatch, _transport(payload=_release()))
    assert result.status is UpdateStatus.UPDATE_AVAILABLE
    assert result.installed == _INSTALADA_VIEJA
    assert result.published is not None
    assert result.published.tag == _TAG
    assert result.published.published_on == _FECHA_VISIBLE
    assert result.published.notes == _NOTAS
    assert result.published.url == _URL


def test_la_fecha_es_la_del_aviso_no_en_utc(monkeypatch: pytest.MonkeyPatch):
    result = _check(
        _INSTALADA_VIEJA,
        monkeypatch,
        _transport(payload=_release(published_at="2026-08-01T23:30:00-03:00")),
    )
    assert result.published is not None
    assert result.published.published_on == _FECHA_VISIBLE


def test_comparacion_numerica_no_lexicografica(monkeypatch: pytest.MonkeyPatch):
    result = _check(
        "v1.2.9",
        monkeypatch,
        _transport(payload=_release(tag="v1.2.10", url=f"{RELEASE_URL_PREFIX}v1.2.10")),
    )
    assert result.status is UpdateStatus.UPDATE_AVAILABLE


@pytest.mark.parametrize("installed", ["v0.5.0", "v0.6.0", "v1.0.0"])
def test_al_dia_cuando_no_hay_una_mas_nueva(
    installed: str, monkeypatch: pytest.MonkeyPatch
):
    result = _check(installed, monkeypatch, _transport(payload=_release()))
    assert result.status is UpdateStatus.UP_TO_DATE
    assert result.published is not None
    assert result.published.tag == _TAG


def test_notas_largas_se_recortan(monkeypatch: pytest.MonkeyPatch):
    body = "palabra " * 80 + "COLA-UNICA"
    result = _check(
        _INSTALADA_VIEJA, monkeypatch, _transport(payload=_release(body=body))
    )
    assert result.published is not None
    assert result.published.notes.endswith("…")
    assert "COLA-UNICA" not in result.published.notes
    assert len(result.published.notes) <= 180


@pytest.mark.parametrize(
    "installed",
    ["v1.2", "1.2.3", "v1.2.3-rc1", "desconocida", ""],
)
def test_version_instalada_no_comparable_no_consulta(
    installed: str, monkeypatch: pytest.MonkeyPatch
):
    calls: list[str] = []
    result = _check(
        installed,
        monkeypatch,
        _transport(calls=calls, error=httpx.ConnectError("offline")),
    )
    assert result.status is UpdateStatus.NOT_COMPARABLE
    assert calls == []


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("dns " + _SECRETO), httpx.ReadTimeout("lento")],
)
def test_sin_conexion_un_solo_intento(
    error: Exception, monkeypatch: pytest.MonkeyPatch
):
    calls: list[str] = []
    result = _check(
        _INSTALADA_VIEJA,
        monkeypatch,
        _transport(calls=calls, error=error),
    )
    assert result.status is UpdateStatus.OFFLINE
    assert calls == [RELEASES_LATEST_URL]
    assert result.published is None


def test_limite_por_header_o_por_429(monkeypatch: pytest.MonkeyPatch):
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
):
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    result = _check(_INSTALADA_VIEJA, monkeypatch, httpx.MockTransport(_handler))
    assert result.status is UpdateStatus.UNEXPECTED
    assert result.published is None


def test_json_invalido_es_respuesta_inesperada(monkeypatch: pytest.MonkeyPatch):
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"no-json")

    result = _check(_INSTALADA_VIEJA, monkeypatch, httpx.MockTransport(_handler))
    assert result.status is UpdateStatus.UNEXPECTED


# --- página ---


def _htmx(api, path: str):
    return api.get(path, headers={HEADER_HTMX: HTMX_REQUEST})


def test_la_pagina_no_consulta_github(api, monkeypatch: pytest.MonkeyPatch):
    def _boom() -> None:
        raise AssertionError("GitHub")

    monkeypatch.setattr("facturador.web.routes.diagnostico.check_update", _boom)
    for path in ("/diagnostico", "/diagnostico?arca=1"):
        response = api.get(path)
        assert response.status_code == 200
    text = api.get("/diagnostico").text
    assert "Buscar actualizaciones" in text
    assert 'hx-get="/diagnostico/actualizacion"' in text
    assert 'hx-trigger="load"' not in text
    assert "Tenés la última versión" not in text
    assert "Versión de desarrollo" not in text
    assert "github.com" not in text


def test_boton_en_dev_no_llama_a_github(api, monkeypatch: pytest.MonkeyPatch):
    def _boom() -> httpx.Client:
        raise AssertionError("no debe abrir un cliente")

    monkeypatch.setattr("facturador.update_check.github_client", _boom)
    response = _htmx(api, Pagina.ACTUALIZACION)
    assert response.status_code == 200
    assert "Versión de desarrollo: no se compara." in response.text
    assert ">dev<" in response.text
    assert "Buscar actualizaciones" not in response.text


def test_boton_con_version_vieja_muestra_el_release(
    api, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    monkeypatch.setattr(
        "facturador.update_check.github_client",
        lambda: httpx.Client(
            transport=_transport(
                payload=_release(body="Antes <script>alert(1)</script> después")
            )
        ),
    )
    response = _htmx(api, Pagina.ACTUALIZACION)
    assert response.status_code == 200
    text = response.text
    assert "Hay una versión nueva." in text
    assert _TAG in text
    assert _FECHA_VISIBLE in text
    assert _INSTALADA_VIEJA in text
    assert "Ver la versión nueva" in text
    assert f'href="{_URL}"' in text
    assert 'target="_blank"' in text
    assert 'rel="noopener noreferrer"' in text
    assert "<script>" not in text
    assert "&lt;script&gt;" in text


def test_boton_al_dia(api, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("facturador.update_check.installed_version", lambda: _TAG)
    monkeypatch.setattr(
        "facturador.update_check.github_client",
        lambda: httpx.Client(transport=_transport(payload=_release())),
    )
    text = _htmx(api, Pagina.ACTUALIZACION).text
    assert "Tenés la última versión." in text
    assert "Ver la versión nueva" not in text


def test_sin_internet_el_parcial_es_200_y_la_pagina_sigue(
    api, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    monkeypatch.setattr(
        "facturador.update_check.github_client",
        lambda: httpx.Client(
            transport=_transport(error=httpx.ConnectError("dns " + _SECRETO))
        ),
    )
    response = _htmx(api, Pagina.ACTUALIZACION)
    assert response.status_code == 200
    assert "No hay conexión para consultar GitHub." in response.text
    assert _SECRETO not in response.text
    pagina = api.get("/diagnostico")
    assert pagina.status_code == 200
    assert "Buscar actualizaciones" in pagina.text


def test_url_ajena_no_se_muestra(api, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    monkeypatch.setattr(
        "facturador.update_check.github_client",
        lambda: httpx.Client(
            transport=_transport(
                payload=_release(url=f"https://evil.example/{_SECRETO}")
            )
        ),
    )
    text = _htmx(api, Pagina.ACTUALIZACION).text
    assert "GitHub respondió algo inesperado." in text
    assert "evil.example" not in text
    assert _SECRETO not in text
    assert "Ver la versión nueva" not in text


def test_limite_en_la_pagina(api, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "facturador.update_check.installed_version", lambda: _INSTALADA_VIEJA
    )
    monkeypatch.setattr(
        "facturador.update_check.github_client",
        lambda: httpx.Client(
            transport=_transport(status=429, payload={"message": _SECRETO})
        ),
    )
    text = _htmx(api, Pagina.ACTUALIZACION).text
    assert "GitHub limitó las consultas. Probá más tarde." in text
    assert _SECRETO not in text


def test_sin_htmx_la_pagina_entera_sigue_en_pie(api):
    response = api.get(Pagina.ACTUALIZACION, follow_redirects=False)
    assert response.status_code == 200
    assert "Buscar actualizaciones" in response.text
    assert "Versión de desarrollo: no se compara." in response.text
    assert "Verificar ARCA" in response.text


def test_sin_setup_no_redirige_y_explica(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("facturador.update_check.build_version", lambda: None)
    profile = EnvironmentProfile.for_testing(ArcaEnvironment.HOMO, tmp_path / "p")
    client = _client_for_profile(profile, seed=False)
    response = client.get(Pagina.ACTUALIZACION, follow_redirects=False)
    assert response.status_code == 200
    assert "No se puede emitir." in response.text
    assert "Versión de desarrollo: no se compara." in response.text
    assert is_setup_exempt("GET", Pagina.ACTUALIZACION)
