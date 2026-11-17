#!/usr/bin/env python3
"""Deterministic Atlas deploy for Biggy Workspace ↔ Hermes session bridge only.

Modes:
  --preflight-only   Inspect remote/local readiness; no mutation
  --apply            Preflight then apply (release overlay, secrets, compose,
                     recreate workspace service only, update LaunchAgent, restart
                     ai.biggy.webui only)

Never prints secret values. Never puts secrets on argv. Does not change owner
password, Tailscale, or model services. Cursor must not run --apply; Atlas does.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# ── Fixed contract (Atlas card) ─────────────────────────────────────────────
SSH_HOST = "192.168.0.25"
SSH_USER = "root"
SSH_CONNECT_TIMEOUT = "10"
REMOTE_CONTAINER = "biggy-workspace-poc-biggy-workspace-1"
COMPOSE_PROJECT = "biggy-workspace-poc"
COMPOSE_SERVICE = "biggy-workspace"
LIVE_RELEASE_DIR = (
    "/mnt/DATA_Hot/Biggy_Workspace/releases/"
    "f65a720d9e339d5954a171ec80473d3b34176019"
)
RELEASES_PARENT = "/mnt/DATA_Hot/Biggy_Workspace/releases"
STATE_HINTS = (
    "/mnt/DATA_Hot/Biggy_Workspace/state",
    "/var/lib/biggy-workspace",
)
LOCAL_WORKSPACE_ROOT = Path("/Users/rick/Projects/biggy-workspace")
RUNTIME_REL_PATHS = (
    "biggy_workspace/auth.py",
    "biggy_workspace/app.py",
    "biggy_workspace/static/app.js",
    "biggy_workspace/static/index.html",
)
EMBED_ORIGIN = "http://127.0.0.1:8790"
UPSTREAM_ORIGIN = "https://plato.tail061f03.ts.net"
LAUNCH_AGENT_LABEL = "ai.biggy.webui"
LAUNCH_AGENT_PLIST = Path(
    "/Users/rick/Library/LaunchAgents/ai.biggy.webui.plist"
)
LOCAL_SECRET_PATH = Path(
    "/Users/rick/.hermes/profiles/biggy/secrets/biggy_hermes_bridge_secret"
)
REMOTE_SECRET_REL = "secrets/biggy_hermes_bridge_secret.txt"
COMPOSE_OVERRIDE_NAME = "compose.session-bridge.yaml"
CONTAINER_UID = 10001
CONTAINER_GID = 10001
WORKSPACE_LOOPBACK_HEALTH = "http://127.0.0.1:18765/health"
WORKSPACE_LOOPBACK_SESSION = "http://127.0.0.1:18765/api/v1/session"
LOCAL_GUI_HEALTH = "http://127.0.0.1:8790/health"


class DeployError(RuntimeError):
    pass


class Evidence:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.rollback: list[str] = []

    def add(self, msg: str) -> None:
        self.lines.append(msg)

    def add_rollback(self, msg: str) -> None:
        self.rollback.append(msg)

    def dump(self) -> None:
        print("=== session-bridge deploy evidence (sanitized) ===")
        for line in self.lines:
            print(line)
        if self.rollback:
            print("=== rollback paths ===")
            for line in self.rollback:
                print(line)


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _run(
    argv: Sequence[str],
    *,
    input_bytes: bytes | None = None,
    check: bool = True,
    timeout: int = 120,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command. Never log argv elements that might contain secrets."""
    try:
        return subprocess.run(
            list(argv),
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=check,
            timeout=timeout,
            env=dict(env) if env is not None else None,
        )
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or b"").decode("utf-8", "replace").strip()
        # Sanitize: drop lines that look like env assignments of secrets.
        safe = []
        for line in err.splitlines()[:20]:
            upper = line.upper()
            if any(k in upper for k in ("SECRET", "PASSWORD", "TOKEN", "CREDENTIAL", "BEARER")):
                safe.append("<redacted-line>")
            else:
                safe.append(line[:200])
        raise DeployError(
            f"command failed ({exc.returncode}): {' '.join(argv[:3])}… :: "
            + " | ".join(safe)
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise DeployError(f"command timed out: {' '.join(argv[:3])}…") from exc


def ssh_argv(*remote_cmd: str) -> list[str]:
    return [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={SSH_CONNECT_TIMEOUT}",
        "-o",
        "StrictHostKeyChecking=accept-new",
        f"{SSH_USER}@{SSH_HOST}",
        "--",
        *remote_cmd,
    ]


def ssh(remote: str, *, timeout: int = 120, input_bytes: bytes | None = None) -> str:
    proc = _run(ssh_argv("bash", "-lc", remote), timeout=timeout, input_bytes=input_bytes)
    return (proc.stdout or b"").decode("utf-8", "replace")


def scp_to_remote(local: Path, remote_path: str) -> None:
    _run(
        [
            "scp",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={SSH_CONNECT_TIMEOUT}",
            str(local),
            f"{SSH_USER}@{SSH_HOST}:{remote_path}",
        ],
        timeout=180,
    )


def generate_bridge_secret() -> str:
    # urlsafe, >=32 bytes entropy; never logged.
    return secrets.token_urlsafe(32)


def write_secret_file(path: Path, value: str, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write via temp + replace so partial files are not left readable.
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".bridge-secret.")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(value)
            fh.write("\n")
        os.chmod(tmp, mode)
        tmp.replace(path)
        os.chmod(path, mode)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def local_runtime_files() -> list[Path]:
    missing = []
    files = []
    for rel in RUNTIME_REL_PATHS:
        path = LOCAL_WORKSPACE_ROOT / rel
        if not path.is_file():
            missing.append(rel)
        else:
            files.append(path)
    if missing:
        raise DeployError(f"missing local runtime files: {', '.join(missing)}")
    return files


def compose_override_yaml() -> str:
    # Preserve existing compose; additive override only.
    return (
        "# Generated by deploy_biggy_workspace_session_bridge.py — session bridge only.\n"
        "# Does not alter owner password, Tailscale, or model services.\n"
        "services:\n"
        f"  {COMPOSE_SERVICE}:\n"
        "    environment:\n"
        "      BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET_FILE: /run/secrets/biggy_hermes_bridge_secret\n"
        f"      BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS: \"{EMBED_ORIGIN}\"\n"
        "    secrets:\n"
        "      - biggy_hermes_bridge_secret\n"
        "secrets:\n"
        "  biggy_hermes_bridge_secret:\n"
        f"    file: ./{REMOTE_SECRET_REL}\n"
    )


def probe_json(url: str, *, timeout: float = 5.0) -> tuple[int, dict[str, Any]]:
    req = Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            status = int(getattr(resp, "status", 200))
    except HTTPError as exc:
        body = exc.read() if exc.fp else b"{}"
        status = int(exc.code)
    except (URLError, TimeoutError, OSError) as exc:
        raise DeployError(f"probe failed for {url}: {exc.__class__.__name__}") from exc
    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return status, payload


def preflight(ev: Evidence) -> dict[str, Any]:
    info: dict[str, Any] = {}
    local_runtime_files()
    ev.add(f"local_runtime_files=ok count={len(RUNTIME_REL_PATHS)}")

    if not LAUNCH_AGENT_PLIST.is_file():
        raise DeployError(f"LaunchAgent missing: {LAUNCH_AGENT_PLIST}")
    ev.add(f"launch_agent_plist=present label={LAUNCH_AGENT_LABEL}")

    # SSH + remote layout
    who = ssh("printf '%s' \"$(hostname)\" && echo && id -u && docker --version | head -1").strip()
    ev.add("ssh=ok")
    info["remote_banner"] = who.splitlines()[0] if who else "unknown"

    live_check = ssh(
        f"test -d {LIVE_RELEASE_DIR!r} && echo LIVE_OK || echo LIVE_MISSING; "
        f"test -f {LIVE_RELEASE_DIR!r}/compose.yaml && echo COMPOSE_OK || echo COMPOSE_MISSING; "
        f"docker inspect -f '{{{{.State.Status}}}}|{{{{.Config.Image}}}}' {REMOTE_CONTAINER} 2>/dev/null "
        f"|| echo 'missing|none'"
    ).strip().splitlines()
    if not live_check or live_check[0] != "LIVE_OK":
        raise DeployError(f"live release dir missing: {LIVE_RELEASE_DIR}")
    if len(live_check) < 2 or live_check[1] != "COMPOSE_OK":
        raise DeployError("live compose.yaml missing")
    status_image = live_check[2] if len(live_check) > 2 else "missing|none"
    container_status, image = (status_image.split("|", 1) + ["none"])[:2]
    if container_status == "missing":
        raise DeployError(f"container not found: {REMOTE_CONTAINER}")
    info["container_status"] = container_status
    info["image"] = image
    ev.add(f"container={REMOTE_CONTAINER} status={container_status} image={image}")

    # State path discovery (no env dump)
    state_probe = ssh(
        "set -e; "
        f"for p in {' '.join(repr(x) for x in STATE_HINTS)}; do "
        "  if [ -d \"$p\" ]; then echo DIR:$p; "
        "    if [ -f \"$p/workspace.sqlite3\" ]; then echo DB:$p/workspace.sqlite3; fi; "
        "  fi; "
        "done; "
        f"docker inspect -f '{{{{range .Mounts}}}}{{{{println .Source .Destination}}}}{{{{end}}}}' "
        f"{REMOTE_CONTAINER} 2>/dev/null | awk '/workspace/ {{print \"MOUNT:\" $0}}' || true"
    )
    info["state_probe"] = state_probe.strip()
    ev.add("state_probe=" + (state_probe.strip().replace("\n", "; ")[:300] or "none"))

    # Owner session setup state — no login, no secrets
    session_raw = ssh(
        "curl -fsS --max-time 5 "
        f"{WORKSPACE_LOOPBACK_SESSION} || echo '{{\"state\":\"unreachable\"}}'"
    ).strip()
    try:
        session = json.loads(session_raw)
    except json.JSONDecodeError:
        session = {"state": "unreachable"}
    state = str(session.get("state") or "unknown")
    info["owner_session_state"] = state
    ev.add(f"owner_session_state={state}")
    if state == "setup_required":
        ev.add(
            "WARN: owner setup_required — bridge mint will fail until owner password "
            "is configured on Workspace (not done by this script)"
        )

    health_raw = ssh(
        f"curl -fsS --max-time 5 {WORKSPACE_LOOPBACK_HEALTH} || echo fail"
    ).strip()
    health_ok = ("ok" in health_raw) or ('"status"' in health_raw)
    ev.add(f"workspace_health_preflight={'ok' if health_ok else 'fail'}")

    # Disk / zfs availability note
    zfs = ssh("command -v zfs >/dev/null && echo zfs_yes || echo zfs_no").strip()
    info["zfs"] = zfs
    ev.add(f"zfs={zfs}")

    info["live_release"] = LIVE_RELEASE_DIR
    return info


def _remote_db_path(state_probe: str) -> str | None:
    for line in state_probe.splitlines():
        if line.startswith("DB:"):
            return line[3:].strip()
    return None


def backup_remote_state(ev: Evidence, info: dict[str, Any]) -> str:
    stamp = _utc_stamp()
    db = _remote_db_path(str(info.get("state_probe") or ""))
    backup_root = f"/mnt/DATA_Hot/Biggy_Workspace/backups/session-bridge-{stamp}"
    ssh(f"mkdir -p {backup_root!r}")
    if db:
        # Prefer SQLite online backup API via remote python (no secret content printed).
        ssh(
            "python3 - <<'PY'\n"
            "import sqlite3\n"
            f"src = {db!r}\n"
            f"dst = {backup_root + '/workspace.sqlite3.bak'!r}\n"
            "s = sqlite3.connect(src)\n"
            "d = sqlite3.connect(dst)\n"
            "s.backup(d)\n"
            "d.close(); s.close()\n"
            "print('sqlite_backup_ok')\n"
            "PY",
            timeout=180,
        )
        ev.add(f"state_backup=sqlite path={backup_root}/workspace.sqlite3.bak")
    elif info.get("zfs") == "zfs_yes":
        # Best-effort dataset snapshot if state dir is on ZFS; ignore failure shape.
        snap = ssh(
            "set +e; "
            "ds=$(df -h /mnt/DATA_Hot/Biggy_Workspace/state 2>/dev/null | awk 'NR==2{print $1}'); "
            f"if [ -n \"$ds\" ] && zfs list -H -o name \"$ds\" >/dev/null 2>&1; then "
            f"  zfs snapshot \"$ds@session-bridge-{stamp}\" && echo SNAP:$ds@session-bridge-{stamp}; "
            "else echo SNAP_SKIP; fi"
        ).strip()
        ev.add(f"state_backup={snap}")
    else:
        # Copy state directory if present
        ssh(
            "set -e; "
            "if [ -d /mnt/DATA_Hot/Biggy_Workspace/state ]; then "
            f"  cp -a /mnt/DATA_Hot/Biggy_Workspace/state {backup_root}/state; "
            "  echo STATE_COPY_OK; "
            "else echo STATE_COPY_SKIP; fi"
        )
        ev.add(f"state_backup=dir_copy root={backup_root}")
    ev.add_rollback(f"state_backup={backup_root}")
    return backup_root


def create_immutable_release(ev: Evidence) -> str:
    stamp = _utc_stamp()
    new_dir = f"{RELEASES_PARENT}/session-bridge-{stamp}"
    ssh(
        f"set -e; test ! -e {new_dir!r}; "
        f"cp -a {LIVE_RELEASE_DIR!r} {new_dir!r}; "
        f"echo COPIED",
        timeout=300,
    )
    ev.add(f"release_copy={new_dir} from={LIVE_RELEASE_DIR}")
    ev.add_rollback(f"previous_release={LIVE_RELEASE_DIR}")
    ev.add_rollback(f"new_release={new_dir}")
    return new_dir


def overlay_runtime_files(ev: Evidence, release_dir: str) -> None:
    for rel in RUNTIME_REL_PATHS:
        local = LOCAL_WORKSPACE_ROOT / rel
        remote = f"{release_dir}/{rel}"
        # Ensure parent exists; scp file
        ssh(f"mkdir -p $(dirname {remote!r})")
        scp_to_remote(local, remote)
        # Match packaged non-root readability (world read on app files is typical in image;
        # host overlay for build context: readable).
        ssh(f"chmod 644 {remote!r}")
    ev.add(f"overlay_runtime_files={len(RUNTIME_REL_PATHS)}")


def install_remote_secret(ev: Evidence, release_dir: str, secret: str) -> None:
    remote_path = f"{release_dir}/{REMOTE_SECRET_REL}"
    ssh(f"mkdir -p $(dirname {remote_path!r})")
    # Stream secret on stdin — never argv. Mode 640 root:10001 for container readability.
    ssh(
        f"umask 077; cat > {remote_path!r}; "
        f"chown {CONTAINER_UID}:{CONTAINER_GID} {remote_path!r}; "
        f"chmod 640 {remote_path!r}; "
        f"test -s {remote_path!r} && echo SECRET_INSTALLED",
        input_bytes=(secret + "\n").encode("utf-8"),
    )
    # Confirm metadata only
    meta = ssh(f"stat -c '%U:%G %a %s' {remote_path!r}").strip()
    # If GNU stat unavailable, try BSD-like — PLATO is Linux.
    ev.add(f"remote_secret_meta={meta} path={REMOTE_SECRET_REL}")


def write_remote_compose_override(ev: Evidence, release_dir: str) -> None:
    remote_path = f"{release_dir}/{COMPOSE_OVERRIDE_NAME}"
    payload = compose_override_yaml().encode("utf-8")
    ssh(
        f"cat > {remote_path!r} && chmod 644 {remote_path!r} && echo OVERRIDE_OK",
        input_bytes=payload,
    )
    ev.add(f"compose_override={COMPOSE_OVERRIDE_NAME}")


def record_image_for_rollback(ev: Evidence, info: dict[str, Any], release_dir: str) -> None:
    image = str(info.get("image") or "")
    ssh(
        f"printf '%s\\n' {image!r} > {release_dir}/.session-bridge-rollback-image "
        f"&& printf '%s\\n' {LIVE_RELEASE_DIR!r} > {release_dir}/.session-bridge-rollback-release"
    )
    ev.add(f"rollback_image_recorded={image}")


def build_and_recreate_workspace(ev: Evidence, release_dir: str) -> None:
    # ONLY the workspace service in the existing project.
    ssh(
        f"set -e; cd {release_dir!r}; "
        f"docker compose -p {COMPOSE_PROJECT} "
        f"-f compose.yaml -f {COMPOSE_OVERRIDE_NAME} "
        f"build {COMPOSE_SERVICE}; "
        f"docker compose -p {COMPOSE_PROJECT} "
        f"-f compose.yaml -f {COMPOSE_OVERRIDE_NAME} "
        f"up -d --no-deps --force-recreate {COMPOSE_SERVICE}; "
        f"echo RECREATE_OK",
        timeout=900,
    )
    ev.add(f"compose_recreate={COMPOSE_SERVICE} project={COMPOSE_PROJECT}")


def remote_health_check(ev: Evidence, *, expect_session_not_setup: bool = True) -> None:
    # Bounded retries
    last = ""
    for attempt in range(1, 13):
        raw = ssh(
            f"curl -fsS --max-time 5 {WORKSPACE_LOOPBACK_HEALTH} 2>/dev/null || echo FAIL"
        ).strip()
        last = raw[:120]
        if raw and raw != "FAIL" and "FAIL" not in raw:
            ev.add(f"workspace_health_post=ok attempt={attempt}")
            break
        time.sleep(2)
    else:
        raise DeployError(f"workspace health failed after retries last={last!r}")

    sess = ssh(
        f"curl -fsS --max-time 5 {WORKSPACE_LOOPBACK_SESSION} 2>/dev/null "
        f"|| echo '{{\"state\":\"unreachable\"}}'"
    ).strip()
    try:
        state = str(json.loads(sess).get("state") or "unknown")
    except json.JSONDecodeError:
        state = "unknown"
    ev.add(f"owner_session_state_post={state}")
    if expect_session_not_setup and state == "setup_required":
        raise DeployError(
            "owner session still setup_required after deploy — bridge mint will not work"
        )


def rollback_remote(ev: Evidence, release_dir: str | None, info: dict[str, Any]) -> None:
    """Best-effort: recreate workspace from previous live release compose."""
    prev = LIVE_RELEASE_DIR
    try:
        ssh(
            f"set -e; cd {prev!r}; "
            f"docker compose -p {COMPOSE_PROJECT} -f compose.yaml "
            f"up -d --no-deps --force-recreate {COMPOSE_SERVICE}; "
            f"echo ROLLBACK_COMPOSE_OK",
            timeout=600,
        )
        ev.add(f"rollback_compose=ok release={prev}")
    except DeployError as exc:
        ev.add(f"rollback_compose=FAILED detail={exc}")


def backup_and_update_launchagent(ev: Evidence, secret_path: Path) -> Path:
    if not LAUNCH_AGENT_PLIST.is_file():
        raise DeployError("LaunchAgent plist missing")
    stamp = _utc_stamp()
    backup = LAUNCH_AGENT_PLIST.with_suffix(f".plist.session-bridge-{stamp}.bak")
    shutil.copy2(LAUNCH_AGENT_PLIST, backup)
    ev.add(f"plist_backup={backup}")
    ev.add_rollback(f"plist_backup={backup}")

    data = plistlib.loads(LAUNCH_AGENT_PLIST.read_bytes())
    env = dict(data.get("EnvironmentVariables") or {})
    env["HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM"] = UPSTREAM_ORIGIN
    env["HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE"] = str(secret_path)
    data["EnvironmentVariables"] = env
    # Atomic replace
    fd, tmp_name = tempfile.mkstemp(
        dir=str(LAUNCH_AGENT_PLIST.parent), prefix=".ai.biggy.webui.", suffix=".plist"
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            plistlib.dump(data, fh, sort_keys=False)
        os.chmod(tmp, 0o644)
        tmp.replace(LAUNCH_AGENT_PLIST)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    # Verify keys present without printing values
    verify = plistlib.loads(LAUNCH_AGENT_PLIST.read_bytes())
    venv = verify.get("EnvironmentVariables") or {}
    if venv.get("HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM") != UPSTREAM_ORIGIN:
        raise DeployError("plist upstream not applied")
    if venv.get("HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE") != str(secret_path):
        raise DeployError("plist secret file path not applied")
    # Preserve other fields: label unchanged
    if verify.get("Label") != LAUNCH_AGENT_LABEL:
        raise DeployError("plist label mutated unexpectedly")
    ev.add(
        "plist_updated=keys "
        "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM,"
        "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE"
    )
    return backup


def restore_launchagent(backup: Path, ev: Evidence) -> None:
    if backup.is_file():
        shutil.copy2(backup, LAUNCH_AGENT_PLIST)
        ev.add(f"plist_restored_from={backup}")


def restart_launchagent(ev: Evidence) -> None:
    uid = os.getuid()
    target = f"gui/{uid}/{LAUNCH_AGENT_LABEL}"
    # Prefer kickstart -k; fall back to bootout/bootstrap if needed.
    try:
        _run(["launchctl", "kickstart", "-k", target], timeout=60)
        ev.add(f"launchagent_restart=kickstart {target}")
    except DeployError:
        plist = str(LAUNCH_AGENT_PLIST)
        _run(["launchctl", "bootout", f"gui/{uid}", plist], check=False, timeout=60)
        _run(["launchctl", "bootstrap", f"gui/{uid}", plist], timeout=60)
        _run(["launchctl", "enable", target], check=False, timeout=30)
        _run(["launchctl", "kickstart", "-k", target], timeout=60)
        ev.add(f"launchagent_restart=bootstrap {target}")


def local_gui_health(ev: Evidence) -> None:
    last = ""
    for attempt in range(1, 16):
        try:
            status, payload = probe_json(LOCAL_GUI_HEALTH, timeout=3.0)
            if status == 200:
                ev.add(f"local_gui_health=ok attempt={attempt} status={status}")
                return
            last = f"status={status} keys={list(payload)[:4]}"
        except DeployError as exc:
            last = str(exc)
        time.sleep(2)
    raise DeployError(f"local GUI health failed last={last}")


def install_local_secret(ev: Evidence, secret: str) -> Path:
    write_secret_file(LOCAL_SECRET_PATH, secret, mode=0o600)
    # Metadata only
    st = LOCAL_SECRET_PATH.stat()
    ev.add(
        f"local_secret_meta=mode={oct(st.st_mode & 0o777)} size={st.st_size} "
        f"path={LOCAL_SECRET_PATH}"
    )
    return LOCAL_SECRET_PATH


def apply(ev: Evidence) -> None:
    info = preflight(ev)
    release_dir: str | None = None
    plist_backup: Path | None = None
    secret = generate_bridge_secret()
    try:
        backup_remote_state(ev, info)
        release_dir = create_immutable_release(ev)
        record_image_for_rollback(ev, info, release_dir)
        overlay_runtime_files(ev, release_dir)
        install_remote_secret(ev, release_dir, secret)
        write_remote_compose_override(ev, release_dir)
        build_and_recreate_workspace(ev, release_dir)
        remote_health_check(
            ev, expect_session_not_setup=(info.get("owner_session_state") != "setup_required")
        )
        local_path = install_local_secret(ev, secret)
        # Drop local secret material from memory ASAP
        secret = ""
        plist_backup = backup_and_update_launchagent(ev, local_path)
        restart_launchagent(ev)
        local_gui_health(ev)
        # Optional: same-origin embed preflight path exists (503 until first request mints)
        ev.add("apply=SUCCESS")
        ev.add(
            f"NEXT: Open Workspace from GUI {EMBED_ORIGIN} — expect no owner login panel"
        )
    except Exception as exc:
        ev.add(f"apply=FAILED error={exc.__class__.__name__}: {exc}")
        if release_dir:
            rollback_remote(ev, release_dir, info)
        if plist_backup is not None:
            try:
                restore_launchagent(plist_backup, ev)
                restart_launchagent(ev)
            except Exception as restore_exc:
                ev.add(f"plist_rollback=FAILED {restore_exc.__class__.__name__}")
        raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Atlas-only Biggy Workspace session-bridge deploy (Hermes↔PLATO)"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight-only", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    ev = Evidence()
    try:
        if args.preflight_only:
            info = preflight(ev)
            ev.add("mode=preflight-only result=OK")
            if info.get("owner_session_state") == "setup_required":
                ev.add("BLOCKER=setup_required (owner must set password before apply)")
            ev.dump()
            return 0
        apply(ev)
        ev.dump()
        return 0
    except Exception as exc:
        ev.add(f"result=FAILED {exc.__class__.__name__}: {exc}")
        ev.dump()
        return 1


# ── Testable pure helpers (mocks exercise these) ────────────────────────────
def parse_owner_session_state(payload: Mapping[str, Any]) -> str:
    return str(payload.get("state") or "unknown")


def sanitize_stat_line(line: str) -> str:
    return line.strip()[:120]


if __name__ == "__main__":
    sys.exit(main())
