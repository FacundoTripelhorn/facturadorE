"""Diagnóstico: ¿se puede emitir con este perfil?"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ...invoicing.service import InvoiceService
from ...runtime.diagnostics import (
    Destino,
    diagnosticar_arca,
    diagnosticar_perfil,
    peor_nivel,
)
from ...server.deps import ServiceDep
from ...server.pages import Pagina
from ...update_check import UpdateResult, UpdateStatus, check_update
from ..view_constants import HEADER_HTMX, HTMX_REQUEST, TabConfiguracion
from ._comun import (
    templates,
)
from .configuracion import url_configuracion

router = APIRouter()

_PAGE = "diagnostico.html"
_PARTIAL = "_actualizacion.html"

# Link de cada pantalla a la que lleva un chequeo (``Accion.destino``).
_ENLACES: dict[Destino, str] = {
    Destino.MAQUINAS_CON_ACCESO: url_configuracion(TabConfiguracion.MAQUINAS),
}


def _is_htmx(request: Request) -> bool:
    return request.headers.get(HEADER_HTMX) == HTMX_REQUEST


def _page(
    request: Request,
    service: InvoiceService,
    *,
    arca: bool,
    update: UpdateResult | None,
) -> HTMLResponse:
    profile = request.app.state.profile
    # ARCA primero: cada respuesta actualiza los avisos guardados, que el
    # chequeo local lee después.
    remotos = diagnosticar_arca(profile, service.conn, service.wsfex) if arca else None
    locales = diagnosticar_perfil(profile, service.conn)
    return templates.TemplateResponse(
        request,
        _PAGE,
        {
            "locales": locales,
            "remotos": remotos,
            "arca_verificado": arca,
            "nivel": peor_nivel(locales + (remotos or [])),
            "update": update,
            "UpdateStatus": UpdateStatus,
            "Pagina": Pagina,
            "enlaces": _ENLACES,
        },
    )


@router.get(Pagina.DIAGNOSTICO, response_class=HTMLResponse)
def diagnostico(
    request: Request, service: ServiceDep, arca: bool = False
) -> HTMLResponse:
    """¿Se puede emitir con este perfil? Los chequeos locales corren siempre;
    los de ARCA solo con ``?arca=1`` (botón), porque pueden tardar.
    Esta página no consulta GitHub."""
    return _page(request, service, arca=arca, update=None)


@router.get(Pagina.ACTUALIZACION, response_class=HTMLResponse)
def actualizacion(request: Request, service: ServiceDep) -> HTMLResponse:
    """Busca una versión publicada. Solo corre cuando el usuario lo pide.

    HTMX reemplaza el bloque de resultado; sin JS, la misma ruta vuelve a
    pintar Diagnóstico con el resultado adentro.
    """
    update = check_update()
    if _is_htmx(request):
        return templates.TemplateResponse(
            request,
            _PARTIAL,
            {"update": update, "UpdateStatus": UpdateStatus},
        )
    return _page(request, service, arca=False, update=update)
