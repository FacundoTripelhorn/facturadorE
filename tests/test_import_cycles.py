"""No import cycles between the modules of ``runtime/``, ``storage/``,
``certificates/``, ``backup/``, ``restore/`` and ``invoicing/``.

Every import counts, including the ones inside a function: a deferred import
hides a cycle from Python at load time, but the two modules still depend on
each other. The graph is read with ``ast``, so no module is imported.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "facturador"
PACKAGE_NAME = PACKAGE_DIR.name
INIT_MODULE = "__init__"

# Packages whose modules must form an acyclic graph among themselves.
ACYCLIC_PACKAGES = (
    "runtime",
    "storage",
    "certificates",
    "backup",
    "restore",
    "invoicing",
)


def _module_name(path: Path) -> str:
    parts = path.relative_to(PACKAGE_DIR.parent).with_suffix("").parts
    return ".".join(part for part in parts if part != INIT_MODULE)


def _package_name(path: Path) -> str:
    module = _module_name(path)
    if path.stem == INIT_MODULE:
        return module
    return module.rpartition(".")[0]


def _imported_names(source: str, package: str) -> Iterable[str]:
    """Every module or ``module.name`` that ``source`` imports, made absolute.

    ``package`` is the package the source lives in, to resolve relative
    imports.
    """
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base_parts = package.split(".")
                base_parts = base_parts[: len(base_parts) - (node.level - 1)]
                if node.module:
                    base_parts.append(node.module)
                base = ".".join(base_parts)
            else:
                base = node.module or ""
            yield base
            yield from (f"{base}.{alias.name}" for alias in node.names)


def _graph(paths: Iterable[Path]) -> dict[str, set[str]]:
    by_name = {_module_name(path): path for path in paths}
    return {
        name: {
            imported
            for imported in _imported_names(
                path.read_text(encoding="utf-8"), _package_name(path)
            )
            if imported in by_name and imported != name
        }
        for name, path in by_name.items()
    }


def _pop_component(stack: list[str], on_stack: set[str], root: str) -> list[str]:
    """Pop the strongly connected component whose root is ``root``."""
    component: list[str] = []
    while True:
        member = stack.pop()
        on_stack.discard(member)
        component.append(member)
        if member == root:
            return component


def _cycles(graph: Mapping[str, set[str]]) -> list[list[str]]:
    """Strongly connected components with more than one module (Tarjan)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    found: list[list[str]] = []

    def visit(node: str) -> None:
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)
        for target in graph.get(node, set()):
            if target not in index:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in on_stack:
                low[node] = min(low[node], index[target])
        if low[node] != index[node]:
            return
        component = _pop_component(stack, on_stack, node)
        if len(component) > 1:
            found.append(sorted(component))

    for node in sorted(graph):
        if node not in index:
            visit(node)
    return found


def _acyclic_package_files() -> list[Path]:
    return [
        path
        for package in ACYCLIC_PACKAGES
        for path in sorted((PACKAGE_DIR / package).rglob("*.py"))
    ]


def test_no_import_cycles_in_the_domain_packages() -> None:
    cycles = _cycles(_graph(_acyclic_package_files()))
    assert not cycles, f"Import cycles in {ACYCLIC_PACKAGES}: {cycles}"


def test_every_acyclic_package_exists() -> None:
    missing = [p for p in ACYCLIC_PACKAGES if not (PACKAGE_DIR / p).is_dir()]
    assert not missing, f"Missing packages under {PACKAGE_NAME}/: {missing}"


def test_a_cycle_is_reported_with_its_members() -> None:
    graph = {
        "facturador.certificates.a": {"facturador.certificates.b"},
        "facturador.certificates.b": {"facturador.certificates.a"},
        "facturador.certificates.c": {"facturador.certificates.a"},
    }

    assert _cycles(graph) == [
        ["facturador.certificates.a", "facturador.certificates.b"]
    ]


def test_an_import_inside_a_function_is_read() -> None:
    source = "def f() -> None:\n    from .fiscal_identity import seal_fiscal_cuit\n"

    names = set(_imported_names(source, "facturador.certificates"))

    assert "facturador.certificates.fiscal_identity" in names
    assert "facturador.certificates.fiscal_identity.seal_fiscal_cuit" in names


def test_a_parent_relative_import_is_resolved() -> None:
    names = set(
        _imported_names("from ..runtime import profile\n", "facturador.storage")
    )

    assert "facturador.runtime.profile" in names
