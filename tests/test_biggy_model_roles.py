"""Model roles map: defaults, writes, guards, heavy fallback, voice lane wiring."""

import importlib
import json
import sys
from pathlib import Path

import pytest

from api import biggy_model_roles as mr

MODELS = [
    {"id": "qwen/qwen3.5-35b-a3b", "state": "loaded"},
    {"id": "openai/gpt-oss-20b", "state": "loaded"},
    {"id": "td-heavy", "state": "loaded"},
    {"id": "qwen/qwen3-14b", "state": "loaded"},
    {"id": "openai/gpt-oss-120b", "state": "not-loaded"},
]


@pytest.fixture(autouse=True)
def roles_file(tmp_path, monkeypatch):
    p = tmp_path / "model-roles.json"
    monkeypatch.setenv("BIGGY_MODEL_ROLES_PATH", str(p))
    return p


def test_defaults_when_missing_or_corrupt(roles_file):
    assert mr.read_roles() == mr.DEFAULTS
    roles_file.write_text("{not json")
    assert mr.read_roles() == mr.DEFAULTS


def test_bad_entries_fall_back_per_field(roles_file):
    roles_file.write_text(json.dumps({"roles": {"voice": {"model": "", "reasoning": "extreme"},
                                                "heavy": {"model": "openai/gpt-oss-20b"}}}))
    roles = mr.read_roles()
    assert roles["voice"] == mr.DEFAULTS["voice"]
    assert roles["heavy"] == {"model": "openai/gpt-oss-20b", "reasoning": "low"}


def test_set_voice_and_heavy_persist(roles_file):
    out = mr.set_role("voice", "openai/gpt-oss-20b", None, _models=MODELS)
    assert out["after"]["model"] == "openai/gpt-oss-20b"
    mr.set_role("heavy", None, "medium", _models=MODELS)
    saved = json.loads(roles_file.read_text())
    assert saved["roles"]["voice"]["model"] == "openai/gpt-oss-20b"
    assert saved["roles"]["heavy"] == {"model": "td-heavy", "reasoning": "medium"}
    assert oct(roles_file.stat().st_mode & 0o777) == "0o600"


def test_coordinator_writes_through(roles_file):
    seen = []
    mr.set_role("coordinator", "openai/gpt-oss-20b", "low", _models=MODELS,
                _apply=lambda m, r: seen.append((m, r)))
    assert seen == [("openai/gpt-oss-20b", "low")]
    assert mr.role_model("coordinator") == "openai/gpt-oss-20b"


def test_coordinator_write_failure_leaves_map_unchanged(roles_file):
    def boom(m, r):
        raise RuntimeError("config write failed")
    with pytest.raises(RuntimeError):
        mr.set_role("coordinator", "openai/gpt-oss-20b", None, _models=MODELS, _apply=boom)
    assert mr.read_roles() == mr.DEFAULTS


@pytest.mark.parametrize("kwargs,msg", [
    ({"role": "chef", "model": "td-heavy"}, "role must be"),
    ({"role": "voice", "model": "nope/model"}, "not available"),
    ({"role": "voice", "model": "openai/gpt-oss-120b"}, "not loaded"),
    ({"role": "voice", "reasoning": "extreme"}, "reasoning must be"),
    ({"role": "voice"}, "nothing to change"),
])
def test_set_role_refusals(kwargs, msg):
    with pytest.raises(ValueError, match=msg):
        mr.set_role(kwargs.pop("role"), _models=MODELS, **kwargs)


def test_set_role_refuses_when_lm_studio_down(monkeypatch):
    monkeypatch.setattr(mr, "list_models", lambda *a, **k: None)
    with pytest.raises(ValueError, match="not reachable"):
        mr.set_role("voice", "td-heavy")


@pytest.mark.parametrize("model,msg", [
    (mr.EMBED_MODEL, "protected"),
    ("qwen/qwen3-14b", "protected"),
    ("qwen/qwen3.5-35b-a3b", "assigned to"),
    ("td-heavy", "assigned to"),
])
def test_unload_guards(model, msg):
    calls = []
    with pytest.raises(ValueError, match=msg):
        mr.unload_model(model, _run=lambda a, t: calls.append(a) or (0, ""), _models=MODELS)
    assert calls == []


def test_unload_and_load_run_lms():
    calls = []
    run = lambda a, t: calls.append(a) or (0, "")
    assert mr.unload_model("openai/gpt-oss-20b", _run=run, _models=MODELS)["changed"] is True
    assert mr.load_model("openai/gpt-oss-120b", _run=run, _models=MODELS)["changed"] is True
    assert mr.load_model("td-heavy", _run=run, _models=MODELS)["changed"] is False
    assert calls == [["unload", "openai/gpt-oss-20b"], ["load", "openai/gpt-oss-120b", "-y"]]


def test_load_failure_raises():
    with pytest.raises(RuntimeError, match="could not load"):
        mr.load_model("openai/gpt-oss-120b", _run=lambda a, t: (1, "out of memory"), _models=MODELS)


def test_heavy_fallback():
    assert mr.heavy_model_now(MODELS) == ("td-heavy", "")
    no_td = [m for m in MODELS if m["id"] != "td-heavy"]
    model, note = mr.heavy_model_now(no_td)
    assert model == mr.HEAVY_FALLBACK and "not available" in note


def test_handle_post_dispatch():
    with pytest.raises(ValueError, match="action must be"):
        mr.handle_post({"action": "delete"})
    with pytest.raises(ValueError, match="JSON object"):
        mr.handle_post(["x"])


def test_voice_lane_reads_role_map(roles_file, monkeypatch):
    from api import biggy_voice_route as vr
    monkeypatch.delenv("BIGGY_V6_LIGHT_MODEL", raising=False)
    assert vr._voice_role_model() == vr.DEFAULT_MODEL  # no map yet
    roles_file.write_text(json.dumps({"roles": {"voice": {"model": "qwen/qwen3.8-27b"}}}))
    assert vr._voice_role_model() == "qwen/qwen3.8-27b"
    roles_file.write_text("garbage")
    assert vr._voice_role_model() == mr.DEFAULTS["voice"]["model"]


def test_rag_heavy_role(tmp_path, monkeypatch):
    rag_dir = Path(__file__).resolve().parents[1] / "runtime" / "argus-rag"
    monkeypatch.syspath_prepend(str(rag_dir))
    sys.modules.pop("rag_config", None)
    rc = importlib.import_module("rag_config")
    p = tmp_path / "roles.json"
    monkeypatch.setattr(rc, "MODEL_ROLES_PATH", str(p))
    assert rc.heavy_role() == (rc.DEFAULT_MODEL, "low")  # no map
    p.write_text(json.dumps({"roles": {"heavy": {"model": "td-heavy", "reasoning": "medium"}}}))
    monkeypatch.setattr(rc, "gateway_models", lambda timeout=5: {"td-heavy", "qwen/qwen3.5-35b-a3b"})
    assert rc.heavy_role() == ("td-heavy", "medium")
    monkeypatch.setattr(rc, "gateway_models", lambda timeout=5: {"qwen/qwen3.5-35b-a3b"})
    assert rc.heavy_role() == (rc.HEAVY_FALLBACK, "medium")
    monkeypatch.setattr(rc, "gateway_models", lambda timeout=5: {"openai/gpt-oss-20b"})
    assert rc.heavy_role() == (rc.DEFAULT_MODEL, "medium")


@pytest.mark.parametrize("raw", [None, "corrupt", {}, {"roles": {}},
    {"roles": {"heavy": {"model": "td-heavy", "reasoning": "low"}}},
    {"roles": {"voice": {"model": "", "reasoning": "extreme"}}}])
def test_missing_corrupt_partial_defaults_are_35b_without_writes(roles_file, raw):
    if raw is not None:
        roles_file.write_text("{invalid json" if raw == "corrupt" else json.dumps(raw))
    before = roles_file.read_bytes() if roles_file.exists() else None
    roles = mr.read_roles()
    assert roles["coordinator"] == {"model": "qwen/qwen3.5-35b-a3b", "reasoning": "none"}
    assert roles["voice"] == {"model": "qwen/qwen3.5-35b-a3b", "reasoning": "none"}
    assert roles["heavy"] == {"model": "td-heavy", "reasoning": "low"}
    assert (roles_file.read_bytes() if roles_file.exists() else None) == before


def test_explicit_owner_overrides_including_legacy_survive(roles_file):
    saved = {"coordinator": {"model": "qwen/qwen3.8-27b", "reasoning": "high"},
             "voice": {"model": "openai/gpt-oss-20b", "reasoning": "medium"},
             "heavy": {"model": "owner/custom-heavy", "reasoning": "none"}}
    roles_file.write_text(json.dumps({"roles": saved}))
    assert mr.read_roles() == saved


@pytest.mark.parametrize("models, expected, fallback", [
    ([{"id": "td-heavy", "state": "loaded"}, {"id": "qwen/qwen3.5-35b-a3b", "state": "loaded"}], "td-heavy", False),
    ([{"id": "qwen/qwen3.5-35b-a3b", "state": "loaded"}], "qwen/qwen3.5-35b-a3b", True),
    ([{"id": "qwen/qwen3.5-35b-a3b", "state": "not-loaded"}], "td-heavy", False),
    ([], "td-heavy", False),
    (None, "td-heavy", False),
])
def test_heavy_actual_loaded_fallback_and_unreachable(monkeypatch, models, expected, fallback):
    monkeypatch.setattr(mr, "list_models", lambda *a, **k: models)
    model, note = mr.heavy_model_now()
    assert model == expected
    assert note == ("td-heavy is not available; using qwen/qwen3.5-35b-a3b on Smedley" if fallback else "")


@pytest.mark.parametrize("corrupt", [False, True])
def test_new_default35_is_assigned_and_cannot_be_unloaded(roles_file, corrupt):
    if corrupt:
        roles_file.write_text("corrupt")
    calls = []
    with pytest.raises(ValueError, match="assigned to"):
        mr.unload_model("qwen/qwen3.5-35b-a3b", _run=lambda a, t: calls.append(a) or (0, ""), _models=MODELS)
    assert calls == []


def test_explicit_legacy_assigned_model_unload_protection_is_preserved(roles_file):
    roles_file.write_text(json.dumps({"roles": {"voice": {"model": "qwen/qwen3.8-27b", "reasoning": "none"}}}))
    calls = []
    with pytest.raises(ValueError, match="assigned to.*voice"):
        mr.unload_model("qwen/qwen3.8-27b", _run=lambda a, t: calls.append(a) or (0, ""),
                        _models=[{"id": "qwen/qwen3.8-27b", "state": "loaded"}])
    assert calls == []


def test_explicit_loaded_legacy_heavy_choice_is_preserved(roles_file):
    roles_file.write_text(json.dumps({"roles": {"heavy": {"model": "qwen/qwen3.8-27b", "reasoning": "high"}}}))
    assert mr.heavy_model_now([{"id": "qwen/qwen3.8-27b", "state": "loaded"},
                               {"id": "qwen/qwen3.5-35b-a3b", "state": "loaded"}]) == ("qwen/qwen3.8-27b", "")
