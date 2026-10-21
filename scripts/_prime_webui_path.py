"""Insert WebUI + staged candidate roots before importing api.* from CLI entrypoints."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _is_webui_root(root: Path) -> bool:
    return (root / "api" / "pa_brief_http.py").is_file() and (
        root / "api" / "routes.py"
    ).is_file()


def _schedule_webui_root() -> Path | None:
    home = os.environ.get("HERMES_HOME", "").strip()
    if not home:
        return None
    sched = (
        Path(home).expanduser()
        / "webui-state"
        / "daily-brief-source-complete-v2"
        / "auto-prepare-schedule.json"
    )
    if not sched.is_file():
        return None
    try:
        doc = json.loads(sched.read_text(encoding="utf-8"))
        wr = doc.get("webui_root")
        if isinstance(wr, str) and wr.strip():
            root = Path(wr).expanduser().resolve()
            if _is_webui_root(root):
                return root
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None
    return None


def prime(script_file: str | Path) -> Path:
    script = Path(script_file).resolve()
    staged = script.parent.parent
    candidates: list[Path] = []
    wr = os.environ.get("HERMES_WEBUI_ROOT", "").strip()
    if wr:
        candidates.append(Path(wr).expanduser())
    sched_root = _schedule_webui_root()
    if sched_root is not None:
        candidates.append(sched_root)
    try:
        candidates.append(Path.cwd())
    except OSError:
        pass
    for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep):
        entry = entry.strip()
        if entry:
            candidates.append(Path(entry))
    if _is_webui_root(staged):
        candidates.append(staged)

    seen: set[Path] = set()
    for root in candidates:
        root = root.resolve()
        if root in seen:
            continue
        seen.add(root)
        if _is_webui_root(root):
            os.chdir(root)
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            if staged != root and (staged / "api" / "pa_brief_auto_bootstrap.py").is_file():
                if str(staged) not in sys.path:
                    sys.path.insert(0, str(staged))
            return root
    raise SystemExit(
        "daily_brief_auto: cannot resolve WebUI root "
        "(set HERMES_WEBUI_ROOT, run with workdir=webui, or write schedule webui_root)"
    )
