"""Registro de comprobantes y resumen anual."""

from __future__ import annotations

import datetime as dt
import re
import sys
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from ...invoicing.resumen import MESES, resumir
from ...server.deps import ServiceDep
from ...server.pages import Pagina
from ...storage import repo
from ..grafico import grafico_por_mes
from ..view_constants import (
    TAMANO_PAGINA_COMPROBANTES,
    ClaveComprobantes,
    TabComprobantes,
    TamanoPaginaComprobantes,
)
from ._comun import (
    TAB_FILTERS,
    TAB_LABELS,
    _catchup_aviso,
    templates,
)

router = APIRouter()

# Page index shown to the user. 1 is the first page.
_PRIMERA_PAGINA = 1
# Past any listing: the route clamps a page above the last one.
_PAGINA_MAS_ALLA_DEL_FINAL = sys.maxsize


def _pagina_solicitada(valor: str | None) -> int:
    """Requested page. Blank or non-numeric input stays on the first page.

    A digit string that ``int()`` cannot convert (Python's digit limit) is
    treated as past the last page, so the listing clamps instead of failing.
    """
    if valor is not None and re.fullmatch(r"[1-9][0-9]*", valor):
        try:
            return int(valor)
        except ValueError:
            return _PAGINA_MAS_ALLA_DEL_FINAL
    return _PRIMERA_PAGINA


def _tamano_pagina_solicitado(valor: str | None) -> TamanoPaginaComprobantes:
    """Requested page size. Anything other than 10, 25 or 50 is the default."""
    if valor is not None and re.fullmatch(r"[1-9][0-9]*", valor):
        try:
            return TamanoPaginaComprobantes(int(valor))
        except ValueError:
            return TAMANO_PAGINA_COMPROBANTES
    return TAMANO_PAGINA_COMPROBANTES


def _cantidad_paginas(total: int, por_pagina: int) -> int:
    if total <= 0:
        return _PRIMERA_PAGINA
    return (total + por_pagina - 1) // por_pagina


def url_comprobantes(
    estado: TabComprobantes,
    pagina: int = _PRIMERA_PAGINA,
    por_pagina: int = TAMANO_PAGINA_COMPROBANTES,
) -> str:
    """Listing URL for one status tab.

    The first page omits the page number. The default size omits ``limit``.
    """
    params: dict[str, str] = {ClaveComprobantes.ESTADO: estado}
    if pagina > _PRIMERA_PAGINA:
        params[ClaveComprobantes.PAGINA] = str(pagina)
    if por_pagina != TAMANO_PAGINA_COMPROBANTES:
        params[ClaveComprobantes.LIMITE] = str(por_pagina)
    return f"{Pagina.COMPROBANTES}?{urlencode(params)}"


templates.env.globals["url_comprobantes"] = url_comprobantes
templates.env.globals["ClaveComprobantes"] = ClaveComprobantes
templates.env.globals["TamanoPaginaComprobantes"] = TamanoPaginaComprobantes


@router.get(Pagina.COMPROBANTES, response_class=HTMLResponse)
def comprobantes(
    request: Request,
    service: ServiceDep,
    estado: Annotated[str, Query(alias=ClaveComprobantes.ESTADO)] = (
        TabComprobantes.TODAS
    ),
    aviso: str = "",
    n: str = "",
    error: str = "",
):
    tab = TabComprobantes.desde_query(estado)
    counts = repo.count_invoices_by_status(service.conn)
    tab_counts = {
        tab: (
            sum(counts.values())
            if statuses is None
            else sum(counts.get(s, 0) for s in statuses)
        )
        for tab, statuses in TAB_FILTERS.items()
    }
    por_pagina = _tamano_pagina_solicitado(
        request.query_params.get(ClaveComprobantes.LIMITE)
    )
    paginas = _cantidad_paginas(tab_counts[tab], por_pagina)
    pagina = min(
        _pagina_solicitada(request.query_params.get(ClaveComprobantes.PAGINA)),
        paginas,
    )
    return templates.TemplateResponse(
        request,
        "comprobantes.html",
        {
            "tabs": TAB_LABELS,
            "tab_counts": tab_counts,
            "estado": tab,
            "aviso": _catchup_aviso(aviso, n),
            "error": error or None,
            "facturas": repo.list_invoices(
                service.conn,
                limit=por_pagina,
                offset=(pagina - _PRIMERA_PAGINA) * por_pagina,
                statuses=TAB_FILTERS[tab],
            ),
            "pagina": pagina,
            "paginas": paginas,
            "por_pagina": por_pagina,
            "url_anterior": (
                url_comprobantes(tab, pagina - 1, por_pagina)
                if pagina > _PRIMERA_PAGINA
                else None
            ),
            "url_siguiente": (
                url_comprobantes(tab, pagina + 1, por_pagina)
                if pagina < paginas
                else None
            ),
        },
    )


@router.get("/comprobantes/resumen", response_class=HTMLResponse)
def comprobantes_resumen(request: Request, service: ServiceDep, anio: str = ""):
    """Totales del año en la moneda original de cada comprobante autorizado."""
    env = service.config.env
    anio_actual = dt.date.today().year
    # Solo dígitos ASCII: str.isdigit() acepta "²" y otros que int() rechaza.
    elegido = int(anio) if re.fullmatch(r"[0-9]{4}", anio) else anio_actual
    anios = repo.authorized_years(service.conn, env)
    # El selector ofrece los años con comprobantes; el elegido figura aunque
    # no tenga ninguno (el actual, por defecto) para no mostrar otro.
    opciones = sorted({*anios, elegido}, reverse=True)
    resumen = resumir(elegido, repo.list_authorized_in_year(service.conn, env, elegido))
    return templates.TemplateResponse(
        request,
        "resumen.html",
        {
            "resumen": resumen,
            "anios": opciones,
            "meses": MESES,
            "graficos": [
                (m.moneda, grafico_por_mes(m.por_mes)) for m in resumen.monedas
            ],
        },
    )
