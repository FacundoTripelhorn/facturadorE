"""Operating systems the packaged app is built for.

The ``sys.platform`` values the launcher branches on for the bundle layout,
the bundled tool names and the window quirks of each OS. Checks that must
narrow types for mypy (imports of ``winreg``, ``msvcrt``, ``fcntl``) keep
the literal, as the shared code rules allow.
"""

from __future__ import annotations

from enum import StrEnum


class Platform(StrEnum):
    """``sys.platform`` of each OS FacturadorE ships an app for."""

    WINDOWS = "win32"
    MACOS = "darwin"
