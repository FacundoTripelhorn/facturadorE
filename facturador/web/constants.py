"""Valores fijos de la UI web: rutas de las páginas y acciones, clases de
badge, estados que muestra la pantalla de backups y claves de los
avisos/errores que viajan en la URL.

Los StrEnum: cada miembro ES su texto, así que entra igual en un
f-string de URL, en una plantilla o como clave de un dict que después se
consulta con el string que llega en el query param. Los tamaños de
página del listado son IntEnum: el valor ES el número.
"""

from __future__ import annotations

from enum import Enum, IntEnum, StrEnum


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


# Header que HTMX manda en el pedido del botón. Sin él, la misma ruta
# responde la página entera.
HEADER_HTMX = "hx-request"
HTMX_REQUEST = "true"


# Sufijo de la página de revisión de un borrador: /facturas/<id>/revisar.
REVISAR = "/revisar"


class Accion(StrEnum):
    """Rutas POST ``/ui/…`` que se nombran en más de un lugar (handler,
    plantilla o página de recuperación del rechazo CSRF)."""

    PREFIJO = "/ui/"
    FACTURAS = "/ui/facturas"
    CLIENTES = "/ui/clientes"
    EMISORES = "/ui/emisores"
    SETUP = "/ui/setup/"
    CONFIGURACION = "/ui/configuracion/"
    CAMBIAR_AMBIENTE = "/ui/cambiar-ambiente"
    CATCH_UP = "/ui/registry/catch-up"
    CREDENCIALES_AWS = "/ui/configuracion/backup/credenciales"
    QUITAR_CREDENCIALES_AWS = "/ui/configuracion/backup/credenciales/quitar"
    PROBAR_CONEXION_S3 = "/ui/configuracion/backup/probar"
    CREAR_CLAVE_RECUPERACION = "/ui/configuracion/backup/recuperacion"
    CERRAR_CLAVE_RECUPERACION = "/ui/configuracion/backup/recuperacion/cerrar"


class Badge(StrEnum):
    """Clase CSS de un ``.badge`` (ver ``static/app.css``)."""

    OK = "ok"
    ERROR = "error"
    AVISO = "aviso"
    NEUTRO = "neutro"


class EstadoBackupUI(Enum):
    """Cómo se muestra el estado del backup: badge y título."""

    AL_DIA = (Badge.OK, "Al día")
    ERROR = (Badge.ERROR, "Error")
    PENDIENTE = (Badge.AVISO, "Pendiente")
    SIN_BACKUP = (Badge.NEUTRO, "Sin backup")

    def __init__(self, badge: Badge, titulo: str) -> None:
        self.badge = badge
        self.titulo = titulo


class AvisoConfiguracion(StrEnum):
    """``/configuracion?aviso=<clave>`` después de una acción que salió bien."""

    GUARDADO = "guardado"
    BACKUP = "backup"
    ACTIVADO = "activado"
    IDENTIDAD = "identidad"
    MAQUINA = "maquina"
    MAQUINA_QUITADA = "maquina_quitada"
    BACKUP_HECHO = "backup_hecho"
    CREDENCIALES = "credenciales"
    CREDENCIALES_QUITADAS = "credenciales_quitadas"
    CONEXION = "conexion"


class AvisoInicio(StrEnum):
    """``/?aviso=<clave>``."""

    DESCARTADO = "descartado"


class AvisoRegistro(StrEnum):
    """``?aviso=<clave>`` en ``/comprobantes`` y en la revisión, después del
    catch-up desde ARCA."""

    CATCHUP = "catchup"


class ErrorConfiguracion(StrEnum):
    """``/configuracion?error=<clave>`` cuando la acción falló después del
    redirect (el detalle queda en el log, no en la URL)."""

    BACKUP = "backup"
    CONEXION_CREDENCIALES = "conexion_credenciales"
    CONEXION_DENEGADO = "conexion_denegado"
    CONEXION_BUCKET = "conexion_bucket"
    CONEXION_REGION = "conexion_region"
    CONEXION_RED = "conexion_red"
    CONEXION = "conexion"


class TabConfiguracion(StrEnum):
    """Solapas de ``/configuracion`` (``?tab=<valor>``)."""

    EMISORES = "emisores"
    BACKUP = "backup"
    MAQUINAS = "maquinas"
    S3 = "s3"

    @classmethod
    def desde_query(cls, valor: str) -> TabConfiguracion:
        """La solapa pedida; una ausente o desconocida (link viejo o armado a
        mano) es EMISORES. El valor de la URL nunca llega a un redirect sin
        pasar por acá."""
        try:
            return cls(valor)
        except ValueError:
            return cls.EMISORES


TITULOS_TAB_CONFIGURACION: dict[TabConfiguracion, str] = {
    TabConfiguracion.EMISORES: "Emisores",
    TabConfiguracion.BACKUP: "Backup",
    TabConfiguracion.MAQUINAS: "Máquinas con acceso",
    TabConfiguracion.S3: "S3",
}


class ClaveConfiguracion(StrEnum):
    """Claves del query string de ``/configuracion``."""

    TAB = "tab"
    EDIT = "edit"
    AVISO = "aviso"
    ERROR = "error"
    REEMPLAZAR = "reemplazar"


# ``?reemplazar=`` abre el formulario de credenciales. El template y la ruta
# comparten este valor.
REEMPLAZAR_CREDENCIALES = "1"

# El tilde «La guardé en un lugar seguro» envía este valor. La plantilla y
# cerrar_clave_recuperacion lo comparten. No reusa el "1" de
# REEMPLAZAR_CREDENCIALES: cada valor tiene un solo nombre.
CONFIRMACION_CLAVE_RECUPERACION = "confirmacion_clave_recuperacion"

# Id (y fragmento de URL) de la tarjeta de la solapa Backup.
ANCLA_BACKUPS = "backups"

# Guía de la app instalada, desde Configuración → Backup.
GUIA_BACKUPS_URL = (
    "https://github.com/FacundoTripelhorn/facturadorE/blob/master/docs/backups-y-pcs.md"
)


class TabComprobantes(StrEnum):
    """Solapas de ``/comprobantes`` (``?estado=<valor>``)."""

    TODAS = "todas"
    BORRADORES = "borradores"
    AUTORIZADAS = "autorizadas"
    ATENCION = "atencion"

    @classmethod
    def desde_query(cls, valor: str) -> TabComprobantes:
        """La solapa pedida; una desconocida (link viejo o tipeado) es TODAS."""
        try:
            return cls(valor)
        except ValueError:
            return cls.TODAS


class TamanoPaginaComprobantes(IntEnum):
    """Tamaños de página del listado HTML de ``/comprobantes``.

    ``GET /invoices`` tiene su propio ``limit`` (lo elige el cliente). Acá
    solo valen estos tres; cualquier otro valor vuelve a ``DIEZ``.
    """

    DIEZ = 10
    VEINTICINCO = 25
    CINCUENTA = 50


# Tamaño cuando el query no pide uno, o pide uno que no está en el enum.
TAMANO_PAGINA_COMPROBANTES = TamanoPaginaComprobantes.DIEZ


class ClaveComprobantes(StrEnum):
    """Claves del query string de ``/comprobantes`` que arma el listado."""

    ESTADO = "estado"
    PAGINA = "page"
    LIMITE = "limit"


class AvisoSetup(StrEnum):
    """``/setup?aviso=<valor>``: qué paso del onboarding se acaba de completar."""

    INSTALADO = "instalado"
    EMISOR = "emisor"
    PUNTO_VENTA = "punto_venta"
    LISTO = "listo"
    REGISTRO = "registro"

    @classmethod
    def desde_query(cls, valor: str) -> AvisoSetup | None:
        """El aviso pedido, o None. Un texto cualquiera en la URL no se
        muestra: un link armado no puede poner mensajes en la app."""
        try:
            return cls(valor)
        except ValueError:
            return None
