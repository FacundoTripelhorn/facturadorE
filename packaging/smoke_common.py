"""Headless smoke of the packaged app, shared by Windows and macOS CI.

Covers what needs no screen: the app starts the Homologación backend in a
temporary app-data, ``/health`` answers, a second launch reuses the session
without starting another backend, the launcher writes its log (the app has
no console), age and pypdf travel in the bundle, the bundled age makes and
opens a backup, and a busy port gives the clear message (the backend's
output reaches the supervisor's pipe). The chooser, the window, the
environment switch and closing are checked by hand: docs/smoke-test.md.

Each OS has its own script (``packaging/windows/smoke_ci.py``,
``packaging/macos/smoke_ci.py``) that describes its bundle with ``Bundle``
and calls ``run``.
"""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from facturador.constants import ArcaEnvironment
from facturador.launcher.frozen import (
    BUNDLED_TOOLS_DIRNAME,
    LAUNCHER_LOG,
    bundled_tool_names,
)
from facturador.launcher.plataforma import Platform

PORT = 8411
LOOPBACK_HOST = "127.0.0.1"
PORT_BUSY = 8412
STARTUP_TIMEOUT_S = 120
LAUNCH_TIMEOUT_S = 60
HEALTH_PATH = "/health"
# Environment the smoke gives the app: a throwaway app-data, no dialogs.
APP_DATA_ENV = "FACTURADOR_APP_DATA"
NO_DIALOGS_ENV = "FACTURADOR_NO_DIALOGS"
# Launcher command line.
ENV_FLAG = "--env"
NO_BROWSER_FLAG = "--no-browser"
PORT_FLAG = "--port"
TIMEOUT_FLAG = "--timeout"
VERSION_FLAG = "--version"
# PyInstaller's Tcl/Tk data: without it the chooser and dialogs cannot open.
TK_DATA_DIRS = ("_tcl_data", "_tk_data")
# Joins the payment order PDFs; without it that page fails.
REQUIRED_MODULES = ("pypdf",)
# age command lines: write to a file, public key of an identity, encrypt to a
# recipient, decrypt with an identity.
AGE_OUTPUT_FLAG = "-o"
KEYGEN_PUBLIC_FLAG = "-y"
AGE_RECIPIENT_FLAG = "-r"
AGE_DECRYPT_FLAG = "-d"
AGE_IDENTITY_FLAG = "-i"
# The age identity is private: age-keygen writes it readable by the owner.
PRIVATE_KEY_MODE = 0o600
_PUBLIC_KEY_PREFIX = "age1"
# Lines the launcher writes to launcher.log.
READY_LINE = "listo en http://127.0.0.1"
LOG_POLL_INTERVAL_S = 0.2
REUSED_LINE = "ya estaba en marcha"


@dataclass(frozen=True)
class Bundle:
    """One packaged build, as each OS lays it out."""

    executable: Path
    """The launcher (and, with ``--backend``, the backend)."""
    resources: Path
    """``sys._MEIPASS`` of the build: ``bin/``, Tcl/Tk data, version.txt."""
    platform: Platform
    count_processes: Callable[[], int]
    """Running processes of ``executable``."""
    stop_launcher: Callable[[subprocess.Popen[bytes]], None]
    """Stops a launcher started by the smoke, with its backend."""

    @property
    def tools(self) -> tuple[Path, Path]:
        """age and age-keygen inside the bundle."""
        age, keygen = bundled_tool_names(self.platform)
        tools = self.resources / BUNDLED_TOOLS_DIRNAME
        return tools / age, tools / keygen


def app_env(app_data: Path) -> dict[str, str]:
    """Environment of the app under test: throwaway app-data, no dialogs."""
    return dict(os.environ, **{APP_DATA_ENV: str(app_data), NO_DIALOGS_ENV: "1"})


def launcher_argv(executable: Path, port: int, *extra: str) -> list[str]:
    """Homologación without a window on ``port``."""
    return [
        str(executable),
        ENV_FLAG,
        ArcaEnvironment.HOMO.value,
        NO_BROWSER_FLAG,
        PORT_FLAG,
        str(port),
        *extra,
    ]


def health(port: int, timeout: float) -> dict[str, object]:
    """``/health`` of the backend on ``port``, waiting up to ``timeout``."""
    end = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}{HEALTH_PATH}", timeout=2
            ) as resp:
                body = json.loads(resp.read())
                assert isinstance(body, dict), body
                return body
        except (urllib.error.URLError, OSError) as exc:
            last = exc
            time.sleep(1)
    raise AssertionError(f"/health no respondió en {timeout:.0f} s: {last}")


def check_tk_data(bundle: Bundle) -> None:
    """If PyInstaller did not find Tcl/Tk it leaves tkinter out silently and
    the app opens without a chooser."""
    for name in TK_DATA_DIRS:
        assert (bundle.resources / name).is_dir(), f"falta {name} (tkinter)"


def check_tools(bundle: Bundle) -> None:
    """The bundled age and age-keygen run."""
    for tool in bundle.tools:
        version = subprocess.run(
            [str(tool), VERSION_FLAG], capture_output=True, text=True, check=True
        )
        print(f"{tool.name}: {version.stdout.strip()}")


def check_age_roundtrip(
    age: Path, keygen: Path, workdir: Path, *, posix_modes: bool
) -> None:
    """An identity made by the bundled age-keygen (owner-only on POSIX)
    opens what the bundled age encrypted to it: a backup works."""
    key = workdir / "key.txt"
    subprocess.run(
        [str(keygen), AGE_OUTPUT_FLAG, str(key)], capture_output=True, check=True
    )
    if posix_modes:
        mode = stat.S_IMODE(key.stat().st_mode)
        assert mode == PRIVATE_KEY_MODE, f"la identidad quedó con {mode:o}"
    public = subprocess.run(
        [str(keygen), KEYGEN_PUBLIC_FLAG, str(key)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert public.startswith(_PUBLIC_KEY_PREFIX), "age-keygen -y sin clave pública"
    plain = workdir / "seed.json"
    sealed = workdir / "seed.age"
    opened = workdir / "seed.out"
    plain.write_bytes(b'{"smoke": true}\n')
    subprocess.run(
        [
            str(age),
            AGE_RECIPIENT_FLAG,
            public,
            AGE_OUTPUT_FLAG,
            str(sealed),
            str(plain),
        ],
        capture_output=True,
        check=True,
    )
    subprocess.run(
        [
            str(age),
            AGE_DECRYPT_FLAG,
            AGE_IDENTITY_FLAG,
            str(key),
            AGE_OUTPUT_FLAG,
            str(opened),
            str(sealed),
        ],
        capture_output=True,
        check=True,
    )
    assert opened.read_bytes() == plain.read_bytes(), "age no devolvió el original"
    print("age: backup cifrado y abierto con las herramientas del bundle")


def check_modules(executable: Path, modules: Sequence[str]) -> None:
    """Pure Python modules travel compressed in the PYZ inside the
    executable: read it with PyInstaller's reader (``packaging`` group)."""
    from PyInstaller.archive.readers import CArchiveReader

    package = CArchiveReader(str(executable))
    pyz = next(name for name in package.toc if name.endswith(".pyz"))
    contents = package.open_embedded_archive(pyz).toc
    for module in modules:
        assert any(
            name == module or name.startswith(f"{module}.") for name in contents
        ), f"falta {module} en el bundle"
        print(f"{module}: en el bundle")


def check_port_busy(bundle: Bundle) -> None:
    """Another program on the port: the launcher exits with the clear
    message. Tests the real path: the backend (same executable, --backend,
    no console) writes the bind error to the pipe the supervisor reads."""
    occupant = socket.socket()
    occupant.bind((LOOPBACK_HOST, PORT_BUSY))
    occupant.listen()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            argv = launcher_argv(
                bundle.executable, PORT_BUSY, TIMEOUT_FLAG, str(LAUNCH_TIMEOUT_S)
            )
            result = subprocess.run(
                argv, env=app_env(Path(tmp)), timeout=STARTUP_TIMEOUT_S
            )
            assert result.returncode != 0, result.returncode
            text = (Path(tmp) / LAUNCHER_LOG).read_text(encoding="utf-8")
            expected = f"el puerto {PORT_BUSY} ya lo está usando otro programa"
            assert expected in text, text
    finally:
        occupant.close()
    time.sleep(1)
    assert bundle.count_processes() == 0, "quedó un proceso tras el puerto ocupado"
    print("puerto ocupado: mensaje claro")


def wait_for_log_line(path: Path, line: str, timeout: float) -> str:
    """The launcher writes its ready line after its own health check, which
    can finish after ours: poll the log until the line is there."""
    deadline = time.monotonic() + timeout
    text = ""
    while time.monotonic() < deadline:
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            if line in text:
                return text
        time.sleep(LOG_POLL_INTERVAL_S)
    raise AssertionError(f"{path.name} sin {line!r} en {timeout:.0f} s: {text}")


def check_session(bundle: Bundle) -> None:
    """Start, second launch reusing the session, log, stop without orphans."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        env = app_env(Path(tmp))
        argv = launcher_argv(bundle.executable, PORT)
        launcher = subprocess.Popen(argv, env=env)
        try:
            body = health(PORT, timeout=STARTUP_TIMEOUT_S)
            assert body.get("environment") == ArcaEnvironment.HOMO.value, body
            print(f"/health: {body}")

            # Launcher + backend (the same executable with --backend).
            assert bundle.count_processes() == 2, bundle.count_processes()
            log = Path(tmp) / LAUNCHER_LOG
            wait_for_log_line(log, READY_LINE, STARTUP_TIMEOUT_S)

            second = subprocess.run(argv, env=env, timeout=LAUNCH_TIMEOUT_S)
            assert second.returncode == 0, second.returncode
            assert bundle.count_processes() == 2, "el segundo launch creó otro backend"
            print("segundo launch: reusó la sesión")

            text = log.read_text(encoding="utf-8")
            assert READY_LINE in text, text
            assert REUSED_LINE in text, text
            print("launcher.log: ok")
        finally:
            bundle.stop_launcher(launcher)
        # No orphans: the backend goes down with the launcher.
        time.sleep(2)
        assert bundle.count_processes() == 0, "quedó un backend huérfano"


def run(bundle: Bundle) -> int:
    """Every check, in order; an AssertionError stops the smoke."""
    assert bundle.executable.is_file(), f"no está {bundle.executable}"
    check_tk_data(bundle)
    check_tools(bundle)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        age, keygen = bundle.tools
        check_age_roundtrip(
            age,
            keygen,
            Path(tmp),
            posix_modes=bundle.platform is not Platform.WINDOWS,
        )
    check_modules(bundle.executable, REQUIRED_MODULES)
    check_port_busy(bundle)
    check_session(bundle)
    print("smoke OK")
    return 0


def usage_error(doc: str | None) -> int:
    """Prints the script's usage line (last line of its docstring)."""
    print((doc or "").strip().splitlines()[-1], file=sys.stderr)
    return 2
