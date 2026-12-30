"""Asistente de restauración en la ventana del launcher.

Origen (S3 o un archivo), clave (recuperación o la identidad de esta PC),
confirmación si el ambiente ya tiene datos, y el resultado. Los errores
salen por la ventana de error del launcher. La clave pegada no se guarda:
la usa ``facturador.restore.new_pc`` y la descarta.
"""

from __future__ import annotations

import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..backup.seed_backup import SeedBackupError
from ..constants import ArcaEnvironment
from ..restore.new_pc import (
    AjustesS3,
    DatosS3,
    RestaurarError,
    ResultadoRestauracion,
    SemillaAbierta,
    abrir_semilla,
    aplicar_semilla,
    bajar_semilla_s3,
    leer_archivo_seed,
    perfil_con_datos,
)
from ..restore.seed_import import SeedIdentityError
from ..runtime.profile import EnvironmentProfile
from .chooser import ENVIRONMENT_OPTIONS, EnvironmentOption
from .failure_window import show_failure_window
from .restore_flow import RestoreBusy, perfil_detenido
from .theme import MARGEN
from .widgets import PUNTO, Boton, Tarjeta, ventana

BTN_CONTINUAR = "Continuar"
BTN_VOLVER = "Volver"
RESULT_OK = "ok"
RESULT_ERROR = "error"
CAMPO_BUCKET = "bucket"
CAMPO_PREFIX = "prefix"
CAMPO_REGION = "region"
CAMPO_CUIT = "cuit"
CAMPO_ACCESS = "access"
CAMPO_SECRET = "secret"
BTN_S3 = "Desde S3"
BTN_ARCHIVO = "Desde un archivo"
BTN_ELEGIR = "Elegir archivo"
BTN_IDENTIDAD = "Usar la identidad de esta PC"
TITULO = "Restaurar desde backup"


class _Volver:
    """Volver al paso anterior."""


VOLVER = _Volver()


@dataclass(frozen=True, repr=False)
class _Origen:
    ciphertext: bytes
    recipients: str
    bucket: str = ""
    prefix: str = ""
    region: str = ""

    def __repr__(self) -> str:
        return "_Origen(...)"


@dataclass(frozen=True, repr=False)
class _Clave:
    clave: str | None
    usar_identidad: bool

    def __repr__(self) -> str:
        return f"_Clave(usar_identidad={self.usar_identidad})"

    def __str__(self) -> str:
        return repr(self)


@dataclass
class Dependencias:
    """Piezas que los tests reemplazan. La clave no se loguea."""

    bajar: Callable[[DatosS3], tuple[bytes, str]]
    leer_archivo: Callable[[Path], bytes]
    abrir: Callable[..., SemillaAbierta]
    aplicar: Callable[..., ResultadoRestauracion]
    con_datos: Callable[[EnvironmentProfile], bool]
    hay_identidad: Callable[[EnvironmentProfile], bool]
    elegir_archivo: Callable[[], str | None]
    mostrar_error: Callable[[str, ArcaEnvironment], None]
    app_data_root: Path | None = None
    sincrono: bool = False


def dependencias_reales() -> Dependencias:
    from ..backup.age_identity import MachineIdentity

    def _bajar(datos: DatosS3) -> tuple[bytes, str]:
        return bajar_semilla_s3(datos)

    def _abrir(
        ciphertext: bytes,
        *,
        identity_path: Path | None = None,
        clave: str | None = None,
    ) -> SemillaAbierta:
        return abrir_semilla(ciphertext, identity_path=identity_path, clave=clave)

    def _aplicar(
        profile: EnvironmentProfile,
        abierta: SemillaAbierta,
        *,
        confirmacion: str | None,
        ajustes: AjustesS3,
    ) -> ResultadoRestauracion:
        with perfil_detenido(profile):
            return aplicar_semilla(
                profile, abierta, confirmacion=confirmacion, ajustes=ajustes
            )

    def _hay(profile: EnvironmentProfile) -> bool:
        return MachineIdentity.for_profile(profile.paths).exists()

    return Dependencias(
        bajar=_bajar,
        leer_archivo=leer_archivo_seed,
        abrir=_abrir,
        aplicar=_aplicar,
        con_datos=perfil_con_datos,
        hay_identidad=_hay,
        elegir_archivo=_dialogo_archivo,
        mostrar_error=_mostrar_error,
    )


def correr_asistente(deps: Dependencias | None = None) -> ArcaEnvironment | None:
    """None si cancela. Si no, el ambiente para abrir."""
    deps = deps or dependencias_reales()
    while True:
        ambiente = _pedir_ambiente()
        if ambiente is None:
            return None
        abierto = _flujo(deps, ambiente)
        if isinstance(abierto, ArcaEnvironment):
            return abierto
        if abierto is VOLVER:
            continue
        return None


def _flujo(
    deps: Dependencias, ambiente: ArcaEnvironment
) -> ArcaEnvironment | _Volver | None:
    while True:
        origen = _pedir_origen(deps, ambiente)
        if not isinstance(origen, _Origen):
            return origen
        profile = EnvironmentProfile.resolve(ambiente, app_data_root=deps.app_data_root)
        abierta = _pedir_clave(deps, ambiente, origen, profile)
        if abierta is VOLVER:
            continue
        if not isinstance(abierta, SemillaAbierta):
            return None
        confirmacion = _pedir_confirmacion(deps, ambiente, profile)
        if confirmacion is VOLVER:
            continue
        if not isinstance(confirmacion, str):
            return None
        try:
            resultado = _ejecutar(deps, profile, abierta, origen, confirmacion)
        except (
            RestaurarError,
            RestoreBusy,
            SeedBackupError,
            SeedIdentityError,
        ) as exc:
            deps.mostrar_error(str(exc), ambiente)
            continue
        return _mostrar_resultado(resultado)


def _titulo(ambiente: ArcaEnvironment) -> str:
    for opcion in ENVIRONMENT_OPTIONS:
        if opcion.environment is ambiente:
            return opcion.title
    return ambiente.value


def _pedir_ambiente() -> ArcaEnvironment | None:
    v = ventana()
    opciones = list(ENVIRONMENT_OPTIONS)
    indice = [0]
    resultado: list[ArcaEnvironment | None] = [None]

    def _abrir() -> None:
        resultado[0] = opciones[indice[0]].environment
        v.terminar()

    def _seleccionar(i: int) -> None:
        indice[0] = i
        for j, tarjeta in enumerate(tarjetas):
            tarjeta.seleccionar(j == i)

    v.texto(v.contenido, TITULO, tamanio=17, negrita=True).pack(
        side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(6))
    )
    v.texto(v.contenido, "Elegí el ambiente a restaurar.", tamanio=13).pack(
        side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(10))
    )
    tarjetas = _tarjetas(v, opciones, _seleccionar)
    _pie(v, BTN_CONTINUAR, _abrir, "Cancelar", v.terminar)
    _seleccionar(0)
    v.foco_inicial = tarjetas[0]
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: v.terminar())
    v.ejecutar()
    return resultado[0]


def _tarjetas(
    v: object,
    opciones: list[EnvironmentOption],
    al_click: Callable[[int], None],
) -> list[Tarjeta]:
    from .widgets import Ventana

    if not isinstance(v, Ventana):
        raise RestaurarError(TITULO)
    tarjetas: list[Tarjeta] = []
    for i, opcion in enumerate(opciones):

        def _ir(indice: int = i) -> None:
            al_click(indice)

        tarjeta = Tarjeta(
            v,
            v.contenido,
            titulo=opcion.title,
            descripcion=opcion.description,
            punto=PUNTO[opcion.environment],
            command=_ir,
        )
        tarjeta.pack(side="top", anchor="w", pady=(0, v.px(8)))
        tarjetas.append(tarjeta)
    return tarjetas


def _pedir_origen(
    deps: Dependencias, ambiente: ArcaEnvironment
) -> _Origen | _Volver | None:
    eleccion = _elegir_origen(ambiente)
    if eleccion == BTN_S3:
        return _origen_s3(deps, ambiente)
    if eleccion == BTN_ARCHIVO:
        return _origen_archivo(deps, ambiente)
    if eleccion is VOLVER:
        return VOLVER
    return None


def _elegir_origen(ambiente: ArcaEnvironment) -> str | _Volver | None:
    v = ventana()
    resultado: list[object] = [None]

    def _poner(valor: str) -> None:
        resultado[0] = valor
        v.terminar()

    _encabezado(v, ambiente, "¿De dónde sale el backup?")
    v.texto(
        v.contenido,
        "Podés bajarlo de S3 o elegir un archivo seed.age.",
        tamanio=13,
    ).pack(side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(8)))
    Boton(
        v,
        v.contenido,
        BTN_S3,
        variante="primario",
        command=lambda: _poner(BTN_S3),
    ).pack(side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(4)))
    Boton(v, v.contenido, BTN_ARCHIVO, command=lambda: _poner(BTN_ARCHIVO)).pack(
        side="top", anchor="w", padx=v.px(MARGEN)
    )
    Boton(v, v.pie, BTN_VOLVER, command=lambda: _poner_volver(resultado, v)).pack(
        side="right"
    )
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: _poner_volver(resultado, v))
    v.ejecutar()
    eleccion = resultado[0] if resultado else None
    if isinstance(eleccion, str) or eleccion is VOLVER or eleccion is None:
        return eleccion
    return None


def _poner_volver(resultado: list[object], v: object) -> None:
    from .widgets import Ventana

    resultado[0] = VOLVER
    if isinstance(v, Ventana):
        v.terminar()


def _origen_s3(
    deps: Dependencias, ambiente: ArcaEnvironment
) -> _Origen | _Volver | None:
    while True:
        datos = _form_s3(ambiente)
        if not isinstance(datos, DatosS3):
            return datos
        try:
            ciphertext, recipients = deps.bajar(datos)
        except RestaurarError as exc:
            deps.mostrar_error(str(exc), ambiente)
            continue
        return _Origen(
            ciphertext=ciphertext,
            recipients=recipients,
            bucket=datos.bucket.strip(),
            prefix=datos.prefix.strip(),
            region=datos.region.strip(),
        )


def _form_s3(ambiente: ArcaEnvironment) -> DatosS3 | _Volver | None:
    v = ventana()
    resultado: list[object] = [None]
    _encabezado(v, ambiente, "Backup en S3")
    campos = {
        CAMPO_BUCKET: _campo(v, "Bucket"),
        CAMPO_PREFIX: _campo(v, "Prefijo"),
        CAMPO_REGION: _campo(v, "Región"),
        CAMPO_CUIT: _campo(v, "CUIT"),
        CAMPO_ACCESS: _campo(v, "Access key"),
        CAMPO_SECRET: _campo(v, "Secret", secreto=True),
    }

    def _continuar() -> None:
        resultado[0] = DatosS3(
            bucket=campos[CAMPO_BUCKET].get(),
            prefix=campos[CAMPO_PREFIX].get(),
            region=campos[CAMPO_REGION].get(),
            cuit=campos[CAMPO_CUIT].get(),
            environment=ambiente,
            access_key_id=campos[CAMPO_ACCESS].get(),
            secret=campos[CAMPO_SECRET].get(),
        )
        v.terminar()

    _pie(v, BTN_CONTINUAR, _continuar, BTN_VOLVER, lambda: _volver(resultado, v))
    v.foco_inicial = campos[CAMPO_BUCKET]
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: _volver(resultado, v))
    v.ejecutar()
    datos = resultado[0] if resultado else None
    if isinstance(datos, DatosS3) or datos is VOLVER or datos is None:
        return datos
    return None


def _origen_archivo(
    deps: Dependencias, ambiente: ArcaEnvironment
) -> _Origen | _Volver | None:
    while True:
        ruta = _form_archivo(ambiente, deps.elegir_archivo)
        if not isinstance(ruta, str):
            return ruta
        try:
            ciphertext = deps.leer_archivo(Path(ruta))
        except RestaurarError as exc:
            deps.mostrar_error(str(exc), ambiente)
            continue
        return _Origen(ciphertext=ciphertext, recipients="")


def _form_archivo(
    ambiente: ArcaEnvironment, elegir: Callable[[], str | None]
) -> str | _Volver | None:
    v = ventana()
    resultado: list[object] = [None]
    elegido = [""]
    _encabezado(v, ambiente, "Archivo de backup")
    nombre = v.texto(v.contenido, "Todavía no elegiste un archivo.", tamanio=13)
    nombre.pack(side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(8)))

    def _elegir() -> None:
        ruta = elegir()
        if ruta:
            elegido[0] = ruta
            nombre.configure(text=Path(ruta).name)

    def _continuar() -> None:
        if not elegido[0]:
            return
        resultado[0] = elegido[0]
        v.terminar()

    Boton(v, v.contenido, BTN_ELEGIR, command=_elegir).pack(
        side="top", anchor="w", padx=v.px(MARGEN)
    )
    _pie(v, BTN_CONTINUAR, _continuar, BTN_VOLVER, lambda: _volver(resultado, v))
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: _volver(resultado, v))
    v.ejecutar()
    ruta = resultado[0] if resultado else None
    if isinstance(ruta, str) or ruta is VOLVER or ruta is None:
        return ruta
    return None


def _pedir_clave(
    deps: Dependencias,
    ambiente: ArcaEnvironment,
    origen: _Origen,
    profile: EnvironmentProfile,
) -> SemillaAbierta | _Volver | None:
    while True:
        eleccion = _form_clave(ambiente, deps.hay_identidad(profile))
        if not isinstance(eleccion, _Clave):
            return eleccion
        try:
            return _abrir_con(deps, origen, profile, eleccion)
        except (RestaurarError, SeedBackupError, SeedIdentityError) as exc:
            deps.mostrar_error(str(exc), ambiente)


def _abrir_con(
    deps: Dependencias,
    origen: _Origen,
    profile: EnvironmentProfile,
    eleccion: _Clave,
) -> SemillaAbierta:
    from ..backup.age_identity import MachineIdentity

    if eleccion.usar_identidad:
        path = MachineIdentity.for_profile(profile.paths).path
        return deps.abrir(origen.ciphertext, identity_path=path, clave=None)
    return deps.abrir(origen.ciphertext, identity_path=None, clave=eleccion.clave)


def _form_clave(
    ambiente: ArcaEnvironment, hay_identidad: bool
) -> _Clave | _Volver | None:
    v = ventana()
    resultado: list[object] = [None]
    _encabezado(v, ambiente, "Clave del backup")
    v.texto(
        v.contenido,
        "Pegá la clave de recuperación. Se usa solo para abrir el backup "
        "y no se guarda.",
        tamanio=13,
    ).pack(side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(8)))
    clave = _campo(v, "Clave de recuperación", secreto=True)
    if hay_identidad:
        Boton(
            v,
            v.contenido,
            BTN_IDENTIDAD,
            variante="enlace",
            command=lambda: _usar_identidad(resultado, v),
        ).pack(side="top", anchor="w")

    def _continuar() -> None:
        resultado[0] = _Clave(clave=clave.get(), usar_identidad=False)
        v.terminar()

    _pie(v, BTN_CONTINUAR, _continuar, BTN_VOLVER, lambda: _volver(resultado, v))
    v.foco_inicial = clave
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: _volver(resultado, v))
    v.ejecutar()
    eleccion = resultado[0] if resultado else None
    if isinstance(eleccion, _Clave) or eleccion is VOLVER or eleccion is None:
        return eleccion
    return None


def _usar_identidad(resultado: list[object], v: object) -> None:
    from .widgets import Ventana

    resultado[0] = _Clave(clave=None, usar_identidad=True)
    if isinstance(v, Ventana):
        v.terminar()


def _pedir_confirmacion(
    deps: Dependencias, ambiente: ArcaEnvironment, profile: EnvironmentProfile
) -> str | _Volver | None:
    if not deps.con_datos(profile):
        return ""
    return _form_confirmacion(ambiente)


def _form_confirmacion(ambiente: ArcaEnvironment) -> str | _Volver | None:
    v = ventana()
    nombre = _titulo(ambiente)
    resultado: list[object] = [None]
    _encabezado(v, ambiente, "Este ambiente ya tiene datos")
    v.texto(
        v.contenido,
        f"Se reemplazan los emisores, los clientes, el CUIT y los ajustes "
        f"de {nombre}. El registro se vuelve a armar desde ARCA cuando "
        f"cargues el certificado. Antes se guarda una copia del perfil.",
        tamanio=13,
    ).pack(side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(8)))
    escrito = _campo(v, f"Escribí {nombre} para continuar")

    def _continuar() -> None:
        resultado[0] = escrito.get()
        v.terminar()

    _pie(v, BTN_CONTINUAR, _continuar, BTN_VOLVER, lambda: _volver(resultado, v))
    v.foco_inicial = escrito
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: _volver(resultado, v))
    v.ejecutar()
    texto = resultado[0] if resultado else None
    if isinstance(texto, str) or texto is VOLVER or texto is None:
        return texto
    return None


def _ejecutar(
    deps: Dependencias,
    profile: EnvironmentProfile,
    abierta: SemillaAbierta,
    origen: _Origen,
    confirmacion: str | _Volver | None,
) -> ResultadoRestauracion:
    texto = confirmacion if isinstance(confirmacion, str) else None
    ajustes = AjustesS3(
        bucket=origen.bucket,
        prefix=origen.prefix,
        region=origen.region,
        recipients=origen.recipients,
    )

    def _trabajo() -> ResultadoRestauracion:
        return deps.aplicar(profile, abierta, confirmacion=texto, ajustes=ajustes)

    if deps.sincrono:
        return _trabajo()
    return _con_progreso(profile.environment, _trabajo)


def _con_progreso(
    ambiente: ArcaEnvironment, trabajo: Callable[[], ResultadoRestauracion]
) -> ResultadoRestauracion:
    v = ventana()
    hecho = threading.Event()
    caja: dict[str, ResultadoRestauracion | BaseException] = {}
    _encabezado(v, ambiente, f"Restaurando {_titulo(ambiente)}…")
    v.texto(v.contenido, "Esto puede tardar un momento.", tamanio=13).pack(
        side="top", anchor="w", padx=v.px(MARGEN)
    )

    def _run() -> None:
        try:
            caja[RESULT_OK] = trabajo()
        except BaseException as exc:
            caja[RESULT_ERROR] = exc
        finally:
            hecho.set()

    def _vigilar() -> None:
        if hecho.is_set():
            v.terminar()
            return
        v.despues(50, _vigilar)

    threading.Thread(target=_run, name="restaurar", daemon=True).start()
    v.al_cerrar(lambda: None)
    v.despues(50, _vigilar)
    v.ejecutar()
    error = caja.get(RESULT_ERROR)
    if isinstance(error, BaseException):
        raise error
    ok = caja.get(RESULT_OK)
    if not isinstance(ok, ResultadoRestauracion):
        raise RestaurarError("No se pudo restaurar el backup.")
    return ok


def _mostrar_resultado(resultado: ResultadoRestauracion) -> ArcaEnvironment | None:
    v = ventana()
    nombre = _titulo(resultado.ambiente)
    elegido: list[ArcaEnvironment | None] = [None]
    _encabezado(v, resultado.ambiente, "Backup restaurado")
    pvs = ", ".join(str(pv) for pv in resultado.puntos_venta) or "—"
    for linea in (
        f"CUIT {resultado.cuit}",
        f"Emisor {resultado.emisor}",
        f"Puntos de venta {pvs}",
        "Falta cargar el certificado de esta PC.",
    ):
        v.texto(v.contenido, linea, tamanio=13).pack(
            side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(4))
        )

    def _abrir() -> None:
        elegido[0] = resultado.ambiente
        v.terminar()

    _pie(v, f"Abrir {nombre}", _abrir, "Cerrar", v.terminar)
    v.al_cerrar(v.terminar)
    v.tecla("<Escape>", lambda _e: v.terminar())
    v.ejecutar()
    return elegido[0]


def _encabezado(v: object, ambiente: ArcaEnvironment, titulo: str) -> None:
    from .widgets import Ventana, pildora

    if not isinstance(v, Ventana):
        return
    pildora(v, v.contenido, ambiente, _titulo(ambiente)).pack(
        side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(8))
    )
    v.texto(v.contenido, titulo, tamanio=17, negrita=True).pack(
        side="top", anchor="w", padx=v.px(MARGEN), pady=(0, v.px(8))
    )


def _campo(v: object, etiqueta: str, *, secreto: bool = False) -> tk.Entry:
    from .widgets import Ventana

    if not isinstance(v, Ventana):
        raise RestaurarError(TITULO)
    v.texto(v.contenido, etiqueta, tamanio=12, token="tinta-suave").pack(
        side="top", anchor="w", padx=v.px(MARGEN), pady=(v.px(4), 0)
    )
    entry = tk.Entry(
        v.contenido,
        bg=v.color("superficie"),
        fg=v.color("tinta"),
        insertbackground=v.color("tinta"),
        relief="flat",
        font=v.fuente(13),
        highlightthickness=1,
        highlightbackground=v.color("borde"),
        highlightcolor=v.color("acento"),
    )
    if secreto:
        entry.configure(show="•")
    entry.pack(
        side="top",
        fill="x",
        padx=v.px(MARGEN),
        pady=(v.px(2), v.px(4)),
        ipady=4,
    )
    return entry


def _pie(
    v: object,
    primario: str,
    al_primario: Callable[[], None],
    secundario: str,
    al_secundario: Callable[[], None],
) -> None:
    from .widgets import Ventana

    if not isinstance(v, Ventana):
        return
    Boton(v, v.pie, primario, variante="primario", command=al_primario).pack(
        side="right"
    )
    Boton(v, v.pie, secundario, command=al_secundario).pack(
        side="right", padx=(0, v.px(8))
    )


def _volver(resultado: list[object], v: object) -> None:
    from .widgets import Ventana

    resultado.clear()
    resultado.append(VOLVER)
    if isinstance(v, Ventana):
        v.terminar()


def _dialogo_archivo() -> str | None:
    from tkinter import filedialog

    ruta = filedialog.askopenfilename(
        title="Elegir backup",
        filetypes=[("Backup cifrado", "*.age"), ("Todos los archivos", "*.*")],
    )
    return str(ruta) if ruta else None


def _mostrar_error(mensaje: str, ambiente: ArcaEnvironment) -> None:
    show_failure_window(mensaje, environment=ambiente, can_choose=False)
