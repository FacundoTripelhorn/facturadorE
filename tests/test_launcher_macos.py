"""Ventana nativa en macOS: Cmd+Q y el botón rojo cierran la ventana sin
terminar el proceso, así el launcher apaga el backend.

pywebview (Cocoa) le pregunta a los handlers de ``closing`` tanto al cerrar
la ventana como al pedir salir de la app; acá se simula con un doble que
corre esos handlers como lo hace pywebview: devolver False cancela.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from facturador.launcher import UiEndReason, open_app_ui
from facturador.launcher.plataforma import Platform

URL = "http://127.0.0.1:8399/"
TITLE = "FacturadorE — Homologación"


class _Event:
    """Like ``webview.event.Event``: ``+=`` subscribes, ``set`` returns True
    when a handler returned False (the request is cancelled)."""

    def __init__(self) -> None:
        self.handlers: list[Callable[[], object]] = []

    def __iadd__(self, handler: Callable[[], object]) -> _Event:
        self.handlers.append(handler)
        return self

    def set(self) -> bool:
        return any(handler() is False for handler in self.handlers)


class _Events:
    def __init__(self) -> None:
        self.closing = _Event()


class _Window:
    def __init__(self) -> None:
        self.events = _Events()
        self.destroyed = 0

    def destroy(self) -> None:
        self.destroyed += 1


class _Webview:
    """``start`` plays a close request (Cmd+Q, Quit in the Dock, the red
    button): what pywebview's Cocoa backend asks before closing."""

    def __init__(self) -> None:
        self.window = _Window()
        self.cancelled: list[bool] = []

    def create_window(
        self, title: str, url: str | None = None, **_kwargs: object
    ) -> _Window:
        return self.window

    def start(
        self,
        func: Callable[..., object] | None = None,
        args: object = None,
        **_kwargs: object,
    ) -> None:
        self.cancelled.append(self.window.events.closing.set())


def _abrir(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> tuple[_Webview, UiEndReason]:
    monkeypatch.setattr("facturador.launcher.window.sys.platform", platform)
    webview = _Webview()
    result = open_app_ui(
        URL,
        title=TITLE,
        webview_module=webview,
        browser_opener=lambda _url: None,
    )
    return webview, result.reason


def test_en_macos_salir_cierra_la_ventana_en_vez_de_terminar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    webview, reason = _abrir(monkeypatch, Platform.MACOS.value)

    # Cocoa no termina el proceso (pedido cancelado) y la ventana se destruye:
    # webview.start() vuelve y el launcher apaga el backend.
    assert webview.cancelled == [True]
    assert webview.window.destroyed == 1
    assert reason is UiEndReason.CLOSED


@pytest.mark.parametrize("platform", [Platform.WINDOWS.value, "linux"])
def test_fuera_de_macos_el_cierre_no_cambia(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    webview, reason = _abrir(monkeypatch, platform)

    assert webview.window.events.closing.handlers == []
    assert webview.cancelled == [False]
    assert webview.window.destroyed == 0
    assert reason is UiEndReason.CLOSED


def test_ventana_sin_events_abre_igual_en_macos(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Un pywebview (o doble) sin ``events`` no impide abrir la UI."""
    monkeypatch.setattr("facturador.launcher.window.sys.platform", Platform.MACOS.value)

    class _SinEvents:
        def create_window(self, *_args: object, **_kwargs: object) -> object:
            return object()

        def start(self, *_args: object, **_kwargs: object) -> None:
            return None

    result = open_app_ui(
        URL,
        title=TITLE,
        webview_module=_SinEvents(),
        browser_opener=lambda _url: None,
    )

    assert result.reason is UiEndReason.CLOSED
    assert "Cmd+Q" in caplog.text
