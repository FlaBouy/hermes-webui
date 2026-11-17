"""Authenticated Content connection checks; no publication adapter is enabled.

The existing Content authority resolves the profile and server-reviewed export.
The dedicated owner-local transport can only read its own session. Connection
receipts are not external-publication approval, jobs, or provider post receipts.
"""
import json
import math
import time
import uuid
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_jobs import package
from api.content_publish_session import request, locations

KIND = "publisher_connection_check"
DISABLED = "The dedicated browser supports read-only connection checks. Upload and posting are disabled."


def session_status(binding_id, client=request):
    try:
        receipt = client("status")
        result = receipt["result"]
        connected = (isinstance(result.get("session_binding"), str)
                     and result.get("readonly_only") is True
                     and result.get("profile") == str(locations()[1])
                     and result.get("state") in {"login_window_ready", "qualified_readonly", "qualification_incomplete", "service_available_browser_not_started", "service_available_page_not_ready"})
        browser_started = connected and result.get('browser_started', result.get('state') != 'service_available_browser_not_started') is True
        service_only = connected and (not browser_started or result.get('page_start_pending') is True)
        return {"binding_id": binding_id, "connected": connected,
                "browser_started": browser_started, "browser_start_pending": service_only,
                "readiness_state": result.get('state') if connected else "unavailable",
                "session_binding": result.get("session_binding") if connected else None,
                "receipt_id": receipt.get("request_id"), "read_only": True,
                "posting_enabled": False, "account_check_fresh": False,
                "execution_transport_ready": connected and result.get("execution_protocol_version") == 2 and result.get("publication_capability_ready") is True,
                "qualification_ready": browser_started and not service_only and result.get("qualification_protocol_version") == 2,
                "publication_enabled": result.get("publication_enabled") is True,
                "last_account_verified": browser_started and not service_only and result.get("account_verified") is True,
                "message": "Publisher service is available. The dedicated publishing page is prepared only after exact-package Publish consent." if service_only else DISABLED if connected else "Dedicated publishing browser is unavailable. Nothing was started."}
    except Exception:
        return {"binding_id": binding_id, "connected": False, "read_only": True,
                "posting_enabled": False, "account_check_fresh": False,
                "message": "Dedicated publishing browser is unavailable. Nothing was started."}


class Connection:
    def __init__(self, workflow, client=request, clock=time.time):
        self.w, self.store, self.client, self.clock = workflow, workflow.store, client, clock

    def current(self, selection):
        reviewed = Publication(self.w).review(selection)
        raw, _ = self.store.artifact(selection["job_id"])
        return package(reviewed, raw, self.w.content.binding_id)

    def _load(self, db, operation):
        row = db.execute("SELECT payload FROM jobs WHERE id=?", (operation,)).fetchone()
        if not row:
            raise core.Conflict("Connection check not found")
        value = json.loads(row[0])
        if value.get("kind") != KIND or value.get("profile_binding") != self.w.content.binding_id:
            raise core.Conflict("Connection check belongs to another operation or profile")
        return value

    def view(self, value):
        item, plan = value["package"], value["package"]["plan"]
        state = value["state"]
        if state == "checking" and self.clock() - value["created_at"] > 90:
            state = "unknown"
        try:
            current = self.current(plan["selection"]) == item
        except Exception:
            current = False
        if not current:
            state = "stale"
        return {"connection_id": value["id"], "state": state,
                "record_id": plan["record_id"], "record_version": plan["record_version"],
                "accepted_job_id": plan["selection"]["job_id"], "graphic_sha256": plan["graphic_sha256"],
                "package_sha256": item["package_sha256"], "selection": plan["selection"], "binding_id": self.w.content.binding_id,
                "connection_verified": state == "verified", "external_write": False,
                "external_publication_verified": False, "posting_enabled": False,
                "receipt": value.get("receipt"),
                "message": ("Connection verified for this accepted package. Upload and posting remain disabled."
                            if state == "verified" else "The accepted package changed; this check cannot apply to it."
                            if state == "stale" else "Connection check is in progress; no publication was started."
                            if state == "checking" else "Connection check could not be verified. No publication was started.")}

    def status(self, operation):
        if str(uuid.UUID(operation)) != operation:
            raise ValueError("Canonical connection UUID required")
        with self.store.db() as db:
            return self.view(self._load(db, operation))

    def check(self, operation, values):
        core.exact(values, "selection review_hash")
        Publication.validate_target({key: values["selection"][key] for key in Publication.TARGET})
        if str(uuid.UUID(operation)) != operation:
            raise ValueError("Canonical connection UUID required")
        item = self.current(values["selection"])
        if values["review_hash"] != item["review_hash"]:
            raise core.Conflict("Accepted post changed before connection check")
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM jobs WHERE id=?", (operation,)).fetchone():
                value = self._load(db, operation)
                if value["package"] != item:
                    raise core.Conflict("Connection operation already belongs to another package")
                return self.view(value)
            value = {"id": operation, "kind": KIND, "package": item,
                     "profile_binding": self.w.content.binding_id, "state": "checking",
                     "created_at": self.clock(), "external_write": False}
            db.execute("INSERT INTO jobs VALUES(?,?,NULL)", (operation, core.canonical(value).decode()))
        try:
            before = self.client("status")["result"]
            if (before.get("qualification_protocol_version") != 2
                    or before.get("profile") != str(locations()[1])
                    or not before.get("session_binding")):
                raise core.Unavailable("Draft-preserving observer update is required before another account check")
            receipt = self.client("verify_account", timeout=40)
            if len(core.canonical(receipt)) > 65536:
                raise core.Unavailable("Connection receipt exceeds bound")
            observed = receipt["result"]
            when = observed.get("observed_at")
            valid = (str(uuid.UUID(receipt["request_id"])) == receipt["request_id"]
                     and observed.get("state") == "qualified_readonly"
                     and observed.get("read_only") is True
                     and observed.get("readonly_only") is True
                     and observed.get("profile") == str(locations()[1])
                     and isinstance(observed.get("session_binding"), str)
                     and bool(observed["session_binding"])
                     and observed["session_binding"] == before["session_binding"]
                     and observed.get("account_verified") is True
                     and observed.get("group_verified") is True
                     and observed.get("category_verified") is True
                     and observed.get("authenticated_account_id") == Publication.TARGET["account_id"]
                     and observed.get("group_url") == Publication.TARGET["group_url"]
                     and observed.get("category_id") == Publication.TARGET["category_id"]
                     and type(when) in (int, float) and math.isfinite(when)
                     and 0 <= self.clock() - when <= 60
                     and bool(observed.get("evidence_reference")))
            value.update(state="verified" if valid else "blocked", receipt=receipt)
        except Exception as error:
            value.update(state="blocked", error_type=type(error).__name__)
        value["finished_at"] = self.clock()
        # Content may have changed during the read-only browser observation.
        # Preserve the original request/receipt; never silently rebind it.
        with self.store.db() as db, db:
            db.execute("UPDATE jobs SET payload=? WHERE id=?",
                       (core.canonical(value).decode(), operation))
        return self.view(value)
