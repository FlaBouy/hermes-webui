from pathlib import Path
from types import SimpleNamespace
import importlib.util
import subprocess

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("workspace_perf",ROOT/"api/workspace_open_performance.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SOURCE=(ROOT/"tests/fixtures/workspace_optional_health_input.js").read_bytes()
def transform(body=SOURCE,**changes):
    values=dict(command="GET",path="/biggy-workspace/static/app.js")
    status=changes.pop("status",200);ctype=changes.pop("ctype","application/javascript")
    values.update(changes)
    return module.extend_workspace_open(SimpleNamespace(**values),status,body,ctype)

def test_optional_health_behavior(tmp_path):
    changed=transform()
    assert changed!=SOURCE
    candidate=tmp_path/"app.js";candidate.write_bytes(changed)
    subprocess.run(["node",str(ROOT/"tests/fixtures/run_workspace_optional_health.mjs"),str(candidate)],check=True)

def test_unknown_route_method_type_version_remains_unchanged():
    for changes in ({"path":"/other/app.js"},{"command":"POST"},{"status":401},{"ctype":"text/plain"}):
        assert transform(**changes)==SOURCE
    for old in [b"await refresh();",b"const aiProbe = await api",b"const argusResp = await fetch",b"headers: { Accept:"]:
        changed=SOURCE.replace(old,b"upstream changed",1)
        assert transform(changed)==changed
    assert transform(b"\xff")==b"\xff"
    once=transform();assert transform(once)==once

def test_mail_watch_singleflight():
    subprocess.run(["node",str(ROOT/"tests/fixtures/run_mail_watch_singleflight.mjs"),str(ROOT/"static/biggy-email-subscriptions.js")],check=True)
