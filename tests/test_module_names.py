"""Guard against repeated module names inside ``facturador/``.

Two modules with the same file name are only allowed when they are the same
feature in different layers (``api/clients.py`` and ``repo/clients.py``):
each copy must sit directly in one of ``LAYER_PACKAGES`` (a folder holds a
file name only once, so the copies are always in different layers).
Different things get different names.

``KNOWN_REPEATS`` lists the repeated names that existed when this guard was
added, with their exact paths. The restructuring of the package removes them
one by one, and each removal must also drop or update its entry here: an
entry whose paths no longer match the tree fails, so the list only shrinks.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "facturador"

# Python's own file names, repeated by design in every package.
DUNDER_MODULES = frozenset({"__init__", "__main__"})

# Packages that split a layer into one module per feature. The same name in
# two of them is the same feature seen from two layers.
LAYER_PACKAGES = frozenset({"api", "repo", "web/routes"})

KNOWN_REPEATS: dict[str, frozenset[str]] = {
    "backup": frozenset({"api/backup.py", "backup.py"}),
    "clients": frozenset({"api/clients.py", "repo/clients.py"}),
    "constants": frozenset({"constants.py", "web/constants.py"}),
    "emisores": frozenset({"repo/emisores.py", "web/routes/emisores.py"}),
    "invoices": frozenset({"api/invoices.py", "repo/invoices.py"}),
    "orden_pago": frozenset({"orden_pago.py", "web/routes/orden_pago.py"}),
    "params": frozenset({"api/params.py", "repo/params.py"}),
    "production_ack": frozenset({"launcher/production_ack.py", "production_ack.py"}),
    "registry": frozenset({"api/registry.py", "pdf/registry.py"}),
    "settings": frozenset({"repo/settings.py", "settings.py"}),
    "setup": frozenset({"api/setup.py", "setup.py", "web/routes/setup.py"}),
}


def _modules_by_name(root: Path) -> dict[str, frozenset[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for path in root.rglob("*.py"):
        if path.stem in DUNDER_MODULES:
            continue
        found[path.stem].add(path.relative_to(root).as_posix())
    return {name: frozenset(paths) for name, paths in found.items()}


def _package_of(relative_path: str) -> str:
    return relative_path.rpartition("/")[0]


def _same_feature_across_layers(paths: frozenset[str]) -> bool:
    return all(_package_of(path) in LAYER_PACKAGES for path in paths)


def _repeated(modules: dict[str, frozenset[str]]) -> dict[str, frozenset[str]]:
    return {name: paths for name, paths in modules.items() if len(paths) > 1}


def _new_repeats(modules: dict[str, frozenset[str]]) -> dict[str, list[str]]:
    return {
        name: sorted(paths)
        for name, paths in _repeated(modules).items()
        if name not in KNOWN_REPEATS and not _same_feature_across_layers(paths)
    }


def _stale_known_repeats(modules: dict[str, frozenset[str]]) -> dict[str, list[str]]:
    return {
        name: sorted(modules.get(name, frozenset()))
        for name, listed in KNOWN_REPEATS.items()
        if modules.get(name, frozenset()) != listed
    }


def test_no_new_repeated_module_names() -> None:
    new = _new_repeats(_modules_by_name(PACKAGE_DIR))
    assert not new, (
        "Repeated module names in facturador/ (rename one of them, or keep the "
        f"same feature in different packages of LAYER_PACKAGES): {new}"
    )


def test_known_repeats_match_the_tree() -> None:
    stale = _stale_known_repeats(_modules_by_name(PACKAGE_DIR))
    assert not stale, (
        "KNOWN_REPEATS is out of date: update or drop these entries so the "
        f"list matches the files that exist today: {stale}"
    )


def test_same_feature_across_layers_is_allowed() -> None:
    modules = {"health": frozenset({"api/health.py", "repo/health.py"})}

    assert _new_repeats(modules) == {}


def test_repeat_outside_the_layers_is_rejected() -> None:
    modules = {"helpers": frozenset({"helpers.py", "web/helpers.py"})}

    assert _new_repeats(modules) == {"helpers": ["helpers.py", "web/helpers.py"]}


def test_repeat_in_a_subpackage_of_a_layer_is_rejected() -> None:
    modules = {"health": frozenset({"api/health.py", "api/v2/health.py"})}

    assert _new_repeats(modules) == {"health": ["api/health.py", "api/v2/health.py"]}


def test_known_repeat_that_changed_is_reported() -> None:
    modules = {"settings": frozenset({"settings.py", "storage/settings.py"})}

    assert _stale_known_repeats(modules)["settings"] == [
        "settings.py",
        "storage/settings.py",
    ]
