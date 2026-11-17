"""Default-dry-run Bishop deployment operator — validates frozen package only unless explicitly executed."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class OperatorResult:
    dry_run: bool
    executed: bool
    ok: bool
    errors: list[str]
    plan: dict[str, Any]


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_pins(pins: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    for rel, expected in (pins.get("content_sha256") or {}).items():
        base = Path(pins["package_root"])
        fp = base / rel
        if not fp.is_file():
            errs.append(f"missing:{rel}")
            continue
        if _sha256_file(fp) != expected:
            errs.append(f"hash_mismatch:{rel}")
    allow = pins.get("source_allowlist") or []
    for entry in allow:
        sp = Path(entry["path"])
        if not sp.is_file():
            errs.append(f"source_missing:{entry.get('source_hash')}")
        elif _sha256_file(sp) != entry["source_hash"]:
            errs.append(f"source_hash_mismatch:{entry.get('source_hash')}")
    return errs


def run_guarded_deployment(
    package: dict,
    *,
    root_approval_uuid: str | None = None,
    exclusive_intent_id: str | None = None,
    execute: bool = False,
    dry_run: bool = True,
) -> OperatorResult:
    """Validate package pins; optional execute copies staged tree to CAS target (offline lane only)."""
    errors: list[str] = []
    if dry_run and execute:
        errors.append("dry_run_and_execute_mutually_exclusive")
    if execute and not dry_run:
        if not root_approval_uuid:
            errors.append("missing_root_approval_uuid")
        if not exclusive_intent_id:
            errors.append("missing_exclusive_intent_id")
        try:
            uuid.UUID(str(root_approval_uuid))
        except (ValueError, TypeError):
            errors.append("invalid_root_approval_uuid")
    if package.get("promotion_approved"):
        errors.append("package_marked_promotion_approved_must_be_false_for_cursor_lane")
    pins = package.get("immutable_pins") or {}
    errors.extend(_verify_pins(pins))
    op = package.get("deployment_operator") or {}
    if op.get("default_dry_run") is not True:
        errors.append("operator_must_default_dry_run")
    target = Path(op.get("cas_staging_target") or "")
    plan = {
        "exclusive_intent_id": exclusive_intent_id,
        "root_approval_uuid": root_approval_uuid,
        "cas_staging_target": str(target) if target else None,
        "backup_before_pin": op.get("backup_before_pin"),
        "fsync": op.get("fsync"),
        "post_image_verify": op.get("post_image_verify"),
        "files_to_promote": len(pins.get("content_sha256") or {}),
    }
    executed = False
    if execute and not dry_run and not errors:
        backup_root = Path(op.get("backup_root") or "")
        backup_root.mkdir(parents=True, exist_ok=True)
        backup_dir = backup_root / f"pre-{exclusive_intent_id}-{root_approval_uuid}"
        if target.is_dir() and op.get("backup_before_pin"):
            shutil.copytree(target, backup_dir, dirs_exist_ok=True)
        cas_root = Path(op.get("cas_content_root") or "")
        for rel in pins.get("content_sha256") or {}:
            src = Path(pins["package_root"]) / rel
            dst = cas_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            if op.get("fsync"):
                with dst.open("rb") as f:
                    os.fsync(f.fileno())
            if _sha256_file(dst) != pins["content_sha256"][rel]:
                errors.append(f"post_image_mismatch:{rel}")
        executed = True
    return OperatorResult(
        dry_run=dry_run or not execute,
        executed=executed,
        ok=len(errors) == 0,
        errors=errors,
        plan=plan,
    )
