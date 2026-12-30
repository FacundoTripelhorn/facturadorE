"""Launcher hook for the full rebuild from ARCA (backend must be stopped)."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..backup.seed_backup import SeedBackupError, seed_archive_path
from ..certificates.certificate import CertificateError
from ..certificates.fiscal_identity import FiscalIdentityError
from ..constants import ArcaEnvironment
from ..restore.from_seed import run_restore
from ..restore.reconstruct import ReconstructError
from ..restore.seed_import import SeedIdentityError
from ..runtime.profile import EnvironmentProfile, ProfileError
from .lock import LockHolder, ProfileLock, ProfileLockHeld

# Puerto sentinel solo para tomar el flock mientras corre el restore
# (no arranca un backend). Distinto de cualquier listen real.
_RESTORE_LOCK_PORT = 1

MENSAJE_PERFIL_OCUPADO = (
    "FacturadorE está abierto en este ambiente. Cerralo antes de restaurar."
)


class RestoreBusy(RuntimeError):
    """El perfil tiene un backend vivo. No se tocó nada."""


def _backend_session_healthy(holder: LockHolder, expected: ArcaEnvironment) -> bool:
    """True si ``holder`` sirve ``/health`` OK en el ambiente esperado.

    Misma semántica que ``ProcessSupervisor._holder_session_healthy``:
    flock libre + metadata displazada + health OK ⇒ backend huérfano vivo.
    """
    if holder.environment != expected.value:
        return False
    try:
        with urllib.request.urlopen(holder.health_url, timeout=1.0) as response:
            if response.status != 200:
                return False
            raw = response.read().decode("utf-8")
            payload: Any = json.loads(raw)
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ):
        return False
    if not isinstance(payload, dict):
        return False
    return (
        payload.get("status") == "ok" and payload.get("environment") == expected.value
    )


@contextmanager
def perfil_detenido(profile: EnvironmentProfile) -> Iterator[None]:
    """Lock del perfil mientras se escribe la restauración.

    Si el backend está vivo, no se adquiere el lock y no se escribe.
    """
    lock = ProfileLock(profile.paths.launcher_lock)
    try:
        lock.acquire(port=_RESTORE_LOCK_PORT, environment=profile.environment.value)
    except ProfileLockHeld as exc:
        raise RestoreBusy(MENSAJE_PERFIL_OCUPADO) from exc
    try:
        displaced = lock.displaced_holder
        ocupado = displaced is not None and _backend_session_healthy(
            displaced, profile.environment
        )
        if ocupado:
            lock.restore_displaced_holder()
            raise RestoreBusy(MENSAJE_PERFIL_OCUPADO)
        yield
    finally:
        lock.release()


def run_launcher_restore(
    environment: ArcaEnvironment,
    *,
    identity_path: Path,
    seed_path: Path | None = None,
    app_data_root: Path | None = None,
    wsfex_factory=None,
    print_fn: Callable[..., None] = print,
) -> int:
    """Stop-gated restore: refuses if the profile lock is held (backend live)."""
    try:
        profile = EnvironmentProfile.resolve(environment, app_data_root=app_data_root)
    except ProfileError as exc:
        print_fn(f"ERROR: {exc}", file=sys.stderr)
        return 2

    lock = ProfileLock(profile.paths.launcher_lock)
    try:
        lock.acquire(port=_RESTORE_LOCK_PORT, environment=environment.value)
    except ProfileLockHeld as exc:
        print_fn(
            "ERROR: el backend de este perfil está en marcha. "
            "Detener FacturadorE antes de restaurar desde backup "
            f"({exc}).",
            file=sys.stderr,
        )
        return 1

    try:
        # Launcher muerto + flock libre + backend huérfano sano: no wipe.
        displaced = lock.displaced_holder
        if displaced is not None and _backend_session_healthy(displaced, environment):
            lock.restore_displaced_holder()
            print_fn(
                f"ERROR: FacturadorE ({profile.display_name}) ya está "
                f"sirviendo en {displaced.base_url}/ sin un launcher activo. "
                "Cerrá esa instancia e intentá de nuevo.",
                file=sys.stderr,
            )
            return 1

        archive = seed_path or seed_archive_path(profile.paths)
        print_fn(f"Restaurando {profile.display_name} desde {archive}…")
        report = run_restore(
            environment.value,
            seed_path=archive,
            identity_path=identity_path,
            wsfex_factory=wsfex_factory,
        )
        print_fn(
            f"Listo: {report.inserted} comprobantes; "
            f"{len(report.gaps)} huecos conocidos."
        )
        return 0
    except (
        SeedBackupError,
        SeedIdentityError,
        ReconstructError,
        FiscalIdentityError,
        CertificateError,
    ) as exc:
        print_fn(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        lock.release()
