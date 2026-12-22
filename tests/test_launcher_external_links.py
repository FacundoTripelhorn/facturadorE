"""The Release link in Diagnóstico opens in the system browser."""

from __future__ import annotations

from collections.abc import Callable

from facturador.launcher import UiEndReason, open_app_ui
from facturador.launcher.window import WebviewSetting


def test_open_app_ui_abre_links_externos_en_el_navegador() -> None:
    """``target="_blank"`` must leave the pywebview window.

    The existing downloads fake only lists ``ALLOW_DOWNLOADS``. This one
    also lists the external-links flag, which has to be on before the
    window is created.
    """
    settings = {
        WebviewSetting.ALLOW_DOWNLOADS: False,
        WebviewSetting.OPEN_EXTERNAL_LINKS_IN_BROWSER: False,
    }
    visto_al_crear: list[tuple[bool, bool]] = []

    class _FakeWebview:
        def __init__(self) -> None:
            self.settings = settings

        def create_window(
            self, title: str, url: str | None = None, **_kwargs: object
        ) -> object:
            visto_al_crear.append(
                (
                    bool(settings[WebviewSetting.ALLOW_DOWNLOADS]),
                    bool(settings[WebviewSetting.OPEN_EXTERNAL_LINKS_IN_BROWSER]),
                )
            )
            return object()

        def start(
            self,
            func: Callable[..., object] | None = None,
            args: object = None,
            **_kwargs: object,
        ) -> None:
            return None

    result = open_app_ui(
        "http://127.0.0.1:8399/",
        title="FacturadorE — Homologación",
        webview_module=_FakeWebview(),
        browser_opener=lambda _u: None,
    )
    assert result.reason is UiEndReason.CLOSED
    assert visto_al_crear == [(True, True)]
