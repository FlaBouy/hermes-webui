#!/usr/bin/env python3
"""install_staged.sh Python phases (manifest already verified in shell)."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from _load_staged_api import bootstrap_provision_import


def _verify_manifest(manifest: Path, webui: Path, cand: Path) -> None:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for rel, expected in data.get("preimage", {}).items():
        path = webui / rel
        if not path.is_file():
            raise SystemExit(f"preimage missing: {path}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise SystemExit(f"preimage drift {rel}: expected {expected} got {actual}")
    for entry in data.get("files", []):
        path = Path(entry["path"])
        if not path.is_file():
            raise SystemExit(f"manifest file missing: {path}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != entry["sha256"]:
            raise SystemExit(f"staged artifact drift {path.name}: manifest mismatch")


def cmd_preflight(webui: Path, home: Path, cand: Path) -> None:
    import os

    os.environ.setdefault(
        "HERMES_WEBUI_DEFAULT_WORKSPACE", str((webui / "workspace").resolve())
    )
    bootstrap_provision_import(webui, cand)
    from api.pa_brief_auto_prepare_provision import preflight_cron_job, preflight_install

    preflight_install(webui)
    preflight_cron_job(home)
    print("install preflight ok")


def cmd_backup_cron(webui: Path, home: Path, cand: Path, out: Path) -> None:
    import os

    os.environ.setdefault(
        "HERMES_WEBUI_DEFAULT_WORKSPACE", str((webui / "workspace").resolve())
    )
    bootstrap_provision_import(webui, cand)
    from api.pa_brief_auto_prepare_provision import backup_owned_cron_job

    job = backup_owned_cron_job(home)
    if job is not None:
        out.write_text(json.dumps(job, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("cron backup ok")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("verify-manifest", "preflight", "backup-cron"))
    parser.add_argument("webui_root")
    parser.add_argument("hermes_home")
    parser.add_argument("candidate_root")
    parser.add_argument("cron_backup_out", nargs="?")
    args = parser.parse_args()
    webui = Path(args.webui_root).expanduser().resolve()
    home = Path(args.hermes_home).expanduser().resolve()
    cand = Path(args.candidate_root).expanduser().resolve()
    manifest = cand.parent / "daily-brief-auto-manifest.json"
    if args.command == "verify-manifest":
        if not manifest.is_file():
            raise SystemExit(f"Missing manifest: {manifest}")
        _verify_manifest(manifest, webui, cand)
        print("preimage and staged manifest ok")
        return 0
    if args.command == "preflight":
        cmd_preflight(webui, home, cand)
        return 0
    if args.command == "backup-cron":
        if not args.cron_backup_out:
            raise SystemExit("backup-cron requires output path")
        cmd_backup_cron(webui, home, cand, Path(args.cron_backup_out))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
