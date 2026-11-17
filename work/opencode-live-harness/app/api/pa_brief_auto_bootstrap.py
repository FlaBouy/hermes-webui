"""Resolve Hermes WebUI root and sys.path for CLI/cron entrypoints."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def resolve_webui_root(script_file: str | Path) -> Path:
    script = Path(script_file).resolve()
    env_root = os.environ.get("HERMES_WEBUI_ROOT", "").strip()
    candidates: list[Path] = []
    if env_root:
        candidates.append(Path(env_root).expanduser())
    candidates.append(script.parent.parent)
    home = os.environ.get("HERMES_HOME", "").strip()
    if home:
        sched = (
            Path(home).expanduser()
            / "webui-state"
            / "daily-brief-source-complete-v2"
            / "auto-prepare-schedule.json"
        )
        if sched.is_file():
            try:
                import json

                doc = json.loads(sched.read_text(encoding="utf-8"))
                wr = doc.get("webui_root")
                if isinstance(wr, str) and wr.strip():
                    candidates.append(Path(wr).expanduser())
            except (OSError, TypeError, ValueError, json.JSONDecodeError):
                pass
    def _is_webui_root(root: Path) -> bool:
        return (root / "api" / "pa_brief_http.py").is_file() and (
            root / "api" / "routes.py"
        ).is_file()

    for root in candidates:
        root = root.resolve()
        if _is_webui_root(root):
            return root
    raise SystemExit(
        "daily_brief_auto: cannot resolve WebUI root "
        "(set HERMES_WEBUI_ROOT or install schedule doc with webui_root)"
    )


def bootstrap_webui_imports(script_file: str | Path) -> Path:
    script = Path(script_file).resolve()
    webui = resolve_webui_root(script)
    os.chdir(webui)
    if str(webui) not in sys.path:
        sys.path.insert(0, str(webui))
    # Staged candidate: api/ beside scripts/ when not yet promoted into webui tree.
    staged_root = script.parent.parent
    staged_provision = staged_root / "api" / "pa_brief_auto_prepare_provision.py"
    webui_provision = webui / "api" / "pa_brief_auto_prepare_provision.py"
    if staged_provision.is_file() and not webui_provision.is_file():
        if str(staged_root) not in sys.path:
            sys.path.insert(0, str(staged_root))
    return webui
