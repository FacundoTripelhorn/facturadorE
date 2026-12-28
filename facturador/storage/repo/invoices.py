"""Acceso a datos de invoices / invoice_items, incluido el lock de submit."""

from __future__ import annotations

import datetime as dt
import sqlite3

from ...constants import InvoiceSource, InvoiceStatus
from ._common import new_id, now

INVOICE_FIELDS = (
    "emisor_id",
    "client_id",
    "cbte_tipo",
    "punto_venta",
    "fecha_cbte",
    "fecha_pago",
    "tipo_expo",
    "permiso_existente",
    "dst_cmp",
    "dst_cmp_ds",
    "cliente",
    "cuit_pais_cliente",
    "cuit_pais_cliente_ds",
    "domicilio_cliente",
    "id_impositivo",
    "moneda_id",
    "moneda_ds",
    "moneda_ctz",
    "incoterms",
    "incoterms_ds",
    "forma_pago",
    "idioma_cbte",
    "imp_total",
    "obs",
    "cuit_emisor",
    "emisor_razon_social",
    "emisor_domicilio",
    "emisor_condicion_iva",
    "emisor_iibb",
    "emisor_inicio_actividades",
    "pdf_render_version",
    "environment",
)


def create_invoice(
    conn: sqlite3.Connection, data: dict, items: list[dict]
) -> sqlite3.Row:
    invoice_id = new_id()
    ts = now()
    with conn:
        conn.execute(
            f"INSERT INTO invoices (id, {', '.join(INVOICE_FIELDS)},"
            " status, created_at, updated_at)"
            f" VALUES (?{', ?' * len(INVOICE_FIELDS)}, ?, ?, ?)",
            (
                invoice_id,
                *(data[f] for f in INVOICE_FIELDS),
                InvoiceStatus.DRAFT,
                ts,
                ts,
            ),
        )
        for item in items:
            conn.execute(
                "INSERT INTO invoice_items"
                " (id, invoice_id, pro_codigo, pro_ds, pro_qty, pro_umed,"
                "  pro_umed_ds, pro_precio_uni, pro_total_item)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id(),
                    invoice_id,
                    item["pro_codigo"],
                    item["pro_ds"],
                    item["pro_qty"],
                    item["pro_umed"],
                    item.get("pro_umed_ds", ""),
                    item["pro_precio_uni"],
                    item["pro_total_item"],
                ),
            )
    row = get_invoice(conn, invoice_id)
    if row is None:  # recién insertado: no debe pasar
        raise RuntimeError(f"Factura {invoice_id} no se pudo releer tras el INSERT")
    return row


def get_invoice(conn: sqlite3.Connection, invoice_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()


def get_invoice_items(conn: sqlite3.Connection, invoice_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY rowid",
        (invoice_id,),
    ).fetchall()


def list_invoices(
    conn: sqlite3.Connection,
    limit: int = 50,
    offset: int = 0,
    statuses: tuple[str, ...] | None = None,
) -> list[sqlite3.Row]:
    where = ""
    params: tuple = ()
    if statuses:
        where = f" WHERE status IN ({', '.join('?' * len(statuses))})"
        params = tuple(statuses)
    return conn.execute(
        f"SELECT * FROM invoices{where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()


def list_authorized_in_year(
    conn: sqlite3.Connection, environment: str, year: int
) -> list[sqlite3.Row]:
    """Autorizados del ambiente con fecha de comprobante en ``year``."""
    return conn.execute(
        "SELECT client_id, cliente, fecha_cbte, moneda_id, imp_total"
        " FROM invoices"
        " WHERE status = ? AND environment = ? AND substr(fecha_cbte, 1, 4) = ?"
        " ORDER BY fecha_cbte, created_at",
        (InvoiceStatus.AUTHORIZED, environment, f"{year:04d}"),
    ).fetchall()


def list_authorized_for_client(
    conn: sqlite3.Connection, client_id: str
) -> list[sqlite3.Row]:
    """Autorizadas del cliente, más las que no tienen ``client_id`` (las
    reconstruidas desde ARCA, que el llamador filtra por receptor); la más
    nueva primero."""
    return conn.execute(
        "SELECT * FROM invoices"
        " WHERE status = ? AND (client_id = ? OR client_id IS NULL)"
        " ORDER BY cbte_nro DESC, punto_venta DESC",
        (InvoiceStatus.AUTHORIZED, client_id),
    ).fetchall()


def authorized_years(conn: sqlite3.Connection, environment: str) -> list[int]:
    """Años con al menos un autorizado en el ambiente, del más reciente al
    más viejo."""
    rows = conn.execute(
        "SELECT DISTINCT substr(fecha_cbte, 1, 4) AS anio FROM invoices"
        " WHERE status = ? AND environment = ? ORDER BY anio DESC",
        (InvoiceStatus.AUTHORIZED, environment),
    ).fetchall()
    return [int(row["anio"]) for row in rows if row["anio"].isdigit()]


def count_invoices_by_status(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM invoices GROUP BY status"
    ).fetchall()
    return {row["status"]: row["n"] for row in rows}


# Columnas que la máquina de estados puede tocar tras la creación. Los nombres
# de columna se interpolan en el SQL, así que el allowlist es obligatorio.
UPDATABLE_INVOICE_FIELDS = frozenset(
    {
        "status",
        "arca_id",
        "cbte_nro",
        "cae",
        "cae_fch_vto",
        "raw_request",
        "raw_response",
        "last_error",
    }
)


def update_invoice(conn: sqlite3.Connection, invoice_id: str, **fields) -> None:
    unknown = set(fields) - UPDATABLE_INVOICE_FIELDS
    if unknown:
        raise ValueError(f"Columnas no actualizables: {', '.join(sorted(unknown))}")
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with conn:
        conn.execute(
            f"UPDATE invoices SET {assignments}, updated_at = ? WHERE id = ?",
            (*fields.values(), now(), invoice_id),
        )


def try_transition_to_submitting(
    conn: sqlite3.Connection, invoice_id: str, stale_seconds: int = 300
) -> bool:
    """Lock anti doble-submit (§2.3 regla 1): pasa a 'submitting' solo desde
    draft/unknown, o desde un 'submitting' viejo (proceso muerto a mitad de
    llamada). Un 'submitting' reciente => otro submit en curso, no tomar."""
    stale_cutoff = (
        dt.datetime.now(dt.UTC) - dt.timedelta(seconds=stale_seconds)
    ).isoformat()
    with conn:
        cursor = conn.execute(
            "UPDATE invoices SET status = ?, updated_at = ?"
            " WHERE id = ? AND (status IN (?, ?)"
            "   OR (status = ? AND updated_at < ?))",
            (
                InvoiceStatus.SUBMITTING,
                now(),
                invoice_id,
                InvoiceStatus.DRAFT,
                InvoiceStatus.UNKNOWN,
                InvoiceStatus.SUBMITTING,
                stale_cutoff,
            ),
        )
    return cursor.rowcount == 1


def max_authorized_cbte_nro(
    conn: sqlite3.Connection, punto_venta: int, cbte_tipo: int
) -> int:
    """Máximo cbte_nro autorizado emitido por esta app (source=wsfex).

    Los históricos importados (source=imported) no cuentan: no satisfacen el
    chequeo de DB desactualizada ni pueden hacer parecer que el perfil local
    está alineado o por delante de ARCA.
    """
    row = conn.execute(
        "SELECT MAX(cbte_nro) AS m FROM invoices"
        " WHERE punto_venta = ? AND cbte_tipo = ? AND status = ?"
        " AND source = ?",
        (
            punto_venta,
            cbte_tipo,
            InvoiceStatus.AUTHORIZED,
            InvoiceSource.WSFEX,
        ),
    ).fetchone()
    return int(row["m"] or 0)


def delete_draft(conn: sqlite3.Connection, invoice_id: str) -> bool:
    """Borra un borrador jamás enviado (status=draft, raw_request NULL).

    Los ítems se borran ANTES que la factura porque ``PRAGMA foreign_keys=ON``
    rechazaría borrar el padre primero. Ambos DELETE repiten la
    guarda de estado vía subquery, así que la operación sigue siendo
    atómica: si otro proceso ya lo transicionó, no se borra nada."""
    with conn:
        conn.execute(
            "DELETE FROM invoice_items WHERE invoice_id = ("
            "  SELECT id FROM invoices"
            "  WHERE id = ? AND status = ? AND raw_request IS NULL)",
            (invoice_id, InvoiceStatus.DRAFT),
        )
        cursor = conn.execute(
            "DELETE FROM invoices WHERE id = ? AND status = ? AND raw_request IS NULL",
            (invoice_id, InvoiceStatus.DRAFT),
        )
    return cursor.rowcount == 1


def max_arca_id(conn: sqlite3.Connection) -> int:
    """Máximo Id de FEXAuthorize reservado localmente, en cualquier estado.

    Una factura 'unknown'/'submitting' ya reservó su arca_id aunque ARCA no
    lo conozca todavía (el timeout pudo ser pre-envío): el próximo Id nuevo
    debe superar también estas reservas, no solo FEXGetLast_ID."""
    row = conn.execute("SELECT MAX(arca_id) AS m FROM invoices").fetchone()
    return int(row["m"] or 0)
