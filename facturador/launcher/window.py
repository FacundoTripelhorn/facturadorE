"""Ventana nativa del launcher vía pywebview.

Tras ``GET /health``, el launcher abre ``http://127.0.0.1:<port>/`` en una
ventana del webview del SO (WebView2 en Windows, WebKit en macOS) en lugar de
una pestaña genérica del navegador. Si pywebview no puede arrancar, se cae al
navegador del sistema: queda un mensaje claro en el log y, antes de abrir el
navegador, se avisa al usuario (``fallback_notice``).

``webview.start()`` bloquea el hilo que lo invoca hasta que se cierra la
ventana (o ``interrupt_check`` fuerza ``destroy``). El caller (supervisor /
``__main__``) usa ese retorno para apagar el backend o atender un cambio de
ambiente.

En macOS, Cmd+Q (o Salir desde el menú o el Dock) le pide a Cocoa terminar
el proceso entero: ``webview.start()`` nunca vuelve y el backend
supervisado quedaría corriendo. Ahí todo pedido de cierre se convierte en
cerrar la ventana (``_close_instead_of_quitting``), así el launcher apaga el
backend igual que cuando se cierra la ventana.
"""

from __future__ import annotations

import logging
import sys
import time
import webbrowser
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from .plataforma import Platform

_log = logging.getLogger(__name__)

_POLL_INTERVAL_S = 0.25
_DEFAULT_WIDTH = 1100
_DEFAULT_HEIGHT = 780


class WebviewSetting(StrEnum):
    """Keys of ``webview.settings`` this window turns on."""

    ALLOW_DOWNLOADS = "ALLOW_DOWNLOADS"
    # target="_blank" (the Release link in Diagnóstico) opens in the
    # system browser instead of a second webview.
    OPEN_EXTERNAL_LINKS_IN_BROWSER = "OPEN_EXTERNAL_LINKS_IN_BROWSER"


class UiEndReason(StrEnum):
    """Por qué terminó ``open_app_ui``."""

    CLOSED = "closed"
    """El usuario cerró la ventana nativa."""

    INTERRUPTED = "interrupted"
    """``interrupt_check`` pidió destruir la ventana (p.ej. cambio de ambiente)."""

    BROWSER_FALLBACK = "browser"
    """No hubo webview; se abrió (o intentó abrir) el navegador del sistema."""


@dataclass(frozen=True)
class UiOpenResult:
    reason: UiEndReason


def app_window_title(display_name: str) -> str:
    """Título de ventana: producto + cue de ambiente (Homologación / Producción)."""
    name = display_name.strip() or "FacturadorE"
    if name.lower().startswith("facturadore"):
        return name
    return f"FacturadorE — {name}"


def open_app_ui(
    url: str,
    *,
    title: str,
    interrupt_check: Callable[[], bool] | None = None,
    webview_module: Any | None = None,
    browser_opener: Callable[[str], Any] | None = None,
    fallback_notice: Callable[[str], Any] | None = None,
) -> UiOpenResult:
    """Abre la UI local en webview o, si falla, en el navegador del sistema.

    Args:
        url: Base URL del backend (típicamente ``http://127.0.0.1:<port>/``).
        title: Título de la ventana nativa.
        interrupt_check: Si devuelve True, se destruye la ventana y el
            resultado es ``INTERRUPTED`` (cambio de ambiente sin dejar el GUI loop
            colgado).
        webview_module: Inyectable en tests; por defecto ``import webview``.
        browser_opener: Fallback; por defecto ``webbrowser.open``.
        fallback_notice: Se llama con el motivo cuando la ventana nativa no
            abre, antes de abrir el navegador; bloquea hasta que el usuario
            lo acepta. Sin él, la caída al navegador solo queda en el log.
    """
    open_browser = browser_opener or webbrowser.open
    try:
        if webview_module is not None:
            webview = webview_module
        else:
            import webview as _webview

            webview = _webview
    except ImportError as exc:
        _log.warning(
            "pywebview no está disponible (%s); abriendo el navegador del sistema "
            "en %s",
            exc,
            url,
        )
        _notify_fallback(fallback_notice, f"pywebview no está disponible ({exc})")
        _open_system_browser(open_browser, url)
        return UiOpenResult(reason=UiEndReason.BROWSER_FALLBACK)

    interrupted = False
    try:
        _configure_webview(webview)
        window = webview.create_window(
            title,
            url,
            width=_DEFAULT_WIDTH,
            height=_DEFAULT_HEIGHT,
            min_size=(640, 480),
            text_select=True,
        )
        if window is None:
            raise RuntimeError("webview.create_window devolvió None")
        if sys.platform == Platform.MACOS:
            _close_instead_of_quitting(window)

        def _watch(win: Any) -> None:
            nonlocal interrupted
            if interrupt_check is None:
                return
            while True:
                try:
                    if interrupt_check():
                        interrupted = True
                        win.destroy()
                        return
                except Exception:
                    _log.debug(
                        "interrupt_check falló; se sigue con la ventana",
                        exc_info=True,
                    )
                time.sleep(_POLL_INTERVAL_S)

        if interrupt_check is not None:
            webview.start(_watch, window)
        else:
            webview.start()
    except Exception as exc:
        _log.warning(
            "No se pudo abrir la ventana nativa de FacturadorE (%s); "
            "abriendo el navegador del sistema en %s",
            exc,
            url,
            exc_info=True,
        )
        _notify_fallback(fallback_notice, str(exc) or type(exc).__name__)
        _open_system_browser(open_browser, url)
        return UiOpenResult(reason=UiEndReason.BROWSER_FALLBACK)

    if interrupted:
        return UiOpenResult(reason=UiEndReason.INTERRUPTED)
    return UiOpenResult(reason=UiEndReason.CLOSED)


def _configure_webview(webview: Any) -> None:
    """Native downloads, and ``target="_blank"`` links in the system browser.

    pywebview blocks downloads by default. The Release link in Diagnóstico
    uses ``target="_blank"``; with ``OPEN_EXTERNAL_LINKS_IN_BROWSER`` the
    system browser opens it instead of another webview. A module without
    ``settings`` still opens the window.
    """
    settings = getattr(webview, "settings", None)
    if not isinstance(settings, MutableMapping):
        _log.warning(
            "pywebview sin 'settings'; las descargas quedan bloqueadas "
            "y los links se abren en la ventana"
        )
        return
    _set_flag(
        settings,
        WebviewSetting.ALLOW_DOWNLOADS,
        "pywebview no acepta ALLOW_DOWNLOADS; las descargas quedan bloqueadas",
    )
    _set_flag(
        settings,
        WebviewSetting.OPEN_EXTERNAL_LINKS_IN_BROWSER,
        "pywebview no acepta OPEN_EXTERNAL_LINKS_IN_BROWSER; "
        "los links se abren en la ventana",
    )


def _set_flag(settings: MutableMapping[str, object], key: str, warning: str) -> None:
    try:
        settings[key] = True
    except (KeyError, TypeError):
        _log.warning(warning, exc_info=True)


class _DestroyableWindow(Protocol):
    """The part of a pywebview window this module needs to close it."""

    def destroy(self) -> None: ...


def _close_instead_of_quitting(window: _DestroyableWindow) -> None:
    """Turn every close request of the window into destroying it.

    pywebview's Cocoa backend asks the ``closing`` handlers both when the
    window closes and when the app is told to quit; a handler returning
    False cancels the request. Cancelling and destroying the window instead
    makes ``webview.start()`` return in both cases, so the caller stops the
    backend. Destroying does not ask ``closing`` again, so there is no loop.
    """
    events = getattr(window, "events", None)
    if events is None:
        _log.warning("pywebview sin 'events'; Cmd+Q puede dejar el backend en marcha")
        return

    def _on_closing() -> bool:
        window.destroy()
        return False

    events.closing += _on_closing


def _notify_fallback(notice: Callable[[str], Any] | None, motivo: str) -> None:
    """El aviso es una cortesía: si falla, el navegador se abre igual."""
    if notice is None:
        return
    try:
        notice(motivo)
    except Exception:
        _log.debug("no se pudo mostrar el aviso de caída al navegador", exc_info=True)


def _open_system_browser(opener: Callable[[str], Any], url: str) -> None:
    try:
        opener(url)
    except Exception:
        _log.warning(
            "Tampoco se pudo abrir el navegador del sistema; la app ya está en %s",
            url,
            exc_info=True,
        )
