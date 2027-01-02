"""The ruff ``banned-api`` rule (``TID251``) keeps the import direction of
``AGENTS.md``: nothing below the HTTP and launcher layers imports them.

Each case feeds ruff a one-line module through stdin with a path inside the
package, so the rule is checked with the repository's own configuration and
no file is written.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BANNED_RULE = "TID251"

# Modules that a lower layer may not import, absolute and relative.
UPPER_IMPORTS = (
    "import facturador.web.view_constants",
    "from facturador.api import clients",
    "from facturador.server.pages import Pagina",
    "from facturador.launcher import frozen",
    "from facturador.app import create_app",
    "from .web import view_constants",
)

# Paths of modules in the layers below the HTTP and launcher ones.
# ``app_version.py`` reads the exe version through ``runtime/``, so it gets
# no exemption either.
LOWER_MODULES = (
    "facturador/probe.py",
    "facturador/arca/probe.py",
    "facturador/runtime/probe.py",
    "facturador/storage/probe.py",
    "facturador/certificates/probe.py",
    "facturador/backup/probe.py",
    "facturador/restore/probe.py",
    "facturador/invoicing/probe.py",
    "facturador/app_version.py",
)


def _banned_hits(path: str, source: str) -> list[str]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--output-format",
            "json",
            "--stdin-filename",
            path,
            "-",
        ],
        input=source,
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    return [item["code"] for item in json.loads(result.stdout)]


@pytest.mark.parametrize("source", UPPER_IMPORTS)
def test_lower_layer_cannot_import_upper_layers(source: str) -> None:
    path = "facturador/probe.py"
    assert BANNED_RULE in _banned_hits(path, f"{source}\n")


@pytest.mark.parametrize("path", LOWER_MODULES)
def test_import_inside_a_function_is_caught(path: str) -> None:
    source = "def f():\n    from facturador.web import view_constants\n"
    assert BANNED_RULE in _banned_hits(path, source)


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("facturador/web/routes/probe.py", "from ...server.pages import Pagina\n"),
        ("facturador/api/probe.py", "from ..server.deps import ServiceDep\n"),
        (
            "facturador/launcher/probe.py",
            "from ..runtime.switch import mark_launcher_supervised\n",
        ),
        ("facturador/app.py", "from .web import router\n"),
    ],
)
def test_upper_layers_import_what_the_arrows_allow(path: str, source: str) -> None:
    assert BANNED_RULE not in _banned_hits(path, source)
