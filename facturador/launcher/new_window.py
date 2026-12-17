"""Cancel WebView2's empty popup while moving around the app.

On Windows, WebView2 raises ``NewWindowRequested`` for a new browsing
context (``window.open``, ``target=_blank``, ctrl-click, and some
subresource loads such as the SVG icon). Until that handler returns it
shows its own top-level window: empty, at the default size and
position, so it looks larger and shifted next to a window the user has
already moved. pywebview marks the event handled and then calls
``webbrowser.open`` on that same stack, so the empty frame stays up for
the whole launch.

Ordinary links in this app already navigate the current window. A
new-window request for our own origin is cancelled and the handler
returns immediately. An external http(s) address still opens in the
system browser, but only after the handler has returned.
"""

from __future__ import annotations

import logging
import sys
import webbrowser
from collections.abc import Callable
from enum import StrEnum
from typing import Protocol
from urllib.parse import urlsplit

_log = logging.getLogger(__name__)

_SCHEME_HTTP = "http"
_SCHEME_HTTPS = "https"
_WEB_SCHEMES = frozenset({_SCHEME_HTTP, _SCHEME_HTTPS})

_HOST_LOOPBACK_V4 = "127.0.0.1"
_HOST_LOOPBACK_V6 = "::1"
_HOST_LOCALHOST = "localhost"
_LOOPBACK_HOSTS = frozenset({_HOST_LOOPBACK_V4, _HOST_LOOPBACK_V6, _HOST_LOCALHOST})

# pywebview's settings key. One name for that string.
_OPEN_EXTERNAL_LINKS = "OPEN_EXTERNAL_LINKS_IN_BROWSER"

_POLICY_ATTR = "_facturador_new_window_policy"


class NewWindowAction(StrEnum):
    """What to do with a WebView2 new-window request after cancelling the popup."""

    IGNORE = "ignore"
    OPEN_EXTERNALLY = "external"
    NAVIGATE_HERE = "navigate"


class NewWindowRequest(Protocol):
    """The slice of ``CoreWebView2NewWindowRequestedEventArgs`` this module uses."""

    def set_Handled(self, handled: bool) -> None: ...

    def get_Uri(self) -> object: ...


def decide_new_window(
    uri: str,
    *,
    user_initiated: bool,
    external_in_browser: bool,
) -> NewWindowAction:
    """Popup stays cancelled. Loopback and non-gestures do nothing else."""
    if _is_loopback_http(uri) or not user_initiated or not _is_external_http(uri):
        return NewWindowAction.IGNORE
    if external_in_browser:
        return NewWindowAction.OPEN_EXTERNALLY
    return NewWindowAction.NAVIGATE_HERE


def install_new_window_policy(edgechromium: object | None = None) -> None:
    """Replace pywebview's Windows handler. No-op on other platforms.

    ``edgechromium`` is injectable in tests. In the app it is imported
    only on Windows, because that module needs ``winreg``.
    """
    module = edgechromium
    if module is None:
        if sys.platform != "win32":
            return
        try:
            from webview.platforms import edgechromium as loaded
        except Exception:
            _log.warning(
                "No se pudo instalar la política de ventanas nuevas; "
                "WebView2 puede mostrar un marco vacío al navegar",
                exc_info=True,
            )
            return
        module = loaded

    cls = getattr(module, "EdgeChrome", None)
    if cls is None:
        _log.warning("pywebview edgechromium no tiene EdgeChrome")
        return
    if getattr(cls, _POLICY_ATTR, False):
        return
    cls.on_new_window_request = on_new_window_request
    setattr(cls, _POLICY_ATTR, True)


def on_new_window_request(
    self: object, _sender: object, args: NewWindowRequest
) -> None:
    """Cancel the popup first, then do only work that can wait."""
    args.set_Handled(True)
    uri = _uri_of(args)
    if uri is None:
        return
    action = decide_new_window(
        uri,
        user_initiated=_user_initiated(args),
        external_in_browser=_external_links_open_in_browser(),
    )
    _log.debug("ventana nueva %s -> %s", _host_of(uri), action)
    if action is NewWindowAction.IGNORE:
        return
    if action is NewWindowAction.NAVIGATE_HERE:
        _navigate(self, uri)
        return
    if not _defer(getattr(self, "webview", None), lambda: _open_in_browser(uri)):
        _open_in_browser(uri)


def _is_loopback_http(uri: str) -> bool:
    parsed = urlsplit(uri.strip())
    if parsed.scheme not in _WEB_SCHEMES:
        return False
    return _host_of(uri) in _LOOPBACK_HOSTS


def _is_external_http(uri: str) -> bool:
    parsed = urlsplit(uri.strip())
    if parsed.scheme not in _WEB_SCHEMES:
        return False
    host = _host_of(uri)
    return bool(host) and host not in _LOOPBACK_HOSTS


def _host_of(uri: str) -> str:
    return (urlsplit(uri.strip()).hostname or "").rstrip(".").lower()


def _uri_of(args: NewWindowRequest) -> str | None:
    try:
        return str(args.get_Uri() or "")
    except Exception:
        _log.warning("pedido de ventana nueva sin URI", exc_info=True)
        return None


def _user_initiated(args: object) -> bool:
    """True when the flag is missing: external links keep opening.

    Loopback is ignored either way, which is the empty-window case.
    """
    getter = getattr(args, "get_IsUserInitiated", None)
    if not callable(getter):
        return True
    try:
        return bool(getter())
    except Exception:
        _log.warning("no se pudo leer IsUserInitiated", exc_info=True)
        return True


def _external_links_open_in_browser() -> bool:
    try:
        from webview import settings
    except Exception:
        _log.debug("webview.settings no está disponible", exc_info=True)
        return True
    try:
        return bool(settings[_OPEN_EXTERNAL_LINKS])
    except (KeyError, TypeError):
        return True


def _navigate(browser: object, uri: str) -> None:
    load = getattr(browser, "load_url", None)
    if not callable(load):
        _log.warning(
            "no se pudo navegar a %s: el webview no tiene load_url",
            _host_of(uri),
        )
        return
    load(uri)


def _ui_delegate(callback: Callable[[], None]) -> object:
    """``BeginInvoke`` wants a ``System.Action``; without pythonnet, the callable."""
    try:
        system = __import__("System")
    except Exception:
        # pythonnet ships System on Windows only. Callers then pass the
        # callable straight to BeginInvoke (the test double accepts it).
        return callback
    action = getattr(system, "Action", None)
    if not callable(action):
        return callback
    return action(callback)


def _open_in_browser(uri: str) -> None:
    try:
        webbrowser.open(uri)
    except Exception:
        _log.warning(
            "no se pudo abrir %s en el navegador del sistema",
            _host_of(uri),
            exc_info=True,
        )


def _defer(webview: object, callback: Callable[[], None]) -> bool:
    """Run ``callback`` after the WebView2 handler returns.

    ``BeginInvoke`` needs a ``System.Action`` under pythonnet. Tests pass
    a double that accepts the callable itself.
    """
    begin = getattr(webview, "BeginInvoke", None)
    if not callable(begin):
        return False
    try:
        begin(_ui_delegate(callback))
    except Exception:
        _log.warning(
            "no se pudo diferir la apertura en el navegador",
            exc_info=True,
        )
        return False
    return True
