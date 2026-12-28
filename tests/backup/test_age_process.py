"""age y age-keygen no abren una consola en Windows.

El exe empaquetado no tiene consola. Un hijo de consola hace que Windows
abra una un instante. Estas llamadas son las de Configuración, Diagnóstico,
el cifrado del seed y la restauración: abrir el seed y crear la identidad
de esta PC.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from facturador.backup.age_identity import (
    AgeIdentityError,
    MachineIdentity,
    generar_clave_recuperacion,
)
from facturador.backup.archive import encrypt_age
from facturador.backup.seed_backup import (
    SeedBackupError,
    decrypt_with_identity,
    encrypt_to_recipients,
)

# El stdlib solo define CREATE_NO_WINDOW en Windows. El valor es el de la API.
_CREATE_NO_WINDOW = 0x08000000
_RECIPIENT = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p"


@dataclass
class _Llamada:
    args: list[str]
    kwargs: dict[str, object]


def _preparar(monkeypatch: pytest.MonkeyPatch, plataforma: str) -> list[_Llamada]:
    monkeypatch.setattr(sys, "platform", plataforma)
    if plataforma == "win32":
        monkeypatch.setattr(
            subprocess, "CREATE_NO_WINDOW", _CREATE_NO_WINDOW, raising=False
        )
    llamadas: list[_Llamada] = []

    def falso(
        args: Sequence[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        llamadas.append(_Llamada(list(args), kwargs))
        return subprocess.CompletedProcess(list(args), 0, stdout=b"", stderr=b"")

    monkeypatch.setattr("facturador.backup.age_process.subprocess.run", falso)
    monkeypatch.setattr(shutil, "which", lambda nombre: nombre)
    return llamadas


def _ejercitar(tmp_path: Path) -> None:
    clave = tmp_path / "key.txt"
    clave.write_text("x", encoding="utf-8")
    with pytest.raises(AgeIdentityError):
        generar_clave_recuperacion()
    with pytest.raises(AgeIdentityError):
        MachineIdentity(clave).public_key()
    with pytest.raises(AgeIdentityError):
        MachineIdentity(tmp_path / "nueva" / "key.txt").create()
    with pytest.raises(SeedBackupError):
        encrypt_to_recipients(b"hola", [_RECIPIENT])
    assert decrypt_with_identity(b"cipher", clave) == b""
    encrypt_age(b"hola", tmp_path / "out.age")


def test_en_windows_age_no_abre_consola(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llamadas = _preparar(monkeypatch, "win32")
    _ejercitar(tmp_path)
    argvs = [llamada.args for llamada in llamadas]
    assert [argv[0] for argv in argvs] == [
        "age-keygen",
        "age-keygen",
        "age-keygen",
        "age",
        "age",
        "age",
    ]
    assert "-o" not in argvs[0]
    assert "-y" in argvs[1]
    assert "-o" in argvs[2]
    assert "-r" in argvs[3]
    assert "-d" in argvs[4]
    assert "-p" in argvs[5]
    flags = [llamada.kwargs.get("creationflags") for llamada in llamadas]
    assert flags == [subprocess.CREATE_NO_WINDOW] * len(llamadas)


def test_fuera_de_windows_no_pasa_creationflags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llamadas = _preparar(monkeypatch, "linux")
    _ejercitar(tmp_path)
    assert llamadas
    assert all("creationflags" not in llamada.kwargs for llamada in llamadas)
