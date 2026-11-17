"""Rotated repair hook on isolated module (vendored)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_VENDOR = Path(__file__).resolve().parent / "vendor"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

from isolated_argus_extract import install_rotated_repair_on_isolated_module  # noqa: E402


def install_rotated_repair_on_isolated(isolated_mod: Any, cohort_entry: dict[str, Any]) -> Callable[[], None]:
    return install_rotated_repair_on_isolated_module(isolated_mod, cohort_entry)
