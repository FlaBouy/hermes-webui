"""Load staged api/*.py into sys.modules without shadowing the installed WebUI api package."""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

STAGED_MODULES = (
    "pa_brief_auto_bootstrap",
    "pa_brief_auto_prepare",
    "pa_brief_auto_prepare_preflight",
    "pa_brief_auto_prepare_provision",
)


def _module_search_roots(staged_root: Path, webui_root: Path) -> list[Path]:
    roots: list[Path] = []
    for entry in (webui_root, staged_root):
        entry = entry.resolve()
        if entry not in roots:
            roots.append(entry)
    for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep):
        entry = entry.strip()
        if not entry:
            continue
        path = Path(entry).expanduser().resolve()
        if (path / "api" / "pa_brief_auto_prepare.py").is_file() and path not in roots:
            roots.append(path)
    return roots


def ensure_staged_api(staged_root: Path, webui_root: Path) -> None:
    roots = _module_search_roots(staged_root, webui_root)
    for name in STAGED_MODULES:
        qual = f"api.{name}"
        path = None
        for root in roots:
            candidate = root / "api" / f"{name}.py"
            if candidate.is_file():
                path = candidate
                break
        if path is None:
            continue
        if not path.is_file():
            continue
        if qual in sys.modules and getattr(sys.modules[qual], "__file__", "") == str(path):
            continue
        spec = importlib.util.spec_from_file_location(qual, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load staged module {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[qual] = module
        spec.loader.exec_module(module)


def bootstrap_provision_import(webui_root: Path, cand_root: Path) -> Path:
    """Installer/inline preflight: load provision from candidate without `import api` package clash."""
    webui_root = webui_root.expanduser().resolve()
    cand_root = cand_root.expanduser().resolve()
    if not os.environ.get("HERMES_WEBUI_DEFAULT_WORKSPACE", "").strip():
        default_ws = webui_root / "workspace"
        if default_ws.is_dir():
            os.environ["HERMES_WEBUI_DEFAULT_WORKSPACE"] = str(default_ws.resolve())
    os.chdir(webui_root)
    if str(webui_root) not in sys.path:
        sys.path.insert(0, str(webui_root))
    ensure_staged_api(cand_root, webui_root)
    return webui_root
