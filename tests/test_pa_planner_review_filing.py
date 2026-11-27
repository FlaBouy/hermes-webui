import copy
import json
import uuid
from types import SimpleNamespace

import pytest

from api import auth, office_planner as office, pa_planner_writes as planner
from api.pa_planner_review_authority import authorize_review_filing
from test_pa_planner_writes import home, counts, tasks, request


def owner_handler():
    cookie = auth.create_session()
    return SimpleNamespace(
        headers={
            "Host": "127.0.0.1:19117",
            "Origin": "http://127.0.0.1:19117",
            "Cookie": f"{auth.COOKIE_NAME}={cookie}",
            auth.CSRF_HEADER_NAME: auth.csrf_token_for_session(cookie),
        },
        path="/api/project-reviews/fixture-filing",
    )


def filing_payload():
    return {
        "schema": "biggy-review-planner-file-v1",
        "operation_id": str(uuid.uuid4()),
        "expected": planner.context()["expected"],
        "source": {
            "review_project_id": "synthetic-review-2026",
            "source_item_id": "open-item-001",
            "source_revision": "review-r1",
        },
        "fields": {
            "title": "Check synthetic panel label",
            "priority": "high",
            "due": "2026-11-25",
        },
        "mode": "save",
    }


def authority(payload, allowed=True):
    trusted_source = copy.deepcopy(payload["source"])
    trusted_fields = copy.deepcopy(payload["fields"])
    return authorize_review_filing(
        owner_handler(),
        payload,
        validate_source=lambda source, fields: (
            allowed and source == trusted_source and fields == trusted_fields
        ),
    )


def test_documented_filing_call_same_operation_then_new_operation_same_source(home):
    payload = filing_payload()
    first = planner.file_review_task(payload, authority=authority(payload))
    assert first["task"]["review_project_id"] == payload["source"]["review_project_id"]
    assert first["source_link"] == payload["source"]
    replay = planner.file_review_task(payload, authority=authority(payload))
    assert replay["replayed"] is True
    fresh = {
        **copy.deepcopy(payload),
        "operation_id": str(uuid.uuid4()),
        "expected": planner.context()["expected"],
    }
    linked = planner.file_review_task(fresh, authority=authority(fresh))
    assert linked["source_existing"] is True
    assert linked["task"]["id"] == first["task"]["id"]
    assert counts() == (1, 1)


def test_new_filing_operation_preserves_owner_task_edits(home):
    payload = filing_payload()
    first = planner.file_review_task(payload, authority=authority(payload))
    task = first["task"]
    office.store().act(
        {
            "action": "update",
            "id": task["id"],
            "version": task["version"],
            "task": {**task, "title": "Owner changed title", "notes": "Retain me"},
        }
    )
    fresh = {
        **copy.deepcopy(payload),
        "operation_id": str(uuid.uuid4()),
        "expected": planner.context()["expected"],
    }
    linked = planner.file_review_task(fresh, authority=authority(fresh))
    assert linked["task"]["title"] == "Owner changed title"
    assert linked["task"]["notes"] == "Retain me"
    assert linked["task"]["version"] == 2
    assert linked["committed_version"] == 1
    replayed = planner.file_review_task(fresh, authority=authority(fresh))
    assert replayed["replayed"] is True
    assert replayed["task"]["id"] == task["id"]
    assert replayed["task"]["version"] == 2
    assert replayed["committed_version"] == 1
    # The pre-fix durable receipt retains the source-filing version correctly;
    # only its returned replay projection used to overwrite that version.
    checked = {**fresh, "mode": "check"}
    reconciled = planner.file_review_task(checked, authority=authority(checked))
    assert reconciled["committed_version"] == 1
    assert counts() == (1, 2)


def test_conflicting_reuse_of_source_item_does_not_overwrite(home):
    payload = filing_payload()
    planner.file_review_task(payload, authority=authority(payload))
    changed = {
        **copy.deepcopy(payload),
        "operation_id": str(uuid.uuid4()),
        "expected": planner.context()["expected"],
    }
    changed["fields"]["title"] = "Conflicting source revision content"
    with pytest.raises(office.Conflict):
        planner.file_review_task(changed, authority=authority(changed))
    assert counts() == (1, 1)
    assert tasks()[0]["title"] == "Check synthetic panel label"


def test_forged_authority_and_source_changes_fail_before_store(home):
    payload = filing_payload()
    with pytest.raises(PermissionError):
        planner.file_review_task(payload, authority={"owner": True})
    with pytest.raises(PermissionError):
        authority(payload, allowed=False)
    granted = authority(payload)
    payload["source"]["source_item_id"] = "different-item"
    with pytest.raises(PermissionError):
        planner.file_review_task(payload, authority=granted)
    assert not office.store().path.exists()


def test_other_project_same_item_is_distinct_but_same_project_concurrent_idempotent(
    home,
):
    from concurrent.futures import ThreadPoolExecutor

    payload = filing_payload()
    first = planner.file_review_task(payload, authority=authority(payload))
    calls = [
        {
            **copy.deepcopy(payload),
            "operation_id": str(uuid.uuid4()),
            "expected": planner.context()["expected"],
        }
        for _ in range(2)
    ]
    granted = [authority(p) for p in calls]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda pair: planner.file_review_task(pair[0], authority=pair[1]),
                zip(calls, granted),
            )
        )
    assert all(r["task"]["id"] == first["task"]["id"] for r in results)
    assert counts() == (1, 1)
    other = {
        **copy.deepcopy(payload),
        "operation_id": str(uuid.uuid4()),
        "expected": planner.context()["expected"],
    }
    other["source"]["review_project_id"] = "different-review"
    planner.file_review_task(other, authority=authority(other))
    assert counts() == (2, 2)
