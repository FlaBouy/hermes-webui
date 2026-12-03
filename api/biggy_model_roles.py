"""Biggy model roles: one owner-editable map of which local model does which job.

Roles
  coordinator  Biggy's chat default (phone/watch/GUI turns). Written through to the
               profile config.yaml default model + agent.reasoning_effort, so the
               existing Settings "Default Model" picker and the CLI stay in step.
  voice        The fast local voice lane (api/biggy_voice_route.py).
  heavy        Document/NEC/RAG/design answers (runtime/argus-rag/rag_config.py).
               Falls back to HEAVY_FALLBACK on Smedley when its model is not
               available. Never falls back to a cloud model.

The map lives in the Biggy profile state dir (not Git). Changes apply on the next
turn; no restart. Only models LM Studio reports as available can be assigned.
LM Studio load/unload is guarded: the embedding model, any model currently
assigned to a role, and models on other machines that this job does not own are
refused.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Any

SCHEMA = "biggy.model_roles.v1"
ROLES = ("coordinator", "voice", "heavy")
REASONING = ("none", "low", "medium", "high")
LMS_BASE = "http://127.0.0.1:1234"
LMS_CLI = "/Users/rick/.lmstudio/bin/lms"
EMBED_MODEL = "text-embedding-nomic-embed-text-v1.5"
HEAVY_FALLBACK = "qwen/qwen3.5-35b-a3b"
# Models the role tool must never unload (not ours to manage).
PROTECTED_UNLOAD = frozenset({EMBED_MODEL, "qwen/qwen3-14b"})

DEFAULTS: dict[str, dict[str, str]] = {
    "coordinator": {"model": HEAVY_FALLBACK, "reasoning": "none"},
    "voice": {"model": HEAVY_FALLBACK, "reasoning": "none"},
    "heavy": {"model": "td-heavy", "reasoning": "low"},   # Strata on TD via the model gateway (2026-12-03)
}
GATEWAY_MODELS = "http://127.0.0.1:8097/v1/models"

_LOCK = threading.Lock()


def roles_path() -> Path:
    override = os.environ.get("BIGGY_MODEL_ROLES_PATH", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".hermes" / "profiles" / "biggy" / "model-roles.json"


def _clean(raw: Any) -> dict[str, dict[str, str]]:
    out = {k: dict(v) for k, v in DEFAULTS.items()}
    roles = raw.get("roles") if isinstance(raw, dict) else None
    if isinstance(roles, dict):
        for role in ROLES:
            entry = roles.get(role)
            if not isinstance(entry, dict):
                continue
            model = str(entry.get("model") or "").strip()
            reasoning = str(entry.get("reasoning") or "").strip().lower()
            if model and len(model) <= 200:
                out[role]["model"] = model
            if reasoning in REASONING:
                out[role]["reasoning"] = reasoning
    return out


def read_roles() -> dict[str, dict[str, str]]:
    """Current role map; defaults for anything missing or unreadable. Never raises."""
    try:
        return _clean(json.loads(roles_path().read_text(encoding="utf-8")))
    except Exception:
        return _clean(None)


def _write_roles(roles: dict[str, dict[str, str]]) -> None:
    path = roles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"schema": SCHEMA, "roles": roles}, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".model-roles.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def role_model(role: str) -> str:
    return read_roles()[role]["model"]


def role_reasoning(role: str) -> str:
    return read_roles()[role]["reasoning"]


# ---------- LM Studio ----------

def list_models(timeout: float = 4.0) -> list[dict[str, Any]] | None:
    """Models LM Studio can serve right now (local + LM Link peers). None if unreachable."""
    try:
        with urllib.request.urlopen(LMS_BASE + "/api/v0/models", timeout=timeout) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    out = []
    for m in data.get("data", []) if isinstance(data, dict) else []:
        mid = str(m.get("id") or "").strip()
        if not mid or m.get("type") == "embeddings" or mid == EMBED_MODEL:
            continue
        out.append({
            "id": mid,
            "state": str(m.get("state") or ""),
            "quant": str(m.get("quantization") or ""),
            "max_context": m.get("max_context_length"),
        })
    # Fleet models served through the Biggy model gateway (td-heavy = Strata on TD), listed when they answer.
    try:
        with urllib.request.urlopen(GATEWAY_MODELS, timeout=timeout) as r:
            gw = json.loads(r.read())
        known = {m["id"] for m in out}
        for m in gw.get("data", []) if isinstance(gw, dict) else []:
            if m.get("served_by") and m.get("id") not in known:
                out.append({"id": str(m["id"]), "state": "loaded", "quant": "", "max_context": None,
                            "host": str(m.get("owned_by") or "")})
    except Exception:
        pass
    return out


def _available_ids(models: list[dict[str, Any]] | None) -> set[str]:
    return {m["id"] for m in models or []}


def _loaded_ids(models: list[dict[str, Any]] | None) -> set[str]:
    return {m["id"] for m in models or [] if m.get("state") == "loaded"}


def heavy_model_now(models: list[dict[str, Any]] | None = None) -> tuple[str, str]:
    """(model, note) for the heavy role, with the Smedley fallback when unavailable."""
    want = role_model("heavy")
    models = list_models() if models is None else models
    if models is None:
        return want, ""
    loaded = _loaded_ids(models)
    if want in loaded:
        return want, ""
    if HEAVY_FALLBACK in loaded:
        return HEAVY_FALLBACK, f"{want} is not available; using {HEAVY_FALLBACK} on Smedley"
    return want, ""


def status() -> dict[str, Any]:
    models = list_models()
    roles = read_roles()
    heavy, note = heavy_model_now(models)
    return {
        "schema": SCHEMA,
        "roles": roles,
        "heavy_effective": heavy,
        "heavy_note": note,
        "lm_studio_reachable": models is not None,
        "models": models or [],
        "reasoning_options": list(REASONING),
    }


# ---------- writes ----------

def _apply_coordinator(model: str, reasoning: str) -> None:
    """Write the coordinator through to the profile default model + reasoning effort."""
    from api.config import set_hermes_default_model, set_reasoning_effort

    set_hermes_default_model(model, provider="lmstudio")
    set_reasoning_effort(reasoning)


def set_role(role: str, model: str | None = None, reasoning: str | None = None,
             *, _apply=_apply_coordinator, _models=None) -> dict[str, Any]:
    role = str(role or "").strip().lower()
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    model = str(model or "").strip() or None
    reasoning = str(reasoning or "").strip().lower() or None
    if reasoning is not None and reasoning not in REASONING:
        raise ValueError(f"reasoning must be one of {', '.join(REASONING)}")
    if model is None and reasoning is None:
        raise ValueError("nothing to change: give a model and/or reasoning")
    if model is not None:
        models = list_models() if _models is None else _models
        if models is None:
            raise ValueError("LM Studio is not reachable; cannot check the model")
        if model not in _available_ids(models):
            raise ValueError(f"{model} is not available in LM Studio")
        if model not in _loaded_ids(models):
            raise ValueError(f"{model} is not loaded; load it first")
    with _LOCK:
        roles = read_roles()
        before = dict(roles[role])
        if model is not None:
            roles[role]["model"] = model
        if reasoning is not None:
            roles[role]["reasoning"] = reasoning
        if role == "coordinator":
            _apply(roles[role]["model"], roles[role]["reasoning"])
        _write_roles(roles)
    return {"ok": True, "role": role, "before": before, "after": roles[role], "roles": roles}


def _run_lms(args: list[str], timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run([LMS_CLI, *args], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr)[-600:]
    except subprocess.TimeoutExpired:
        return 124, "lms timed out"
    except FileNotFoundError:
        return 127, "lms CLI not found"


def load_model(model: str, *, _run=_run_lms, _models=None) -> dict[str, Any]:
    model = str(model or "").strip()
    if not model:
        raise ValueError("model is required")
    models = list_models() if _models is None else _models
    if models is not None and model in _loaded_ids(models):
        return {"ok": True, "model": model, "changed": False, "detail": "already loaded"}
    code, out = _run(["load", model, "-y"], 600)
    if code != 0:
        raise RuntimeError(f"LM Studio could not load {model}: {out.strip()[-300:]}")
    return {"ok": True, "model": model, "changed": True}


def unload_model(model: str, *, _run=_run_lms, _models=None) -> dict[str, Any]:
    model = str(model or "").strip()
    if not model:
        raise ValueError("model is required")
    if model in PROTECTED_UNLOAD:
        raise ValueError(f"{model} is protected and will not be unloaded")
    in_use = {r: e["model"] for r, e in read_roles().items() if e["model"] == model}
    if in_use:
        raise ValueError(f"{model} is assigned to {', '.join(in_use)}; reassign that role first")
    models = list_models() if _models is None else _models
    if models is not None and model not in _loaded_ids(models):
        return {"ok": True, "model": model, "changed": False, "detail": "not loaded"}
    code, out = _run(["unload", model], 120)
    if code != 0:
        raise RuntimeError(f"LM Studio could not unload {model}: {out.strip()[-300:]}")
    return {"ok": True, "model": model, "changed": True}


def handle_post(body: dict[str, Any]) -> dict[str, Any]:
    """POST /api/biggy/model-roles. {role, model?, reasoning?} or {action: load|unload, model}."""
    if not isinstance(body, dict):
        raise ValueError("JSON object required")
    action = str(body.get("action") or "set").strip().lower()
    if action == "set":
        return set_role(body.get("role"), body.get("model"), body.get("reasoning"))
    if action == "load":
        return load_model(body.get("model"))
    if action == "unload":
        return unload_model(body.get("model"))
    raise ValueError("action must be set, load or unload")
