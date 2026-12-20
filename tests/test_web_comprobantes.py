"""Listado de /comprobantes: una página por vez, conservando la solapa."""

from __future__ import annotations

import re
import sqlite3
import sys
from typing import Protocol

from httpx import Response

from facturador import repo
from facturador.constants import ArcaEnvironment
from facturador.web.constants import COMPROBANTES_POR_PAGINA, TabComprobantes

_PREFIJO = "PAG"
# Typical live volume: more than one page of 10, fewer than the old cap of 50.
_VEINTE_COMPROBANTES = 20


class ClienteListado(Protocol):
    """``TestClient`` plus the profile connection the ``api`` fixture attaches."""

    conn: sqlite3.Connection

    def get(self, url: str) -> Response: ...


def _borrador(conn: sqlite3.Connection, indice: int) -> None:
    data: dict[str, object] = {field: "" for field in repo.INVOICE_FIELDS}
    data.update(
        emisor_id=None,
        client_id=None,
        cbte_tipo=19,
        punto_venta=1,
        fecha_cbte="20240101",
        fecha_pago="20240101",
        tipo_expo=2,
        dst_cmp=225,
        cliente=f"{_PREFIJO}-{indice:02d}",
        cuit_pais_cliente=55000002002,
        moneda_id="DOL",
        moneda_ctz="1",
        idioma_cbte=1,
        imp_total="10.00",
        pdf_render_version=1,
        environment=ArcaEnvironment.HOMO,
    )
    invoice = repo.create_invoice(conn, data, [])
    # El listado ordena por created_at: el índice más chico es el más viejo.
    with conn:
        conn.execute(
            "UPDATE invoices SET created_at = ? WHERE id = ?",
            (f"2024-01-01T00:00:00.{indice:06d}+00:00", invoice["id"]),
        )


def _sembrar(conn: sqlite3.Connection, cantidad: int) -> None:
    for indice in range(cantidad):
        _borrador(conn, indice)


def test_una_pagina_exacta_no_muestra_navegacion(api: ClienteListado) -> None:
    _sembrar(api.conn, COMPROBANTES_POR_PAGINA)

    pagina = api.get("/comprobantes")
    assert pagina.status_code == 200
    assert f"{_PREFIJO}-00" in pagina.text
    assert f"{_PREFIJO}-{COMPROBANTES_POR_PAGINA - 1:02d}" in pagina.text
    assert 'rel="next"' not in pagina.text
    assert 'rel="prev"' not in pagina.text
    assert "Página" not in pagina.text


def test_veinte_comprobantes_muestran_paginacion(api: ClienteListado) -> None:
    _sembrar(api.conn, _VEINTE_COMPROBANTES)
    mas_nuevo = f"{_PREFIJO}-{_VEINTE_COMPROBANTES - 1:02d}"
    mas_viejo = f"{_PREFIJO}-00"
    ultimo_de_primera = (
        f"{_PREFIJO}-{_VEINTE_COMPROBANTES - COMPROBANTES_POR_PAGINA:02d}"
    )
    primero_de_segunda = (
        f"{_PREFIJO}-{_VEINTE_COMPROBANTES - COMPROBANTES_POR_PAGINA - 1:02d}"
    )

    primera = api.get("/comprobantes")
    assert primera.status_code == 200
    assert mas_nuevo in primera.text
    assert ultimo_de_primera in primera.text
    assert primero_de_segunda not in primera.text
    assert mas_viejo not in primera.text
    assert 'href="/comprobantes?estado=todas&amp;page=2" rel="next"' in primera.text
    assert 'rel="prev"' not in primera.text
    assert "Página 1 de 2" in primera.text
    assert f'class="conteo num">{_VEINTE_COMPROBANTES}<' in primera.text
    assert primera.text.count("<tr>") == COMPROBANTES_POR_PAGINA + 1

    segunda = api.get("/comprobantes?page=2")
    assert segunda.status_code == 200
    assert mas_viejo in segunda.text
    assert primero_de_segunda in segunda.text
    assert ultimo_de_primera not in segunda.text
    assert mas_nuevo not in segunda.text
    assert 'href="/comprobantes?estado=todas" rel="prev"' in segunda.text
    assert 'rel="next"' not in segunda.text
    assert "Página 2 de 2" in segunda.text
    assert segunda.text.count("<tr>") == COMPROBANTES_POR_PAGINA + 1


def test_la_segunda_pagina_muestra_los_mas_viejos(api: ClienteListado) -> None:
    _sembrar(api.conn, COMPROBANTES_POR_PAGINA + 1)
    mas_nuevo = f"{_PREFIJO}-{COMPROBANTES_POR_PAGINA:02d}"
    mas_viejo = f"{_PREFIJO}-00"
    siguiente = f"{_PREFIJO}-01"

    primera = api.get("/comprobantes")
    assert primera.status_code == 200
    assert mas_nuevo in primera.text
    assert mas_viejo not in primera.text
    assert 'href="/comprobantes?estado=todas&amp;page=2" rel="next"' in primera.text
    assert 'rel="prev"' not in primera.text
    assert "Página 1 de 2" in primera.text
    assert f'class="conteo num">{COMPROBANTES_POR_PAGINA + 1}<' in primera.text
    assert primera.text.count("<tr>") == COMPROBANTES_POR_PAGINA + 1

    segunda = api.get("/comprobantes?page=2")
    assert segunda.status_code == 200
    assert mas_viejo in segunda.text
    assert siguiente not in segunda.text
    assert mas_nuevo not in segunda.text
    assert 'href="/comprobantes?estado=todas" rel="prev"' in segunda.text
    assert 'rel="next"' not in segunda.text
    assert "Página 2 de 2" in segunda.text
    assert segunda.text.count("<tr>") == 2


def test_la_paginacion_conserva_la_solapa(api: ClienteListado) -> None:
    _sembrar(api.conn, COMPROBANTES_POR_PAGINA + 1)

    borradores = api.get(f"/comprobantes?estado={TabComprobantes.BORRADORES}")
    assert (
        'href="/comprobantes?estado=borradores&amp;page=2" rel="next"'
        in borradores.text
    )
    assert 'href="/comprobantes?estado=autorizadas"' in borradores.text
    assert "estado=autorizadas&amp;page" not in borradores.text

    segunda = api.get(f"/comprobantes?estado={TabComprobantes.BORRADORES}&page=2")
    assert f"{_PREFIJO}-00" in segunda.text
    assert 'href="/comprobantes?estado=borradores" rel="prev"' in segunda.text
    assert re.search(
        r'href="/comprobantes\?estado=borradores"\s+aria-current="page"',
        segunda.text,
    )

    autorizadas = api.get(f"/comprobantes?estado={TabComprobantes.AUTORIZADAS}&page=2")
    assert autorizadas.status_code == 200
    assert "Sin comprobantes en esta vista." in autorizadas.text
    assert f"{_PREFIJO}-00" not in autorizadas.text
    assert 'rel="next"' not in autorizadas.text
    assert 'rel="prev"' not in autorizadas.text


def test_pagina_invalida_o_de_mas_no_esconde_el_listado(api: ClienteListado) -> None:
    _sembrar(api.conn, COMPROBANTES_POR_PAGINA + 1)
    mas_nuevo = f"{_PREFIJO}-{COMPROBANTES_POR_PAGINA:02d}"
    mas_viejo = f"{_PREFIJO}-00"

    invalida = api.get("/comprobantes?page=no")
    assert invalida.status_code == 200
    assert mas_nuevo in invalida.text
    assert mas_viejo not in invalida.text
    assert "Página 1 de 2" in invalida.text

    de_mas = api.get("/comprobantes?estado=borradores&page=9")
    assert de_mas.status_code == 200
    assert mas_viejo in de_mas.text
    assert mas_nuevo not in de_mas.text
    assert "Página 2 de 2" in de_mas.text
    assert 'href="/comprobantes?estado=borradores" rel="prev"' in de_mas.text
    assert 'rel="next"' not in de_mas.text


def test_pagina_con_demasiados_digitos_muestra_la_ultima(
    api: ClienteListado,
) -> None:
    _sembrar(api.conn, COMPROBANTES_POR_PAGINA + 1)
    mas_nuevo = f"{_PREFIJO}-{COMPROBANTES_POR_PAGINA:02d}"
    mas_viejo = f"{_PREFIJO}-00"
    # One digit past Python's default int() conversion limit.
    enorme = "9" * (sys.get_int_max_str_digits() + 1)

    pagina = api.get(f"/comprobantes?page={enorme}")
    assert pagina.status_code == 200
    assert mas_viejo in pagina.text
    assert mas_nuevo not in pagina.text
    assert "Página 2 de 2" in pagina.text
    assert 'href="/comprobantes?estado=todas" rel="prev"' in pagina.text
    assert 'rel="next"' not in pagina.text
