"""Rutas GET de las páginas del frontend.

Viven en ``server/`` y no en ``web/`` porque las usan las dos capas: las
rutas de ``web/routes/`` las registran y la guardia de setup
(``setup_guard.py``) decide con ellas qué páginas quedan libres.
"""

from __future__ import annotations

from enum import StrEnum


class Pagina(StrEnum):
    """Rutas GET de las páginas del frontend."""

    INICIO = "/"
    FACTURAS = "/facturas"
    COMPROBANTES = "/comprobantes"
    CLIENTES = "/clientes"
    SETUP = "/setup"
    CONFIGURACION = "/configuracion"
    CONSTATACION = "/constatacion"
    DIAGNOSTICO = "/diagnostico"
    # Pedido HTMX (y el fallback sin JS) de "Buscar actualizaciones".
    ACTUALIZACION = "/diagnostico/actualizacion"
