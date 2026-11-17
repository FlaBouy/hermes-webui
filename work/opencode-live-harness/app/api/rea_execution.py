"""Existing authenticated Core exchange + existing journal, actual upstream worker.
No process may be started by admission, GET, client receipts or recovery.
"""

from pathlib import Path
import copy, hashlib, json, threading, uuid
from api.rea_action_contract import (
    produce_action,
    retained_body,
    job_id,
    owner_descriptor,
    clock,
)
from api.rea_jobs import Jobs, public_status, ReaUncertain
from api.rea_targets import capture_manifest, read_bound_file
from api.rea_worker import runtime_binding, run_worker


def existing_core_exchange(body):
    from urllib.request import urlopen
    from api.argus_route import exchange_native_core_phase, _pa_core_token

    return exchange_native_core_phase(
        body, phase=body["core_phase"], opener=urlopen, token_provider=_pa_core_token
    )


class Execution:
    def __init__(
        self,
        *,
        profile_home,
        journal_root,
        profile,
        sid,
        owner_info,
        exchange=None,
        launch=None,
    ):
        if profile != "biggy":
            raise PermissionError("rea_biggy_only")
        self.home = Path(profile_home)
        self.jobs = Jobs(journal_root, profile, sid)
        self.profile = profile
        self.sid = sid
        self.owner = copy.deepcopy(owner_info)
        check = owner_descriptor(
            self.owner,
            profile=profile,
            sid=sid,
            rid=str(uuid.uuid4()),
            action_hash="0" * 64,
            captured_at=clock(),
        )
        if check["qualified"] is not True:
            raise PermissionError("rea_designated_owner_required")
        self.actor_id = check["actor_id"]
        self.exchange = exchange or existing_core_exchange
        self.launch = launch or self._launch

    def _owned(self, rid, *, authorized=True):
        uuid.UUID(rid)
        slot = self.jobs.authorize(rid) if authorized else self.jobs.get(rid)
        if slot["body"]["owner_verification"]["actor_id"] != self.actor_id:
            raise PermissionError("rea_foreign_owner")
        return slot

    def _action(self, body):
        if body["owner_verification"]["actor_id"] != self.actor_id:
            raise PermissionError("rea_foreign_owner")
        self.jobs.retain_owner(retained_body(body))
        self.jobs.phase(body["request_id"], "admission", self.exchange)
        self.jobs.phase(body["request_id"], "disposition", self.exchange)
        return self.jobs.authorize(body["request_id"])

    def start(self, payload):
        if (
            set(payload) != {"session_id", "request_id", "target_id"}
            or payload["session_id"] != self.sid
        ):
            raise ValueError("rea_start_fields")
        rid = str(uuid.UUID(payload["request_id"]))
        # Do not acquire a new manifest or re-launch when the same action is retried.
        try:
            prior = self._owned(rid, authorized=False)
        except ValueError as e:
            if str(e) != "rea_job_not_found":
                raise
        else:
            if (
                prior["body"]["owner_action"]["action"] != "start"
                or prior["body"]["target_manifest"]["target_id"] != payload["target_id"]
            ):
                raise ValueError("rea_request_identity_conflict")
            return public_status(prior)
        manifest = capture_manifest(
            payload["target_id"], profile=self.profile, sid=self.sid
        )
        runtime = runtime_binding(self.home, job_id(self.profile, self.sid, rid))
        body = produce_action(
            profile=self.profile,
            sid=self.sid,
            rid=rid,
            action="start",
            target_manifest=manifest,
            runtime_binding=runtime,
            owner_info=self.owner,
        )
        self._action(body)
        slot = self.jobs.claim_start(rid)
        try:
            self.launch(slot)
        except Exception:
            self.jobs.finish(rid, error="rea_launch_uncertain", exited=False)
            raise
        return public_status(self.jobs.get(rid))

    def _launch(self, slot):
        def work():
            try:
                run_worker(slot, self.jobs)
            except Exception:
                self.jobs.finish(
                    slot["body"]["request_id"],
                    error="rea_worker_startup_uncertain",
                    exited=False,
                )

        threading.Thread(
            target=work,
            name="rea-owned-" + slot["body"]["job_binding"]["job_id"],
            daemon=True,
        ).start()

    def status(self, rid):
        return public_status(self._owned(rid))

    def stop(self, payload):
        if (
            set(payload) != {"session_id", "request_id", "parent_request_id"}
            or payload["session_id"] != self.sid
        ):
            raise ValueError("rea_stop_fields")
        rid = str(uuid.UUID(payload["request_id"]))
        parent = self._owned(payload["parent_request_id"])
        b = parent["body"]
        if (
            b["owner_action"]["action"] != "start"
            or parent["state"] != "running"
            or not parent["process_identity"]
        ):
            raise ReaUncertain("rea_no_owned_running_process")
        body = produce_action(
            profile=self.profile,
            sid=self.sid,
            rid=rid,
            action="stop",
            target_manifest=b["target_manifest"],
            runtime_binding=b["runtime_binding"],
            owner_info=self.owner,
            parent_job={
                "job_id": b["job_binding"]["job_id"],
                "request_id": b["request_id"],
                "process_identity": parent["process_identity"],
            },
        )
        self._action(body)
        self.jobs.stop(rid, b["request_id"])
        return public_status(self.jobs.get(b["request_id"]))

    def result(self, rid, offset=0):
        if type(offset) is not int or not 0 <= offset <= 1000000:
            raise ValueError("rea_result_offset")
        slot = self._owned(rid)
        descriptor = slot["result"]
        if (
            slot["state"] != "completed"
            or slot["process_exited"] is not True
            or not isinstance(descriptor, dict)
        ):
            raise ReaUncertain("rea_no_verified_completed_result")
        scope = Path(slot["body"]["job_binding"]["output_scope"])
        raw = read_bound_file(scope / "result.json", scope, 67108864)
        if (
            len(raw) != descriptor["bytes"]
            or hashlib.sha256(raw).hexdigest() != descriptor["artifact_sha256"]
        ):
            raise ValueError("rea_result_integrity")
        artifact = json.loads(raw)
        for k in ["job_id", "target_manifest_hash", "runtime_binding_hash"]:
            if artifact.get(k) != (
                slot["body"]["job_binding"]["job_id"]
                if k == "job_id"
                else slot["body"][k]
            ):
                raise ValueError("rea_result_job_binding")
        records = [
            {"relative_path": f["relative_path"], "record": r}
            for f in artifact["files"]
            for r in f["records"]
        ]
        page = []
        used = 0
        for row in records[offset : offset + 100]:
            size = len(json.dumps(row, ensure_ascii=False).encode())
            if used + size > 1048576:
                break
            page.append(row)
            used += size
        if offset < len(records) and not page:
            raise ValueError("rea_single_record_page_limit")
        return {
            "schema": "biggy.rea.result-page.v1",
            "status": public_status(slot),
            "artifact_sha256": descriptor["artifact_sha256"],
            "coverage": artifact["coverage"],
            "offset": offset,
            "records": page,
            "next_offset": offset + len(page)
            if offset + len(page) < len(records)
            else None,
            "target_executed": False,
            "network": False,
        }
