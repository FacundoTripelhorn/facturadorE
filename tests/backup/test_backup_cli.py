"""``python -m facturador.backup`` sigue siendo la línea de comandos del backup."""

from __future__ import annotations

import subprocess
import sys

BACKUP_MODULE = "facturador.backup"


def test_python_m_backup_runs_the_archive_cli() -> None:
    result = subprocess.run(
        [sys.executable, "-m", BACKUP_MODULE, "--help"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "--env" in result.stdout
    assert "--root" in result.stdout
