"""Load review_native_recovery as a fresh module instance."""
from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType


def load_isolated_review_native_recovery(rnr_file: Path) -> ModuleType:
    if not rnr_file.is_file():
        raise FileNotFoundError(f"missing_review_native_recovery:{rnr_file}")
    name = f"_nr27_isolated_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, rnr_file)
    if spec is None or spec.loader is None:
        raise ImportError("cannot_load_isolated_rnr")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod
