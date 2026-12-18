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


# ---------- Governance G3: Disputed status, dissent record, Rick's ruling ----------

SIDES = [
    {"side": "builder", "identity": "claude@smedley", "position": "All 12 tests pass on the commit.", "evidence": "Governance/verification/x/builder.md"},
    {"side": "verifier", "identity": "codex@smedley", "verdict": "fail", "position": "Cleanup removes a file outside its own folder.", "evidence": "Governance/verification/x/codex.txt"},
]


def disputed(store, docs, **extra):
    r = wb.save_board({"board": linked_board()})
    out = wb.raise_dispute(dict({"id": r["id"], "item_id": "a", "work": "G9 cleanup step", "positions": SIDES}, **extra))
    return r["id"], out


def test_a_dispute_marks_the_item_and_keeps_both_positions(store, docs):
    bid, out = disputed(store, docs, round="r-1")
    assert out["review"]["status"] == "disputed"
    item = {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]
    assert [p["side"] for p in item["dissent"]["positions"]] == ["builder", "verifier"]
    assert item["dissent"]["positions"][1]["verdict"] == "fail" and item["dissent"]["round"] == "r-1"
    assert wb.STAMP_PREFIX + " Disputed" in (docs / "Knowledge Well" / "P1.md").read_text()
    summary = (store / (bid + ".md")).read_text()
    assert "dispute over G9 cleanup step" in summary and "verifier codex@smedley" in summary


@pytest.mark.parametrize("positions", [None, [], SIDES[:1], [SIDES[0], SIDES[0]], [SIDES[1], SIDES[1]],
                                       [SIDES[0], dict(SIDES[1], position="")], [SIDES[0], dict(SIDES[1], side="judge")],
                                       [SIDES[0], dict(SIDES[1], identity=" ")]])
def test_a_dispute_needs_both_sides_with_a_position_each(store, docs, positions):
    r = wb.save_board({"board": linked_board()})
    with pytest.raises(wb.WhiteboardError):
        wb.raise_dispute({"id": r["id"], "item_id": "a", "work": "w", "positions": positions})
    assert "review" not in {i["id"]: i for i in wb.get_board(r["id"])["board"]["items"]}["a"]
    assert wb.STAMP_PREFIX not in (docs / "Knowledge Well" / "P1.md").read_text()


def test_a_dispute_needs_the_work_named_and_cannot_be_raised_twice(store, docs):
    r = wb.save_board({"board": linked_board()})
    with pytest.raises(wb.WhiteboardError):
        wb.raise_dispute({"id": r["id"], "item_id": "a", "work": "  ", "positions": SIDES})
    with pytest.raises(wb.WhiteboardError):
        wb.raise_dispute({"id": r["id"], "item_id": "a", "work": "w", "positions": SIDES, "ledger_item": "../x"})
    wb.raise_dispute({"id": r["id"], "item_id": "a", "work": "w", "positions": SIDES})
    with pytest.raises(wb.WhiteboardError) as e:
        wb.raise_dispute({"id": r["id"], "item_id": "a", "work": "w", "positions": SIDES})
    assert e.value.status == 409


@pytest.mark.parametrize("status", ["draft", "in_review", "approved", "changes_requested"])
def test_a_disputed_item_cannot_be_moved_by_review_even_by_rick(store, docs, status):
    bid, _ = disputed(store, docs)
    with pytest.raises(wb.WhiteboardError) as e:
        wb.set_review({"id": bid, "item_id": "a", "status": status, "note": "x"}, owner=True)
    assert e.value.status == 409
    assert {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]["review"]["status"] == "disputed"


def test_a_later_review_stamp_keeps_ricks_ruling_in_the_document(store, docs):
    bid, _ = disputed(store, docs)
    doc = docs / "Knowledge Well" / "P1.md"
    wb.rule({"id": bid, "item_id": "a", "ruling": "uphold_verifier", "note": "Fix | it"}, owner=True)
    ruled = [ln for ln in doc.read_text().split("\n") if ln.startswith(wb.RULING_PREFIX)]
    assert len(ruled) == 1 and "Uphold verifier by Rick" in ruled[0] and "Note: Fix" in ruled[0]
    for status in ("in_review", "approved", "draft", "in_review"):      # ordinary review traffic afterwards
        wb.set_review({"id": bid, "item_id": "a", "status": status}, owner=True)
        text = doc.read_text()
        assert [ln for ln in text.split("\n") if ln.startswith(wb.RULING_PREFIX)] == ruled
        assert text.count(wb.STAMP_PREFIX) == 1
    lines = doc.read_text().split("\n")
    assert lines[0].startswith("# ") and lines[1] == "" and lines[2].startswith(wb.STAMP_PREFIX)
    assert lines[3] == ruled[0] and lines[4] == "" and lines[5] != ""      # no blank lines pile up
    assert "Body line." in doc.read_text()


def test_a_second_ruling_on_the_same_document_adds_a_line(store, docs):
    bid, _ = disputed(store, docs)
    doc = docs / "Knowledge Well" / "P1.md"
    wb.rule({"id": bid, "item_id": "a", "ruling": "changes_requested", "note": "again"}, owner=True)
    wb.set_review({"id": bid, "item_id": "a", "status": "in_review"}, owner=True)
    wb.raise_dispute({"id": bid, "item_id": "a", "work": "second try", "positions": SIDES})
    wb.rule({"id": bid, "item_id": "a", "ruling": "uphold_builder"}, owner=True)
    ruled = [ln for ln in doc.read_text().split("\n") if ln.startswith(wb.RULING_PREFIX)]
    assert len(ruled) == 2 and "Changes requested" in ruled[0] and "Uphold builder" in ruled[1] and "second try" in ruled[1]
    assert doc.read_text().count(wb.STAMP_PREFIX) == 1


def test_an_item_rick_stopped_can_only_be_reopened_by_rick(store, docs):
    bid, _ = disputed(store, docs)
    wb.rule({"id": bid, "item_id": "a", "ruling": "stop"}, owner=True)
    for status in ("draft", "in_review"):
        with pytest.raises(wb.WhiteboardError) as e:
            wb.set_review({"id": bid, "item_id": "a", "status": status}, owner=False)
        assert e.value.status == 403
    assert {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]["review"]["status"] == "stopped"
    wb.set_review({"id": bid, "item_id": "a", "status": "in_review"}, owner=True)
    assert {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]["review"]["status"] == "in_review"


@pytest.mark.parametrize("status", ["disputed", "stopped"])
def test_review_cannot_set_disputed_or_stopped(store, docs, status):
    r = wb.save_board({"board": linked_board()})
    with pytest.raises(wb.WhiteboardError):
        wb.set_review({"id": r["id"], "item_id": "a", "status": status}, owner=True)
    assert "review" not in {i["id"]: i for i in wb.get_board(r["id"])["board"]["items"]}["a"]


def test_only_rick_can_rule_and_only_on_a_disputed_item(store, docs):
    bid, _ = disputed(store, docs)
    with pytest.raises(wb.WhiteboardError) as e:
        wb.rule({"id": bid, "item_id": "a", "ruling": "uphold_builder"}, owner=False)
    assert e.value.status == 403
    with pytest.raises(wb.WhiteboardError) as e:
        wb.rule({"id": bid, "item_id": "b", "ruling": "uphold_builder"}, owner=True)      # not disputed
    assert e.value.status == 409
    with pytest.raises(wb.WhiteboardError):
        wb.rule({"id": bid, "item_id": "a", "ruling": "split the difference"}, owner=True)
    with pytest.raises(wb.WhiteboardError):
        wb.rule({"id": bid, "item_id": "a", "ruling": "changes_requested"}, owner=True)   # needs a note
    assert {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]["review"]["status"] == "disputed"
    assert not (docs / "Governance" / "PRECEDENTS.md").exists()


@pytest.mark.parametrize("ruling,status,label", [("uphold_builder", "approved", "Uphold builder"),
                                                 ("uphold_verifier", "changes_requested", "Uphold verifier"),
                                                 ("changes_requested", "changes_requested", "Changes requested"),
                                                 ("stop", "stopped", "Stop")])
def test_each_ruling_moves_the_item_stamps_the_doc_and_logs_a_precedent(store, docs, ruling, status, label):
    bid, _ = disputed(store, docs)
    out = wb.rule({"id": bid, "item_id": "a", "ruling": ruling, "note": "Keep the file | list"}, owner=True)
    assert out["review"]["status"] == status and out["review"]["by"] == "Rick" and "warning" not in out
    item = {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]
    assert item["dissent"]["ruling"]["ruling"] == ruling and len(item["dissent"]["positions"]) == 2   # both sides are kept
    doc = (docs / "Knowledge Well" / "P1.md").read_text()
    assert doc.count(wb.STAMP_PREFIX) == 1 and f"Ruling on the dispute: {label}" in doc
    log = (docs / "Governance" / "PRECEDENTS.md").read_text()
    row = log.strip().split("\n")[-1]
    assert label in row and "G9 cleanup step" in row and "verifier codex@smedley (fail)" in row
    assert row.count("|") == 7 and "Keep the file / list" in row          # a bar in the note cannot break the table
    with pytest.raises(wb.WhiteboardError) as e:                            # one ruling per dispute
        wb.rule({"id": bid, "item_id": "a", "ruling": "stop"}, owner=True)
    assert e.value.status == 409
    assert (docs / "Governance" / "PRECEDENTS.md").read_text() == log


def test_rulings_add_rows_to_the_precedent_log_in_order(store, docs):
    first, _ = disputed(store, docs)
    wb.rule({"id": first, "item_id": "a", "ruling": "stop"}, owner=True)
    r = wb.save_board({"board": board("Second")})
    wb.raise_dispute({"id": r["id"], "item_id": "b", "work": "Second job", "positions": SIDES})
    wb.rule({"id": r["id"], "item_id": "b", "ruling": "uphold_builder"}, owner=True)
    rows = [ln for ln in (docs / "Governance" / "PRECEDENTS.md").read_text().split("\n") if ln.startswith("| 20")]
    assert len(rows) == 2 and "G9 cleanup step" in rows[0] and "Second job" in rows[1]


def test_save_cannot_set_or_wipe_a_dissent(store, docs):
    bid, out = disputed(store, docs)
    b = wb.get_board(bid)["board"]
    b["items"][1].pop("dissent"); b["items"][1].pop("review")        # client drops the dispute
    b["items"][2]["dissent"] = {"work": "forged", "positions": SIDES}   # client forges one
    wb.save_board({"id": bid, "rev": out["rev"], "board": b})
    items = {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}
    assert items["a"]["review"]["status"] == "disputed" and items["a"]["dissent"]["work"] == "G9 cleanup step"
    assert "dissent" not in items["b"]


def test_a_save_cannot_remove_a_disputed_item_but_can_after_the_ruling(store, docs):
    bid, out = disputed(store, docs)
    b = wb.get_board(bid)["board"]
    b["items"] = [i for i in b["items"] if i["id"] != "a"]            # the editor's Delete: the item is simply left out
    b["connectors"] = []
    with pytest.raises(wb.WhiteboardError) as e:
        wb.save_board({"id": bid, "rev": out["rev"], "board": b})
    assert e.value.status == 423 and e.value.extra == {"disputed": ["a"]}
    still = wb.get_board(bid)
    assert still["rev"] == out["rev"]                                 # nothing was written
    assert {i["id"]: i for i in still["board"]["items"]}["a"]["dissent"]["work"] == "G9 cleanup step"
    moved = wb.get_board(bid)["board"]
    moved["items"][1]["x"] = 500; moved["items"][1]["text"] = "Renamed"      # moving or rewording it is still allowed
    r2 = wb.save_board({"id": bid, "rev": out["rev"], "board": moved})
    ruled = wb.rule({"id": bid, "item_id": "a", "ruling": "stop"}, owner=True)
    assert ruled["rev"] == r2["rev"] + 1
    wb.save_board({"id": bid, "rev": ruled["rev"], "board": b})     # once Rick has ruled it can be removed
    assert "a" not in {i["id"] for i in wb.get_board(bid)["board"]["items"]}


def test_the_editor_keeps_disputed_items_out_of_delete():
    body = JS.split("function del() {")[1].split("function copySel")[0]
    assert "review?.status === 'disputed'" in body and "S.sel.delete(i.id)" in body


def ledger_stand_in(tmp_path, monkeypatch, code):
    said = tmp_path / "ledger-said.txt"
    cli = tmp_path / "gov"
    cli.write_text(f"#!/bin/sh\nprintf \"%s\\n\" \"$@\" > \"{said}\"\necho refused: evidence does not match\nexit {code}\n")
    cli.chmod(0o755)
    monkeypatch.setenv("BIGGY_GOV_CLI", str(cli))
    return said


def test_a_ruling_goes_to_the_ledger_first_when_the_dispute_names_a_ledger_item(store, docs, tmp_path, monkeypatch):
    said = ledger_stand_in(tmp_path, monkeypatch, 0)
    bid, _ = disputed(store, docs, ledger_item="g9-cleanup")
    wb.rule({"id": bid, "item_id": "a", "ruling": "uphold_verifier", "note": "Fix the cleanup"}, owner=True)
    args = said.read_text().split("\n")
    assert args[:5] == ["state", "g9-cleanup", "changes_requested", "--by", "rick"] and "Uphold verifier. Fix the cleanup" in args[6]


def test_a_ruling_the_ledger_refuses_changes_nothing_on_the_board(store, docs, tmp_path, monkeypatch):
    ledger_stand_in(tmp_path, monkeypatch, 2)
    bid, _ = disputed(store, docs, ledger_item="g9-cleanup")
    doc_before = (docs / "Knowledge Well" / "P1.md").read_text()
    with pytest.raises(wb.WhiteboardError) as e:
        wb.rule({"id": bid, "item_id": "a", "ruling": "uphold_builder"}, owner=True)
    assert e.value.status == 409 and "evidence does not match" in str(e.value)
    item = {i["id"]: i for i in wb.get_board(bid)["board"]["items"]}["a"]
    assert item["review"]["status"] == "disputed" and "ruling" not in item["dissent"]
    assert (docs / "Knowledge Well" / "P1.md").read_text() == doc_before
    assert not (docs / "Governance" / "PRECEDENTS.md").exists()


def test_a_ruling_without_a_ledger_item_does_not_call_the_ledger(store, docs, tmp_path, monkeypatch):
    said = ledger_stand_in(tmp_path, monkeypatch, 2)
    bid, _ = disputed(store, docs)
    wb.rule({"id": bid, "item_id": "a", "ruling": "stop"}, owner=True)
    assert not said.exists()


def test_after_a_ruling_the_item_can_be_reviewed_and_disputed_again(store, docs):
    bid, _ = disputed(store, docs)
    wb.rule({"id": bid, "item_id": "a", "ruling": "uphold_verifier"}, owner=True)
    assert wb.set_review({"id": bid, "item_id": "a", "status": "in_review"}, owner=False)["review"]["status"] == "in_review"
    again = wb.raise_dispute({"id": bid, "item_id": "a", "work": "Second look", "positions": SIDES})
    assert again["review"]["status"] == "disputed" and "ruling" not in again["dissent"]


def test_dispute_routes_and_editor_controls_are_wired():
    src = (ROOT / "api" / "biggy_whiteboard.py").read_text(encoding="utf-8")
    assert "path == '/dispute'" in src and "rule(read_body(handler), owner=is_owner(handler))" in src
    for ruling in ("uphold_builder", "uphold_verifier", "changes_requested", "stop"):
        assert ruling in JS
    assert "disputed: 'Disputed'" in JS and "/ruling" in JS and 'id="wb-doc-dissent"' in PAGE
    css = (ROOT / "static" / "biggy-whiteboard" / "whiteboard.css").read_text(encoding="utf-8")
    assert ".wb-badge.rv-disputed" in css and ".wb-badge.rv-stopped" in css
