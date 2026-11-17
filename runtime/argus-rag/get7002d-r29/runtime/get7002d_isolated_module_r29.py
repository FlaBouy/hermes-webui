"""Load review_native_recovery as a fresh module instance (no shared sys.modules mutation)."""
from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType


def load_isolated_review_native_recovery(rnr_file: Path) -> ModuleType:
    rnr_file = rnr_file.resolve()
    if not rnr_file.is_file():
        raise FileNotFoundError(f"missing_review_native_recovery:{rnr_file}")
    name = f"_get7002d_isolated_rnr_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, rnr_file)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot_load:{rnr_file}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
