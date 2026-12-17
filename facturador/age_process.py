"""Run ``age`` and ``age-keygen`` without a console window on Windows.

The packaged app is a windowed executable: it has no console of its own.
A console child (``age``, ``age-keygen``) makes Windows open one for an
instant — a dark frame at the default size and position. Configuración and
Diagnóstico hit this on every visit, because they read this machine's
public key with ``age-keygen -y``. ``CREATE_NO_WINDOW`` is the same flag
the supervisor already uses for the backend. It is Windows-only: passing
``creationflags`` on another platform raises ``ValueError``.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence


def run_age(
    args: Sequence[str],
    *,
    input: bytes | None = None,
    capture_output: bool = False,
    stdin: int | None = None,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run an ``age`` or ``age-keygen`` argv. ``check`` is always on."""
    if sys.platform == "win32":
        return subprocess.run(
            args,
            input=input,
            check=True,
            capture_output=capture_output,
            stdin=stdin,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    return subprocess.run(
        args,
        input=input,
        check=True,
        capture_output=capture_output,
        stdin=stdin,
        timeout=timeout,
    )
