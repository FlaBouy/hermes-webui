"""Button -> durable job -> owner-local actor -> durable correlated result.

Live permission and a qualified real-site DOM contract are deliberately absent.
Neither HTTP values nor the session-only approval can enable publication.
"""
from dataclasses import fields
import json
import math
import os
from pathlib import Path
import stat
import time
import uuid

from api import content_poc as core
from api.content_publication import Publication, owner_reported_plan
from api.content_publish_jobs import Jobs, KIND, package, run_job, same_item
from api.content_publish_browser import Contract, BrowserAdapter, live_adapter
from api.content_publish_session import locations


def select_existing(contexts, probe, *, limit=64):
    """Scan only already-authorized handles; never attach or grant authority."""
    from urllib.parse import urlsplit
    matches=[];seen=set();inspected=0
    for context in contexts:
        for page in context.pages:
            if id(page) in seen:continue
            seen.add(id(page));inspected+=1
            if inspected>limit:raise core.Unavailable('Browser selection budget exceeded')
            if page.is_closed():continue
            u=urlsplit(page.url)
            if (u.scheme!='https' or u.hostname!='www.skool.com' or u.username or u.password
                    or u.port not in (None,443) or u.query or u.fragment
                    or not (u.path.rstrip('/')=='/aiworkshop' or u.path.startswith('/aiworkshop/'))):continue
            state=probe(page)
            if state=='exact_partial':matches.append(page)
            elif state not in {'absent','foreign'}:raise core.Unavailable('Existing composer resource cannot be verified; preserve it before any new post')
    if len(matches)>1:raise core.Conflict('Multiple matching composers; no page selected')
    return matches[0] if matches else None


def readiness(*, service, qualified_code, browser, consent, hold_clear, selected, fields, fenced):
    checks=locals().copy();checks.pop('fenced')
    for stage,ok in checks.items():
        if ok is not True:return {'ready_to_fire':False,'stage':stage}
    if fenced is not False:return {'ready_to_fire':False,'stage':'reconcile_only'}
    return {'ready_to_fire':True,'stage':'final_control'}


def private_json(path):
    from api.pa_planner_passive_cache import _safe_path
    _safe_path(path)
    if not path.exists():
        return None
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 65536):
        raise core.Unavailable("Publisher authority metadata needs review")
    return json.loads(path.read_text())


def permission(home, binding, clock=time.time):
    """Deployment qualification only. Never a global grant to upload or Post.

    Actual action authority is issued by the authenticated approve route for
    one immutable package/attempt and checked again inside the actor.
    """
    root = Path(home) / "webui-state/content/simple-workflow"
    try:
        contract = contract_for(root)
    except core.Unavailable:
        return None
    personal = private_json(root.parent / "publisher-runtime/personal-signin.json")
    if (not personal or personal.get("scope") != "owner_personal_signin"
            or personal.get("profile") != str(locations()[1]) or not personal.get("source_reference")):
        return None
    return {"scope": "owner_clicked_exact_package", "profile_binding": binding,
            "selector_contract_sha256": core.digest(__import__('dataclasses').asdict(contract)),
            "source_reference": "authenticated-content-owner", "expires_at": clock()+900}


def held(root, plan):
    rows = private_json(root / "publication-holds.json")
    if rows is None:
        return None
    if not isinstance(rows, dict) or not isinstance(rows.get("holds"), list):
        raise core.Unavailable("Publication hold metadata needs review")
    for row in rows["holds"]:
        if not isinstance(row, dict) or row.get("state") != "held_no_auto_retry" or not row.get("source_reference"):
            raise core.Unavailable("Publication hold metadata needs review")
        if (all(row.get(key) == plan.get(key) for key in ("record_id", "record_version", "graphic_sha256"))
                and all(row.get(key) == plan["selection"].get(key) for key in Publication.TARGET)):
            return row
    return None


def contract_for(root, mode=None):
    record = private_json(root / "publisher-selector-contract.json")
    if not record or not record.get("evidence_reference") or not isinstance(record.get("contract"), dict):
        raise core.Unavailable("Observed real-site composer contract is not qualified")
    values = record["contract"]
    if (values.get("qualification_reference", "").startswith("LOCAL_")
            or not values.get("qualification_reference")
            or set(values) - {field.name for field in fields(Contract)}):
        raise core.Unavailable("Local fixture selectors cannot authorize a live session")
    digest = core.digest(values)
    if record.get("sha256") != digest or mode and mode.get("selector_contract_sha256") != digest:
        raise core.Unavailable("Qualified composer contract changed")
    return Contract(**values)


class ActorRefusal(Exception):
    """The publisher actor replied with an error instead of a result."""


def view(value, binding):
    plan = value["package"]["plan"]
    messages = {"prepared": "Prepared; nothing dispatched.", "checking": "Checking the dedicated account and destination.",
        "ready": "Read-only account check passed.", "submit_intent": "Processing this exact approved package; do not start another attempt.",
        "unknown": "Execution is uncertain. Check the existing result; it will never retry automatically.",
        "upload_failed": "Upload stopped. The existing draft is preserved; check its retained state.",
        "blocked_before_post": "Stopped before Post. The existing draft and exact approved package are preserved.",
        "blocked": "The required account or destination check failed; no publication was started.",
        "owner_reported": "Owner reports manual publication; no automated attempt will be made.",
        "published": "Matching provider publication independently observed."}
    observations = [event["result"].get("observation", {}) for event in value.get("events", [])]
    failure=(value.get('events') or [{}])[-1].get('result',{})
    failure_phase=failure.get('phase') if value['state']!='published' else None
    reason=failure.get('reason') if failure.get('error_type') in {'Conflict','Unavailable'} else None
    from api.content_publish_jobs import no_effect_block
    again=no_effect_block(value)
    if not reason and value['state']=='blocked':reason=value.get('reason')
    if reason:
        reason=__import__('re').sub(r'https?://\S+','[resource]',str(reason))[:180]
    post_url = observations[-1].get("post_url") if value["state"] == "published" and observations else None
    return {"attempt_id": value["id"], "state": value["state"], "message": messages.get(value["state"], "Check retained execution state."),
        "release_attempt_id": value.get('preflight_recovery_of', value['id']),
        "preflight_recovery_of": value.get('preflight_recovery_of'),
        "record_id": plan["record_id"], "record_version": plan["record_version"],
        "accepted_job_id": plan["selection"]["job_id"], "graphic_sha256": plan["graphic_sha256"],
        "package_sha256": value["package"]["package_sha256"], "binding_id": binding,
        "external_write": value.get("external_write"), "external_verified": value.get("external_verified", False),
        "remote_draft_possible": value.get("remote_draft_possible", False), "post_url": post_url,
        "can_resume": False, "can_reconcile": value['state']=='unknown',
        "needs_new_authority": False, "stage":value.get('last_stage',value.get('stopped_phase')),
        "failure_phase":failure_phase,"failure_reason":reason,
        "field_checks":failure.get('observation',{}).get('field_checks',{}),
        "browser_selection":value.get('browser_selection'),
        "stage_checks":value.get('stages',[]),
        "dedicated_execution": True, "submission_fenced": value.get("post_fenced_at") is not None,
        "can_publish_again": again}


class Publisher:
    def __init__(self, workflow, transport, session_client, policy=None, hold_reader=None, clock=time.time):
        self.w, self.store, self.transport, self.session_client = workflow, workflow.store, transport, session_client
        self.clock = clock
        self.policy = policy or (lambda: permission(workflow.content.home, workflow.content.binding_id, clock))
        self.hold_reader = hold_reader or (lambda plan: held(workflow.root, plan))
        self.pending_grants = {}
        self.pending_items = {}
        self.jobs = Jobs(self.store, self.revalidate, self.stored_grant,
                         lambda plan: owner_reported_plan(workflow.root, plan), clock)

    def revalidate(self, selection):
        reviewed = Publication(self.w).review(selection)
        raw, _ = self.store.artifact(selection["job_id"])
        return reviewed, raw

    def stored_grant(self, operation, digest, readonly=False):
        from api.content_publish_authority import valid
        grant = self.pending_grants.get(operation)
        item = self.pending_items.get(operation)
        if grant is None:
            with self.store.db() as db:
                row = Jobs._get(db, operation)
            grant, item = row.get("approval"), row["package"]
        if (not item or item["package_sha256"] != digest
                or self.hold_reader(item["plan"]) or owner_reported_plan(self.w.root,item["plan"])):
            return None
        hold=private_json(locations()[0]/'owner-browser-hold.json')
        if not valid(grant,item,operation,grant.get('session_binding'),hold,
                     readonly=readonly,now=self.clock()):return None
        return grant

    def begin(self, operation, values):
        core.exact(values, "selection review_hash confirmed execution_protocol browser_consent")
        if values["execution_protocol"] != 1 or type(values["execution_protocol"]) is not int:
            raise core.Conflict("Reload the qualified publisher interface before any publication")
        mode = self.policy()
        if mode is None:
            raise core.Unavailable("Publishing setup needs real-site control qualification; no upload or Post was started")
        if values["confirmed"] is not True or values["browser_consent"] is not True:
            raise PermissionError("Approve the exact package and destination")
        reviewed, raw = self.revalidate(values["selection"])
        item = package(reviewed, raw, self.w.content.binding_id)
        if item["review_hash"] != values["review_hash"]:
            raise core.Conflict("Accepted content changed")
        if self.hold_reader(item["plan"]):
            raise core.Conflict("This package is held from automated retry; manual publication is not confirmed")
        if mode.get("scope") == "one_exact_publication_test" and mode.get("package_sha256") != item["package_sha256"]:
            raise PermissionError("This package is outside the exact authorized live test")
        with self.store.db() as db:
            if db.execute("SELECT 1 FROM jobs WHERE id=?", (operation,)).fetchone():
                value = Jobs._get(db, operation)
                if value["package"] != item:
                    raise core.Conflict("Operation belongs to another package")
                resume = self.status(operation)
                if resume.get('needs_new_authority'):
                    self.renew_saved_consent(value,item,values)
                    self.transport('execute_job',operation,value['dispatch_id'])
                    return self.status(operation)
                if resume.get('can_resume'):
                    self.transport('execute_job', operation, value['dispatch_id'])
                    return self.status(operation)
                return resume
        status = self.session_client("status")["result"]
        if (status.get("profile") != str(locations()[1]) or not status.get("session_binding")
                or status.get("execution_protocol_version") != 2 or status.get("publication_capability_ready") is not True):
            raise core.Unavailable("Dedicated signed-in session needs read-only qualification")
        from api.content_publish_authority import issue
        self.pending_grants[operation] = issue(item, operation, status["session_binding"],
            values['browser_consent'],private_json(locations()[0]/'owner-browser-hold.json'),self.clock())
        self.pending_items[operation] = item
        try:
            self.jobs.prepare(operation, item)
        finally:
            self.pending_grants.pop(operation, None)
            self.pending_items.pop(operation, None)
        return self._dispatch_prepared(operation, values)

    def renew_saved_consent(self, value, item, values):
        """Only the authenticated explicit begin action can renew this exact attempt."""
        from copy import deepcopy
        def eligible(row):
            last=(row.get('events') or [{}])[-1].get('result',{})
            return (row.get('state') in {'unknown','blocked_before_post'} and row.get('post_fenced_at') is None
                    and last.get('post_clicked') is False and row.get('resume_count',0)<1 and row.get('package')==item)
        if values.get('confirmed') is not True or values.get('browser_consent') is not True:raise PermissionError('Fresh exact-package publication consent required')
        if not eligible(value):raise core.Conflict('Saved attempt cannot be renewed or replayed')
        status=self.session_client('status')['result']
        if (status.get('profile')!=str(locations()[1]) or status.get('session_binding')!=value['approval'].get('session_binding')
                or status.get('execution_protocol_version')!=2 or status.get('publication_capability_ready') is not True
                or status.get('browser_started') is not True or status.get('page_start_pending') is True):
            raise core.Conflict('Retained dedicated browser/session changed; no new browser started')
        from api.content_publish_authority import issue
        hold=private_json(locations()[0]/'owner-browser-hold.json')
        grant=issue(item,value['id'],status['session_binding'],True,hold,self.clock())
        before=core.digest(value)
        with self.store.db() as db,db:
            db.execute('BEGIN IMMEDIATE');current=Jobs._get(db,value['id'])
            if core.digest(current)!=before or not eligible(current):raise core.Conflict('Saved attempt changed before renewed consent')
            self.jobs._current(item)
            if private_json(locations()[0]/'owner-browser-hold.json')!=hold:raise core.Conflict('Owner hold changed during consent renewal')
            current.setdefault('approval_history',[]).append(deepcopy(current['approval']))
            current['approval']=grant;current['consent_renewed_at']=self.clock()
            Jobs._save(db,current)

    def _dispatch_prepared(self, operation, approved_values=None):
        dispatch = self.jobs.claim_dispatch(operation)
        if dispatch is not None:
            try:
                receipt = self.transport("execute_job", operation, dispatch["dispatch_id"])
                if isinstance(receipt, dict) and "result" not in receipt and receipt.get("error_type"):
                    raise ActorRefusal(receipt.get("reason") or receipt["error_type"])
                observed = receipt["result"]
                if (observed.get("operation_id") != operation or observed.get("dispatch_id") != dispatch["dispatch_id"]
                        or observed.get("package_sha256") != self.jobs.read(operation)["package"]["package_sha256"]):
                    raise core.Conflict("Uncorrelated actor acknowledgement")
            except ActorRefusal as refusal:
                self.jobs.record_actor_refusal(operation, str(refusal))
            except Exception:
                self.jobs.record_transport_loss(operation)
        # Actor writes to the same durable store. Never trust an echoed result
        # as a provider receipt or overwrite the authoritative journal with it.
        outcome = self.status(operation)
        if approved_values is not None:
            original = self.jobs.read(operation)
            item = original['package']
            grant = self.stored_grant(operation, item['package_sha256'])
            if (grant and original['state'] == 'blocked'
                    and original.get('stopped_phase') in {'preflight', 'browser_start'}
                    and original.get('external_write') is False
                    and not any(original.get(k) for k in ['execution_id','post_fenced_at','check','events'])):
                # One bounded continuation within the original owner release.
                # No child can recursively recover; unknown/write boundaries
                # never enter this branch and the original journal is retained.
                return self.recover_preflight(operation, dict(approved_values,
                    recovery_reference='authenticated-content-owner/preflight-continuation/' + operation),
                    approval_limit=grant['expires_at'])
        return outcome

    def recover_preflight(self, parent_operation, values, *, approval_limit=None):
        """Trusted owner repair entry: one child of a proven no-effect preflight.

        Not a replay or new-content approval. Caller must possess current owner
        authority for this exact package/browser recovery. No unauthenticated
        HTTP route or automatic timer invokes this method.
        """
        core.exact(values, "selection review_hash confirmed execution_protocol browser_consent recovery_reference")
        if (values['confirmed'] is not True or values['browser_consent'] is not True
                or type(values['execution_protocol']) is not int or values['execution_protocol'] != 1
                or not isinstance(values['recovery_reference'], str) or not values['recovery_reference']):
            raise PermissionError('Explicit exact-package owner recovery required')
        parent_operation = str(uuid.UUID(parent_operation))
        operation = str(uuid.uuid5(uuid.NAMESPACE_URL, 'exact-preflight-recovery-v1:' + parent_operation))
        reviewed, raw = self.revalidate(values['selection'])
        item = package(reviewed, raw, self.w.content.binding_id)
        if item['review_hash'] != values['review_hash']:
            raise core.Conflict('Accepted recovery package changed')
        # Return any existing child without renewing authority or redispatching.
        with self.store.db() as db:
            existing = db.execute('SELECT payload FROM jobs WHERE id=?', (operation,)).fetchone()
            child = Jobs._get(db, operation) if existing else None
            if child and (child['package'] != item or child.get('preflight_recovery_of') != parent_operation):
                raise core.Conflict('Recovery identity changed')
        if child:
            if child['state'] == 'prepared' and not child.get('dispatch_id'):
                return self._dispatch_prepared(operation)
            return view(child, self.w.content.binding_id)
        status = self.session_client('status')['result']
        if (status.get('state') not in {'login_window_ready','qualified_readonly','qualification_incomplete','service_available_browser_not_started','service_available_page_not_ready'}
                or status.get('profile') != str(locations()[1]) or not status.get('session_binding')
                or status.get('execution_protocol_version') != 2
                or status.get('publication_capability_ready') is not True):
            raise core.Unavailable('Dedicated browser must be restored before exact preflight recovery')
        if self.policy() is None or self.hold_reader(item['plan']) or owner_reported_plan(self.w.root,item['plan']):
            raise core.Unavailable('Current exact recovery setup or disposition does not permit submission')
        from api.content_publish_authority import issue
        approval = issue(item, operation, status['session_binding'], True,
            private_json(locations()[0]/'owner-browser-hold.json'), self.clock())
        if approval_limit is not None:
            if approval_limit <= self.clock():
                raise core.Unavailable('Original exact-package release expired before continuation')
            approval['expires_at'] = min(approval['expires_at'], approval_limit)
        with self.store.db() as db, db:
            db.execute('BEGIN IMMEDIATE')
            parent = Jobs._get(db, parent_operation)
            if (parent['package'] != item or parent['state'] != 'blocked'
                    or parent.get('stopped_phase') not in {'preflight', 'browser_start'} or parent.get('external_write') is not False
                    or any(parent.get(k) for k in ['execution_id','post_fenced_at','check','events'])):
                raise core.Conflict('Only a definite unchanged no-effect preflight may continue')
            prior = db.execute('SELECT payload FROM jobs WHERE id=?', (operation,)).fetchone()
            if prior:
                child = Jobs._get(db, operation)
                if child['package'] != item or child.get('preflight_recovery_of') != parent_operation:
                    raise core.Conflict('Concurrent recovery identity changed')
                return view(child, self.w.content.binding_id)
            for (raw_job,) in db.execute('SELECT payload FROM jobs'):
                other = json.loads(raw_job)
                if other.get('id') != parent_operation and other.get('kind') in {KIND,'publication','owner_publication'} and other.get('profile_binding',item['profile_binding']) == item['profile_binding'] and same_item(other.get('package',{}).get('plan',other.get('plan',{})),item['plan']):
                    raise core.Conflict('Another exact-package attempt requires observation, never duplicate dispatch')
            child = {'id': operation, 'kind': KIND, 'profile_binding': item['profile_binding'],
                'package': item, 'approval': approval, 'state': 'prepared', 'external_write': False,
                'external_verified': False, 'created_at': self.clock(), 'events': [],
                'preflight_recovery_of': parent_operation, 'recovery_reference': values['recovery_reference']}
            db.execute('INSERT INTO jobs VALUES(?,?,NULL)', (operation, core.canonical(child).decode()))
        return self._dispatch_prepared(operation)

    def observed_attempt(self, operation):
        """Follow the one exact recorded child on reads, never create/dispatch it."""
        value = self.jobs.read(operation)
        if value["profile_binding"] != self.w.content.binding_id:
            raise core.Conflict("Publication belongs to another profile")
        if (value['state'] == 'blocked' and value.get('stopped_phase') in {'preflight','browser_start'}
                and value.get('external_write') is False
                and not any(value.get(k) for k in ['execution_id','post_fenced_at','check','events'])):
            child_id = str(uuid.uuid5(uuid.NAMESPACE_URL, 'exact-preflight-recovery-v1:' + operation))
            with self.store.db() as db:
                exists = db.execute('SELECT 1 FROM jobs WHERE id=?', (child_id,)).fetchone()
            if exists:
                child = self.jobs.read(child_id)
                if (child.get('preflight_recovery_of') != operation or child['package'] != value['package']
                        or child['profile_binding'] != value['profile_binding']):
                    raise core.Conflict('Retained continuation belongs to another release')
                value = child
        return value

    def status(self, operation):
        value = self.observed_attempt(operation)
        result=view(value, self.w.content.binding_id)
        last=(value.get('events') or [{}])[-1].get('result',{})
        resumable=(value['state'] in {'blocked_before_post','unknown'}
                   and value.get('post_fenced_at') is None and last.get('post_clicked') is False
                   and value.get('resume_count',0)<1)
        if resumable:
            authority=self.stored_grant(value['id'],value['package']['package_sha256'])
            result.update(can_resume=bool(authority),needs_new_authority=not bool(authority))
        result['next_action']=('Open the verified published result.' if value['state']=='published' else
            'Continue the saved draft under its current consent.' if result['can_resume'] else
            'Renew exact-package consent before continuing the saved draft.' if result['needs_new_authority'] else
            'Check the existing published result without resubmitting.' if result['can_reconcile'] else
            'Nothing was posted. Fix what is reported above, then approve and press Publish again.' if result.get('can_publish_again') else
            'Resolve the reported publishing stage; the saved package is preserved.')
        result['ready_to_fire']=False
        result['readiness_stage']='published' if value['state']=='published' else 'requires_fresh_live_verification'
        return result

    def reconcile(self, operation):
        value = self.observed_attempt(operation)
        if value["state"] != "unknown":
            return self.status(operation)
        receipt = self.transport("reconcile_job", value['id'], value.get("dispatch_id"))
        if not isinstance(receipt, dict) or receipt.get('error_type'):
            reason = receipt.get('reason') if isinstance(receipt, dict) else None
            raise core.Unavailable('Existing result verification failed: ' + (reason or 'Publisher response unavailable'))
        observed = receipt.get('result')
        if (not isinstance(observed, dict) or observed.get('operation_id') != value['id']
                or observed.get('dispatch_id') != value.get('dispatch_id')
                or observed.get('package_sha256') != value['package']['package_sha256']):
            raise core.Conflict('Uncorrelated existing-result verification receipt')
        return self.status(operation)



def automatic_result_read_allowed(value, retained, binding):
    """One read-only recovery after a witnessed Post; never a submission retry."""
    from api.content_publish_receipt_identity import valid_at_fence
    last=(value.get('events') or [{}])[-1].get('result',{})
    witness=value.get('submission_witness') or {}
    return bool(value.get('state')=='unknown' and value.get('post_fenced_at') is not None
        and last.get('post_clicked') is True and retained
        and retained.get('package_sha256')==value['package']['package_sha256']
        and retained.get('page_token')==witness.get('page_token')
        and witness.get('session_binding')==binding
        and retained.get('page') is not None and not retained['page'].is_closed()
        and valid_at_fence(value,witness,Publication.TARGET,value['post_fenced_at']))


class ActorRuntime:
    """Runs inside the existing dedicated actor, on its existing Playwright page."""
    def __init__(self, page, binding, workflow_factory, policy=None, contract_loader=contract_for,
                 clock=time.time, driver_factory=live_adapter, account_verifier=None, deferred=False):
        self.page, self.binding, self.factory = page, binding, workflow_factory
        self.policy_override, self.contract_loader = policy, contract_loader
        self.clock, self.driver_factory = clock, driver_factory
        self.account_verifier = account_verifier
        self.deferred = deferred

    def enabled(self):
        if self.page is None and not self.deferred or self.page is not None and self.page.is_closed():
            return False
        if self.policy_override is not None:
            return self.policy_override() is not None
        workflow = self.factory()
        return permission(workflow.content.home, workflow.content.binding_id, self.clock) is not None

    def handle(self, command, operation, dispatch_id):
        resuming=False
        if command == "execute_job" and not self.enabled():
            raise core.Unavailable("Live actor publication is disabled")
        workflow = self.factory()
        publisher = Publisher(workflow, None, None, policy=self.policy_override, clock=self.clock)
        mode = publisher.policy()
        if command == "execute_job" and mode is None:
            raise core.Unavailable("Live actor publication is disabled")
        value = publisher.jobs.read(operation)
        if value.get("dispatch_id") != dispatch_id or value["approval"].get("session_binding") != self.binding:
            raise core.Conflict("Publication belongs to another dispatch or dedicated session")
        if command == "execute_job":
            with workflow.store.db() as db:raw=Jobs._get(db,operation)
            last=(raw.get('events') or [{}])[-1].get('result',{})
            resuming=(raw['state'] in {'blocked_before_post','unknown'} and raw.get('post_fenced_at') is None
                      and last.get('post_clicked') is False and raw.get('resume_count',0)<1)
            if resuming:
                if raw['state'] in {'published','owner_reported'}:
                    return {'operation_id':operation,'dispatch_id':dispatch_id,
                        'package_sha256':value['package']['package_sha256'],'state':raw['state']}
                last=(raw.get('events') or [{}])[-1].get('result',{})
                if (raw.get('post_fenced_at') is not None or last.get('post_clicked') is not False
                        or raw.get('resume_count',0)>=1):
                    raise core.Conflict('Submission is fenced or uncertain; reconcile without another browser write')
            if raw["state"] == 'blocked_before_post' and raw.get('prepared_post_consent'):
                return resume_prepared(self,publisher,raw,operation,dispatch_id)
            if raw["state"] != "prepared" and not resuming:
                return {"operation_id":operation,"dispatch_id":dispatch_id,
                        "package_sha256":value["package"]["package_sha256"],"state":value["state"]}
        try:
            contract = self.contract_loader(workflow.root, mode)
            fresh_page=False
            original_page=self.page
            # The fixed actor module survives publication-module reloads. Keep
            # attempt-owned pages there, scoped to the existing session only.
            # An old draft/result/unknown page is never the next post's composer.
            from api import content_publish_session as session
            registry=getattr(session,"_attempt_pages",None)
            if registry is None:
                registry={};session._attempt_pages=registry
            key=(self.binding,operation)
            retained=registry.get(key)
            if resuming and retained is None:
                raise core.Unavailable('Retained composer unavailable; state recovery required before resume')
            if retained is not None:
                if retained["package_sha256"]!=value["package"]["package_sha256"]:
                    raise core.Conflict("Attempt page belongs to another package")
                if retained["page"].is_closed():
                    raise core.Unavailable("Attempt page was closed; retain and reconcile the original result")
                self.page=retained["page"]
            elif command == "execute_job":
                if publisher.stored_grant(operation,value["package"]["package_sha256"]) is None:
                    raise core.Unavailable("Exact current package/browser consent required")
                # Inspect every page in already-authorized contexts before
                # creating any new page. No normal-profile/CDP attachment here.
                def probe(candidate):
                    root=candidate.locator(contract.composer)
                    if root.count()==0 or not root.is_visible():return 'absent'
                    from api.content_publish_session import current_avatar
                    avatar=current_avatar(candidate)[1]
                    inspector=BrowserAdapter(candidate,contract,publisher.jobs,None,None,
                        workflow.root/'publication-evidence'/operation,self.binding,avatar_witness=avatar)
                    raw,_=workflow.store.artifact(value['package']['plan']['selection']['job_id'])
                    if __import__('hashlib').sha256(raw).hexdigest()!=value['package']['plan']['graphic_sha256']:
                        raise core.Conflict('Approved source changed before composer selection')
                    try:inspector._compatible(root,value['package']['plan'])
                    except core.Conflict:return 'foreign'
                    if inspector._recoverable_attachment(root,raw):return 'exact_partial'
                    # A graphic-only draft has no identifying copy. If its
                    # resource cannot be proved, opening a new composer could
                    # duplicate the intended post. Preserve it and diagnose.
                    return 'unverified' if inspector._media(root) else 'absent'
                contexts=getattr(self,'authorized_contexts',None) or [self.page.context]
                selected=select_existing(contexts,probe)
                if selected is not None:
                    if any(row['page'] is selected for row in registry.values()):
                        raise core.Conflict('Matching composer is owned by a retained attempt; reconcile it')
                    self.page=selected
                    registry[key]={'page':selected,'package_sha256':value['package']['package_sha256']}
            if retained is None and command == 'execute_job' and key not in registry:
                used=any(row["page"] is self.page for row in registry.values())
                editors=any(n.is_visible() for n in self.page.locator('[role=dialog],textarea,[contenteditable=true]').all())
                focused=self.page.locator(':focus')
                input_focus=focused.count() and focused.evaluate("e=>['INPUT','TEXTAREA'].includes(e.tagName)||e.isContentEditable")
                if used or self.page.url.rstrip('/')!=Publication.TARGET["group_url"] or editors or input_focus:
                    own=self.page.context.new_page()
                    own.set_default_timeout(contract.timeout_ms)
                    registry[key]={"page":own,"package_sha256":value["package"]["package_sha256"]}
                    self.page=own;fresh_page=True
                    own.goto(Publication.TARGET["group_url"],wait_until="domcontentloaded",timeout=contract.timeout_ms)
                else:
                    registry[key]={"page":self.page,"package_sha256":value["package"]["package_sha256"]}
            if command == 'reconcile_job' and retained is not None:
                last=(value.get('events') or [{}])[-1].get('result',{})
                if (value.get('state')=='unknown' and value.get('post_fenced_at') is None
                        and last.get('phase')=='upload' and last.get('post_clicked') is False):
                    return observe_stopped_attachment(publisher,value,retained,self.page,contract,self.binding)
            if command == 'reconcile_job' and (retained is None or not value.get('submission_witness')):
                raise core.Unavailable('This legacy attempt has no retained submission witness; preserve its owner-reported result')
            if command == 'execute_job':
                registry[key].setdefault('page_token', uuid.uuid4().hex)
            if command == "execute_job":
                # Inspect the durable grant before any navigation. A previous result
                # page is normal retained state, never a destination for a new post.
                if publisher.stored_grant(operation,value["package"]["package_sha256"]) is None:
                    raise core.Unavailable("Exact current package/browser consent required")
                from api.content_publish_contract import publication_feed
                publication_feed(self.page,contract)
            account_guard = None
            avatar_witness = None
            if command == "execute_job" and contract.account_profile is None:
                if self.account_verifier is None:
                    raise core.Unavailable("Exact-account verifier is unavailable")
                if resuming:
                    proof=fresh_retained_identity(self.page,locations()[0],value,self.binding,self.clock)
                elif self.page is not original_page or fresh_page:
                    ready=(registry.get(key) or {}).get("identity_ready") or private_json(locations()[0]/"ready.json")
                    if not ready or ready.get("session_binding")!=self.binding:
                        raise core.Conflict("Dedicated session changed before account qualification")
                    proof=session.publication_identity(self.page,locations()[0],ready)
                    registry[key]["identity_ready"]=proof
                else:
                    proof = self.account_verifier()
                if (proof.get("authenticated_account_id") != Publication.TARGET["account_id"]
                        or not all(proof.get(key) is True for key in ("account_verified","group_verified","category_verified"))
                        or not callable(proof.get("_guard"))):
                    raise core.Unavailable("Exact-account proof is incomplete")
                from api.content_publish_browser import account_continuity
                try:
                    account_guard=account_continuity(self.page, proof)
                finally:
                    release=proof.get("_release_guard")
                    if callable(release):release()
                avatar_witness=proof.get("account_witness_sha256")
        except Exception as error:
            if command != "execute_job":raise
            # These checks cannot upload, fill or Post. Preserve a definite
            # preflight stop as terminal instead of a false unknown delivery.
            with workflow.store.db() as db,db:
                db.execute("BEGIN IMMEDIATE")
                current=Jobs._get(db,operation)
                if (current["state"]!="prepared" or current.get("dispatch_id")!=dispatch_id
                        or current.get("post_fenced_at") is not None):raise
                current.update(state="blocked",external_write=False,external_verified=False,
                    reason=str(error)[:300] if isinstance(error,(core.Conflict,core.Unavailable,RuntimeError)) else ("Dedicated account/destination check could not finish: "+type(error).__name__+": "+str(error))[:300],
                    stopped_phase="preflight",remote_draft_possible=True)
                Jobs._save(db,current)
            return {"operation_id":operation,"dispatch_id":dispatch_id,
                    "package_sha256":value["package"]["package_sha256"],"state":"blocked"}
        def authority(execution, phase):
            grant = publisher.stored_grant(operation, execution["package"]["package_sha256"],
                readonly=phase in {"read_only", "reconcile_readonly"})
            return bool(grant and grant.get("session_binding") == self.binding)
        def artifact(plan):
            raw, _ = workflow.store.artifact(plan["selection"]["job_id"])
            return {"bytes": raw, "filename": "approved-" + plan["graphic_sha256"][:12] + ".png"}
        arguments = (self.page, contract, publisher.jobs, artifact, authority,
                     workflow.root / "publication-evidence" / operation, self.binding)
        try:
            if command == "execute_job":
                identities=getattr(session,'_browser_identities',None)
                if identities is None:identities={};session._browser_identities=identities
                context=self.page.context
                browser=getattr(context,'browser',None) or context
                def token(obj):return identities.setdefault((self.binding,id(obj)),uuid.uuid4().hex)
                publisher.jobs.record_selection(value,dict(session=self.binding,browser_token=token(browser),
                    context_token=token(context),page_token=registry[key]['page_token'],
                    profile_sha256=__import__('hashlib').sha256(str(locations()[1]).encode()).hexdigest(),
                    rationale='retained_attempt' if retained else 'existing_exact_composer' if selected is not None else 'new_attempt_page',
                    page_count=len(context.pages)))
                driver = self.driver_factory(*arguments, clock=self.clock, account_guard=account_guard,avatar_witness=avatar_witness,
                                             page_token=registry[key]["page_token"],
                                             permit=lambda: publisher.policy() is not None)
                if resuming:
                    resumed=publisher.jobs.resume_before_post(value)
                    result=driver.submit(resumed)
                    publisher.jobs.record_result(operation,dict(result,attempt_id=operation,
                        execution_id=resumed['execution_id'],package_sha256=resumed['package']['package_sha256']))
                else:
                    run_job(publisher.jobs, operation, driver)
            elif command == "reconcile_job":
                from api import content_publish_receipt_identity as receipt_identity
                witness = value['submission_witness']
                identity_kind = witness.get('identity', {}).get('kind')
                # Inspect only the same retained attempt page. No account-menu
                # transition or new authentication proof is requested on result reads.
                driver = BrowserAdapter(*arguments, clock=self.clock,
                    avatar_witness=witness.get('identity', {}).get('sha256') if identity_kind == 'avatar' else None,
                    page_token=retained.get('page_token'))
                driver.result_identity_guard = lambda: receipt_identity.result_read_allowed(value,
                    session=self.binding, page_token=retained.get('page_token'),
                    identity=driver._current_identity(), target=Publication.TARGET,
                    readonly_grant_valid=authority(value, 'reconcile_readonly'))
                if driver.result_identity_guard() is not True:
                    raise core.Unavailable('Retained exact-attempt result identity changed; preserve the existing result')
                result = driver.reconcile(value)
                publisher.jobs.record_result(operation, dict(result, attempt_id=operation,
                    execution_id=value.get("execution_id"), package_sha256=value["package"]["package_sha256"]))
            else:
                raise ValueError("Unsupported execution command")
        finally:
            close = getattr(account_guard, 'close', None)
            if close is not None:
                close()
        saved = publisher.jobs.read(operation)
        if (command=='execute_job' and automatic_result_read_allowed(saved,registry.get(key),self.binding)
                and publisher.stored_grant(operation,saved['package']['package_sha256'],readonly=True) is not None):
            # The old document guard has been released. Reuse the existing exact
            # retained-page read branch with its fresh identity and original consent.
            return self.handle('reconcile_job',operation,dispatch_id)
        return {"operation_id": operation, "dispatch_id": dispatch_id,
                "package_sha256": saved["package"]["package_sha256"], "state": saved["state"]}


def resume_prepared(actor,publisher,row,operation,dispatch):
    """Owner-reconfirmed continuation after known no-Post stop, never a retry."""
    consent=row.get('prepared_post_consent') or {};now=actor.clock();item=row['package']
    def verify(current):
        prior=current.get('events',[])
        return (current['state']=='blocked_before_post' and current.get('post_fenced_at') is None
                and prior and prior[-1]['result'].get('post_clicked') is False
                and prior[-1]['result'].get('form_filled') is True
                and current.get('prepared_post_consent')==consent
                and consent.get('scope')=='post_existing_exact_draft_only'
                and consent.get('package_sha256')==item['package_sha256']
                and consent.get('session_binding')==actor.binding
                and consent.get('source_reference') and now<consent.get('expires_at',0))
    if not verify(row):raise core.Conflict('Prepared Post continuation is not authorized')
    from api import content_publish_session as session
    retained = getattr(session, '_attempt_pages', {}).get((actor.binding, operation))
    if (not retained or retained.get('package_sha256') != item['package_sha256']
            or not retained.get('page_token') or retained['page'].is_closed()):
        raise core.Unavailable('Prepared draft has no retained exact page identity; no Post')
    actor.page = retained['page']
    class PreparedJobs:
        def read(self, attempt):
            return publisher.jobs.read(attempt)
        def validate_execution(self,execution):
            with publisher.store.db() as db:current=Jobs._get(db,operation)
            if not verify(current) or current['package']!=execution['package']:raise core.Conflict('Prepared draft state changed')
            publisher.jobs._current(item);publisher.jobs._approval(operation,item)
        def claim_post(self,execution,submission_witness=None,fresh_check=None):
            with publisher.store.db() as db,db:
                db.execute('BEGIN IMMEDIATE');current=Jobs._get(db,operation)
                if not verify(current):return False
                publisher.jobs._current(item);publisher.jobs._approval(operation,item)
                if publisher.jobs.manual_report(item['plan']):return False
                from api.content_publish_receipt_identity import valid_at_fence
                observed = dict(current, check=execution['check'])
                if not valid_at_fence(observed, submission_witness, Publication.TARGET, actor.clock()):
                    raise core.Conflict('Prepared draft receipt witness changed')
                current.update(check=execution['check'],submission_witness=submission_witness,
                    state='post_intent',post_fenced_at=actor.clock(),prepared_post_confirmed_at=actor.clock())
                Jobs._save(db,current);return True
    from api.content_publish_session import current_avatar
    witness=consent['account_witness_sha256']
    def guard():
        return actor.clock()<consent['expires_at'] and current_avatar(actor.page)[1]==witness
    contract=actor.contract_loader(publisher.w.root,publisher.policy())
    def source(plan):
        raw,_=publisher.w.store.artifact(plan['selection']['job_id'])
        return {'bytes':raw,'filename':'approved-'+plan['graphic_sha256'][:12]+'.png'}
    def authority(execution,phase):return publisher.stored_grant(operation,item['package_sha256'],readonly=phase in {'read_only','reconcile_readonly'}) is not None
    from api.content_publish_browser import live_adapter
    driver=live_adapter(actor.page,contract,PreparedJobs(),source,authority,publisher.w.root/'publication-evidence'/operation,actor.binding,clock=actor.clock,account_guard=guard,avatar_witness=witness,page_token=retained['page_token'],permit=lambda:publisher.policy()is not None)
    result=driver.post_prepared(row)
    publisher.jobs.record_result(operation,dict(result,attempt_id=operation,execution_id=row['execution_id'],package_sha256=item['package_sha256']))
    saved=publisher.jobs.read(operation)
    return {'operation_id':operation,'dispatch_id':dispatch,'package_sha256':item['package_sha256'],'state':saved['state']}


def observe_stopped_attachment(publisher,value,retained,page,contract,binding):
    """Pure observation on the retained exact-attempt page; no ledger updates."""
    from urllib.parse import urlsplit
    from api.content_publish_session import current_avatar
    plan=value['package']['plan'];selected=value.get('browser_selection') or {}
    last=(value.get('events') or [{}])[-1].get('result',{})
    if (value.get('state')!='unknown' or value.get('post_fenced_at') is not None
            or last.get('phase')!='upload' or last.get('post_clicked') is not False):
        raise core.Conflict('Only a proven stopped pre-Post upload may be observed here')
    grant=publisher.stored_grant(value['id'],value['package']['package_sha256'],readonly=True)
    if not grant or grant.get('session_binding')!=binding:raise core.Unavailable('Exact read-only package consent required')
    if (page is not retained.get('page') or page.is_closed() or retained.get('package_sha256')!=value['package']['package_sha256']
            or selected.get('session')!=binding or not selected.get('page_token') or retained.get('page_token')!=selected['page_token']):
        raise core.Conflict('Retained exact-attempt page identity changed')
    url=urlsplit(page.url)
    if url.scheme!='https' or url.hostname!='www.skool.com' or url.username or url.password or url.port not in (None,443) or url.path.rstrip('/')!='/aiworkshop' or url.query or url.fragment:
        raise core.Conflict('Retained page target changed')
    identity=value.get('check',{}).get('account_identity') or {}
    if identity.get('kind')!='avatar' or current_avatar(page)[1]!=identity.get('sha256'):
        raise core.Conflict('Retained exact-account witness changed')
    raw,_=publisher.store.artifact(plan['selection']['job_id'])
    if __import__('hashlib').sha256(raw).hexdigest()!=plan['graphic_sha256'] or len(raw)!=value['package']['png_bytes']:
        raise core.Conflict('Approved PNG changed')
    driver=object.__new__(BrowserAdapter);driver.avatar_witness=identity['sha256']
    root=page.locator(contract.composer)
    if root.count()!=1 or not root.is_visible():raise core.Conflict('Retained composer absent or ambiguous')
    diagnostic=driver.attachment_diagnostic(root,raw)
    if current_avatar(page)[1]!=identity['sha256'] or page.is_closed():raise core.Conflict('Account/page changed during observation')
    return {'state':'upload_observed_no_action','operation_id':value['id'],'dispatch_id':value['dispatch_id'],
            'package_sha256':value['package']['package_sha256'],'diagnostic':diagnostic,'job_state_unchanged':True,
            'uploads':0,'post_clicks':0,'text_entries':0,'navigation':0,'focus_changes':0,'screenshots':0}

def fresh_retained_identity(page,runtime,value,binding,clock=time.time):
    """Owner resume only: fresh own-profile proof on a temporary same-context page."""
    from api.content_publish_session import current_avatar,qualify_identity,GROUP
    if page.is_closed() or page.url.rstrip('/')!=GROUP:raise core.Conflict('Retained draft page changed')
    witness=current_avatar(page)[1]
    original_url=page.url;document=page.evaluate_handle('document');verification=None;delivered=False
    def release():
        try:document.dispose()
        except Exception:pass
    def same_draft():
        try:
            return (not page.is_closed() and page.url==original_url and page.evaluate('(doc)=>doc===document',document)
                    and current_avatar(page)[1]==witness)
        except Exception:return False
    try:
        if not same_draft():raise core.Conflict('Retained draft document changed')
        verification=page.context.new_page()
        verification.goto(GROUP,wait_until='domcontentloaded',timeout=30000)
        evidence=Path(runtime)/'resume-account-evidence'/value['id']/uuid.uuid4().hex
        evidence.mkdir(parents=True,mode=0o700)
        ready={'session_binding':binding,'profile':str(locations()[1])}
        proof=qualify_identity(verification,evidence,ready)
        if (proof.get('authenticated_account_id')!=Publication.TARGET['account_id']
                or not all(proof.get(key) is True for key in ('account_verified','group_verified','category_verified'))
                or not callable(proof.get('_guard')) or proof['_guard']() is not True
                or proof.get('account_witness_sha256')!=witness or not same_draft()):
            raise core.Conflict('Fresh own-profile proof does not match retained draft account')
        category=page.locator('#chip-filter-chip-'+Publication.TARGET['category_id'])
        if category.count()!=1 or category.inner_text().strip()!='Local AI/Setup 🤖':raise core.Conflict('Retained draft category witness changed')
        observed=clock()
        def guard():return 0<=clock()-observed<=60 and same_draft()
        result=dict(proof,_guard=guard,_release_guard=release,qualification_observed_at=observed,
                    evidence_reference=str(evidence/'qualification.png'),retained_draft_preserved=True)
        delivered=True;return result
    finally:
        if verification is not None:
            try:verification.close()
            except Exception:pass
        if not delivered:release()
