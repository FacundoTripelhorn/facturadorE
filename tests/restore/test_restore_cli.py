"""``python -m facturador.restore`` sigue siendo la línea de comandos de la
restauración."""

from __future__ import annotations

import subprocess
import sys

RESTORE_MODULE = "facturador.restore"


def test_python_m_restore_runs_the_from_seed_cli() -> None:
    result = subprocess.run(
        [sys.executable, "-m", RESTORE_MODULE, "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "--seed" in result.stdout
    assert "--identity" in result.stdout
