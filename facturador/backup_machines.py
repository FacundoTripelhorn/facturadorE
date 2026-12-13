"""Máquinas con acceso al backup: lectura y edición de ``recipients.txt``.

Cada máquina es una clave pública ``age1…``; su nombre es la línea
``# nombre`` que está justo arriba de la clave (si no hay, "Sin nombre").
La clave de recuperación usa el nombre reservado ``Recuperación``: no es
una PC, y en la lista se muestra aparte. Agregar y quitar devuelven el
texto nuevo con el resto del archivo tal cual (comentarios incluidos);
quien llama lo escribe con ``SeedBackupCoordinator.replace_recipients``,
que dispara un solo backup.

La lista local es la que manda: el upload pisa la de S3 con esta.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass

from .age_identity import is_public_key
from .seed_backup import parse_recipients

NOMBRE_MAX = 80
# Comentario de la línea de arriba de la pública. Reservado: no es una PC.
NOMBRE_RECUPERACION = "Recuperación"


class MaquinasError(ValueError):
    """Alta o baja inválida; el mensaje es para mostrar al usuario."""


@dataclass(frozen=True)
class Maquina:
    clave: str
    nombre: str | None

    @property
    def clave_corta(self) -> str:
        return f"{self.clave[:12]}…{self.clave[-6:]}"

    @property
    def es_recuperacion(self) -> bool:
        return self.nombre == NOMBRE_RECUPERACION


def _clave_de_linea(linea: str) -> str | None:
    """La clave de una línea de recipients (sin comentario al final)."""
    texto = linea.strip()
    if not texto or texto.startswith("#"):
        return None
    return texto.split("#", 1)[0].strip() or None


def _nombre_de_comentario(linea: str) -> str | None:
    texto = linea.strip()
    if not texto.startswith("#"):
        return None
    return limpiar_nombre(texto.lstrip("#")) or None


def limpiar_nombre(nombre: str) -> str:
    """Una sola línea, sin espacios de más, con tope de largo."""
    return " ".join(nombre.split())[:NOMBRE_MAX]


def nombre_del_equipo() -> str:
    return limpiar_nombre(platform.node())


def listar_maquinas(texto: str) -> list[Maquina]:
    """Las claves del archivo, en orden y sin repetir, con su nombre.

    Valida igual que el backup (``parse_recipients``): un archivo que el
    backup no puede usar levanta ``SeedBackupError``.
    """
    parse_recipients(texto)
    lineas = texto.splitlines()
    maquinas: list[Maquina] = []
    vistas: set[str] = set()
    for i, linea in enumerate(lineas):
        clave = _clave_de_linea(linea)
        if clave is None or clave in vistas:
            continue
        vistas.add(clave)
        nombre = _nombre_de_comentario(lineas[i - 1]) if i > 0 else None
        if nombre is None and "#" in linea:
            nombre = limpiar_nombre(linea.split("#", 1)[1]) or None
        maquinas.append(Maquina(clave=clave, nombre=nombre))
    return maquinas


def _entrada(texto: str, *, nombre: str, clave: str) -> str:
    base = texto if texto == "" or texto.endswith("\n") else texto + "\n"
    if nombre:
        return base + f"# {nombre}\n{clave}\n"
    return base + f"{clave}\n"


def agregar_maquina(texto: str, *, nombre: str, clave: str) -> str:
    """Texto nuevo con la clave al final y su ``# nombre`` arriba."""
    clave = clave.strip()
    if not is_public_key(clave):
        raise MaquinasError(
            "La clave tiene que ser una clave pública age: empieza con "
            "age1, tiene 62 caracteres y se pega completa, tal como la "
            "muestra la otra PC."
        )
    clave = clave.lower()
    if clave in parse_recipients(texto):
        raise MaquinasError("Esa clave ya está en la lista.")
    nombre = limpiar_nombre(nombre)
    if nombre.casefold() == NOMBRE_RECUPERACION.casefold():
        raise MaquinasError("Ese nombre está reservado para la clave de recuperación.")
    return _entrada(texto, nombre=nombre, clave=clave)


def clave_de_recuperacion(texto: str) -> str | None:
    """La pública marcada ``# Recuperación``, o None si no hay."""
    for maquina in listar_maquinas(texto):
        if maquina.es_recuperacion:
            return maquina.clave
    return None


def poner_clave_recuperacion(
    texto: str, *, clave: str, anterior: str | None = None
) -> str:
    """Deja una sola clave de recuperación, conservando el resto del archivo.

    Con ``anterior``, saca esa pública (aunque sea la única) y agrega la
    nueva. Sin ``anterior``, rechaza si ya había una. Un solo texto: quien
    llama dispara un solo backup.
    """
    clave = clave.strip().lower()
    if not is_public_key(clave):
        raise MaquinasError("La clave de recuperación no es una clave pública age.")
    if anterior is not None:
        texto = quitar_maquina(texto, clave=anterior, permitir_ultima=True)
    elif clave_de_recuperacion(texto) is not None:
        raise MaquinasError("Ya hay una clave de recuperación.")
    if clave in parse_recipients(texto):
        raise MaquinasError("Esa clave ya está en la lista.")
    return _entrada(texto, nombre=NOMBRE_RECUPERACION, clave=clave)


def quitar_maquina(texto: str, *, clave: str, permitir_ultima: bool = False) -> str:
    """Texto nuevo sin la clave ni su ``# nombre``; el resto queda igual."""
    clave = clave.strip()
    claves = parse_recipients(texto)
    if clave not in claves:
        raise MaquinasError("Esa máquina ya no está en la lista.")
    if len(claves) == 1 and not permitir_ultima:
        raise MaquinasError(
            "No se puede quitar la última máquina: sin ninguna clave el "
            "backup no se puede cifrar."
        )
    lineas = texto.splitlines(keepends=True)
    quitar: set[int] = set()
    for i, linea in enumerate(lineas):
        if _clave_de_linea(linea) != clave:
            continue
        quitar.add(i)
        if i > 0 and _nombre_de_comentario(lineas[i - 1]) is not None:
            quitar.add(i - 1)
    return "".join(linea for i, linea in enumerate(lineas) if i not in quitar)
