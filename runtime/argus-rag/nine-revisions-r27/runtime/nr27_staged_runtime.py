"""Staged nine-revisions extract on isolated review_native_recovery instance."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from review_readiness import NotReady, validate_manifest


def run_nr27_staged_core_extract(
    isolated_mod: Any,
    isolated_core: Callable[..., Any],
    path: str,
    state: Callable[[str], None],
    *,
    review_root: Path,
    entry: dict[str, Any],
) -> tuple[str, dict] | None:
    os.environ["ARGUS_REVIEW_STATE_DIR"] = str(review_root)
    from nr27_extensions import install_nr27_extensions_on_isolated
    from nr27_rotated_repair import install_rotated_repair_on_isolated

    restore_ext = install_nr27_extensions_on_isolated(isolated_mod)
    restore_repair = install_rotated_repair_on_isolated(isolated_mod, entry)
    try:
        try:
            result = isolated_core(str(Path(path).resolve()), state, _root=str(review_root))
        except NotReady as exc:
            manifest = exc.manifest or {}
            if manifest.get("pages"):
                try:
                    validate_manifest(manifest, entry["source_hash"], source_path=str(path))
                    text = "\n\n".join(p["text"] for p in manifest["pages"])
                    return text, manifest
                except NotReady:
                    pass
            raise
        if result is None:
            return None
        text, manifest = result
        validate_manifest(manifest, entry["source_hash"], source_path=str(path))
        return text, manifest
    finally:
        restore_ext()
        restore_repair()
