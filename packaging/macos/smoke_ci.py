"""Smoke headless de FacturadorE.app (CI en macOS, sin ventana).

Los chequeos comunes son los de ``packaging/smoke_common.py`` (los mismos que
en Windows). Acá se suma lo de macOS: el ejecutable es solo arm64, el
Info.plist apunta al ícono, Tk dibuja ventanas nativas (Aqua), cómo se
cuentan los procesos (``ps``) y cómo se detiene el launcher (Ctrl+C: apaga
su backend con ``killpg``, la rama POSIX del supervisor). Con el .dmg,
además lo monta y verifica que trae la app y el acceso a Aplicaciones para
instalar arrastrando. El chooser, la ventana,
el cambio de ambiente, Cmd+Q y Gatekeeper se prueban a mano:
docs/smoke-test.md.

Uso: ``python packaging/macos/smoke_ci.py <FacturadorE.app> [<FacturadorE.dmg>]``
"""

from __future__ import annotations

import plistlib
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

# smoke_common.py lives one folder up, shared with Windows.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import smoke_common

from facturador.launcher.plataforma import Platform

APP_NAME = "FacturadorE.app"
EXECUTABLE_NAME = "FacturadorE"
ICON_NAME = "facturadore.icns"
# Apple Silicon only: no universal2 build.
ARCHITECTURE = "arm64"
APPLICATIONS_LINK = "Applications"
APPLICATIONS_DIR = Path("/Applications")
INFO_PLIST_ICON_KEY = "CFBundleIconFile"
STOP_TIMEOUT_S = 60
# Native Tk on macOS; "x11" would need XQuartz and the chooser would not open.
TK_WINDOWING_SYSTEM = "aqua"
# Run the next argument as a Python program.
PYTHON_RUN_CODE_FLAG = "-c"
_TK_PROBE = (
    "import tkinter; root = tkinter.Tk(); "
    "print(root.tk.call('tk', 'windowingsystem')); root.destroy()"
)


# Layout of a macOS .app bundle.
BUNDLE_CONTENTS = "Contents"
BUNDLE_EXECUTABLES = "MacOS"
BUNDLE_FRAMEWORKS = "Frameworks"
BUNDLE_RESOURCES = "Resources"
BUNDLE_INFO_PLIST = "Info.plist"


def executable_of(app: Path) -> Path:
    return app / BUNDLE_CONTENTS / BUNDLE_EXECUTABLES / EXECUTABLE_NAME


def resources_of(app: Path) -> Path:
    """``sys._MEIPASS`` of a PyInstaller .app: binaries, with the data
    files linked in from ``Contents/Resources``."""
    return app / BUNDLE_CONTENTS / BUNDLE_FRAMEWORKS


def count_in_ps(ps_output: str, executable: Path) -> int:
    """Lines of ``ps -o command=`` that run ``executable`` (with or
    without arguments)."""
    path = str(executable)
    return sum(
        1
        for line in ps_output.splitlines()
        if line.strip() == path or line.strip().startswith(f"{path} ")
    )


# Every process with its full command line, untruncated and without a header.
PS_ALL_COMMANDS: tuple[str, ...] = ("ps", "-axww", "-o", "command=")
# Architectures inside a Mach-O executable, space-separated.
LIPO_ARCHS: tuple[str, ...] = ("lipo", "-archs")
# Mount a disk image read-only, hidden from the Finder, at a given folder.
HDIUTIL_ATTACH: tuple[str, ...] = (
    "hdiutil",
    "attach",
    "-nobrowse",
    "-readonly",
    "-mountpoint",
)
HDIUTIL_DETACH: tuple[str, ...] = ("hdiutil", "detach")


def _process_counter(executable: Path) -> Callable[[], int]:
    def count() -> int:
        output = subprocess.run(
            list(PS_ALL_COMMANDS),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return count_in_ps(output, executable)

    return count


def _interrupt(launcher: subprocess.Popen[bytes]) -> None:
    """Ctrl+C, as in a terminal: the launcher stops its backend and exits 0."""
    launcher.send_signal(signal.SIGINT)
    code = launcher.wait(timeout=STOP_TIMEOUT_S)
    assert code == 0, f"el launcher salió con {code} tras Ctrl+C"


def bundle(app: Path) -> smoke_common.Bundle:
    # Absolute, like the sys.executable the backend is relaunched with:
    # ps shows each process's argv[0] and both have to match.
    app = app.resolve()
    executable = executable_of(app)
    return smoke_common.Bundle(
        executable=executable,
        resources=resources_of(app),
        platform=Platform.MACOS,
        count_processes=_process_counter(executable),
        stop_launcher=_interrupt,
    )


def check_architecture(executable: Path) -> None:
    archs = subprocess.run(
        [*LIPO_ARCHS, str(executable)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert archs == [ARCHITECTURE], f"arquitecturas inesperadas: {archs}"
    print(f"arquitectura: {ARCHITECTURE}")


def check_tk_windowing_system() -> None:
    """PyInstaller bundles the Tcl/Tk of the Python that built the app (this
    one): it has to draw native macOS windows."""
    system = subprocess.run(
        [sys.executable, PYTHON_RUN_CODE_FLAG, _TK_PROBE],
        capture_output=True,
        text=True,
        check=True,
        timeout=STOP_TIMEOUT_S,
    ).stdout.strip()
    assert system == TK_WINDOWING_SYSTEM, f"Tk dibuja con {system!r}"
    print(f"Tk: {TK_WINDOWING_SYSTEM}")


def check_icon(app: Path) -> None:
    """The Finder and the Dock take the icon named in Info.plist."""
    with (app / BUNDLE_CONTENTS / BUNDLE_INFO_PLIST).open("rb") as fh:
        info = plistlib.load(fh)
    icon = info.get(INFO_PLIST_ICON_KEY)
    assert icon == ICON_NAME, f"Info.plist: {INFO_PLIST_ICON_KEY}={icon!r}"
    icon_file = app / BUNDLE_CONTENTS / BUNDLE_RESOURCES / ICON_NAME
    assert icon_file.is_file(), "falta el .icns"
    print(f"ícono: {ICON_NAME}")


def check_dmg_layout(volume: Path) -> None:
    """What the user sees when opening the .dmg: the app and a link to
    Applications to drag it onto."""
    assert executable_of(volume / APP_NAME).is_file(), f"falta {APP_NAME}"
    link = volume / APPLICATIONS_LINK
    assert link.is_symlink(), f"falta el acceso a {APPLICATIONS_LINK}"
    assert Path(link.readlink()) == APPLICATIONS_DIR, link.readlink()
    print(f".dmg: {APP_NAME} y {APPLICATIONS_LINK}")


def check_dmg(dmg: Path) -> None:
    with tempfile.TemporaryDirectory() as mount:
        subprocess.run(
            [*HDIUTIL_ATTACH, mount, str(dmg)],
            capture_output=True,
            check=True,
        )
        try:
            check_dmg_layout(Path(mount))
        finally:
            subprocess.run([*HDIUTIL_DETACH, mount], check=True)


def main(app: Path, dmg: Path | None = None) -> int:
    check_architecture(executable_of(app))
    check_icon(app)
    check_tk_windowing_system()
    smoke_common.run(bundle(app))
    if dmg is not None:
        check_dmg(dmg)
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(smoke_common.usage_error(__doc__))
    dmg_arg = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    raise SystemExit(main(Path(sys.argv[1]), dmg_arg))
