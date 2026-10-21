"""Cron subprocess env — must run before any ``api.config`` import (fixes SESSION_DIR)."""
from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path

_PROFILE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$", re.I)
_PREFLIGHT_REL = Path("api") / "pa_brief_auto_prepare_preflight.py"


def infer_profile_name_from_home(home: Path) -> str | None:
    """Return profile directory name when *home* is under ``.../profiles/<name>``."""
    home = home.expanduser().resolve()
    if home.parent.name == "profiles" and _PROFILE_ID_RE.fullmatch(home.name):
        return home.name
    return None


def _is_verified_webui_root(root: Path) -> bool:
    root = root.expanduser().resolve()
    return (root / "api" / "routes.py").is_file() and (root / _PREFLIGHT_REL).is_file()


def resolve_preflight_module_path() -> Path | None:
    """Find preflight module for profile cron copies (not relative to profile tree)."""
    candidates: list[Path] = []
    wr = os.environ.get("HERMES_WEBUI_ROOT", "").strip()
    if wr:
        candidates.append(Path(wr).expanduser())
    try:
        candidates.append(Path.cwd())
    except OSError:
        pass
    script_parent = Path(__file__).resolve().parent
    staged = script_parent.parent
    if (staged / _PREFLIGHT_REL).is_file() and (staged / "api" / "routes.py").is_file():
        candidates.append(staged)

    seen: set[Path] = set()
    for root in candidates:
        root = root.expanduser().resolve()
        if root in seen:
            continue
        seen.add(root)
        if _is_verified_webui_root(root):
            return root / _PREFLIGHT_REL
    return None


def _load_preflight_module(path: Path):
    spec = importlib.util.spec_from_file_location(
        "pa_brief_auto_prepare_preflight_mirror", path
    )
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ensure_hermes_agent_import_path() -> Path | None:
    """Prime agent root for cron.jobs / hermes_platform (no api.routes import)."""
    agent_path = os.environ.get("HERMES_WEBUI_AGENT_DIR", "").strip()
    if not agent_path:
        agent_path = os.environ.get("HERMES_AGENT_DIR", "").strip()
    if not agent_path:
        default = Path.home() / ".hermes" / "hermes-agent"
        if default.is_dir():
            agent_path = str(default)
    if not agent_path:
        return None
    root = Path(agent_path).expanduser().resolve()
    agent_cron = root / "cron"
    cron_mod = sys.modules.get("cron")
    cron_file = str(getattr(cron_mod, "__file__", "") or "") if cron_mod else ""
    if cron_mod is not None and cron_file.startswith(str(agent_cron) + os.sep):
        return root
    while str(root) in sys.path:
        sys.path.remove(str(root))
    sys.path.insert(0, str(root))
    return root


def _mirror_collect_route_env() -> None:
    """Mirror governed-collect flags from LaunchAgent plist (non-secret, setdefault only)."""
    try:
        preflight_path = resolve_preflight_module_path()
        if preflight_path is None:
            return
        mod = _load_preflight_module(preflight_path)
        if mod is not None:
            mod.mirror_collect_route_env_from_plist()
    except ValueError:
        return
    except Exception:
        return


def apply_cron_subprocess_webui_env(
    *,
    profile_name: str | None = None,
    mirror_launchagent_collect: bool = True,
) -> tuple[Path, Path]:
    """Pin WebUI state (and startup profile) before ``api`` package import."""
    home_raw = os.environ.get("HERMES_HOME", "").strip()
    if not home_raw:
        raise SystemExit("daily_brief_auto: HERMES_HOME required for cron tick bootstrap")
    home = Path(home_raw).expanduser().resolve()
    state_raw = os.environ.get("HERMES_WEBUI_STATE_DIR", "").strip()
    state = Path(state_raw if state_raw else str(home / "webui-state")).expanduser().resolve()
    os.environ["HERMES_WEBUI_STATE_DIR"] = str(state)
    if profile_name is None:
        profile_name = infer_profile_name_from_home(home)
    if profile_name:
        os.environ.setdefault("HERMES_WEBUI_STARTUP_PROFILE", profile_name)
    if mirror_launchagent_collect:
        _mirror_collect_route_env()
    ensure_hermes_agent_import_path()
    return home, state
