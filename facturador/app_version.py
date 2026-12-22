"""Installed app version: the tag baked into the exe, or ``dev`` from source.

The footer and the on-demand update check both read this. Neither talks to
GitHub; only Diagnóstico does that, and only when the user asks.
"""

from __future__ import annotations

import re

from .launcher.frozen import build_version

# Outside the exe, and the prefix of a ``dev-<sha>`` build.
DEV_VERSION = "dev"
_DEV_BUILD = re.compile(rf"^{DEV_VERSION}(?:-[0-9a-fA-F]+)?$")
_VERSION_PREFIX = "v"
RELEASE_TAG = re.compile(rf"^{_VERSION_PREFIX}(\d+)\.(\d+)\.(\d+)$")


def installed_version() -> str:
    """Tag baked into the exe, or ``dev`` when running from source."""
    bundled = build_version()
    if bundled:
        return bundled
    return DEV_VERSION


def is_development_version(text: str) -> bool:
    """True for ``dev`` and ``dev-<sha>`` builds, which are not compared."""
    return _DEV_BUILD.fullmatch(text) is not None


def release_parts(tag: str) -> tuple[int, int, int] | None:
    """Numeric ``vX.Y.Z`` parts, or None when ``tag`` is not a release."""
    match = RELEASE_TAG.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)
