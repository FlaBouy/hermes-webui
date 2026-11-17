"""Install NR27 extensions from vendored lane copy (no task worktree at extract time)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_VENDOR = Path(__file__).resolve().parent / "vendor"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

from isolated_argus_nine_revisions_extensions import install_nine_revisions_extensions  # noqa: E402


def install_nr27_extensions_on_isolated(isolated_mod: Any) -> Callable[[], None]:
    return install_nine_revisions_extensions(isolated_mod)
