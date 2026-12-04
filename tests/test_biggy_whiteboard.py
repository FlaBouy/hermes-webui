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


# ---------- links + review / approval (Rick 2026-12-04) ----------

@pytest.fixture()
def docs(tmp_path, monkeypatch):
    root = tmp_path / "Build Docs"
    (root / "Knowledge Well").mkdir(parents=True)
    (root / "Knowledge Well" / "P1.md").write_text("# P1 draft\n\nBody line.\n", encoding="utf-8")
    monkeypatch.setenv("BIGGY_WHITEBOARD_DOCS_ROOT", str(root))
    return root


def linked_board():
    b = board()
    b["items"][1]["link"] = "Knowledge Well/P1.md"
    return b


def test_link_is_kept_normalised_and_shown_in_summary(store, docs):
    b = linked_board()
    b["items"][1]["link"] = "/Users/rick/Mounts/Z/DATA/Build Docs/Knowledge Well/P1.md"
    r = wb.save_board({"board": b})
    item = wb.get_board(r["id"])["board"]["items"][1]
    assert item["link"] == "Knowledge Well/P1.md"
    assert "doc: Build Docs/Knowledge Well/P1.md" in (store / (r["id"] + ".md")).read_text()


@pytest.mark.parametrize("link", ["../secret.md", "Knowledge Well/../../x.md", "notes.txt", ""])
def test_bad_links_rejected(store, docs, link):
    b = board()
    b["items"][1]["link"] = link or "   "
    with pytest.raises(wb.WhiteboardError):
        wb.save_board({"board": b})


def test_doc_read_and_search_stay_inside_build_docs(store, docs):
    got = wb.get_doc("Knowledge Well/P1.md")
    assert got["path"] == "Knowledge Well/P1.md" and "Body line." in got["text"]
    assert wb.find_docs("p1")["docs"] == ["Knowledge Well/P1.md"]
    with pytest.raises(wb.WhiteboardError):
        wb.get_doc("../../etc/passwd.md")
    with pytest.raises(wb.WhiteboardError) as e:
        wb.get_doc("Knowledge Well/missing.md")
    assert e.value.status == 404


def test_only_owner_can_approve_or_request_changes(store, docs):
    r = wb.save_board({"board": linked_board()})
    for status in ("approved", "changes_requested"):
        with pytest.raises(wb.WhiteboardError) as e:
            wb.set_review({"id": r["id"], "item_id": "a", "status": status, "note": "x"}, owner=False)
        assert e.value.status == 403
    out = wb.set_review({"id": r["id"], "item_id": "a", "status": "in_review"}, owner=False)
    assert out["review"]["status"] == "in_review" and out["review"]["by"] == "Biggy GUI"


def test_owner_approval_stamps_the_linked_doc_once(store, docs):
    r = wb.save_board({"board": linked_board()})
    wb.set_review({"id": r["id"], "item_id": "a", "status": "in_review"}, owner=False)
    out = wb.set_review({"id": r["id"], "item_id": "a", "status": "approved"}, owner=True)
    assert out["review"]["by"] == "Rick"
    text = (docs / "Knowledge Well" / "P1.md").read_text()
    lines = text.split("\n")
    assert lines[0] == "# P1 draft" and lines[2].startswith(wb.STAMP_PREFIX + " Approved by Rick")
    assert text.count(wb.STAMP_PREFIX) == 1 and "Body line." in text
    board_md = (store / (r["id"] + ".md")).read_text()
    assert "review: Approved by Rick" in board_md


def test_changes_requested_needs_a_note_and_records_it(store, docs):
    r = wb.save_board({"board": linked_board()})
    with pytest.raises(wb.WhiteboardError):
        wb.set_review({"id": r["id"], "item_id": "a", "status": "changes_requested"}, owner=True)
    wb.set_review({"id": r["id"], "item_id": "a", "status": "changes_requested", "note": "Add the TD path"}, owner=True)
    assert "Note: Add the TD path" in (docs / "Knowledge Well" / "P1.md").read_text()


def test_save_cannot_set_or_wipe_a_review(store, docs):
    r = wb.save_board({"board": linked_board()})
    out = wb.set_review({"id": r["id"], "item_id": "a", "status": "approved"}, owner=True)
    b = wb.get_board(r["id"])["board"]
    b["items"][1].pop("review")                       # client drops it
    b["items"][2]["review"] = {"status": "approved", "by": "Rick"}   # client forges one
    wb.save_board({"id": r["id"], "rev": out["rev"], "board": b})
    items = {i["id"]: i for i in wb.get_board(r["id"])["board"]["items"]}
    assert items["a"]["review"]["status"] == "approved"
    assert "review" not in items["b"]


def test_unlinked_item_review_does_not_touch_docs(store, docs):
    r = wb.save_board({"board": board()})
    before = (docs / "Knowledge Well" / "P1.md").read_text()
    wb.set_review({"id": r["id"], "item_id": "b", "status": "approved"}, owner=True)
    assert (docs / "Knowledge Well" / "P1.md").read_text() == before
