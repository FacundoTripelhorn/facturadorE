"""Configuración → Backup, Máquinas con acceso y S3: identidad de esta
máquina, máquinas con acceso, bucket S3 y backup a demanda. Cada acción
vuelve a la solapa donde está su formulario."""

from __future__ import annotations

from http import HTTPStatus

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from ...backup.machines import nombre_del_equipo
from ...backup.s3 import (
    BackupS3Error,
    guardar_credenciales_aws,
    probar_conexion_s3,
    quitar_credenciales_aws,
)
from ...backup.s3_seed import CodigoConexion, ErrorConexionS3
from ...backup.seed_backup_sync import SeedBackupStatus
from ...invoicing.schemas import (
    BackupSettingsIn,
    CredencialesAwsIn,
)
from ...invoicing.service import (
    ServiceError,
)
from ...server.deps import ServiceDep
from ...storage.emisor_settings import BACKUP_PREFIX_DEFAULT
from ..view_constants import (
    CONFIRMACION_CLAVE_RECUPERACION,
    Accion,
    AvisoConfiguracion,
    ErrorConfiguracion,
    TabConfiguracion,
)
from .configuracion import (
    _contexto_backups,
    _pagina_configuracion,
    url_configuracion,
)

router = APIRouter()


def _mensaje_validacion(exc: ValidationError) -> str:
    """Solo ``msg``. El input (y el secret) no entra al texto."""
    partes: list[str] = []
    for error in exc.errors():
        msg = str(error["msg"])
        prefijo = "Value error, "
        if msg.startswith(prefijo):
            msg = msg[len(prefijo) :]
        partes.append(msg)
    return "; ".join(partes)


_ERROR_CONEXION: dict[CodigoConexion, ErrorConfiguracion] = {
    CodigoConexion.CREDENCIALES: ErrorConfiguracion.CONEXION_CREDENCIALES,
    CodigoConexion.DENEGADO: ErrorConfiguracion.CONEXION_DENEGADO,
    CodigoConexion.BUCKET: ErrorConfiguracion.CONEXION_BUCKET,
    CodigoConexion.REGION: ErrorConfiguracion.CONEXION_REGION,
    CodigoConexion.CONEXION: ErrorConfiguracion.CONEXION_RED,
    CodigoConexion.OTRO: ErrorConfiguracion.CONEXION,
}


@router.post("/ui/configuracion/backup", response_class=HTMLResponse)
def guardar_backup(
    request: Request,
    service: ServiceDep,
    backup_s3_bucket: str = Form(""),
    backup_s3_prefix: str = Form(BACKUP_PREFIX_DEFAULT),
    backup_s3_region: str = Form(""),
):
    try:
        payload = BackupSettingsIn(
            backup_s3_bucket=backup_s3_bucket,
            backup_s3_prefix=backup_s3_prefix,
            backup_s3_region=backup_s3_region,
        )
    except ValidationError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=f"Datos inválidos: {_mensaje_validacion(exc)}",
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.S3,
        )
    service.update_backup_settings(payload)
    return RedirectResponse(
        url_configuracion(TabConfiguracion.S3, aviso=AvisoConfiguracion.BACKUP),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post(Accion.CREDENCIALES_AWS, response_class=HTMLResponse)
def guardar_credenciales(
    request: Request,
    service: ServiceDep,
    aws_access_key_id: str = Form(""),
    aws_secret_access_key: str = Form(""),
):
    try:
        payload = CredencialesAwsIn(
            aws_access_key_id=aws_access_key_id,
            aws_secret_access_key=aws_secret_access_key,
        )
    except ValidationError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=f"Datos inválidos: {_mensaje_validacion(exc)}",
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.S3,
            reemplazar=True,
        )
    try:
        guardar_credenciales_aws(
            payload.aws_access_key_id, payload.aws_secret_access_key
        )
    except BackupS3Error as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.S3,
            reemplazar=True,
        )
    return RedirectResponse(
        url_configuracion(TabConfiguracion.S3, aviso=AvisoConfiguracion.CREDENCIALES),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post(Accion.QUITAR_CREDENCIALES_AWS, response_class=HTMLResponse)
def quitar_credenciales_de_aws(request: Request, service: ServiceDep):
    try:
        quitar_credenciales_aws()
    except BackupS3Error as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.S3,
        )
    return RedirectResponse(
        url_configuracion(
            TabConfiguracion.S3, aviso=AvisoConfiguracion.CREDENCIALES_QUITADAS
        ),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post(Accion.PROBAR_CONEXION_S3, response_class=HTMLResponse)
def probar_conexion_desde_la_ui(request: Request, service: ServiceDep):
    try:
        probar_conexion_s3(service.conn, service.config.env)
    except ErrorConexionS3 as exc:
        return RedirectResponse(
            url_configuracion(
                TabConfiguracion.S3,
                error=_ERROR_CONEXION.get(exc.codigo, ErrorConfiguracion.CONEXION),
            ),
            status_code=HTTPStatus.SEE_OTHER,
        )
    except BackupS3Error as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.S3,
        )
    return RedirectResponse(
        url_configuracion(TabConfiguracion.S3, aviso=AvisoConfiguracion.CONEXION),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post("/ui/configuracion/backup/identidad", response_class=HTMLResponse)
def crear_identidad_maquina(request: Request, service: ServiceDep):
    try:
        service.create_machine_identity()
    except ServiceError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.BACKUP,
        )
    return RedirectResponse(
        url_configuracion(
            TabConfiguracion.BACKUP, aviso=AvisoConfiguracion.IDENTIDAD, ancla=True
        ),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post("/ui/configuracion/backup/esta-maquina", response_class=HTMLResponse)
def agregar_esta_maquina(request: Request, service: ServiceDep):
    try:
        service.add_this_machine(nombre_del_equipo())
    except ServiceError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.BACKUP,
        )
    return RedirectResponse(
        url_configuracion(
            TabConfiguracion.BACKUP, aviso=AvisoConfiguracion.MAQUINA, ancla=True
        ),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post("/ui/configuracion/backup/maquinas", response_class=HTMLResponse)
def agregar_maquina(
    request: Request,
    service: ServiceDep,
    nombre: str = Form(""),
    clave: str = Form(""),
):
    try:
        service.add_backup_machine(nombre, clave)
    except ServiceError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            backup=_contexto_backups(service, form_nombre=nombre, form_clave=clave),
            tab=TabConfiguracion.MAQUINAS,
        )
    return RedirectResponse(
        url_configuracion(TabConfiguracion.MAQUINAS, aviso=AvisoConfiguracion.MAQUINA),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post(
    Accion.CREAR_CLAVE_RECUPERACION,
    response_class=HTMLResponse,
    # La anotación es HTML o redirect; FastAPI no arma un modelo de eso.
    response_model=None,
)
def crear_clave_recuperacion(
    request: Request,
    service: ServiceDep,
    reemplazar: str = Form(""),
) -> HTMLResponse | RedirectResponse:
    """Genera la clave y la muestra en esta respuesta. No redirige: la
    privada no puede ir en la URL ni quedar guardada para un GET posterior."""
    try:
        if reemplazar:
            privada = service.replace_recovery_key()
        else:
            privada = service.create_recovery_key()
    except ServiceError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.MAQUINAS,
        )
    backup = _contexto_backups(service)
    backup["clave_privada"] = privada
    backup["reemplazo"] = bool(reemplazar)
    return _pagina_configuracion(
        request, service, backup=backup, tab=TabConfiguracion.MAQUINAS
    )


@router.post(
    Accion.CERRAR_CLAVE_RECUPERACION,
    response_class=HTMLResponse,
    response_model=None,
)
def cerrar_clave_recuperacion(
    request: Request,
    service: ServiceDep,
    guarde: str = Form(""),
) -> HTMLResponse | RedirectResponse:
    """Cierra la pantalla de la privada. La clave ya no está en el server."""
    if guarde != CONFIRMACION_CLAVE_RECUPERACION:
        return _pagina_configuracion(
            request,
            service,
            error=(
                "Para cerrar, confirmá que guardaste la clave de recuperación "
                "en un lugar seguro. Si no la copiaste, generá una nueva: "
                "la anterior no se puede volver a mostrar."
            ),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.MAQUINAS,
        )
    return RedirectResponse(
        url_configuracion(TabConfiguracion.MAQUINAS),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post("/ui/configuracion/backup/maquinas/quitar", response_class=HTMLResponse)
def quitar_maquina(request: Request, service: ServiceDep, clave: str = Form("")):
    try:
        service.remove_backup_machine(clave)
    except ServiceError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            tab=TabConfiguracion.MAQUINAS,
        )
    return RedirectResponse(
        url_configuracion(
            TabConfiguracion.MAQUINAS, aviso=AvisoConfiguracion.MAQUINA_QUITADA
        ),
        status_code=HTTPStatus.SEE_OTHER,
    )


@router.post("/ui/configuracion/backup/ahora", response_class=HTMLResponse)
def hacer_backup_ahora(request: Request, service: ServiceDep):
    """Lo mismo que ``POST /backup/seed``: corre el backup ya (con S3 si hay
    bucket) y vuelve a Configuración con el resultado."""
    try:
        estado = service.run_seed_backup_now()
    except ServiceError as exc:
        return _pagina_configuracion(
            request,
            service,
            error=str(exc),
            status_code=HTTPStatus.CONFLICT,
            tab=TabConfiguracion.BACKUP,
        )
    if estado.status is SeedBackupStatus.OK:
        return RedirectResponse(
            url_configuracion(
                TabConfiguracion.BACKUP,
                aviso=AvisoConfiguracion.BACKUP_HECHO,
                ancla=True,
            ),
            status_code=HTTPStatus.SEE_OTHER,
        )
    return RedirectResponse(
        url_configuracion(
            TabConfiguracion.BACKUP, error=ErrorConfiguracion.BACKUP, ancla=True
        ),
        status_code=HTTPStatus.SEE_OTHER,
    )
