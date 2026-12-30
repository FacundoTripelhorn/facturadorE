"""Ruff checks the function limits of ``docs/agent/rules/thresholds.md``:
cyclomatic complexity (``C901``), branches (``PLR0912``) and statements
(``PLR0915``).

The functions that were already over a limit are listed by file in
``per-file-ignores``. These tests keep that list honest: a new function over
a limit fails anywhere else, every listed file exists, and every listed rule
is still broken by its file, so the list only shrinks.

Each probe feeds ruff a generated module through stdin with a path inside the
repository, so the rules are checked with the repository's own configuration
and no file is written.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = REPO_ROOT / "pyproject.toml"
THRESHOLDS_DOC = REPO_ROOT / "docs" / "agent" / "rules" / "thresholds.md"

COMPLEXITY = "C901"
BRANCHES = "PLR0912"
STATEMENTS = "PLR0915"
FUNCTION_RULES = (COMPLEXITY, BRANCHES, STATEMENTS)

# A module path that no exception covers.
UNLISTED_MODULE = "facturador/probe.py"

# One row of the Python table in thresholds.md: "| ... | 10 | ruff `C901` ...".
THRESHOLD_ROW = re.compile(r"^\|[^|]+\|\s*(\d+)\s*\|\s*ruff `([A-Z]+\d+)`")


def _ruff_config() -> dict:
    with PYPROJECT.open("rb") as handle:
        return tomllib.load(handle)["tool"]["ruff"]["lint"]


def _listed_exceptions() -> dict[str, list[str]]:
    ignores: dict[str, list[str]] = _ruff_config()["per-file-ignores"]
    return {
        path: [code for code in codes if code in FUNCTION_RULES]
        for path, codes in ignores.items()
        if any(code in FUNCTION_RULES for code in codes)
    }


def _ruff_codes(args: list[str], source: str | None = None) -> list[str]:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--no-cache",
            "--output-format",
            "json",
            *args,
        ],
        input=source,
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    return [item["code"] for item in json.loads(result.stdout)]


def _probe(path: str, source: str) -> list[str]:
    return _ruff_codes(["--stdin-filename", path, "-"], source)


def _function_with_ifs(count: int) -> str:
    body = "".join(f"    if x == {n}:\n        return {n}\n" for n in range(count))
    return f"def f(x: int) -> int:\n{body}    return -1\n"


def _function_with_statements(count: int) -> str:
    body = "".join(f"    a{n} = {n}\n" for n in range(count))
    return f"def f() -> None:\n{body}"


# The lint section of pyproject.toml holds each limit under these keys.
CONFIGURED_LIMITS = {
    COMPLEXITY: ("mccabe", "max-complexity"),
    BRANCHES: ("pylint", "max-branches"),
    STATEMENTS: ("pylint", "max-statements"),
}


def _configured_limit(rule: str) -> int:
    section, key = CONFIGURED_LIMITS[rule]
    return int(_ruff_config()[section][key])


def test_limits_match_thresholds_doc() -> None:
    documented: dict[str, int] = {}
    for line in THRESHOLDS_DOC.read_text(encoding="utf-8").splitlines():
        match = THRESHOLD_ROW.match(line)
        if match:
            documented[match.group(2)] = int(match.group(1))
    for rule in FUNCTION_RULES:
        assert _configured_limit(rule) == documented[rule], rule


def test_rules_are_selected() -> None:
    selected = _ruff_config()["select"]
    for rule in FUNCTION_RULES:
        assert rule in selected


@pytest.mark.parametrize(
    ("source", "rule"),
    [
        (_function_with_ifs(_configured_limit(COMPLEXITY)), COMPLEXITY),
        (_function_with_ifs(_configured_limit(BRANCHES) + 1), BRANCHES),
        (_function_with_statements(_configured_limit(STATEMENTS) + 1), STATEMENTS),
    ],
)
def test_new_function_over_a_limit_fails(source: str, rule: str) -> None:
    assert rule in _probe(UNLISTED_MODULE, source)


@pytest.mark.parametrize(
    "source",
    [
        _function_with_ifs(_configured_limit(COMPLEXITY) - 1),
        _function_with_statements(_configured_limit(STATEMENTS)),
    ],
)
def test_function_at_the_limit_passes(source: str) -> None:
    hits = _probe(UNLISTED_MODULE, source)
    assert not [code for code in hits if code in FUNCTION_RULES]


def _function_over_every_limit() -> str:
    branches = "".join(
        f"    if x == {n}:\n        return {n}\n"
        for n in range(_configured_limit(BRANCHES) + 1)
    )
    statements = "".join(
        f"    a{n} = {n}\n" for n in range(_configured_limit(STATEMENTS) + 1)
    )
    return f"def f(x: int) -> int:\n{statements}{branches}    return -1\n"


@pytest.mark.parametrize("path", sorted(_listed_exceptions()))
def test_listed_file_skips_only_its_own_rules(path: str) -> None:
    listed = _listed_exceptions()[path]
    hits = _probe(path, _function_over_every_limit())
    for rule in FUNCTION_RULES:
        assert (rule in hits) is (rule not in listed), rule


@pytest.mark.parametrize("path", sorted(_listed_exceptions()))
def test_listed_file_exists(path: str) -> None:
    assert (REPO_ROOT / path).is_file(), f"{path} moved: update per-file-ignores"


@pytest.mark.parametrize("path", sorted(_listed_exceptions()))
def test_listed_file_still_needs_each_rule(path: str) -> None:
    codes = _ruff_codes(
        [
            "--select",
            ",".join(FUNCTION_RULES),
            "--config",
            "lint.per-file-ignores = {}",
            path,
        ]
    )
    for rule in _listed_exceptions()[path]:
        assert rule in codes, f"{path} no longer breaks {rule}: drop it from the list"
