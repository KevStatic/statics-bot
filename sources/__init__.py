"""Hackathon sources.

Every public module in this package is a source. A source module defines:

    NAME: str          short id used in Hackathon.id and seen.json, e.g. "devpost"
    DISPLAY_NAME: str  shown in the embed footer, e.g. "Devpost"
    COLOR: int         embed colour, e.g. 0x3770FF
    fetch() -> list[Hackathon]

Modules whose names start with "_" are helpers and are skipped.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType


def module_names() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_"))


def load(name: str) -> ModuleType:
    return importlib.import_module(f"{__name__}.{name}")
