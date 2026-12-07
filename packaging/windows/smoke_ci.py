"""Smoke headless del exe empaquetado (CI en Windows, sin pantalla).

Los chequeos son los de ``packaging/smoke_common.py`` (compartidos con
macOS); acá solo está lo de Windows: dónde queda cada cosa en la carpeta de
PyInstaller, cómo se cuentan los procesos (``tasklist``) y cómo se corta el
árbol del launcher (``taskkill /T``). El chooser, la ventana, el cambio de
ambiente y el cierre se prueban a mano: docs/smoke-test.md.

Uso: ``python packaging/windows/smoke_ci.py packaging/windows/dist/FacturadorE``
"""

from __future__ import annotations

import csv
import io
import subprocess
import sys
from pathlib import Path

# smoke_common.py lives one folder up, shared with macOS.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import smoke_common

from facturador.launcher.plataforma import Platform

EXE_NAME = "FacturadorE.exe"
# PyInstaller one-folder: the resources (sys._MEIPASS) next to the exe.
RESOURCES_DIRNAME = "_internal"
STOP_TIMEOUT_S = 30
# Processes with a given image name, as CSV rows without a header.
TASKLIST_COMMAND = "tasklist"
TASKLIST_FORMAT_ARGS: tuple[str, ...] = ("/FO", "CSV", "/NH")
TASKLIST_FILTER_FLAG = "/FI"
# Force-kill a process and its whole tree by PID.
TASKKILL_TREE: tuple[str, ...] = ("taskkill", "/T", "/F", "/PID")


def count_in_tasklist(csv_output: str, image: str) -> int:
    """Rows of ``tasklist /FO CSV /NH`` whose image name is ``image``."""
    return sum(1 for row in csv.reader(io.StringIO(csv_output)) if row[:1] == [image])


def _count_processes() -> int:
    output = subprocess.run(
        [
            TASKLIST_COMMAND,
            TASKLIST_FILTER_FLAG,
            f"IMAGENAME eq {EXE_NAME}",
            *TASKLIST_FORMAT_ARGS,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return count_in_tasklist(output, EXE_NAME)


def _stop_tree(launcher: subprocess.Popen[bytes]) -> None:
    """Kills the launcher with its tree: the backend goes with it."""
    subprocess.run([*TASKKILL_TREE, str(launcher.pid)], capture_output=True)
    launcher.wait(timeout=STOP_TIMEOUT_S)


def bundle(folder: Path) -> smoke_common.Bundle:
    """The packaged folder (``dist/FacturadorE`` or the installed one)."""
    return smoke_common.Bundle(
        executable=folder / EXE_NAME,
        resources=folder / RESOURCES_DIRNAME,
        platform=Platform.WINDOWS,
        count_processes=_count_processes,
        stop_launcher=_stop_tree,
    )


def main(folder: Path) -> int:
    return smoke_common.run(bundle(folder))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(smoke_common.usage_error(__doc__))
    raise SystemExit(main(Path(sys.argv[1])))
