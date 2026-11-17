#!/usr/bin/env python3
"""One-shot emitter for private tablet-remote guard artifacts (not imported by product)."""

from __future__ import annotations

import hashlib
import json
import shutil
import stat
import textwrap
from pathlib import Path

WORKDIR = Path(
    "/Users/rick/Documents/Codex/2026-10-10/files-pasted-by-the-user-october/work/tablet-remote"
)

ACTIVATE = textwrap.dedent(
    r'''
#!/usr/bin/env python3
"""Guarded activation for ai.biggy.webui Warthog Tailscale Serve allowlist.

Default: preflight only (no mutation). Use --activate to apply candidate plist.
Use --rollback to restore private preimage. Writes sanitized JSON receipt.

Hermes operational executor only; task t_0f594dfe.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PREIMAGE_SHA256 = "7190fc03ecae160400a767b81d06a85cf04c9e96ac9179bd4600362fea4fd322"
CANDIDATE_SHA256 = "b93e20b2900381c06ee2423917b7d1c344852a5c90ca96aed33a1d547e14b8a6"

WARTHOG_V4 = "100.81.92.81"
WARTHOG_V6 = "fd7a:115c:a1e0::435:5c52"
SERVE_DEVICES_KEY = "HERMES_WEBUI_TAILSCALE_SERVE_DEVICES"

LABEL = "ai.biggy.webui"
PROGRAM_MARKER = "/Users/rick/hermes-webui/server.py"
HEALTH_PORTS = (8790, 8787)
HTTPS_PROBE = "https://smedley.tail061f03.ts.net:8790/"
PTT_STATUS_URL = "http://127.0.0.1:5004/ptt/status"
KNOWN_PTT_PHASES = frozenset({"idle", "listening", "processing", "speaking", "error"})
BUSY_PTT_PHASES = frozenset({"listening", "processing", "speaking"})

WORKDIR = Path(__file__).resolve().parent
PREIMAGE = WORKDIR / "ai.biggy.webui.plist.preimage-20261010T0446CDT"
CANDIDATE = WORKDIR / "ai.biggy.webui.plist.candidate-20261010T0446CDT"


def _uid() -> int:
    return os.getuid()


def _domain() -> str:
    return f"gui/{_uid()}"


def _service_id() -> str:
    return f"{_domain()}/{LABEL}"


def _live_plist() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _device_tokens(raw: str) -> list[str]:
    return [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]


def verify_semantic_device_diff(preimage: Path, candidate: Path) -> dict:
    with preimage.open("rb") as handle:
        pre = plistlib.load(handle)
    with candidate.open("rb") as handle:
        cand = plistlib.load(handle)
    pre_env = pre.get("EnvironmentVariables") or {}
    cand_env = cand.get("EnvironmentVariables") or {}
    changed = [k for k in sorted(set(pre_env) | set(cand_env)) if pre_env.get(k) != cand_env.get(k)]
    if changed != [SERVE_DEVICES_KEY]:
        raise SystemExit(f"semantic verify failed: env keys changed {changed!r}")
    for key in set(pre) | set(cand):
        if key == "EnvironmentVariables":
            continue
        if pre.get(key) != cand.get(key):
            raise SystemExit(f"semantic verify failed: top-level key {key!r} differs")
    old = _device_tokens(str(pre_env[SERVE_DEVICES_KEY]))
    new = _device_tokens(str(cand_env[SERVE_DEVICES_KEY]))
    added = set(new) - set(old)
    removed = set(old) - set(new)
    if added != {WARTHOG_V4, WARTHOG_V6} or removed:
        raise SystemExit(f"semantic verify failed: added={added!r} removed={removed!r}")
    return {"added": sorted(added), "removed": [], "device_count_before": len(old), "device_count_after": len(new)}


def _http_json(url: str, timeout: float = 8.0) -> dict:
    request = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"expected JSON object from {url}")
    return data


def check_deep_health(port: int) -> dict:
    payload = _http_json(f"http://127.0.0.1:{port}/health?deep=1", timeout=12.0)
    status = str(payload.get("status", "")).lower()
    runs = int(payload.get("active_runs") or 0)
    streams = int(payload.get("active_streams") or 0)
    if status != "ok" or runs != 0 or streams != 0:
        raise SystemExit(
            f"health:{port} not idle ok (status={payload.get('status')!r} "
            f"active_runs={runs} active_streams={streams})"
        )
    return {"port": port, "status": status, "active_runs": runs, "active_streams": streams}


def check_ptt_idle() -> dict:
    payload = _http_json(PTT_STATUS_URL, timeout=5.0)
    if "phase" not in payload or not isinstance(payload["phase"], str):
        raise SystemExit("PTT schema unknown: missing string phase (fail closed)")
    phase = payload["phase"].strip().lower()
    if phase not in KNOWN_PTT_PHASES:
        raise SystemExit(f"PTT schema unknown: phase={phase!r}")
    for key in ("unacked", "pending", "active_requests"):
        if key in payload:
            value = payload[key]
            if isinstance(value, (int, float)) and value != 0:
                raise SystemExit(f"PTT not idle: {key}={value}")
            if isinstance(value, bool) and value:
                raise SystemExit(f"PTT not idle: {key}=true")
            if isinstance(value, (list, dict)) and len(value) != 0:
                raise SystemExit(f"PTT not idle: {key} non-empty")
    if phase in BUSY_PTT_PHASES:
        raise SystemExit(f"PTT busy phase={phase!r}")
    if phase == "error":
        raise SystemExit("PTT phase=error (fail closed until idle)")
    if phase != "idle":
        raise SystemExit(f"PTT not idle phase={phase!r}")
    return {"endpoint": PTT_STATUS_URL, "phase": phase, "pedal_alive": payload.get("pedal_alive")}


def confirm_launch_service() -> dict:
    service = _service_id()
    try:
        subprocess.run(
            ["launchctl", "print", service],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"launch service missing: {service}") from exc
    live = _live_plist()
    if not live.is_file():
        raise SystemExit(f"live plist missing: {live}")
    with live.open("rb") as handle:
        data = plistlib.load(handle)
    args = list(data.get("ProgramArguments") or [])
    joined = " ".join(str(a) for a in args)
    if LABEL not in (data.get("Label") or ""):
        raise SystemExit("live plist Label mismatch")
    if PROGRAM_MARKER not in joined:
        raise SystemExit("live plist ProgramArguments do not target hermes-webui server.py")
    return {"label": LABEL, "service": service, "live_plist": str(live), "program_arguments_ok": True}


def _listeners_on(port: int) -> list[str]:
    proc = subprocess.run(
        ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [line for line in proc.stdout.splitlines() if "LISTEN" in line]
    return lines


def preflight(receipt: dict) -> None:
    live = _live_plist()
    if sha256_file(live) != PREIMAGE_SHA256:
        raise SystemExit(
            f"live plist sha mismatch (expected preimage {PREIMAGE_SHA256}, got {sha256_file(live)})"
        )
    if sha256_file(PREIMAGE) != PREIMAGE_SHA256:
        raise SystemExit("private preimage sha mismatch")
    if sha256_file(CANDIDATE) != CANDIDATE_SHA256:
        raise SystemExit("private candidate sha mismatch")
    receipt["semantic_device_diff"] = verify_semantic_device_diff(PREIMAGE, CANDIDATE)
    receipt["launch"] = confirm_launch_service()
    receipt["health"] = [check_deep_health(p) for p in HEALTH_PORTS]
    receipt["ptt"] = check_ptt_idle()
    receipt["listeners_8790_before"] = _listeners_on(8790)


def _atomic_install_plist(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copy2(source, tmp)
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        os.replace(tmp, target)
        os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _service_loaded() -> bool:
    return subprocess.run(["launchctl", "print", _service_id()], capture_output=True).returncode == 0


def _bootout_service() -> None:
    service = _service_id()
    if not _service_loaded():
        raise SystemExit(f"launchctl service not loaded: {service}")
    proc = subprocess.run(["launchctl", "bootout", service], capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"launchctl bootout failed ({proc.returncode}): {proc.stderr.strip()}")


def _bootstrap_service(plist: Path) -> None:
    domain = _domain()
    proc = subprocess.run(
        ["launchctl", "bootstrap", domain, str(plist)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"launchctl bootstrap failed ({proc.returncode}): {proc.stderr.strip()}")


def _wait_health(port: int, attempts: int = 30, delay: float = 1.0) -> dict:
    last_error = None
    for _ in range(attempts):
        try:
            return check_deep_health(port)
        except SystemExit as exc:
            last_error = str(exc)
            time.sleep(delay)
    raise SystemExit(f"post health:{port} timeout: {last_error}")


def _https_probe() -> dict:
    request = urllib.request.Request(HTTPS_PROBE, method="GET")
    with urllib.request.urlopen(request, timeout=15.0) as response:
        code = response.getcode()
    if code != 200:
        raise SystemExit(f"HTTPS probe failed code={code}")
    return {"url": HTTPS_PROBE, "http_code": code}


def _process_devices_allowlist() -> dict:
    proc = subprocess.run(["lsof", "-t", "-iTCP:8790", "-sTCP:LISTEN"], capture_output=True, text=True)
    pid = (proc.stdout.strip().splitlines() or [""])[0]
    if not pid.isdigit():
        raise SystemExit("no listener pid on 8790")
    env_proc = subprocess.run(["ps", "eww", "-p", pid], capture_output=True, text=True, check=True)
    devices_line = ""
    for token in env_proc.stdout.replace("\n", " ").split(" "):
        if token.startswith("HERMES_WEBUI_TAILSCALE_SERVE_DEVICES="):
            devices_line = token.split("=", 1)[1]
            break
    if not devices_line:
        raise SystemExit("running process missing HERMES_WEBUI_TAILSCALE_SERVE_DEVICES")
    has_v4 = WARTHOG_V4 in devices_line
    has_v6 = WARTHOG_V6.lower() in devices_line.lower()
    if not (has_v4 and has_v6):
        raise SystemExit("post env allowlist missing Warthog tokens")
    return {"pid": int(pid), "warthog_v4": has_v4, "warthog_v6": has_v6}


def activate(receipt: dict) -> None:
    preflight(receipt)
    live = _live_plist()
    backup = WORKDIR / f"ai.biggy.webui.plist.live-backup-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    shutil.copy2(live, backup)
    os.chmod(backup, stat.S_IRUSR | stat.S_IWUSR)
    receipt["live_backup"] = str(backup)
    receipt["live_backup_sha256"] = sha256_file(backup)
    try:
        _atomic_install_plist(CANDIDATE, live)
        if sha256_file(live) != CANDIDATE_SHA256:
            raise SystemExit("installed plist sha mismatch after copy")
        _bootout_service()
        _bootstrap_service(live)
        receipt["post_health_8790"] = _wait_health(8790)
        receipt["post_health_8787"] = check_deep_health(8787)
        receipt["https_probe"] = _https_probe()
        receipt["listeners_8790_after"] = _listeners_on(8790)
        receipt["serve_devices_env"] = _process_devices_allowlist()
    except Exception:
        receipt["activation_failed"] = True
        _atomic_install_plist(PREIMAGE, live)
        if _service_loaded():
            _bootout_service()
        _bootstrap_service(live)
        raise
    receipt["activation_failed"] = False


def rollback(receipt: dict) -> None:
    if sha256_file(PREIMAGE) != PREIMAGE_SHA256:
        raise SystemExit("rollback aborted: preimage sha mismatch")
    live = _live_plist()
    backup = WORKDIR / f"ai.biggy.webui.plist.rollback-backup-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    if live.is_file():
        shutil.copy2(live, backup)
        os.chmod(backup, stat.S_IRUSR | stat.S_IWUSR)
        receipt["rollback_backup"] = str(backup)
    _atomic_install_plist(PREIMAGE, live)
    _bootout_service()
    _bootstrap_service(live)
    receipt["post_rollback_health_8790"] = _wait_health(8790)
    receipt["live_sha256"] = sha256_file(live)


def write_receipt(name: str, payload: dict) -> Path:
    path = WORKDIR / name
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--activate", action="store_true", help="Apply candidate and reload ai.biggy.webui")
    parser.add_argument("--rollback", action="store_true", help="Restore private preimage and reload")
    parser.add_argument("--preflight", action="store_true", help="Preflight only (default)")
    args = parser.parse_args()
    if args.activate and args.rollback:
        print("choose only one of --activate or --rollback", file=sys.stderr)
        return 2
    receipt = {
        "task_id": "t_0f594dfe",
        "label": LABEL,
        "mode": "rollback" if args.rollback else ("activate" if args.activate else "preflight"),
        "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        if args.rollback:
            rollback(receipt)
        elif args.activate:
            activate(receipt)
        else:
            preflight(receipt)
        receipt["ok"] = True
    except SystemExit as exc:
        receipt["ok"] = False
        receipt["error"] = str(exc)
        write_receipt("tablet-remote-guard-receipt.json", receipt)
        print(receipt["error"], file=sys.stderr)
        return 1
    path = write_receipt("tablet-remote-guard-receipt.json", receipt)
    print(f"ok receipt={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
)

TEST_BODY = Path("/Users/rick/hermes-webui/work/_tablet_test_body.py")
# test body written separately below in emit main

RELEASE_GUARD = """# Tablet Remote release guard — task `t_0f594dfe`

**Phase:** Guard scripts and tests prepared only (no activation executed by Cursor).

## Script hashes (SHA-256)

Populated by `tablet_remote_guard_emit.py` run — see `tablet-remote-guard-manifest.json` in this directory.

## Preflight contract

| Check | Requirement |
|-------|-------------|
| Live plist | SHA-256 equals preimage `7190fc03…fd322` before activate |
| Candidate | SHA-256 `b93e20b2…4b8a6` |
| Semantic diff | Only `HERMES_WEBUI_TAILSCALE_SERVE_DEVICES`; add Warthog v4/v6 only |
| Launch label | `ai.biggy.webui` only; `ProgramArguments` includes `hermes-webui/server.py` |
| Health | `GET /health?deep=1` on **8790** and **8787**: `status=ok`, `active_runs=0`, `active_streams=0` |
| PTT | `GET http://127.0.0.1:5004/ptt/status` — known schema (`phase` string in `ptt_bridge.VALID_PHASES`); must be `idle`; `listening`/`processing`/`speaking`/`error` fail; optional `unacked`/`pending`/`active_requests` if present must be empty/zero |
| Reload | `launchctl bootout gui/$UID/ai.biggy.webui` then `launchctl bootstrap` — **not** kickstart-only |

## Classifier tests

```bash
cd /Users/rick/hermes-webui
./scripts/test.sh /Users/rick/Documents/Codex/2026-10-10/files-pasted-by-the-user-october/work/tablet-remote/test_tablet_remote_tailscale_serve_devices.py -q
```

12 tests including **wrong-owner** (`owner-rejected`) and **wrong-host** (`host-rejected`).

## Executor commands (Hermes operational — not run here)

```bash
# Preflight
python3 .../tablet-remote-activate-ai-biggy-webui.py --preflight

# Activate (after idle + owner approval)
python3 .../tablet-remote-activate-ai-biggy-webui.py --activate

# Rollback
python3 .../tablet-remote-activate-ai-biggy-webui.py --rollback
```

Receipt: `tablet-remote-guard-receipt.json` (mode 0600, sanitized).

## Actual-device limit

Warthog tailnet offline — post-activate tablet browser verification still required separately.

## Preflight snapshot (2026-10-10, read-only)

- Health **8790/8787**: `ok`, `active_runs=0`, `active_streams=0` when probed.
- **PTT** (`http://127.0.0.1:5004/ptt/status`): `phase=error` → preflight **correctly fails closed** until pedal/bridge returns `phase=idle` (not a schema-unknown case).
- Live plist SHA matched preimage before probe; semantic device diff verified.

## Rollback operation (explicit)

```bash
python3 .../tablet-remote-activate-ai-biggy-webui.py --rollback
```

Restores private preimage `7190fc03…` via atomic install + checked `bootout`/`bootstrap` on `ai.biggy.webui` only.
"""


def chmod600(path: Path) -> None:
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    WORKDIR.mkdir(parents=True, exist_ok=True)
    activate_path = WORKDIR / "tablet-remote-activate-ai-biggy-webui.py"
    activate_path.write_text(ACTIVATE.lstrip("\n"), encoding="utf-8")
    activate_path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR)

    test_src = Path(__file__).resolve().parent / "tablet_remote_guard_test_body.py"
    if not test_src.is_file():
        raise SystemExit(f"missing test body: {test_src}")
    test_dest = WORKDIR / "test_tablet_remote_tailscale_serve_devices.py"
    shutil.copy2(test_src, test_dest)
    chmod600(test_dest)

    release_path = WORKDIR / "RELEASE-GUARD.md"
    release_path.write_text(RELEASE_GUARD, encoding="utf-8")
    chmod600(release_path)

    manifest = {
        "activate_script_sha256": sha256_file(activate_path),
        "test_script_sha256": sha256_file(test_dest),
        "preimage_sha256": PREIMAGE_SHA256,
        "candidate_sha256": CANDIDATE_SHA256,
    }
    manifest_path = WORKDIR / "tablet-remote-guard-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    chmod600(manifest_path)

    # refresh RELEASE-GUARD hashes inline
    rg = RELEASE_GUARD.replace(
        "Populated by `tablet_remote_guard_emit.py` run — see `tablet-remote-guard-manifest.json` in this directory.",
        f"`tablet-remote-activate-ai-biggy-webui.py` → `{manifest['activate_script_sha256']}`\n"
        f"`test_tablet_remote_tailscale_serve_devices.py` → `{manifest['test_script_sha256']}`",
    )
    release_path.write_text(rg, encoding="utf-8")

    print(json.dumps(manifest, indent=2))


PREIMAGE_SHA256 = "7190fc03ecae160400a767b81d06a85cf04c9e96ac9179bd4600362fea4fd322"
CANDIDATE_SHA256 = "b93e20b2900381c06ee2423917b7d1c344852a5c90ca96aed33a1d547e14b8a6"

if __name__ == "__main__":
    main()
