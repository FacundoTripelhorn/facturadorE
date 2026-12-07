"""Scripts de empaquetado que corren en CI de Windows y macOS: lo que se
puede probar sin el build (rutas del bundle, conteo de procesos, el .dmg,
el ícono, age, /health y la publicación en el Release)."""

from __future__ import annotations

import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest

from facturador.launcher.plataforma import Platform

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"


def _cargar(nombre: str, ruta: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


smoke_windows = _cargar("smoke_windows", PACKAGING / "windows" / "smoke_ci.py")
smoke_macos = _cargar("smoke_macos", PACKAGING / "macos" / "smoke_ci.py")
# The module both OS scripts import (they put packaging/ on sys.path).
smoke_common = smoke_macos.smoke_common

APP = Path("/Applications/FacturadorE.app")
EXE = APP / "Contents" / "MacOS" / "FacturadorE"


def _sin_procesos() -> int:
    return 0


def _no_detener(_launcher: subprocess.Popen[bytes]) -> None:
    return None


# ---- rutas de cada bundle ----


def test_bundle_de_macos_usa_las_rutas_de_la_app() -> None:
    bundle = smoke_macos.bundle(APP)

    assert bundle.executable == EXE
    assert bundle.resources == APP / "Contents" / "Frameworks"
    assert bundle.platform is Platform.MACOS
    assert bundle.tools == (
        APP / "Contents" / "Frameworks" / "bin" / "age",
        APP / "Contents" / "Frameworks" / "bin" / "age-keygen",
    )


def test_bundle_de_macos_usa_la_ruta_absoluta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ps muestra el argv[0] de cada proceso: el launcher tiene que
    arrancar con la misma ruta absoluta que usa el backend (sys.executable)."""
    monkeypatch.chdir(tmp_path)

    bundle = smoke_macos.bundle(Path("dist") / "FacturadorE.app")

    assert bundle.executable == (
        tmp_path / "dist" / "FacturadorE.app" / "Contents" / "MacOS" / "FacturadorE"
    )


def test_bundle_de_windows_sigue_igual(tmp_path: Path) -> None:
    bundle = smoke_windows.bundle(tmp_path)

    assert bundle.executable == tmp_path / "FacturadorE.exe"
    assert bundle.resources == tmp_path / "_internal"
    assert bundle.tools == (
        tmp_path / "_internal" / "bin" / "age.exe",
        tmp_path / "_internal" / "bin" / "age-keygen.exe",
    )
    # Lo usa installer_ci.py.
    assert smoke_windows.EXE_NAME == "FacturadorE.exe"
    assert callable(smoke_windows.main)


def test_argv_del_launcher_es_homologacion_sin_ventana() -> None:
    argv = smoke_common.launcher_argv(EXE, 8411, "--timeout", "60")

    assert argv == [
        str(EXE),
        "--env",
        "homo",
        "--no-browser",
        "--port",
        "8411",
        "--timeout",
        "60",
    ]


def test_entorno_de_la_app_aisla_el_app_data(tmp_path: Path) -> None:
    env = smoke_common.app_env(tmp_path)

    assert env["FACTURADOR_APP_DATA"] == str(tmp_path)
    assert env["FACTURADOR_NO_DIALOGS"]
    assert env["PATH"] == os.environ["PATH"]


# ---- conteo de procesos ----


def test_ps_cuenta_el_ejecutable_con_y_sin_argumentos() -> None:
    salida = "\n".join(
        [
            f"{EXE} --env homo --no-browser --port 8411",
            f"{EXE} --backend",
            f"{EXE}",
            f"{EXE}2 --backend",  # otra app con un nombre que empieza igual
            "/usr/bin/python3 -m facturador",
            "",
        ]
    )

    assert smoke_macos.count_in_ps(salida, EXE) == 3


def test_tasklist_cuenta_solo_la_imagen_pedida() -> None:
    salida = (
        '"FacturadorE.exe","1234","Console","1","50.000 K"\n'
        '"FacturadorE.exe","5678","Console","1","80.000 K"\n'
        '"python.exe","42","Console","1","10.000 K"\n'
    )

    assert smoke_windows.count_in_tasklist(salida, "FacturadorE.exe") == 2
    assert smoke_windows.count_in_tasklist("", "FacturadorE.exe") == 0


# ---- contenido del bundle y del .dmg ----


def test_tcl_tk_en_el_bundle(tmp_path: Path) -> None:
    bundle = smoke_common.Bundle(
        executable=tmp_path / "exe",
        resources=tmp_path,
        platform=Platform.MACOS,
        count_processes=_sin_procesos,
        stop_launcher=_no_detener,
    )
    with pytest.raises(AssertionError, match="_tcl_data"):
        smoke_common.check_tk_data(bundle)
    for nombre in smoke_common.TK_DATA_DIRS:
        (tmp_path / nombre).mkdir()
    smoke_common.check_tk_data(bundle)


def _app_con_icono(app: Path, icono: str | None) -> None:
    (app / "Contents" / "Resources").mkdir(parents=True)
    info = {} if icono is None else {"CFBundleIconFile": icono}
    with (app / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump(info, fh)


def test_icono_del_info_plist(tmp_path: Path) -> None:
    app = tmp_path / "FacturadorE.app"
    _app_con_icono(app, "facturadore.icns")
    with pytest.raises(AssertionError, match="icns"):
        smoke_macos.check_icon(app)
    (app / "Contents" / "Resources" / "facturadore.icns").write_bytes(b"icns")
    smoke_macos.check_icon(app)


def test_info_plist_sin_icono_falla(tmp_path: Path) -> None:
    app = tmp_path / "FacturadorE.app"
    _app_con_icono(app, None)
    with pytest.raises(AssertionError, match="CFBundleIconFile"):
        smoke_macos.check_icon(app)


@pytest.mark.skipif(sys.platform == "win32", reason="enlaces simbólicos POSIX")
def test_dmg_trae_la_app_y_el_acceso_a_aplicaciones(tmp_path: Path) -> None:
    exe = tmp_path / "FacturadorE.app" / "Contents" / "MacOS" / "FacturadorE"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    with pytest.raises(AssertionError, match="Applications"):
        smoke_macos.check_dmg_layout(tmp_path)

    (tmp_path / "Applications").symlink_to("/tmp")
    with pytest.raises(AssertionError):
        smoke_macos.check_dmg_layout(tmp_path)

    (tmp_path / "Applications").unlink()
    (tmp_path / "Applications").symlink_to("/Applications")
    smoke_macos.check_dmg_layout(tmp_path)


def test_dmg_sin_la_app_falla(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="FacturadorE.app"):
        smoke_macos.check_dmg_layout(tmp_path)


# ---- age ----


@pytest.mark.skipif(
    shutil.which("age") is None or shutil.which("age-keygen") is None,
    reason="age/age-keygen no están en PATH (CI los instala; ver workflow)",
)
def test_backup_con_age_ida_y_vuelta(tmp_path: Path) -> None:
    age = Path(shutil.which("age") or "")
    keygen = Path(shutil.which("age-keygen") or "")

    smoke_common.check_age_roundtrip(
        age, keygen, tmp_path, posix_modes=sys.platform != "win32"
    )

    assert (tmp_path / "seed.out").read_bytes() == b'{"smoke": true}\n'


# ---- /health ----


@pytest.fixture
def servidor_health() -> Iterator[int]:
    class _Health(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            cuerpo = json.dumps({"status": "ok", "environment": "homo"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *_args: object) -> None:
            return None

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), _Health)
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        yield servidor.server_address[1]
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_health_devuelve_el_cuerpo(servidor_health: int) -> None:
    assert smoke_common.health(servidor_health, timeout=5) == {
        "status": "ok",
        "environment": "homo",
    }


def test_health_sin_backend_falla_con_mensaje() -> None:
    with pytest.raises(AssertionError, match="/health no respondió"):
        smoke_common.health(1, timeout=0.5)


# ---- publicación en el Release ----


@pytest.fixture
def gh_falso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Path]]:
    """Un ``gh`` que anota cada llamada y falla los subcomandos listados en
    ``fallan.txt``."""
    if shutil.which("bash") is None:
        pytest.skip("release.sh necesita bash")
    binarios = tmp_path / "bin"
    binarios.mkdir()
    llamadas = tmp_path / "llamadas.txt"
    fallan = tmp_path / "fallan.txt"
    fallan.write_text("", encoding="utf-8")
    gh = binarios / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$*" >> "{llamadas}"\n'
        f'if grep -qx "$2" "{fallan}"; then exit 1; fi\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binarios}{os.pathsep}{os.environ['PATH']}")
    yield llamadas, fallan


def _release(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(PACKAGING / "release.sh"), *args],
        capture_output=True,
        text=True,
    )


def _subcomandos(llamadas: Path) -> list[str]:
    return [linea.split()[1] for linea in llamadas.read_text().splitlines()]


def test_release_nuevo_se_crea_con_el_archivo(gh_falso: tuple[Path, Path]) -> None:
    llamadas, _ = gh_falso

    resultado = _release("v1.2.3", "FacturadorE-macOS-v1.2.3.dmg", "dueno/repo")

    assert resultado.returncode == 0, resultado.stderr
    assert _subcomandos(llamadas) == ["create"]
    assert "--generate-notes" in llamadas.read_text()


def test_release_que_ya_existe_recibe_el_archivo(gh_falso: tuple[Path, Path]) -> None:
    """El otro workflow creó el Release primero: se le suma el archivo."""
    llamadas, fallan = gh_falso
    fallan.write_text("create\n", encoding="utf-8")

    resultado = _release("v1.2.3", "FacturadorE-Setup-v1.2.3.exe", "dueno/repo")

    assert resultado.returncode == 0, resultado.stderr
    assert _subcomandos(llamadas) == ["create", "upload"]
    assert "FacturadorE-Setup-v1.2.3.exe" in llamadas.read_text().splitlines()[1]


def test_release_falla_si_no_se_puede_crear_ni_subir(
    gh_falso: tuple[Path, Path],
) -> None:
    _, fallan = gh_falso
    fallan.write_text("create\nupload\n", encoding="utf-8")

    assert _release("v1.2.3", "x.dmg", "dueno/repo").returncode != 0


def test_release_sin_argumentos_explica_el_uso(gh_falso: tuple[Path, Path]) -> None:
    resultado = _release()

    assert resultado.returncode == 2
    assert "Uso" in resultado.stderr


def test_wait_for_log_line_espera_la_linea_que_llega_tarde(tmp_path: Path) -> None:
    log = tmp_path / "launcher.log"
    log.write_text("arrancando\n", encoding="utf-8")

    def escribir_tarde() -> None:
        time.sleep(0.3)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{smoke_common.READY_LINE}:8411/\n")

    hilo = threading.Thread(target=escribir_tarde)
    hilo.start()
    try:
        texto = smoke_common.wait_for_log_line(log, smoke_common.READY_LINE, 5)
    finally:
        hilo.join()
    assert smoke_common.READY_LINE in texto


def test_wait_for_log_line_falla_si_la_linea_no_llega(tmp_path: Path) -> None:
    log = tmp_path / "launcher.log"
    log.write_text("arrancando\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="launcher.log"):
        smoke_common.wait_for_log_line(log, smoke_common.READY_LINE, 0.5)
