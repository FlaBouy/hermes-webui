"""GUI Whiteboard (Workspace → Whiteboard): local board store + pane wiring (2026-12-03)."""
import json
import subprocess
from pathlib import Path

import pytest

from api import biggy_whiteboard as wb

ROOT = Path(__file__).resolve().parents[1]
BRAND = (ROOT / "static" / "biggy-brand.js").read_text(encoding="utf-8")
PAGE = (ROOT / "static" / "biggy-whiteboard" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "biggy-whiteboard" / "whiteboard.js").read_text(encoding="utf-8")
ROUTES = (ROOT / "api" / "routes.py").read_text(encoding="utf-8")


def board(title="Test board"):
    return {
        "title": title,
        "items": [
            {"id": "s1", "type": "section", "x": 0, "y": 0, "w": 600, "h": 40, "text": "01  FLOW", "color": "blue"},
            {"id": "a", "type": "rect", "x": 0, "y": 80, "w": 192, "h": 96, "text": "Biggy WebUI", "color": "mint"},
            {"id": "b", "type": "cylinder", "x": 300, "y": 80, "w": 192, "h": 120, "text": "Graph store", "color": "purple", "dash": True},
            {"id": "t", "type": "table", "x": 0, "y": 300, "w": 400, "h": 120, "rows": [["Host", "Role"], ["PLATO", "Knowledge service"]], "color": "slate"},
        ],
        "connectors": [{"id": "c1", "from": {"id": "a"}, "to": {"id": "b"}, "kind": "elbow", "end": "arrow", "dash": True, "label": "indexer"}],
    }


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("BIGGY_WHITEBOARD_ROOT", str(tmp_path / "boards"))
    return tmp_path / "boards"


def test_create_list_get_and_summary(store):
    r = wb.save_board({"board": board()})
    assert r["rev"] == 1 and r["id"].startswith("test-board-")
    assert [b["id"] for b in wb.list_boards()["boards"]] == [r["id"]]
    got = wb.get_board(r["id"])
    assert got["rev"] == 1 and got["board"]["items"][1]["text"] == "Biggy WebUI"
    md = (store / (r["id"] + ".md")).read_text(encoding="utf-8")
    assert "## 01 FLOW" in md
    assert "[mint · verified in current inspection] Biggy WebUI (rect)" in md
    assert "[purple · requested target, not deployed · dashed] Graph store (cylinder)" in md
    assert "| PLATO | Knowledge service |" in md
    assert "- Biggy WebUI → Graph store — indexer (dashed)" in md
    assert len(list((store / "revisions" / r["id"]).glob("*.json"))) == 1


def test_save_increments_rev_and_rejects_stale(store):
    r = wb.save_board({"board": board()})
    r2 = wb.save_board({"id": r["id"], "rev": 1, "board": board("Renamed")})
    assert r2["rev"] == 2
    with pytest.raises(wb.WhiteboardError) as e:
        wb.save_board({"id": r["id"], "rev": 1, "board": board()})
    assert e.value.status == 409 and e.value.extra["rev"] == 2
    # Snapshots are rate limited (one per 10 minutes).
    assert len(list((store / "revisions" / r["id"]).glob("*.json"))) == 1


def test_removed_board_is_not_resurrected(store):
    r = wb.save_board({"board": board()})
    (store / (r["id"] + ".json")).unlink()
    with pytest.raises(wb.WhiteboardError) as e:
        wb.save_board({"id": r["id"], "rev": 1, "board": board()})
    assert e.value.status == 410
    assert not (store / (r["id"] + ".json")).exists()


@pytest.mark.parametrize("bad", [
    {"title": "x", "items": [{"id": "a", "type": "blob", "x": 0, "y": 0, "w": 1, "h": 1}], "connectors": []},
    {"title": "x", "items": [], "connectors": [{"from": {"id": "a"}, "to": {"id": "b"}}]},
    {"title": "", "items": [], "connectors": []},
])
def test_invalid_boards_rejected(store, bad):
    with pytest.raises(wb.WhiteboardError):
        wb.save_board({"board": bad})


def test_bad_ids_rejected(store):
    for bad in ["../x", "A", "", "x" * 80]:
        with pytest.raises(wb.WhiteboardError):
            wb.get_board(bad)


def test_unreachable_share_reports_503(tmp_path, monkeypatch):
    monkeypatch.setenv("BIGGY_WHITEBOARD_ROOT", str(tmp_path / "missing" / "boards"))
    with pytest.raises(wb.WhiteboardError) as e:
        wb.list_boards()
    assert e.value.status == 503


def test_pane_loads_local_editor_and_old_diagram_editor_is_gone():
    assert "'/static/biggy-whiteboard/index.html?v=" in BRAND
    for gone in ("planner-whimsical", "BIGGY_LOCAL_DIAGRAM_URL", "argus-open-local-diagram", "showBiggyWhiteboardView",
                 "biggy-whiteboard-back", "biggy-whimsical-retry-board", "Whiteboard · Whimsical"):
        assert gone not in BRAND
    assert not (ROOT / "static" / "planner-whimsical.html").exists()
    assert "argus-close-whiteboard" in BRAND and "argus-close-whiteboard" in JS


def test_routes_post_is_behind_csrf():
    csrf_at = ROUTES.index("if not _csrf_exempt_path(parsed.path) and not _check_csrf(handler):")
    post_at = ROUTES.index("return whiteboard_http(handler, parsed, 'POST')")
    assert post_at > csrf_at
    assert "return whiteboard_http(handler, parsed, 'GET')" in ROUTES


def test_editor_has_whimsical_style_controls():
    for tool in ("select", "hand", "rect", "pill", "cylinder", "diamond", "sticky", "text", "section", "table", "connector"):
        assert f'data-tool="{tool}"' in PAGE
    for needle in ("wb-undo", "wb-redo", "wb-save", "wb-fit", "wb-zoom", "wb-board", "wb-new"):
        assert f'id="{needle}"' in PAGE
    assert "addEventListener('wheel'" in JS and "X-Hermes-CSRF-Token" in JS


def test_elbow_routing_and_arrows_node():
    # whiteboard.js needs a DOM; route logic is checked through a copy of the pure function.
    src = JS[JS.index("const SIDES"):JS.index("function midpoint")].replace("export function", "function")
    code = src + """
const a={x:0,y:0,w:100,h:50}, b={x:300,y:200,w:100,h:50};
const p=routeConnector({from:{id:'a'},to:{id:'b'},kind:'elbow'},a,b);
const ok=p.length>=3 && p.every((q,i)=>i===0||q.x===p[i-1].x||q.y===p[i-1].y) && p[0].x===100 && p[p.length-1].x===300;
const s=routeConnector({from:{id:'a'},to:{id:'b'},kind:'straight'},a,b);
console.log(JSON.stringify({ok, straight:s.length}));
"""
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"ok": True, "straight": 2}
