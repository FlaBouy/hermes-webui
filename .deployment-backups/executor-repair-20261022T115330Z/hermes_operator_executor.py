#!/usr/bin/env python3
"""Hermes operator-action executor — drain HAL deferred operator queues.

Consumes existing HAL contracts only:

  Dashboard/data/kanban/operator-actions/pending/*.json  (kanban_operator_request_v1)
  Dashboard/data/kanban/operator-acks/pending/*.json     (kanban_operator_ack_v1)

Maps to existing Hermes CLI mutations on board fleet-coordination:

  assign_worker            → hermes kanban assign <task_id> <worker_id>
  close_stale (hermes)     → hermes kanban archive <task_id>
  acknowledge_and_archive  → hermes kanban archive <task_id>   (hermes only)

Does not write kanban_status.json, modify dashboard_server.py, Hermes schema,
or Smedley-Agent-Bridge core.

Backlog safety: without --request-id / --task-id / --since / --allow-backlog the
executor refuses to run so historical pending files are not drained accidentally.
LaunchAgent uses --since <install UTC> so only new operator requests are consumed.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

BOARD_DEFAULT = "fleet-coordination"
REQUEST_SCHEMA = "kanban_operator_request_v1"
ACK_SCHEMA = "kanban_operator_ack_v1"
HERMES_TASK_ID = re.compile(r"^t_[0-9a-f]{8}$")
REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,96}$")
WORKER_ID = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")

DEFAULT_HERMES_BIN = "/Users/rick/.hermes/hermes-agent/venv/bin/hermes"
DEFAULT_SSH = "rick@smedley"

ENV_DASHBOARD = "HAL_DASHBOARD_ROOT"
ENV_HERMES_BIN = "HERMES_OPERATOR_EXECUTOR_HERMES_BIN"
ENV_SSH = "HERMES_OPERATOR_EXECUTOR_SSH"
ENV_BOARD = "HERMES_OPERATOR_EXECUTOR_BOARD"
ENV_LOCAL = "HERMES_OPERATOR_EXECUTOR_LOCAL"
ENV_LOG_LEVEL = "HERMES_OPERATOR_EXECUTOR_LOG_LEVEL"

LOG = logging.getLogger("hermes_operator_executor")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def configure_logging(verbose: bool = False) -> None:
    level_name = os.environ.get(ENV_LOG_LEVEL, "").strip().upper()
    if verbose:
        level = logging.DEBUG
    elif level_name in logging._nameToLevel:  # noqa: SLF001
        level = logging._nameToLevel[level_name]
    else:
        level = logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%SZ",
    )
    logging.Formatter.converter = time.gmtime


def default_dashboard_root() -> Path:
    env = os.environ.get(ENV_DASHBOARD)
    if env:
        return Path(env).expanduser()
    candidates = [
        Path("/Volumes/n8n_Share/Dashboard"),
        Path("/Users/rick/Mounts/HAL/Dashboard"),
        Path("/Users/rick/Mounts/HAL/n8n_Share/Dashboard"),
        Path(r"\\hal9000\n8n_Share\Dashboard"),
        Path(r"Z:\n8n_Share\Dashboard"),
    ]
    for path in candidates:
        if (path / "data" / "kanban").is_dir():
            return path
    return candidates[0]


class HermesUnavailableError(RuntimeError):
    """Hermes CLI / SSH / board unreachable."""


class HermesClient:
    """Hermes kanban CLI via local binary or SSH+python argv relay."""

    def __init__(
        self,
        *,
        hermes_bin: str,
        board: str = BOARD_DEFAULT,
        ssh: Optional[str] = None,
        runner: Optional[Callable[..., subprocess.CompletedProcess]] = None,
        dry_run: bool = False,
    ) -> None:
        self.hermes_bin = hermes_bin
        self.board = board
        self.ssh = ssh
        self.runner = runner or subprocess.run
        self.dry_run = dry_run

    def ping(self) -> None:
        result = self.run("stats")
        if result.returncode != 0:
            raise HermesUnavailableError(
                f"hermes unavailable rc={result.returncode}: "
                f"{(result.stderr or result.stdout or '')[:300]}"
            )

    def run(self, *parts: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
        argv = [self.hermes_bin, "kanban", "--board", self.board, *parts]
        if self.dry_run:
            LOG.debug("dry-run hermes %s", argv)
            return subprocess.CompletedProcess(argv, 0, stdout="{}\n", stderr="")
        try:
            if self.ssh:
                blob = base64.b64encode(json.dumps(argv).encode("utf-8")).decode("ascii")
                remote = (
                    "python3 -c "
                    "'import base64,json,subprocess,sys;"
                    f"a=json.loads(base64.b64decode(\"{blob}\"));"
                    "r=subprocess.run(a,capture_output=True,text=True);"
                    "sys.stdout.write(r.stdout or \"\");"
                    "sys.stderr.write(r.stderr or \"\");"
                    "raise SystemExit(r.returncode)'"
                )
                return self.runner(
                    ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", self.ssh, remote],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
            return self.runner(
                argv, capture_output=True, text=True, timeout=timeout, check=False
            )
        except FileNotFoundError as exc:
            raise HermesUnavailableError(f"hermes binary or ssh missing: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise HermesUnavailableError(f"hermes timed out after {timeout}s") from exc
        except OSError as exc:
            raise HermesUnavailableError(f"hermes transport error: {exc}") from exc

    def show(self, task_id: str) -> dict[str, Any]:
        result = self.run("show", task_id, "--json")
        if result.returncode != 0:
            raise RuntimeError(
                f"show {task_id} failed rc={result.returncode}: "
                f"{(result.stderr or result.stdout or '')[:400]}"
            )
        payload = json.loads(result.stdout or "{}")
        task = payload.get("task") if isinstance(payload, dict) else None
        if isinstance(task, dict):
            return task
        if isinstance(payload, dict):
            return payload
        raise RuntimeError(f"unexpected show payload for {task_id}")

    def assign(self, task_id: str, worker: str) -> None:
        result = self.run("assign", task_id, worker)
        if result.returncode != 0:
            raise RuntimeError(
                f"assign {task_id} -> {worker} failed rc={result.returncode}: "
                f"{(result.stderr or result.stdout or '')[:400]}"
            )

    def archive(self, task_id: str) -> None:
        result = self.run("archive", task_id)
        if result.returncode != 0:
            raise RuntimeError(
                f"archive {task_id} failed rc={result.returncode}: "
                f"{(result.stderr or result.stdout or '')[:400]}"
            )


def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            try:
                os.unlink(temp)
            except OSError:
                pass


def load_json(path: Path) -> Optional[dict[str, Any]]:
    try:
        # utf-8-sig tolerates Windows PowerShell Set-Content BOM.
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        LOG.error("malformed pending file %s: %s", path, exc)
        return None
    if not isinstance(payload, dict):
        LOG.error("malformed pending file %s: not an object", path)
        return None
    return payload


def move_processed(path: Path, processed_dir: Path, record: dict[str, Any], outcome: str) -> Path:
    processed_dir.mkdir(parents=True, exist_ok=True)
    destination = processed_dir / path.name
    if destination.exists():
        stamp = utc_now().replace(":", "").replace("-", "")
        destination = processed_dir / f"{path.stem}.{stamp}{path.suffix}"
    updated = dict(record)
    updated["state"] = outcome
    updated["executor_updated"] = utc_now()
    updated["executor_host"] = socket.gethostname()
    atomic_json(destination, updated)
    try:
        path.unlink()
    except OSError as exc:
        LOG.warning("processed written but pending delete failed %s: %s", path, exc)
    return destination


def parse_since(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise SystemExit(f"invalid --since timestamp: {value}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def record_updated(record: dict[str, Any]) -> str:
    return str(record.get("updated") or "")


def matches_filter(
    record: dict[str, Any],
    *,
    request_id: Optional[str],
    task_id: Optional[str],
    since: Optional[str],
) -> bool:
    if request_id and str(record.get("request_id") or "") != request_id:
        return False
    if task_id and str(record.get("task_id") or "") != task_id:
        return False
    if since and record_updated(record) < since:
        return False
    return True


def process_operator_request(
    path: Path,
    record: dict[str, Any],
    hermes: HermesClient,
    *,
    dry_run: bool,
) -> str:
    if record.get("schema") != REQUEST_SCHEMA:
        return "skipped_schema"
    if record.get("board") != hermes.board:
        return "skipped_board"
    action = record.get("action")
    source_system = record.get("source_system")
    task_id = record.get("task_id")
    if action not in ("assign_worker", "close_stale"):
        return "skipped_action"
    if not isinstance(task_id, str):
        return "skipped_task_id"

    if source_system == "gpt_work":
        # Glass-only / non-Hermes projection; consume without Hermes mutation.
        LOG.info(
            "request %s task=%s action=%s source=gpt_work — no Hermes mutation",
            record.get("request_id"),
            task_id,
            action,
        )
        if not dry_run:
            move_processed(path, path.parent.parent / "processed", record, "processed_no_hermes")
        return "processed_no_hermes"

    if source_system != "hermes" or not HERMES_TASK_ID.fullmatch(task_id):
        return "skipped_source"

    if action == "assign_worker":
        worker = record.get("worker_id")
        if not isinstance(worker, str) or not WORKER_ID.fullmatch(worker):
            raise RuntimeError(f"invalid worker_id on {path.name}: {worker!r}")
        LOG.info("assign %s -> %s (request %s)", task_id, worker, record.get("request_id"))
        if not dry_run:
            hermes.assign(task_id, worker)
            move_processed(path, path.parent.parent / "processed", record, "executed")
        return "executed"

    # close_stale
    LOG.info("archive(close_stale) %s (request %s)", task_id, record.get("request_id"))
    if not dry_run:
        hermes.archive(task_id)
        move_processed(path, path.parent.parent / "processed", record, "executed")
    return "executed"


def process_operator_ack(
    path: Path,
    record: dict[str, Any],
    hermes: HermesClient,
    *,
    dry_run: bool,
) -> str:
    if record.get("schema") != ACK_SCHEMA:
        return "skipped_schema"
    if record.get("board") != hermes.board:
        return "skipped_board"
    if record.get("action") != "acknowledge_and_archive":
        return "skipped_action"
    task_id = record.get("task_id")
    source_system = record.get("source_system")
    state = record.get("state")
    if not isinstance(task_id, str):
        return "skipped_task_id"

    if source_system == "gpt_work" or state == "dismissed_from_operator_glass":
        LOG.info(
            "ack %s task=%s source=gpt_work/dismissed — no Hermes mutation",
            record.get("request_id"),
            task_id,
        )
        if not dry_run:
            move_processed(path, path.parent.parent / "processed", record, "processed_no_hermes")
        return "processed_no_hermes"

    if source_system != "hermes" or not HERMES_TASK_ID.fullmatch(task_id):
        return "skipped_source"
    if state not in (None, "acknowledged_pending_executor"):
        # Already terminal / foreign state — leave untouched unless explicitly filtered.
        LOG.info("ack %s state=%s — skip", record.get("request_id"), state)
        return "skipped_state"

    LOG.info("archive(ack) %s (request %s)", task_id, record.get("request_id"))
    if not dry_run:
        hermes.archive(task_id)
        move_processed(path, path.parent.parent / "processed", record, "executed")
    return "executed"


def iter_pending(dashboard: Path) -> list[tuple[str, Path]]:
    actions = dashboard / "data" / "kanban" / "operator-actions" / "pending"
    acks = dashboard / "data" / "kanban" / "operator-acks" / "pending"
    items: list[tuple[str, Path]] = []
    if actions.is_dir():
        items.extend(("action", p) for p in sorted(actions.glob("*.json")) if not p.name.startswith("."))
    if acks.is_dir():
        items.extend(("ack", p) for p in sorted(acks.glob("*.json")) if not p.name.startswith("."))
    return items


def resolve_transport(args: argparse.Namespace) -> tuple[str, Optional[str]]:
    hermes_bin = args.hermes_bin or os.environ.get(ENV_HERMES_BIN) or DEFAULT_HERMES_BIN
    if args.local or os.environ.get(ENV_LOCAL, "").strip() in ("1", "true", "yes"):
        return hermes_bin, None
    if args.ssh is not None:
        ssh = args.ssh.strip() or None
        return hermes_bin, ssh
    env_ssh = os.environ.get(ENV_SSH)
    if env_ssh is not None:
        return hermes_bin, env_ssh.strip() or None
    # Off-box default: SSH to Smedley where Hermes lives.
    host = socket.gethostname().lower()
    if "smedley" in host:
        return hermes_bin, None
    return hermes_bin, DEFAULT_SSH


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Drain HAL operator action queues into Hermes.")
    p.add_argument("--dashboard-root", type=Path, default=None)
    p.add_argument("--board", default=os.environ.get(ENV_BOARD, BOARD_DEFAULT))
    p.add_argument("--hermes-bin", default=None)
    p.add_argument("--ssh", default=None, help="SSH target for Hermes CLI (default rick@smedley off-box)")
    p.add_argument("--local", action="store_true", help="Force local Hermes (no SSH)")
    p.add_argument("--once", action="store_true", help="Single pass (default)")
    p.add_argument("--request-id", help="Process only this request_id")
    p.add_argument("--task-id", help="Process only this task_id")
    p.add_argument(
        "--since",
        help="Process only records with updated >= this UTC timestamp (LaunchAgent watermark)",
    )
    p.add_argument(
        "--allow-backlog",
        action="store_true",
        help="Process all matching pending files (Owner-authorized backlog drain)",
    )
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--json", action="store_true")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(verbose=args.verbose)
    since = parse_since(args.since)
    if not args.request_id and not args.task_id and not args.allow_backlog and not since:
        LOG.error(
            "refusing to run without --request-id, --task-id, --since, or --allow-backlog "
            "(backlog drain requires Owner approval)"
        )
        return 2
    if args.request_id and not REQUEST_ID.fullmatch(args.request_id):
        LOG.error("invalid --request-id")
        return 2
    if args.task_id and not (
        HERMES_TASK_ID.fullmatch(args.task_id) or args.task_id.startswith("gpt:")
    ):
        LOG.error("invalid --task-id")
        return 2

    dashboard = (args.dashboard_root or default_dashboard_root()).expanduser()
    if not (dashboard / "data" / "kanban").is_dir():
        LOG.error("dashboard kanban data missing under %s", dashboard)
        return 2

    hermes_bin, ssh = resolve_transport(args)
    hermes = HermesClient(
        hermes_bin=hermes_bin,
        board=args.board,
        ssh=ssh,
        dry_run=args.dry_run,
    )
    LOG.info(
        "executor start dashboard=%s board=%s ssh=%s hermes_bin=%s since=%s dry_run=%s",
        dashboard,
        args.board,
        ssh or "(local)",
        hermes_bin,
        since or "(none)",
        args.dry_run,
    )
    try:
        hermes.ping()
    except HermesUnavailableError as exc:
        LOG.error("fatal: %s", exc)
        return 3

    summary: dict[str, Any] = {
        "processed": 0,
        "executed": 0,
        "processed_no_hermes": 0,
        "skipped": 0,
        "failed": 0,
        "results": [],
    }

    for kind, path in iter_pending(dashboard):
        record = load_json(path)
        if record is None:
            summary["failed"] += 1
            continue
        if not matches_filter(
            record,
            request_id=args.request_id,
            task_id=args.task_id,
            since=since,
        ):
            continue
        try:
            if kind == "action":
                outcome = process_operator_request(path, record, hermes, dry_run=args.dry_run)
            else:
                outcome = process_operator_ack(path, record, hermes, dry_run=args.dry_run)
        except Exception as exc:  # noqa: BLE001 — keep pending; continue others
            LOG.error(
                "FAIL %s %s request=%s task=%s: %s",
                kind,
                path.name,
                record.get("request_id"),
                record.get("task_id"),
                exc,
            )
            summary["failed"] += 1
            summary["results"].append(
                {
                    "kind": kind,
                    "path": str(path),
                    "request_id": record.get("request_id"),
                    "task_id": record.get("task_id"),
                    "outcome": "failed",
                    "error": str(exc),
                }
            )
            continue

        entry = {
            "kind": kind,
            "path": str(path),
            "request_id": record.get("request_id"),
            "task_id": record.get("task_id"),
            "action": record.get("action"),
            "outcome": outcome,
        }
        summary["results"].append(entry)
        if outcome.startswith("skipped"):
            summary["skipped"] += 1
            LOG.info("skip %s %s → %s", kind, path.name, outcome)
        elif outcome == "executed":
            summary["executed"] += 1
            summary["processed"] += 1
            LOG.info("OK %s %s → executed", kind, path.name)
        elif outcome == "processed_no_hermes":
            summary["processed_no_hermes"] += 1
            summary["processed"] += 1
            LOG.info("OK %s %s → processed_no_hermes", kind, path.name)
        else:
            summary["skipped"] += 1

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"done processed={summary['processed']} executed={summary['executed']} "
            f"no_hermes={summary['processed_no_hermes']} skipped={summary['skipped']} "
            f"failed={summary['failed']}"
        )
        for item in summary["results"]:
            print(
                f"  {item['outcome']}: {item['kind']} {item.get('request_id')} "
                f"task={item.get('task_id')} action={item.get('action')}"
            )
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
