"""Entrada del ejecutable empaquetado (PyInstaller) de Windows y macOS.

Un solo ejecutable (``FacturadorE.exe`` en Windows,
``FacturadorE.app/Contents/MacOS/FacturadorE`` en macOS) hace de launcher y,
con ``--backend``, de backend supervisado: en el build no hay
``python -m facturador`` que el supervisor pueda lanzar, así que se relanza
el mismo ejecutable en ese modo.

El exe de Windows es una app de ventana (sin consola): ``sys.stdout``/
``sys.stderr`` llegan en ``None``. La app de macOS abierta desde el Finder
los tiene apuntando a ``/dev/null``. En los dos casos el launcher los manda a
``launcher.log`` en el app-data para que los prints y el logging no se
pierdan ni fallen. El hijo backend escribe a la pipe que drena el supervisor
y a su log de perfil.

``age`` y ``age-keygen`` (con ``.exe`` en Windows, ``bundled_tool_names``)
viajan dentro del bundle (``bin/``); se agregan al ``PATH`` del proceso (y
por herencia al del backend) para que el backup cifrado funcione sin
instalar nada.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TextIO

from ..age_identity import KEYGEN_BIN
from .plataforma import Platform

BACKEND_FLAG = "--backend"
LAUNCHER_LOG = "launcher.log"
ICON_NAME = "facturadore.ico"
# La escriben build.ps1 y build.sh: el tag del release o dev-<sha>.
VERSION_NAME = "version.txt"
# Folder of the bundle that holds age and age-keygen.
BUNDLED_TOOLS_DIRNAME = "bin"
AGE_BIN = "age"
WINDOWS_EXE_SUFFIX = ".exe"
# El log del launcher se recorta al abrir si pasó este tamaño.
_LOG_MAX_BYTES = 1_000_000


def stdin_is_tty() -> bool:
    """True si hay una terminal para un menú de texto. En el exe de ventana
    ``sys.stdin`` es ``None``."""
    stdin = sys.stdin
    try:
        return bool(stdin is not None and stdin.isatty())
    except (AttributeError, ValueError):
        return False


def has_interactive_terminal() -> bool:
    """True si hay terminal para leer un error. El exe de ventana no tiene
    stdin/stderr (``None``) o los tiene redirigidos a un archivo."""
    stderr = sys.stderr
    try:
        return stdin_is_tty() and bool(stderr is not None and stderr.isatty())
    except (AttributeError, ValueError):
        return False


def is_frozen() -> bool:
    """True dentro del ejecutable de PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path | None:
    """Carpeta de recursos del bundle (``_internal``); None fuera del exe."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if is_frozen() and meipass else None


def app_icon_path() -> Path | None:
    """Ícono de la app para las ventanas tkinter; None si no hay."""
    base = bundle_dir()
    if base is None:
        return None
    icon = base / ICON_NAME
    return icon if icon.is_file() else None


def build_version() -> str | None:
    """Versión con la que se armó el exe; None fuera del exe o si falta."""
    base = bundle_dir()
    if base is None:
        return None
    try:
        version = (base / VERSION_NAME).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    return version or None


def set_window_icon(root: object) -> None:
    """Ícono de la app en una ventana tkinter (y sus diálogos); no-op si no
    hay ícono o tkinter lo rechaza."""
    icon = app_icon_path()
    if icon is None:
        return
    try:
        root.iconbitmap(default=str(icon))  # type: ignore[attr-defined]
    except Exception:
        # Cosmético: sin ícono la ventana funciona igual.
        return


def bundled_tool_names(platform: str | None = None) -> tuple[str, str]:
    """File names of age and age-keygen in ``<bundle>/bin`` for a platform
    (``sys.platform`` by default): Windows needs the ``.exe`` suffix."""
    current = sys.platform if platform is None else platform
    suffix = WINDOWS_EXE_SUFFIX if current == Platform.WINDOWS else ""
    return (f"{AGE_BIN}{suffix}", f"{KEYGEN_BIN}{suffix}")


def add_bundled_tools_to_path(environ: dict[str, str] | None = None) -> None:
    """Antepone ``<bundle>/bin`` al PATH (``bundled_tool_names``)."""
    base = bundle_dir()
    if base is None:
        return
    tools = base / BUNDLED_TOOLS_DIRNAME
    if not tools.is_dir():
        return
    env = os.environ if environ is None else environ
    current = env.get("PATH", "")
    if str(tools) not in current.split(os.pathsep):
        env["PATH"] = os.pathsep.join(p for p in (str(tools), current) if p)


def _stream_missing(stream: TextIO | None, *, replace_non_tty: bool) -> bool:
    """True if the stream has to go to the log: it is None or, with
    ``replace_non_tty``, it is not a terminal (``/dev/null`` from the
    Finder, a pipe from a script)."""
    if stream is None:
        return True
    if not replace_non_tty:
        return False
    try:
        return not stream.isatty()
    except (AttributeError, ValueError):
        # Closed or a stream without isatty: nobody reads it.
        return True


def redirect_missing_streams(
    log_dir: Path, *, replace_non_tty: bool = False
) -> Path | None:
    """Si stdout/stderr son None (exe de ventana), los manda a un archivo.

    Con ``replace_non_tty`` también manda al archivo los que no son una
    terminal: la app de macOS abierta desde el Finder los recibe apuntando
    a ``/dev/null``.

    Devuelve la ruta del log si redirigió. Si no se puede abrir el
    archivo, usa ``os.devnull``: mejor perder la salida que fallar.
    """
    stdout_missing = _stream_missing(sys.stdout, replace_non_tty=replace_non_tty)
    stderr_missing = _stream_missing(sys.stderr, replace_non_tty=replace_non_tty)
    if not stdout_missing and not stderr_missing:
        return None
    path = log_dir / LAUNCHER_LOG
    stream: TextIO
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        _recortar(path)
        stream = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
        path = Path(os.devnull)
    if stdout_missing:
        sys.stdout = stream
    if stderr_missing:
        sys.stderr = stream
    return path


def _recortar(path: Path) -> None:
    """Empieza el log de cero si pasó el tope. En Windows no se puede
    borrar mientras otro launcher lo tiene abierto: ahí se sigue agregando."""
    try:
        if path.is_file() and path.stat().st_size > _LOG_MAX_BYTES:
            path.unlink()
    except OSError:
        return


def _log_dir() -> Path:
    from ..profile import ProfileError, resolve_app_data_root

    try:
        return resolve_app_data_root()
    except ProfileError:
        return Path.home()


def launcher_log_path() -> Path | None:
    """El ``launcher.log`` del app-data; None si todavía no existe (fuera
    del exe la salida va a la terminal)."""
    path = _log_dir() / LAUNCHER_LOG
    return path if path.is_file() else None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    backend = args[:1] == [BACKEND_FLAG]
    # The backend keeps its streams: they are the supervisor's pipe.
    redirect_missing_streams(
        _log_dir(), replace_non_tty=not backend and sys.platform == Platform.MACOS
    )
    add_bundled_tools_to_path()
    if backend:
        from ..__main__ import main as backend_main

        backend_main()
        return 0
    from .__main__ import main as launcher_main

    return launcher_main(args)
