"""Acciones de Configuración → Backups sobre la lista de máquinas.

Lee ``recipients.txt``, lo edita y lo escribe con
``replace_seed_recipients`` (un solo backup por cambio). La clave de
recuperación se genera en memoria: de este módulo sale solo la privada,
para mostrarla una vez. No se loguea ni se guarda.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Protocol

from .age_identity import (
    AgeIdentityError,
    ClaveRecuperacion,
    MachineIdentity,
    generar_clave_recuperacion,
)
from .backup_machines import (
    Maquina,
    MaquinasError,
    agregar_maquina,
    clave_de_recuperacion,
    listar_maquinas,
    poner_clave_recuperacion,
    quitar_maquina,
)
from .runtime.config import Config
from .seed_backup import SeedBackupError, recipients_path
from .seed_backup_sync import SeedBackupState

# Leer, editar y escribir sin que otro request de esta misma app se meta
# en el medio. Entre máquinas rige la regla de un solo escritor.
_LOCK = threading.Lock()

_YA_HAY = (
    "Ya hay una clave de recuperación. Si no llegaste a copiar la privada, "
    "generá una nueva: la anterior no se puede volver a mostrar."
)
_TODAVIA_NO = "Todavía no hay clave de recuperación."
_SIN_IDENTIDAD = "Esta máquina todavía no tiene identidad."
_NO_SE_PUDO_LEER = "No se pudo leer la lista de máquinas con acceso."


class AccesoError(Exception):
    """Alta, baja o clave de recuperación inválida. El mensaje es para la UI
    y nunca incluye una clave privada."""


class ConRecipients(Protocol):
    config: Config
    machine_identity: MachineIdentity

    def replace_seed_recipients(self, text: str) -> SeedBackupState: ...


def clave_publica(service: ConRecipients) -> str | None:
    try:
        return service.machine_identity.public_key()
    except AgeIdentityError as exc:
        raise AccesoError(str(exc)) from exc


def crear_identidad(service: ConRecipients) -> str:
    try:
        return service.machine_identity.create()
    except AgeIdentityError as exc:
        raise AccesoError(str(exc)) from exc


def _leer(service: ConRecipients) -> str:
    try:
        return recipients_path(service.config.paths).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise AccesoError(_NO_SE_PUDO_LEER) from exc


def listar(service: ConRecipients) -> list[Maquina]:
    try:
        return listar_maquinas(_leer(service))
    except SeedBackupError as exc:
        raise AccesoError(str(exc)) from exc


def _editar(service: ConRecipients, edit: Callable[[str], str]) -> SeedBackupState:
    with _LOCK:
        try:
            nuevo = edit(_leer(service))
        except (MaquinasError, SeedBackupError) as exc:
            raise AccesoError(str(exc)) from exc
        return service.replace_seed_recipients(nuevo)


def agregar(service: ConRecipients, nombre: str, clave: str) -> SeedBackupState:
    return _editar(
        service, lambda texto: agregar_maquina(texto, nombre=nombre, clave=clave)
    )


def agregar_esta(service: ConRecipients, nombre: str) -> SeedBackupState:
    clave = clave_publica(service)
    if clave is None:
        raise AccesoError(_SIN_IDENTIDAD)
    return agregar(service, nombre, clave)


def quitar(service: ConRecipients, clave: str) -> SeedBackupState:
    return _editar(service, lambda texto: quitar_maquina(texto, clave=clave))


def _nueva() -> ClaveRecuperacion:
    try:
        return generar_clave_recuperacion()
    except AgeIdentityError as exc:
        raise AccesoError(str(exc)) from exc


def _actual(texto: str) -> str | None:
    try:
        return clave_de_recuperacion(texto)
    except SeedBackupError as exc:
        raise AccesoError(str(exc)) from exc


def _guardar_recuperacion(service: ConRecipients, *, reemplazar: bool) -> str:
    """Genera, escribe solo la pública y devuelve la privada."""
    with _LOCK:
        texto = _leer(service)
        actual = _actual(texto)
        if reemplazar:
            if actual is None:
                raise AccesoError(_TODAVIA_NO)
            anterior: str | None = actual
        else:
            if actual is not None:
                raise AccesoError(_YA_HAY)
            anterior = None
        clave = _nueva()
        try:
            nuevo = poner_clave_recuperacion(
                texto, clave=clave.publica, anterior=anterior
            )
        except MaquinasError as exc:
            raise AccesoError(str(exc)) from exc
        service.replace_seed_recipients(nuevo)
        return clave.privada


def crear_recuperacion(service: ConRecipients) -> str:
    return _guardar_recuperacion(service, reemplazar=False)


def reemplazar_recuperacion(service: ConRecipients) -> str:
    return _guardar_recuperacion(service, reemplazar=True)
