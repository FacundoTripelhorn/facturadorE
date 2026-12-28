"""Listado de /comprobantes: una página por vez, conservando solapa y tamaño."""

from __future__ import annotations

import re
import sqlite3
import sys
from typing import Protocol

from httpx import Response

from facturador.constants import ArcaEnvironment
from facturador.storage import repo
from facturador.web.view_constants import (
    TAMANO_PAGINA_COMPROBANTES,
    ClaveComprobantes,
    TabComprobantes,
    TamanoPaginaComprobantes,
)

_PREFIJO = "PAG"
_POR_PAGINA = TAMANO_PAGINA_COMPROBANTES
_VEINTICINCO = TamanoPaginaComprobantes.VEINTICINCO
_CINCUENTA = TamanoPaginaComprobantes.CINCUENTA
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


def _nombre(indice: int) -> str:
    return f"{_PREFIJO}-{indice:02d}"


def _opcion_elegida(html: str, tamano: int) -> bool:
    return re.search(rf'value="{tamano}"\s+selected', html) is not None


def test_una_pagina_exacta_no_muestra_navegacion(api: ClienteListado) -> None:
    _sembrar(api.conn, _POR_PAGINA)

    pagina = api.get("/comprobantes")
    assert pagina.status_code == 200
    assert _nombre(0) in pagina.text
    assert _nombre(_POR_PAGINA - 1) in pagina.text
    assert 'rel="next"' not in pagina.text
    assert 'rel="prev"' not in pagina.text
    assert "Página" not in pagina.text
    assert 'name="limit"' in pagina.text
    assert _opcion_elegida(pagina.text, _POR_PAGINA)


def test_veinte_comprobantes_muestran_paginacion(api: ClienteListado) -> None:
    _sembrar(api.conn, _VEINTE_COMPROBANTES)
    mas_nuevo = f"{_PREFIJO}-{_VEINTE_COMPROBANTES - 1:02d}"
    mas_viejo = f"{_PREFIJO}-00"
    ultimo_de_primera = f"{_PREFIJO}-{_VEINTE_COMPROBANTES - _POR_PAGINA:02d}"
    primero_de_segunda = f"{_PREFIJO}-{_VEINTE_COMPROBANTES - _POR_PAGINA - 1:02d}"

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
    assert primera.text.count("<tr>") == _POR_PAGINA + 1

    segunda = api.get("/comprobantes?page=2")
    assert segunda.status_code == 200
    assert mas_viejo in segunda.text
    assert primero_de_segunda in segunda.text
    assert ultimo_de_primera not in segunda.text
    assert mas_nuevo not in segunda.text
    assert 'href="/comprobantes?estado=todas" rel="prev"' in segunda.text
    assert 'rel="next"' not in segunda.text
    assert "Página 2 de 2" in segunda.text
    assert segunda.text.count("<tr>") == _POR_PAGINA + 1


def test_la_segunda_pagina_muestra_los_mas_viejos(api: ClienteListado) -> None:
    _sembrar(api.conn, _POR_PAGINA + 1)
    mas_nuevo = _nombre(_POR_PAGINA)
    mas_viejo = _nombre(0)
    siguiente = _nombre(1)

    primera = api.get("/comprobantes")
    assert primera.status_code == 200
    assert mas_nuevo in primera.text
    assert mas_viejo not in primera.text
    assert 'href="/comprobantes?estado=todas&amp;page=2" rel="next"' in primera.text
    assert 'rel="prev"' not in primera.text
    assert "Página 1 de 2" in primera.text
    assert f'class="conteo num">{_POR_PAGINA + 1}<' in primera.text
    assert primera.text.count("<tr>") == _POR_PAGINA + 1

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
    _sembrar(api.conn, _POR_PAGINA + 1)

    borradores = api.get(f"/comprobantes?estado={TabComprobantes.BORRADORES}")
    assert (
        'href="/comprobantes?estado=borradores&amp;page=2" rel="next"'
        in borradores.text
    )
    assert 'href="/comprobantes?estado=autorizadas"' in borradores.text
    assert "estado=autorizadas&amp;page" not in borradores.text

    segunda = api.get(f"/comprobantes?estado={TabComprobantes.BORRADORES}&page=2")
    assert _nombre(0) in segunda.text
    assert 'href="/comprobantes?estado=borradores" rel="prev"' in segunda.text
    assert re.search(
        r'href="/comprobantes\?estado=borradores"\s+aria-current="page"',
        segunda.text,
    )

    autorizadas = api.get(f"/comprobantes?estado={TabComprobantes.AUTORIZADAS}&page=2")
    assert autorizadas.status_code == 200
    assert "Sin comprobantes en esta vista." in autorizadas.text
    assert _nombre(0) not in autorizadas.text
    assert 'rel="next"' not in autorizadas.text
    assert 'rel="prev"' not in autorizadas.text
    assert 'name="limit"' not in autorizadas.text


def test_pagina_invalida_o_de_mas_no_esconde_el_listado(api: ClienteListado) -> None:
    _sembrar(api.conn, _POR_PAGINA + 1)
    mas_nuevo = _nombre(_POR_PAGINA)
    mas_viejo = _nombre(0)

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
    _sembrar(api.conn, _POR_PAGINA + 1)
    mas_nuevo = _nombre(_POR_PAGINA)
    mas_viejo = _nombre(0)
    # One digit past Python's default int() conversion limit.
    enorme = "9" * (sys.get_int_max_str_digits() + 1)

    pagina = api.get(f"/comprobantes?page={enorme}")
    assert pagina.status_code == 200
    assert mas_viejo in pagina.text
    assert mas_nuevo not in pagina.text
    assert "Página 2 de 2" in pagina.text
    assert 'href="/comprobantes?estado=todas" rel="prev"' in pagina.text
    assert 'rel="next"' not in pagina.text


def test_el_selector_ofrece_diez_veinticinco_y_cincuenta(
    api: ClienteListado,
) -> None:
    _sembrar(api.conn, 1)

    pagina = api.get("/comprobantes")
    assert pagina.status_code == 200
    assert 'for="limit">Por página</label>' in pagina.text
    assert _opcion_elegida(pagina.text, _POR_PAGINA)
    assert f'value="{_VEINTICINCO}"' in pagina.text
    assert f'value="{_CINCUENTA}"' in pagina.text
    assert f'name="{ClaveComprobantes.ESTADO}" value="{TabComprobantes.TODAS}"' in (
        pagina.text
    )
    assert 'name="page"' not in pagina.text


def test_veinticinco_por_pagina_se_mantiene_al_cambiar_de_pagina(
    api: ClienteListado,
) -> None:
    _sembrar(api.conn, _VEINTICINCO + 1)
    mas_nuevo = _nombre(_VEINTICINCO)
    mas_viejo = _nombre(0)
    siguiente = _nombre(1)

    primera = api.get(f"/comprobantes?limit={_VEINTICINCO}")
    assert primera.status_code == 200
    assert mas_nuevo in primera.text
    assert mas_viejo not in primera.text
    assert _opcion_elegida(primera.text, _VEINTICINCO)
    assert (
        'href="/comprobantes?estado=todas&amp;page=2&amp;limit=25" rel="next"'
        in primera.text
    )
    assert "Página 1 de 2" in primera.text
    assert primera.text.count("<tr>") == _VEINTICINCO + 1

    segunda = api.get(f"/comprobantes?page=2&limit={_VEINTICINCO}")
    assert segunda.status_code == 200
    assert mas_viejo in segunda.text
    assert siguiente not in segunda.text
    assert mas_nuevo not in segunda.text
    assert 'href="/comprobantes?estado=todas&amp;limit=25" rel="prev"' in segunda.text
    assert 'rel="next"' not in segunda.text
    assert "Página 2 de 2" in segunda.text
    assert _opcion_elegida(segunda.text, _VEINTICINCO)


def test_cincuenta_por_pagina_muestra_los_mas_nuevos(api: ClienteListado) -> None:
    _sembrar(api.conn, _CINCUENTA + 1)
    mas_nuevo = _nombre(_CINCUENTA)
    mas_viejo = _nombre(0)

    primera = api.get(f"/comprobantes?limit={_CINCUENTA}")
    assert primera.status_code == 200
    assert mas_nuevo in primera.text
    assert mas_viejo not in primera.text
    assert _opcion_elegida(primera.text, _CINCUENTA)
    assert (
        'href="/comprobantes?estado=todas&amp;page=2&amp;limit=50" rel="next"'
        in primera.text
    )
    assert primera.text.count("<tr>") == _CINCUENTA + 1

    segunda = api.get(f"/comprobantes?page=2&limit={_CINCUENTA}")
    assert mas_viejo in segunda.text
    assert mas_nuevo not in segunda.text
    assert 'href="/comprobantes?estado=todas&amp;limit=50" rel="prev"' in segunda.text


def test_el_tamano_de_pagina_conserva_la_solapa(api: ClienteListado) -> None:
    _sembrar(api.conn, _VEINTICINCO + 1)

    borradores = api.get(
        f"/comprobantes?estado={TabComprobantes.BORRADORES}&limit={_VEINTICINCO}"
    )
    assert (
        'href="/comprobantes?estado=borradores&amp;page=2&amp;limit=25" rel="next"'
        in borradores.text
    )
    assert 'href="/comprobantes?estado=autorizadas&amp;limit=25"' in borradores.text
    assert (
        f'name="{ClaveComprobantes.ESTADO}" value="{TabComprobantes.BORRADORES}"'
        in borradores.text
    )

    segunda = api.get(
        f"/comprobantes?estado={TabComprobantes.BORRADORES}&page=2&limit={_VEINTICINCO}"
    )
    assert _nombre(0) in segunda.text
    assert (
        'href="/comprobantes?estado=borradores&amp;limit=25" rel="prev"' in segunda.text
    )
    assert re.search(
        r'href="/comprobantes\?estado=borradores&amp;limit=25"\s+aria-current="page"',
        segunda.text,
    )


def test_tamano_fuera_de_diez_veinticinco_cincuenta_vuelve_a_diez(
    api: ClienteListado,
) -> None:
    _sembrar(api.conn, _POR_PAGINA + 1)
    mas_nuevo = _nombre(_POR_PAGINA)
    mas_viejo = _nombre(0)
    enorme = "9" * (sys.get_int_max_str_digits() + 1)

    for pedido in ("7", "100", "no", "0", "", enorme):
        pagina = api.get(f"/comprobantes?limit={pedido}")
        assert pagina.status_code == 200
        assert mas_nuevo in pagina.text
        assert mas_viejo not in pagina.text
        assert _opcion_elegida(pagina.text, _POR_PAGINA)
        assert not _opcion_elegida(pagina.text, _VEINTICINCO)
        assert "Página 1 de 2" in pagina.text
        assert 'href="/comprobantes?estado=todas&amp;page=2" rel="next"' in pagina.text
