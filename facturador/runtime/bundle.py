"""El bundle de PyInstaller del proceso: si corre congelado, dónde están sus
recursos y con qué versión se armó.

Lo leen el launcher (``launcher/frozen.py``) y el backend (la versión del pie
y de la búsqueda de actualización), así que vive abajo de los dos.
"""

from __future__ import annotations

import sys
from pathlib import Path

# La escriben build.ps1 y build.sh: el tag del release o dev-<sha>.
VERSION_NAME = "version.txt"


def is_frozen() -> bool:
    """True dentro del ejecutable de PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path | None:
    """Carpeta de recursos del bundle (``_internal``); None fuera del exe."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if is_frozen() and meipass else None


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
