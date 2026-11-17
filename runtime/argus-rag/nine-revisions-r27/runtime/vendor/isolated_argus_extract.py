"""Load Argus review_native_recovery as a separate module instance (never patch live import)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Callable

ARGUS = Path("/Users/rick/hermes-webui/runtime/argus-rag")
_ISOLATED_MODULE_NAME = "argus_review_native_recovery_isolated_v1"


def load_isolated_review_native_recovery():
    if str(ARGUS) not in sys.path:
        sys.path.insert(0, str(ARGUS))
    existing = sys.modules.get(_ISOLATED_MODULE_NAME)
    if existing is not None:
        return existing
    path = ARGUS / "review_native_recovery.py"
    spec = importlib.util.spec_from_file_location(_ISOLATED_MODULE_NAME, path)
    if spec is None or spec.loader is None:
        raise ImportError("Cannot load isolated review_native_recovery")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_ISOLATED_MODULE_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


def live_review_native_recovery():
    if str(ARGUS) not in sys.path:
        sys.path.insert(0, str(ARGUS))
    import review_native_recovery as rnr

    return rnr


def install_rotated_repair_on_isolated_module(
    isolated_mod: Any,
    cohort_entry: dict[str, Any],
) -> Callable[[], None]:
    """Patch repair only on isolated module; return restore callable."""
    from staged_rotated_vertical_repair import repair_zero_width_vertical_words_rotated

    original = isolated_mod.repair_zero_width_vertical_words
    enabled = bool(cohort_entry.get("staged_rotated_vertical_repair_v1"))

    def staged_repair(page, tp, words, chars, char_indices, mismatches, allow_short=False):
        if int(page.get_rotation() or 0) % 360 == 0:
            return original(page, tp, words, chars, char_indices, mismatches, allow_short=allow_short)
        if not enabled:
            return {}, list(mismatches), {}
        return repair_zero_width_vertical_words_rotated(
            page, tp, words, chars, char_indices, mismatches, allow_short=allow_short
        )

    isolated_mod.repair_zero_width_vertical_words = staged_repair

    def restore() -> None:
        isolated_mod.repair_zero_width_vertical_words = original

    return restore
