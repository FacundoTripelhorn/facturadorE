"""Guardia de setup: bloquea facturación y ARCA hasta que el perfil esté listo.

Mientras el estado del perfil no sea ``ready``, las operaciones de
factura y las que tocan ARCA quedan bloqueadas. También mientras una
restauración dejó el registro pendiente de reconstruir: el setup ya puede
estar ``ready``, pero un reintento borra las facturas creadas en el medio.
Las rutas HTML de la UI redirigen a ``/setup`` para que el usuario vea el
paso pendiente; las APIs JSON siguen respondiendo 503 con ``setup_state``.
Quedan libres el liveness (``GET /health``), las rutas de setup
(``/setup``), estáticos, configuración de emisor, clientes (CRUD offline
con params cacheados) y el diagnóstico del perfil.
"""

from __future__ import annotations

from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ..orden_pago import RutaOrdenPago
from ..setup import SetupState, SetupStateProvider, is_ready

# Destino del onboarding. Query opcional para diagnóstico.
_SETUP_REDIRECT = "/setup"


def _is_diagnostics(path: str) -> bool:
    """True for the diagnostics page and its on-demand version check.

    Imported lazily: ``facturador.web`` builds the routers at import time,
    and that package pulls the API app back in.
    """
    from ..web.constants import Pagina

    return path in (Pagina.DIAGNOSTICO, Pagina.ACTUALIZACION)


def is_setup_exempt(method: str, path: str) -> bool:
    """Rutas permitidas aunque el perfil no esté ``ready``."""
    if path == "/health" or path == "/health/":
        return True
    if path == "/setup" or path.startswith("/setup/"):
        return True
    if path.startswith("/ui/setup"):
        return True
    if path.startswith("/static/"):
        return True
    # Emisor / PV / backups: necesarios para avanzar el setup.
    if path == "/configuracion" or path.startswith("/configuracion/"):
        return True
    if path.startswith("/ui/emisores") or path.startswith("/ui/configuracion"):
        return True
    if path == "/ui/cambiar-ambiente":
        return True
    # Clientes: CRUD offline con arca_params cacheados (AGENTS.md).
    if path == "/clientes" or path.startswith("/clientes/"):
        return True
    if path.startswith("/ui/clientes"):
        return True
    # Diagnóstico: justamente explica qué falta; los chequeos de ARCA se
    # cortan solos si el perfil no está listo. La búsqueda de versión
    # vive en la misma página y tampoco depende del setup.
    if _is_diagnostics(path):
        return True
    # Seed backup status / manual trigger: no depende de ARCA.
    if path == "/backup" or path.startswith("/backup/"):
        return True
    return False


def requires_ready_profile(method: str, path: str) -> bool:
    """True si la ruta es factura/ARCA (o el form de emisión) y exige ready."""
    if is_setup_exempt(method, path):
        return False
    if path.startswith("/invoices"):
        return True
    # HTML de facturas: el detalle reconcilia UNKNOWN vía FEXGetCMP (ARCA).
    if path.startswith("/facturas") or path.startswith("/ui/facturas"):
        return True
    # Constatación WSCDC: necesita cert + TA ``wscdc``.
    if path.startswith("/constatacion") or path.startswith("/ui/constatacion"):
        return True
    # Orden de pago: arma PDFs de facturas, igual que ``/invoices/…/pdf``.
    if path.startswith("/orden-de-pago") or path.startswith("/ui/orden-de-pago"):
        return True
    if path.startswith("/params"):
        return True
    if path == "/registry" or path.startswith("/registry/"):
        return True
    if path.startswith("/ui/registry"):
        return True
    if path == "/health/arca" or path.startswith("/health/arca/"):
        return True
    # Home: el form pide cotización ARCA; sin setup listo no es usable.
    if method == "GET" and path in ("/", ""):
        return True
    return False


def is_html_ui_route(method: str, path: str) -> bool:
    """Rutas de UI del browser: redirigir a ``/setup`` en vez de JSON 503."""
    if method == "GET" and path in ("/", ""):
        return True
    if path.startswith("/facturas") or path.startswith("/ui/facturas"):
        return True
    if path.startswith("/constatacion") or path.startswith("/ui/constatacion"):
        return True
    if path.startswith("/ui/registry"):
        return True
    # Solo la pantalla: las descargas responden JSON (las lee el script de
    # descarga y muestra el error), nunca una redirección a HTML.
    if method == "GET" and path in (RutaOrdenPago.PANTALLA, RutaOrdenPago.NUEVA):
        return True
    return False


def setup_blocked_detail(state: SetupState) -> dict[str, str]:
    return {
        "detail": (
            "El perfil aún no completó el setup; "
            f"paso actual: {state.value}. Completar en /setup."
        ),
        "setup_state": state.value,
        "setup_url": _SETUP_REDIRECT,
    }


def restoration_blocked_detail() -> dict[str, str]:
    return {
        "detail": (
            "Falta recuperar el registro de comprobantes desde ARCA. "
            "Completar en /setup."
        ),
        "setup_state": SetupState.READY.value,
        "setup_url": _SETUP_REDIRECT,
    }


def invoicing_allowed(state: SetupState, *, restoration_pending: bool) -> bool:
    """Se puede emitir: el setup está listo y no queda un registro por armar."""
    return is_ready(state) and not restoration_pending


def _no_restoration_pending() -> bool:
    return False


def _blocked_response(
    method: str,
    path: str,
    state: SetupState,
    *,
    restoration_pending: bool,
) -> RedirectResponse | JSONResponse:
    if is_html_ui_route(method, path):
        if restoration_pending and is_ready(state):
            target = _SETUP_REDIRECT
        else:
            # 303: el launcher abre ``/``; el usuario termina en el onboarding
            # con el paso pendiente (certificado, emisor, PV) en pantalla.
            target = f"{_SETUP_REDIRECT}?desde={state.value}"
        return RedirectResponse(url=target, status_code=303)
    if restoration_pending and is_ready(state):
        body = restoration_blocked_detail()
    else:
        body = setup_blocked_detail(state)
    return JSONResponse(body, status_code=503)


class SetupGuardMiddleware:
    """Bloquea facturación/ARCA hasta ``ready``; setup y health quedan libres."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        get_state: SetupStateProvider,
        restoration_pending: Callable[[], bool] | None = None,
    ) -> None:
        self.app = app
        self.get_state = get_state
        self.restoration_pending = restoration_pending or _no_restoration_pending

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        method = request.method.upper()
        path = request.url.path
        if not requires_ready_profile(method, path):
            await self.app(scope, receive, send)
            return

        state = self.get_state()
        pending = self.restoration_pending()
        if invoicing_allowed(state, restoration_pending=pending):
            await self.app(scope, receive, send)
            return

        response = _blocked_response(method, path, state, restoration_pending=pending)
        await response(scope, receive, send)
