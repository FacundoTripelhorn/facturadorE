"""Ventana nueva de WebView2: no dejar el marco vacío al navegar la app."""

from __future__ import annotations

import sys

import pytest

from facturador.launcher.new_window import (
    NewWindowAction,
    decide_new_window,
    install_new_window_policy,
    on_new_window_request,
)

_APP = "http://127.0.0.1:8399/configuracion?tab=backup"
_ICONO = "http://127.0.0.1:8399/static/brand/icon.svg"
_EXTERNA = "https://example.com/ayuda"


class _Pedido:
    def __init__(self, uri: str, *, usuario: bool | None = True) -> None:
        self.uri = uri
        self.usuario = usuario
        self.handled: bool | None = None

    def set_Handled(self, handled: bool) -> None:
        self.handled = handled

    def get_Uri(self) -> str:
        return self.uri

    def get_IsUserInitiated(self) -> bool:
        if self.usuario is None:
            raise RuntimeError("sin flag")
        return self.usuario


class _WebView:
    def __init__(self) -> None:
        self.deferred: list[object] = []

    def BeginInvoke(self, action: object) -> None:
        self.deferred.append(action)


class _Browser:
    def __init__(self) -> None:
        self.webview = _WebView()
        self.loaded: list[str] = []

    def load_url(self, url: str) -> None:
        self.loaded.append(url)


def test_el_origen_de_la_app_no_abre_otra_ventana() -> None:
    for uri in (_APP, _ICONO, "http://localhost:8399/diagnostico", "http://[::1]/"):
        assert (
            decide_new_window(uri, user_initiated=True, external_in_browser=True)
            is NewWindowAction.IGNORE
        )


def test_un_pedido_sin_gesto_no_abre_el_navegador() -> None:
    assert (
        decide_new_window(_EXTERNA, user_initiated=False, external_in_browser=True)
        is NewWindowAction.IGNORE
    )


def test_un_http_externo_con_gesto_sale_al_navegador() -> None:
    assert (
        decide_new_window(_EXTERNA, user_initiated=True, external_in_browser=True)
        is NewWindowAction.OPEN_EXTERNALLY
    )
    assert (
        decide_new_window(_EXTERNA, user_initiated=True, external_in_browser=False)
        is NewWindowAction.NAVIGATE_HERE
    )


def test_javascript_no_se_entrega_al_sistema() -> None:
    assert (
        decide_new_window(
            "javascript:alert(1)", user_initiated=True, external_in_browser=True
        )
        is NewWindowAction.IGNORE
    )


def test_navegar_la_app_cancela_el_popup_sin_abrir_el_navegador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    monkeypatch.setattr("facturador.launcher.new_window.webbrowser.open", opened.append)
    browser = _Browser()
    pedido = _Pedido(_APP)
    on_new_window_request(browser, None, pedido)
    assert pedido.handled is True
    assert opened == []
    assert browser.loaded == []
    assert browser.webview.deferred == []


def test_el_icono_svg_tampoco_dispara_el_navegador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    monkeypatch.setattr("facturador.launcher.new_window.webbrowser.open", opened.append)
    pedido = _Pedido(_ICONO, usuario=False)
    on_new_window_request(_Browser(), None, pedido)
    assert pedido.handled is True
    assert opened == []


def test_un_link_externo_se_abre_despues_de_volver_del_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    monkeypatch.setattr("facturador.launcher.new_window.webbrowser.open", opened.append)
    browser = _Browser()
    on_new_window_request(browser, None, _Pedido(_EXTERNA))
    assert opened == []
    assert len(browser.webview.deferred) == 1
    deferred = browser.webview.deferred[0]
    assert callable(deferred)
    deferred()
    assert opened == [_EXTERNA]


def test_sin_begin_invoke_el_externo_se_abre_igual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    monkeypatch.setattr("facturador.launcher.new_window.webbrowser.open", opened.append)

    class _SinWebView:
        loaded: list[str] = []

        def load_url(self, url: str) -> None:
            self.loaded.append(url)

    on_new_window_request(_SinWebView(), None, _Pedido(_EXTERNA))
    assert opened == [_EXTERNA]


def test_si_no_se_puede_leer_el_gesto_el_loopback_sigue_adentro() -> None:
    pedido = _Pedido(_APP)
    pedido.usuario = None
    browser = _Browser()
    on_new_window_request(browser, None, pedido)
    assert pedido.handled is True
    assert browser.loaded == []


def test_open_app_ui_instala_la_politica(monkeypatch: pytest.MonkeyPatch) -> None:
    from facturador.launcher import UiEndReason, open_app_ui

    called: list[bool] = []
    monkeypatch.setattr(
        "facturador.launcher.window.install_new_window_policy",
        lambda: called.append(True),
    )

    class _Fake:
        def create_window(
            self, title: str, url: str | None = None, **_kwargs: object
        ) -> object:
            return object()

        def start(
            self, func: object = None, args: object = None, **_kwargs: object
        ) -> None:
            return None

    result = open_app_ui(
        "http://127.0.0.1:8399/",
        title="FacturadorE — Homologación",
        webview_module=_Fake(),
        browser_opener=lambda _url: None,
    )
    assert result.reason is UiEndReason.CLOSED
    assert called == [True]


def test_en_otro_sistema_no_toca_edgechromium(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    install_new_window_policy()


def test_instala_el_handler_en_la_clase() -> None:
    class EdgeChrome:
        def on_new_window_request(self, sender: object, args: object) -> None:
            raise AssertionError("handler viejo")

    class _Modulo:
        pass

    _Modulo.EdgeChrome = EdgeChrome
    install_new_window_policy(_Modulo)
    install_new_window_policy(_Modulo)
    browser = _Browser()
    pedido = _Pedido(_APP)
    EdgeChrome.on_new_window_request(browser, None, pedido)
    assert pedido.handled is True
    assert browser.loaded == []


@pytest.mark.parametrize("ruta", ["/", "/configuracion", "/diagnostico"])
def test_las_paginas_del_engranaje_no_piden_ventana_nueva(api, ruta: str) -> None:
    html = api.get(ruta).text
    assert 'id="sin-ventana-nueva"' in html
    assert "auxclick" in html
    assert 'target="_blank"' not in html
