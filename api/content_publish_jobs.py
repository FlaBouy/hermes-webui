"""Provider-free publication fencing for a future qualified dedicated browser.

Not wired to HTTP, browser startup, or production jobs. Trusted backend callers
must supply current Publication.review output and the existing owner ceremony.
No echoed hash or client boolean constitutes authority or a provider receipt.
"""
from copy import deepcopy
import hashlib
import json
import time
import uuid
from urllib.parse import urlsplit

from api import content_poc as core
from api.content_publication import Publication


KIND = "dedicated_browser_publication"
TERMINAL = {"blocked", "blocked_before_post", "upload_failed", "published", "owner_reported"}


def package(reviewed, png, profile_binding):
    """Bind server-reviewed exact copy, destination and immutable export bytes."""
    plan = deepcopy(reviewed["plan"])
    if reviewed.get("review_hash") != core.digest(plan):
        raise core.Conflict("Reviewed package changed")
    if not isinstance(profile_binding, str) or not profile_binding:
        raise ValueError("Profile binding required")
    if type(plan.get("record_version")) is not int or plan["record_version"] < 1:
        raise ValueError("Exact record version required")
    core.ident(plan["record_id"])
    selection = plan["selection"]
    Publication.validate_target({k: selection[k] for k in Publication.TARGET})
    if selection.get("timing") != "now" or selection.get("when") is not None:
        raise ValueError("Only explicitly approved Post now is supported")
    if not isinstance(png, bytes) or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Retained PNG bytes required")
    if hashlib.sha256(png).hexdigest() != plan["graphic_sha256"]:
        raise core.Conflict("Approved PNG bytes changed")
    if not all(isinstance(plan.get(k), str) and plan[k] for k in ("headline", "copy")):
        raise ValueError("Exact headline and copy required")
    value = {"profile_binding": profile_binding, "plan": plan,
             "review_hash": reviewed["review_hash"], "png_bytes": len(png),
             "headline_sha256": hashlib.sha256(plan["headline"].encode()).hexdigest(),
             "copy_sha256": hashlib.sha256(plan["copy"].encode()).hexdigest()}
    return value | {"package_sha256": core.digest(value)}


def same_item(a, b):
    """Version/artifact/destination identity; never profile-wide stale status."""
    return (all(a.get(k) == b.get(k) for k in
                ("record_id", "record_version", "graphic_sha256"))
            and all(a.get("selection", {}).get(k) == b.get("selection", {}).get(k)
                    for k in ("job_id", *Publication.TARGET)))


def no_effect_block(value):
    """A stop before any browser write: same proof the preflight continuation uses."""
    return (value.get("state") == "blocked" and value.get("stopped_phase") in {"preflight", "browser_start"}
            and value.get("external_write") is False
            and not any(value.get(k) for k in ("execution_id", "post_fenced_at", "check", "events")))


class Jobs:
    """Use the existing artifact-store jobs table; BEGIN IMMEDIATE fences writers.

    authorize(attempt, package_hash) is an existing trusted owner-ceremony hook,
    returning approval reference and expiry. It is never populated from HTTP
    confirmed=True, local-export approval or browser cookies.
    """
    def __init__(self, store, revalidate, authorize, manual_report, clock=time.time):
        self.store, self.revalidate, self.authorize = store, revalidate, authorize
        self.manual_report, self.clock = manual_report, clock

    def _current(self, item):
        reviewed, raw = self.revalidate(item["plan"]["selection"])
        fresh = package(reviewed, raw, item["profile_binding"])
        if fresh != item:
            raise core.Conflict("Accepted package changed; no browser action")

    def _approval(self, attempt, item):
        value = self.authorize(attempt, item["package_sha256"])
        if (not isinstance(value, dict) or not value.get("source_reference")
                or type(value.get("expires_at")) not in (int, float)
                or value["expires_at"] <= self.clock()):
            raise core.Unavailable("Exact external-publication approval required")
        return value

    @staticmethod
    def _get(db, attempt):
        row = db.execute("SELECT payload FROM jobs WHERE id=?", (attempt,)).fetchone()
        if not row:
            raise core.Conflict("Publication request not found")
        value = json.loads(row[0])
        if value.get("kind") != KIND:
            raise core.Conflict("Operation belongs to another workflow")
        return value

    @staticmethod
    def _save(db, value):
        db.execute("UPDATE jobs SET payload=? WHERE id=?",
                   (core.canonical(value).decode(), value["id"]))

    def read(self, attempt):
        with self.store.db() as db:
            value = self._get(db, attempt)
        if value["state"] == "post_intent":
            return dict(value, state="unknown", retained_phase="post_intent", external_write=None)
        if value["state"] == "prepared" and value.get("dispatch_id"):
            return dict(value, state="unknown", retained_phase="dispatch_intent", external_write=None)
        return value

    def claim_dispatch(self, attempt):
        """Fence the app-to-actor message; a lost delivery is never resent."""
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, attempt)
            if value["state"] != "prepared" or value.get("dispatch_id"):
                return None
            self._current(value["package"])
            self._approval(attempt, value["package"])
            value.update(dispatch_id=str(uuid.uuid4()), dispatch_fenced_at=self.clock())
            self._save(db, value)
            return deepcopy(value)

    def record_stage(self, execution, stage, checks):
        allowed = {'composer_acquired','verified_attachment','title_verified','body_verified',
                   'category_verified','final_verification','submit_activated','published_verification',
                   'browser_selected'}
        if stage not in allowed or not isinstance(checks, dict) or len(checks) > 16:
            raise core.Conflict('Invalid publisher stage evidence')
        if any(not isinstance(k,str) or len(k)>64 or type(v) not in (bool, int)
               for k,v in checks.items()):
            raise core.Conflict('Stage evidence may contain only bounded checks')
        with self.store.db() as db, db:
            db.execute('BEGIN IMMEDIATE')
            value = self._get(db, execution['id'])
            if (value['package'] != execution['package']
                    or value.get('execution_id') != execution.get('execution_id')
                    or value['state'] not in {'submit_intent','post_intent','unknown'}):
                raise core.Conflict('Stale publisher checkpoint')
            events=value.setdefault('stages', [])
            if len(events)>=128:raise core.Conflict('Publisher checkpoint budget exhausted')
            events.append({'stage':stage,'at':self.clock(),'checks':deepcopy(checks)})
            value['last_stage']=stage
            self._save(db,value)

    def record_selection(self, execution, identity):
        expected={'session','browser_token','context_token','page_token','profile_sha256','rationale','page_count'}
        if set(identity)!=expected or identity['rationale'] not in {'existing_exact_composer','retained_attempt','new_attempt_page'}:
            raise core.Conflict('Invalid browser selection evidence')
        if any(not isinstance(v,str) or len(v)>128 for k,v in identity.items() if k!='page_count'):
            raise core.Conflict('Invalid browser identity')
        if type(identity['page_count']) is not int or not 1<=identity['page_count']<=64:
            raise core.Conflict('Invalid browser inventory bound')
        with self.store.db() as db,db:
            db.execute('BEGIN IMMEDIATE');value=self._get(db,execution['id'])
            if (value['package']!=execution['package'] or value.get('dispatch_id')!=execution.get('dispatch_id')
                    or value['approval'].get('session_binding')!=identity['session']):
                raise core.Conflict('Browser selection belongs to another attempt')
            self._current(value['package']);self._approval(value['id'],value['package'])
            value['browser_selection']=deepcopy(identity);self._save(db,value)

    def resume_before_post(self, execution):
        """Same attempt, current exact consent, durable proof of zero Post.

        A fenced/lost click can ONLY reconcile. Never erase historical events.
        """
        with self.store.db() as db, db:
            db.execute('BEGIN IMMEDIATE')
            value=self._get(db,execution['id'])
            results=value.get('events',[])
            if (value['package']!=execution['package'] or value.get('execution_id')!=execution.get('execution_id')
                    or value['state'] not in {'blocked_before_post','unknown'}
                    or value.get('post_fenced_at') is not None or not results
                    or results[-1].get('result',{}).get('post_clicked') is not False
                    or value.get('resume_count',0)>=1):
                raise core.Conflict('No proven pre-Post checkpoint; reconcile without resubmit')
            self._current(value['package']);self._approval(value['id'],value['package'])
            if self.manual_report(value['package']['plan']):
                raise core.Conflict('Owner-reported publication suppresses retry')
            value.update(state='submit_intent',resume_count=value.get('resume_count',0)+1)
            self._save(db,value)
            return deepcopy(value)

    def prepare(self, attempt, item):
        if str(uuid.UUID(attempt)) != attempt:
            raise ValueError("Canonical operation UUID required")
        self._current(item)
        approval = self._approval(attempt, item)
        manual = self.manual_report(item["plan"])
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT payload FROM jobs WHERE id=?", (attempt,)).fetchone()
            if prior:
                value = self._get(db, attempt)
                if value["package"] != item:
                    raise core.Conflict("Operation already binds another package")
                return value
            for (raw,) in db.execute("SELECT payload FROM jobs"):
                old = json.loads(raw)
                if (old.get("kind") in {KIND, "publication", "owner_publication"}
                        and old.get("profile_binding", item["profile_binding"]) == item["profile_binding"]
                        and same_item(old.get("package", {}).get("plan", old.get("plan", {})), item["plan"])
                        and old.get("state") not in {"cancelled", "expired"}
                        and not no_effect_block(old)):
                    raise core.Conflict("Retained attempt requires observation; never replay it")
            value = {"id": attempt, "kind": KIND, "profile_binding": item["profile_binding"],
                     "package": deepcopy(item), "approval": approval,
                     "state": "owner_reported" if manual else "prepared",
                     "external_write": False, "external_verified": False,
                     "created_at": self.clock(), "events": []}
            if manual:
                value["manual_report"] = manual
            db.execute("INSERT INTO jobs VALUES(?,?,NULL)",
                       (attempt, core.canonical(value).decode()))
            return value

    def claim_readonly_check(self, attempt):
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, attempt)
            if value["state"] != "prepared":
                return None
            self._current(value["package"])
            self._approval(attempt, value["package"])
            value.update(state="checking", check_id=str(uuid.uuid4()))
            self._save(db, value)
            return deepcopy(value)

    def record_check(self, attempt, check_id, observation):
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, attempt)
            if value["state"] != "checking" or value.get("check_id") != check_id:
                raise core.Conflict("Stale account-check result")
            target = Publication.TARGET
            verified = (observation.get("read_only") is True
                        and observation.get("authenticated_account_id") == target["account_id"]
                        and observation.get("group_url") == target["group_url"]
                        and observation.get("category_id") == target["category_id"]
                        and observation.get("observed_at") is not None
                        and type(observation["observed_at"]) in (int, float)
                        and 0 <= self.clock() - observation["observed_at"] <= 60
                        and isinstance(observation.get("session_binding"), str)
                        and bool(observation["session_binding"])
                        and observation.get("evidence_reference"))
            value.update(state="ready" if verified else "blocked", check=deepcopy(observation))
            self._save(db, value)
            return value

    def claim_submit(self, attempt):
        """Fence exactly once BEFORE calling any future external browser adapter."""
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, attempt)
            if value["state"] != "ready":
                return None
            self._current(value["package"])
            self._approval(attempt, value["package"])
            manual = self.manual_report(value["package"]["plan"])
            if manual:
                value.update(state="owner_reported", external_verified=False,
                             manual_report=manual)
                self._save(db, value)
                return None
            if not 0 <= self.clock() - value["check"]["observed_at"] <= 60:
                raise core.Unavailable("Fresh read-only account check required")
            value.update(state="submit_intent", external_write=None,
                         execution_id=str(uuid.uuid4()))
            self._save(db, value)
            return deepcopy(value)

    def record_result(self, attempt, result, *, expected_payload_sha256=None):
        """Accept only an in-process trusted adapter result, not a web callback.

        The future adapter must produce actual observation evidence. Hash/ID
        correlation here does not authenticate an arbitrary sender.
        """
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            if expected_payload_sha256 is not None:
                retained=db.execute('SELECT payload FROM jobs WHERE id=?',(attempt,)).fetchone()
                raw=retained[0].encode() if retained and isinstance(retained[0],str) else bytes(retained[0]) if retained else b''
                if hashlib.sha256(raw).hexdigest()!=expected_payload_sha256:raise core.Conflict('Publication receipt changed before evidence acceptance')
            value = self._get(db, attempt)
            item = value["package"]
            if (result.get("attempt_id") != attempt
                    or result.get("execution_id") != value.get("execution_id")
                    or result.get("package_sha256") != item["package_sha256"]):
                raise core.Conflict("Uncorrelated publication result")
            if value["state"] in TERMINAL:
                return value
            if value["state"] not in {"submit_intent", "post_intent", "unknown"}:
                raise core.Conflict("No publication execution was fenced")
            observed = result.get("observation", {})
            url = urlsplit(observed.get("post_url", ""))
            plan, target = item["plan"], Publication.TARGET
            published = (result.get("state") == "published"
                         and observed.get("authenticated_account_id") == target["account_id"]
                         and observed.get("group_url") == target["group_url"]
                         and observed.get("category_id") == target["category_id"]
                         and observed.get("headline") == plan["headline"]
                         and observed.get("copy") == plan["copy"]
                         and observed.get("attachment_verified") is True
                         and observed.get("evidence_reference")
                         and url.scheme == "https" and url.hostname == "www.skool.com"
                         and not url.username and not url.password and url.port in (None, 443)
                         and url.path.startswith("/aiworkshop/") and len(url.path) > len("/aiworkshop/"))
            failed_upload = (result.get("state") == "upload_failed"
                             and result.get("post_clicked") is False
                             and result.get("form_filled") is False
                             and value.get("post_fenced_at") is None
                             and observed.get("evidence_reference"))
            stopped = (result.get("state") == "blocked_before_post"
                       and result.get("post_clicked") is False
                       and value.get("post_fenced_at") is None
                       and observed.get("evidence_reference"))
            state = "published" if published else "upload_failed" if failed_upload else "blocked_before_post" if stopped else "unknown"
            value.update(state=state, external_verified=bool(published),
                         remote_draft_possible=result.get("remote_draft_possible") is True,
                         publication_origin=result.get("publication_origin", "observed") if published else None,
                         external_write=(False if result.get("post_clicked") is False else True if result.get("post_clicked") is True else None)
                         if published else False if failed_upload and not result.get("remote_draft_possible") else None)
            value["events"].append({"at": self.clock(), "result": deepcopy(result)})
            self._save(db, value)
            return value

    def record_actor_refusal(self, attempt, reason):
        """The actor answered with an error and no result. If the journal still shows the job
        prepared and untouched, the command never ran: a definite no-effect stop, not a lost delivery."""
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, attempt)
            if (value["state"] == "prepared" and value.get("dispatch_id")
                    and not any(value.get(k) for k in ("execution_id", "post_fenced_at", "check", "events", "stages"))):
                value.update(state="blocked", external_write=False, external_verified=False,
                             reason=("Publisher refused to start: " + str(reason))[:300],
                             stopped_phase="preflight", remote_draft_possible=False)
                self._save(db, value)
                return value
        return self.record_transport_loss(attempt)

    def record_transport_loss(self, attempt):
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, attempt)
            if value["state"] in {"submit_intent", "post_intent"} or value["state"] == "prepared" and value.get("dispatch_id"):
                value.update(state="unknown", external_write=None)
            elif value["state"] == "checking":
                value.update(state="blocked", external_write=False,
                             reason="Read-only connection check unavailable; nothing submitted")
            self._save(db, value)
            return value

    def validate_execution(self, execution):
        with self.store.db() as db:
            value = self._get(db, execution["id"])
        if (value["state"] != "submit_intent"
                or value.get("execution_id") != execution.get("execution_id")
                or value["package"] != execution["package"]):
            raise core.Conflict("Execution is stale or already fenced")
        self._current(value["package"])
        self._approval(value["id"], value["package"])
        if self.manual_report(value["package"]["plan"]):
            raise core.Conflict("Owner reports manual publication; do not submit")

    def claim_post(self, execution, submission_witness=None, fresh_check=None):
        """One durable claim immediately before the ONE possible Post click.

        Lost claim/click acknowledgement is uncertain and can never be replayed.
        """
        with self.store.db() as db, db:
            db.execute("BEGIN IMMEDIATE")
            value = self._get(db, execution["id"])
            if (value["state"] != "submit_intent" or value.get("post_fenced_at") is not None
                    or value.get("execution_id") != execution.get("execution_id")
                    or value["package"] != execution["package"]):
                return False
            self._current(value["package"])
            self._approval(value["id"], value["package"])
            manual = self.manual_report(value["package"]["plan"])
            if manual:
                value.update(state="owner_reported", external_verified=False, manual_report=manual)
                self._save(db, value)
                return False
            if submission_witness is not None or value.get('check', {}).get('require_submission_witness'):
                from api.content_publish_receipt_identity import valid_at_fence
                if fresh_check is not None:
                    prior = value.get('check', {})
                    if (fresh_check.get('account_identity') != prior.get('account_identity')
                            or fresh_check.get('session_binding') != prior.get('session_binding')
                            or fresh_check.get('require_submission_witness') is not True):
                        raise core.Conflict('Fresh account witness changed the original identity')
                    value['check'] = deepcopy(fresh_check)
                if not valid_at_fence(value, submission_witness, Publication.TARGET, self.clock()):
                    raise core.Conflict('Submission witness differs from exact fresh account check')
                value['submission_witness'] = deepcopy(submission_witness)
            value.update(state="post_intent", post_fenced_at=self.clock())
            self._save(db, value)
            return True


def run_job(jobs, attempt, driver):
    """Direct-call execution/result path, usable with a future qualified adapter.

    No browser implementation is supplied here. Driver.readonly_check must not
    open/fill a composer. Driver.submit must recheck its own same session and
    destination before any write and return observations, not optimistic status.
    Never install a driver until its dedicated-session access is approved.
    """
    check = jobs.claim_readonly_check(attempt)
    if check is None:
        return jobs.read(attempt)
    try:
        observation = driver.readonly_check(deepcopy(check))
    except Exception:
        return jobs.record_transport_loss(attempt)
    checked = jobs.record_check(attempt, check["check_id"], observation)
    if checked["state"] != "ready":
        return checked
    execution = jobs.claim_submit(attempt)
    if execution is None:
        return jobs.read(attempt)
    try:
        result = driver.submit(deepcopy(execution))
        # Trusted synchronous call owns correlation. Driver output cannot replace
        # the local attempt/package/execution binding or authorize another item.
        result = dict(result, attempt_id=attempt, execution_id=execution["execution_id"],
                      package_sha256=execution["package"]["package_sha256"])
        return jobs.record_result(attempt, result)
    except Exception:
        return jobs.record_transport_loss(attempt)
