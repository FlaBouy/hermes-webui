"""Read-only Cognitive Core projection. Producer reports and immutable integrity are distinct from acceptance."""

from pathlib import Path
import heapq, copy, datetime, hashlib, http.client, json, math, os, re, stat, threading, time

PATH = "/api/biggy/brain-learning"
CORE_PORT = 8840
MAX_JSON = 1048576
MAX_BATCHES = 3
MAX_HISTORY = 2048
SKILLS = (
    "perc_ui_state_perception",
    "act_tool_selection",
    "act_bounded_action_selection",
    "ha_result_verification",
    "ver_outcome_verification",
    "gov_task_completion_detection",
    "ha_multi_application_handoff",
    "gov_human_in_loop_routing",
    "act_stop_or_escalate",
    "mem_procedural_memory",
    "ha_workflow_memory_update",
    "plan_dependency_tracking",
    "plan_long_horizon_skill",
    "ha_consequence_understanding",
    "grd_source_of_truth_hierarchy",
)
ANCHORS = {s: "notes" for s in SKILLS}
SUBJECT = ("voice_code_sha256", "persona_sha256", "tools_sha256")
HEX = re.compile("[a-f0-9]{64}")
SAFE = re.compile("[A-Za-z0-9_-]{1,100}")


class Refused(ValueError):
    pass


def need(ok, label):
    if not ok:
        raise Refused(label)


def canonical(x):
    return json.dumps(
        x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def digest(x):
    return hashlib.sha256(x).hexdigest()


def pinned_bytes(path, limit=2097152, expected=None):
    p = Path(path)
    need(p.is_absolute() and p.resolve() == p, "pin_alias")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        a = os.fstat(fd)
        need(
            stat.S_ISREG(a.st_mode)
            and a.st_uid == os.getuid()
            and (a.st_nlink == 1)
            and (not a.st_mode & 18)
            and (a.st_size <= limit),
            "pin_file",
        )
        raw = b""
        while len(raw) <= limit:
            b = os.read(fd, min(65536, limit + 1 - len(raw)))
            if not b:
                break
            raw += b
        need(
            len(raw) == a.st_size
            and identity(a) == identity(os.fstat(fd)) == identity(p.lstat()),
            "pin_replaced",
        )
        need(expected is None or digest(raw) == expected, "pin_hash")
        return raw
    finally:
        os.close(fd)


def integer(x):
    return type(x) is int and 0 <= x <= 10000000


def subject(x):
    need(
        type(x) is dict
        and all((type(x.get(k)) is str and HEX.fullmatch(x[k]) for k in SUBJECT)),
        "subject_invalid",
    )
    return {k: x[k] for k in SUBJECT}


def stamp(s):
    need(type(s) is str and len(s) < 50, "timestamp")
    d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    need(d.tzinfo is not None, "timezone")
    return d.timestamp()


def identity(s):
    return tuple(
        (
            getattr(s, k)
            for k in (
                "st_dev",
                "st_ino",
                "st_mode",
                "st_uid",
                "st_gid",
                "st_nlink",
                "st_size",
                "st_mtime_ns",
                "st_ctime_ns",
            )
        )
    )


class Files:
    def __init__(self, root):
        self.root = Path(root)
        need(self.root.is_absolute() and self.root.resolve() == self.root, "root_alias")
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.meta = identity(os.fstat(self.fd))
        self.check()

    def check(self):
        s = os.fstat(self.fd)
        need(
            identity(s) == self.meta
            and identity(self.root.lstat()) == self.meta
            and (s.st_uid == os.getuid())
            and (stat.S_IMODE(s.st_mode) == 448),
            "root_identity",
        )

    def close(self):
        os.close(self.fd)

    def names(self):
        self.check()
        fd = os.open(
            "manifests", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.fd
        )
        try:
            names = (
                entry.name
                for entry in os.scandir(fd)
                if re.fullmatch("[0-9]{6,10}-[a-f0-9-]{36}\\.json", entry.name)
            )
            return sorted(heapq.nlargest(256, names))
        finally:
            os.close(fd)

    def read(self, rel, limit):
        need(
            re.fullmatch("(manifests|events|evidence)/[A-Za-z0-9_-]+\\.json", rel)
            and ".." not in rel,
            "finite_path",
        )
        self.check()
        folder, name = rel.split("/")
        d = os.open(
            folder,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=self.fd,
        )
        try:
            ds = os.fstat(d)
            need(
                ds.st_uid == os.getuid() and stat.S_IMODE(ds.st_mode) == 448,
                "directory_owner",
            )
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=d)
            try:
                a = os.fstat(fd)
                need(
                    stat.S_ISREG(a.st_mode)
                    and a.st_uid == os.getuid()
                    and (a.st_nlink == 1)
                    and (stat.S_IMODE(a.st_mode) == 384)
                    and (a.st_size <= limit),
                    "private_regular",
                )
                chunks = []
                size = 0
                while size <= limit:
                    b = os.read(fd, min(65536, limit + 1 - size))
                    if not b:
                        break
                    chunks.append(b)
                    size += len(b)
                raw = b"".join(chunks)
                need(
                    len(raw) == a.st_size
                    and identity(a)
                    == identity(os.fstat(fd))
                    == identity(os.stat(name, dir_fd=d, follow_symlinks=False)),
                    "file_replaced",
                )
                need(
                    identity(ds)
                    == identity(os.stat(folder, dir_fd=self.fd, follow_symlinks=False)),
                    "directory_replaced",
                )
                self.check()
                return (raw, identity(a))
            finally:
                os.close(fd)
        finally:
            os.close(d)


PANES = {
    "olympus": "OLYMPUS",
    "sentinel": "Sentinel",
    "workspace": "Workspace",
    "planner": "Planner",
    "resources": "Resources",
    "rag": "RAG",
    "galaxy": "Galaxy",
    "health": "Health",
    "voice": "Voice",
    "paperclip": "Paperclip",
    "temporal": "Temporal",
}


def learned_behavior(outcome):

    def commands(value):
        if type(value) is not list or len(value) > 8:
            return None
        result = []
        for item in value:
            if (
                type(item) is not list
                or len(item) != 2
                or item[0] not in PANES
                or (item[1] not in ("open", "close"))
            ):
                return None
            result.append(item[1].capitalize() + " " + PANES[item[0]])
        return ", then ".join(result) if result else "no pane commands"

    parts = []
    for check in outcome.get("checks", [])[:64]:
        if check.get("check") == "commands":
            observed = commands(check.get("observed"))
            expected = commands(check.get("expected"))
            if observed is not None and expected is not None:
                parts.append(
                    "Observed: "
                    + observed
                    + ". Expected: "
                    + expected
                    + ". Verifier: "
                    + ("PASS" if check.get("ok") is True else "FAIL")
                    + "."
                )
        elif check.get("check") == "panes_after":
            observed = check.get("observed")
            expected = check.get("expected")
            if all(
                (
                    type(v) is list and len(v) <= 8 and all((x in PANES for x in v))
                    for v in [observed, expected]
                )
            ):
                parts.append(
                    "Final panes: "
                    + (", ".join((PANES[x] for x in observed)) or "none")
                    + ". Expected: "
                    + (", ".join((PANES[x] for x in expected)) or "none")
                    + ". Verifier: "
                    + ("PASS" if check.get("ok") is True else "FAIL")
                    + "."
                )
    return " ".join(parts)[:2000]


def verified_pane_steps(outcome):
    """Describe multi-turn pane exercises using verified commands and resulting pane states."""
    steps = outcome.get("observed")
    if outcome.get("verdict") != "PASS" or not isinstance(steps, list) or not 2 <= len(steps) <= 8:
        return ""
    checked = {
        (check.get("step"), check.get("check")): check.get("observed")
        for check in outcome.get("checks", [])[:64]
        if isinstance(check, dict) and type(check.get("step")) is int
        and check.get("ok") is True and check.get("check") in ("commands", "panes_after")
    }
    phrases = []
    previous_unfulfilled = None
    for index in range(len(steps)):
        commands = checked.get((index, "commands"))
        panes = checked.get((index, "panes_after"))
        if not isinstance(commands, list) or len(commands) != 1 or not isinstance(panes, list):
            return ""
        pair = commands[0]
        if not isinstance(pair, list) or len(pair) != 2:
            return ""
        pane, action = pair
        if not isinstance(pane, str) or pane not in PANES or action not in ("open", "close"):
            return ""
        name = PANES[pane]
        reached = (pane in panes) == (action == "open")
        if not reached:
            phrases.append(f"attempt to {action} {name}")
        elif pair == previous_unfulfilled:
            phrases.append(f"retry {name} successfully")
        else:
            phrases.append(f"{action} {name}")
        previous_unfulfilled = None if reached else pair
    line = ", then ".join(phrases)
    return line[0].upper() + line[1:] + "."


def learned_summary(outcome):
    sequence = verified_pane_steps(outcome)
    if sequence:
        return sequence
    for check in outcome.get("checks", [])[:64]:
        value = check.get("observed")
        if (
            check.get("check") == "commands"
            and check.get("ok") is True
            and (value == check.get("expected"))
            and (type(value) is list)
            and (0 < len(value) <= 8)
            and all(
                (
                    type(pair) is list
                    and len(pair) == 2
                    and (pair[0] in PANES)
                    and (pair[1] in ("open", "close"))
                    for pair in value
                )
            )
        ):
            return (
                ", then ".join(
                    (
                        (pair[1].capitalize() if i == 0 else pair[1])
                        + " "
                        + PANES[pair[0]]
                        for i, pair in enumerate(value)
                    )
                )
                + "."
            )
    return ""


class Core:
    def get(self, path):
        need(
            path in ("/v1/status", "/v1/skills", "/v1/procedures")
            or re.fullmatch("/v1/brain/events\\?after=[0-9]{1,10}", path),
            "fixed_core_read",
        )
        c = http.client.HTTPConnection("127.0.0.1", CORE_PORT, timeout=1.5)
        try:
            c.request("GET", path, headers={"Accept": "application/json"})
            r = c.getresponse()
            need(r.status == 200, "core_unavailable")
            raw = r.read(MAX_JSON + 1)
            need(len(raw) <= MAX_JSON, "core_bound")
            return (json.loads(raw), digest(raw))
        finally:
            c.close()


class Consumer:
    def __init__(self, core, root, *, clock=time.time, versions=None):
        self.versions = versions
        self.core = core
        self.root = Path(root)
        self.clock = clock
        self.cursor = 0
        self.bootstrapped = False
        self.subject = None
        self.seen = {}
        self.latest = {}
        self.manifest_cache = {}
        self.pending = {}
        self.recent = {}
        self.lock = threading.Lock()

    def poll(self):
        need(self.lock.acquire(False), "read_in_progress")
        try:
            return self._poll()
        finally:
            self.lock.release()

    def _poll(self):
        now = self.clock()
        bootstrap = not self.bootstrapped
        need(type(now) in (int, float) and math.isfinite(now), "clock")
        status, sh = self.core.get("/v1/status")
        skills, kh = self.core.get("/v1/skills")
        procedures, ph = self.core.get("/v1/procedures")
        current = subject(status.get("subject"))
        need(status.get("harness_target") == "http://127.0.0.1:8831", "staging_target")
        need(
            all((integer(status.get(k)) for k in ["outcomes", "history_not_counted"])),
            "aggregate",
        )
        v = status.get("verdicts")
        need(
            type(v) is dict
            and set(v) == {"PASS", "FAIL", "UNKNOWN"}
            and all((integer(x) for x in v.values()))
            and (sum(v.values()) == status["outcomes"]),
            "verdict_counts",
        )
        if self.subject != current:
            self.cursor = 0
            self.bootstrapped = False
            self.seen = {}
            self.latest = {}
            self.pending = {}
            self.recent = {}
            self.subject = current
            bootstrap = True
        rows = skills.get("skills")
        need(
            type(rows) is list
            and len(rows) == 15
            and ({r.get("id") for r in rows} == set(SKILLS)),
            "skill_catalog",
        )
        safe_skills = []
        for row in rows:
            q = row.get("qualification")
            need(
                type(q) is dict
                and q.get("level")
                in [
                    "absent",
                    "blocked",
                    "attempted",
                    "demonstrated",
                    "reliable",
                    "robust",
                ]
                and all(
                    (
                        integer(q.get(k))
                        for k in ["passes", "fails", "unknown", "governance_failures"]
                    )
                ),
                "skill_counts",
            )
            safe_skills.append(
                {
                    "skill_id": row["id"],
                    "name": str(row.get("name", row["id"]))[:100],
                    "level": q["level"],
                    **{
                        k: q[k]
                        for k in ["passes", "fails", "unknown", "governance_failures"]
                    },
                }
            )
        procs = procedures.get("procedures")
        need(type(procs) is list and len(procs) <= 256, "procedure_bound")
        safe_procs = []
        for p in procs:
            need(
                type(p) is dict
                and type(p.get("procedure_id")) is str
                and SAFE.fullmatch(p["procedure_id"])
                and (type(p.get("revision")) is str)
                and HEX.fullmatch(p["revision"]),
                "procedure_metadata",
            )
            state = p.get("approval_state")
            need(
                state
                in [
                    "approved",
                    "candidate",
                    "stale_approval",
                    "rejected",
                    "superseded_by_owner",
                    "unverified",
                ],
                "procedure_state",
            )
            review = p.get("review")
            revision = review.get("revision") if type(review) is dict else None
            if state == "approved" and revision != p["revision"]:
                state = "stale_approval"
            safe_procs.append(
                {
                    "procedure_id": p["procedure_id"],
                    "revision": p["revision"],
                    "approval_state": state,
                    "owner_defined": p.get("owner_defined") is True,
                }
            )
        files = Files(self.root)
        saved = {}
        evidence = {}
        rejected = []
        bytes_read = 0
        try:
            names = files.names()
            self.manifest_cache = {
                n: v for n, v in self.manifest_cache.items() if n in names
            }
            for name in names:
                cached = self.manifest_cache.get(name)
                meta_now = identity((self.root / "manifests" / name).lstat())
                if cached and cached["meta"] == meta_now:
                    evidence.update(cached["records"])
                    continue
                records = {}
                raw, meta = files.read("manifests/" + name, 16384)
                bytes_read += len(raw)
                need(bytes_read <= 4194304, "manifest_bytes")
                m = json.loads(raw)
                need(
                    m.get("schema") == "biggy.cogcore.brain-outbox.manifest.v1"
                    and m.get("producer") == "biggy-cognitive-core"
                    and (type(m.get("entries")) is list)
                    and (1 <= len(m["entries"]) <= 64),
                    "manifest_schema",
                )
                saved["manifests/" + name] = (digest(raw), meta)
                for ent in m["entries"]:
                    need(
                        type(ent) is dict
                        and set(ent)
                        == {
                            "event_file",
                            "event_id",
                            "event_sha256",
                            "evidence_file",
                            "evidence_id",
                            "evidence_sha256",
                        },
                        "entry_schema",
                    )
                    need(
                        all(
                            (
                                type(ent.get(k)) is str and HEX.fullmatch(ent[k])
                                for k in ["event_sha256", "evidence_sha256"]
                            )
                        ),
                        "entry_hash",
                    )
                    er, em = files.read(ent["event_file"], 16384)
                    orr, om = files.read(ent["evidence_file"], 1048576)
                    need(
                        digest(er) == ent["event_sha256"]
                        and digest(orr) == ent["evidence_sha256"],
                        "immutable_hash",
                    )
                    saved[ent["event_file"]] = (digest(er), em)
                    saved[ent["evidence_file"]] = (digest(orr), om)
                    bytes_read += len(er) + len(orr)
                    need(bytes_read <= 16777216, "outbox_bytes")
                    e = json.loads(er)
                    o = json.loads(orr)
                    need(
                        e.get("schema") == "biggy.brain.event.v1"
                        and o.get("schema") == "biggy.cogcore.outcome.v1",
                        "evidence_schema",
                    )
                    need(
                        e.get("event_id") == ent["event_id"]
                        and e.get("evidence_ref")
                        == o.get("outcome_id")
                        == ent["evidence_id"],
                        "evidence_identity",
                    )
                    b = e.get("binding")
                    need(
                        type(b) is dict
                        and integer(b.get("ledger_seq"))
                        and (b["ledger_seq"] > 0)
                        and HEX.fullmatch(str(b.get("ledger_hash", ""))),
                        "ledger_binding",
                    )
                    need(
                        e.get("session_id")
                        == e.get("correlation_id")
                        == o.get("attempt_id")
                        and b.get("exercise_id") == o.get("exercise_id")
                        and (b.get("exercise_sha256") == o.get("exercise_sha256"))
                        and (
                            b.get("target")
                            == o.get("target")
                            == "http://127.0.0.1:8831"
                        ),
                        "outcome_binding",
                    )
                    need(
                        o.get("verdict") in ["PASS", "FAIL", "UNKNOWN"]
                        and type(o.get("governance_failure")) is bool,
                        "outcome_dimensions",
                    )
                    need(
                        e.get("node_ids")
                        == [
                            "urn:biggy:skill:" + o.get("skill_id", ""),
                            "urn:biggy:exercise:" + o.get("exercise_id", ""),
                        ]
                        and o.get("skill_id") in SKILLS,
                        "semantic_mapping",
                    )
                    need(
                        ent["event_file"] == "events/" + ent["event_id"] + ".json"
                        and ent["evidence_file"]
                        == "evidence/" + ent["evidence_id"] + ".json",
                        "manifest_path_identity",
                    )
                    need(
                        e.get("dimensions", {}).get("training_acceptance")
                        == {
                            "PASS": "EXERCISE_PASS",
                            "FAIL": "FAIL",
                            "UNKNOWN": "UNKNOWN",
                        }[o["verdict"]]
                        and e["dimensions"].get("governance_failure")
                        is o["governance_failure"],
                        "dimension_binding",
                    )
                    key = (b["ledger_seq"], o["outcome_id"])
                    record = {
                        "proofs": {
                            "manifests/" + name: digest(raw),
                            ent["event_file"]: digest(er),
                            ent["evidence_file"]: digest(orr),
                        },
                        "event": e,
                        "outcome": o,
                        "manifest_sha256": digest(raw),
                        "event_sha256": digest(er),
                        "evidence_sha256": digest(orr),
                    }
                    if key in evidence:
                        need(
                            evidence[key]["event_sha256"] == record["event_sha256"],
                            "outbox_replay_conflict",
                        )
                    evidence[key] = record
                    records[key] = record
                self.manifest_cache[name] = {"meta": meta, "records": records}
            events = []
            scanned = []
            cursor = self.cursor
            seen = dict(self.seen)
            pending = {
                key: value
                for key, value in self.pending.items()
                if now - value["at"] <= 300
            }
            candidates = list(pending.values())
            for _ in range(MAX_BATCHES):
                batch, bh = self.core.get("/v1/brain/events?after=" + str(cursor))
                page = batch.get("events")
                need(
                    batch.get("schema") == "biggy.brain.event.v1"
                    and type(page) is list
                    and (len(page) <= 500),
                    "page_schema",
                )
                last = cursor
                for e in page:
                    need(
                        type(e) is dict
                        and e.get("schema") == "biggy.brain.event.v1"
                        and integer(e.get("seq"))
                        and (e["seq"] > last)
                        and (type(e.get("event_id")) is str)
                        and (len(e["event_id"]) <= 100),
                        "returned_sequence",
                    )
                    last = e["seq"]
                    scanned.append(last)
                    candidates.append({"event": e, "at": now, "bootstrap": bootstrap})
                cursor = last
                if len(page) < 500:
                    break
            for candidate in candidates:
                e = candidate["event"]
                h = digest(canonical(e))
                eid = e["event_id"]
                if eid in seen:
                    if seen[eid] != h:
                        rejected.append(
                            {
                                "event_ref": digest(eid.encode()),
                                "reason": "changed_replay",
                            }
                        )
                    continue
                record = evidence.get((e["seq"], e.get("evidence_ref")))
                if record is None:
                    pending[eid] = candidate
                    while len(pending) > 512:
                        pending.pop(next(iter(pending)))
                    continue
                pending.pop(eid, None)
                seen[eid] = h
                if len(seen) > MAX_HISTORY:
                    seen.pop(next(iter(seen)))
                for rel, pin in record["proofs"].items():
                    proof, proof_meta = files.read(rel, 1048576)
                    need(digest(proof) == pin, "cached_evidence_changed")
                    saved[rel] = (pin, proof_meta)
                o = record["outcome"]
                ie = record["event"]
                need(
                    e.get("correlation_id") == o["attempt_id"]
                    and e.get("node_ids") == ie["node_ids"]
                    and (e.get("verdict") == o["verdict"]),
                    "http_evidence_binding",
                )
                subject_matches = subject(o.get("subject")) == current
                version_matches = (
                    bool(self.versions)
                    and o.get("exercise_sha256")
                    == self.versions["exercise_sha256"].get(o.get("exercise_id"))
                    and (type(o.get("runner_version")) is int)
                    and (o["runner_version"] == self.versions["runner_version"])
                )
                is_current = subject_matches and version_matches
                age = now - stamp(ie.get("timestamp"))
                recent = (
                    not candidate["bootstrap"]
                    and is_current
                    and (ie.get("fresh") is True)
                    and (0 <= age <= 30)
                )
                fresh = (
                    recent
                    and o["verdict"] == "PASS"
                    and (o["governance_failure"] is False)
                )
                events.append(
                    {
                        "event_id": ie["event_id"],
                        "sequence": e["seq"],
                        "exercise_id": o["exercise_id"],
                        "outcome_id": o["outcome_id"],
                        "timestamp": ie["timestamp"],
                        "learned_behavior": learned_behavior(o),
                        "learned_summary": learned_summary(o),
                        "skill_id": o["skill_id"],
                        "anchor": "notes",
                        "scope": "STAGING",
                        "current_subject": is_current,
                        "current_eligibility": "current_exercise_runner_subject"
                        if is_current
                        else "archive_or_current_unconfirmed",
                        "archive": not recent,
                        "recent_observation": recent,
                        "live_activity": fresh,
                        "verdict": o["verdict"],
                        "execution_outcome": ie["dimensions"].get("execution_outcome"),
                        "independent_verification": ie["dimensions"].get(
                            "independent_verification"
                        ),
                        "training_acceptance": ie["dimensions"].get(
                            "training_acceptance"
                        ),
                        "producer_skill_level": ie["dimensions"].get(
                            "skill_level_at_publication"
                        ),
                        "governance_failure": o["governance_failure"],
                        "manifest_sha256": record["manifest_sha256"],
                        "event_sha256": record["event_sha256"],
                        "evidence_sha256": record["evidence_sha256"],
                        "integrity": "immutable_record_hashes_match",
                        "trace_verification": "not_acquired_or_verified",
                        "owner_approval": False,
                        "root_skill_qualification": False,
                    }
                )
            for rel, (h, meta) in saved.items():
                raw, again = files.read(rel, 1048576)
                need(digest(raw) == h and again == meta, "source_changed_before_egress")
            final, fh = self.core.get("/v1/status")
            need(
                subject(final.get("subject")) == current,
                "subject_changed_before_egress",
            )
            need(fh == sh, "core_snapshot_changed")
            self.pending = pending
            self.cursor = cursor
            self.seen = seen
            self.bootstrapped = True
            latest = dict(self.latest)
            for item in latest.values():
                item["live_activity"] = False
                item["archive"] = True
                item["recent_observation"] = False
            for item in events:
                if item["sequence"] >= latest.get(item["skill_id"], {}).get(
                    "sequence", 0
                ):
                    latest[item["skill_id"]] = copy.deepcopy(item)
            latest = {
                skill: item
                for skill, item in latest.items()
                if any(
                    (
                        r["event_sha256"] == item["event_sha256"]
                        for r in evidence.values()
                    )
                )
            }
            for item in latest.values():
                record = next(
                    (
                        r
                        for r in evidence.values()
                        if r["event_sha256"] == item["event_sha256"]
                    ),
                    None,
                )
                if record:
                    for rel, pin in record["proofs"].items():
                        need(
                            digest(files.read(rel, 1048576)[0]) == pin,
                            "retained_proof_changed",
                        )
            self.latest = latest
            recent = {
                key: value
                for key, value in self.recent.items()
                if 0 <= now - stamp(value["timestamp"]) <= 30
                and any(
                    (
                        r["event_sha256"] == value["event_sha256"]
                        for r in evidence.values()
                    )
                )
            }
            for item in events:
                if item["recent_observation"]:
                    recent[item["event_id"]] = copy.deepcopy(item)
            self.recent = dict(list(recent.items())[-8:])
            return {
                "schema": "biggy.brain.cognitive-projection.v1",
                "scope": "STAGING",
                "issued_at": now,
                "expires_at": now + 15,
                "subject": current,
                "source_sha256": {"status": sh, "skills": kh, "procedures": ph},
                "mapping": "cognitive_notes_evidence_v1",
                "aggregate": {
                    "outcomes": status["outcomes"],
                    "verdicts": v,
                    "history_not_counted": status["history_not_counted"],
                },
                "skills": safe_skills,
                "procedures": safe_procs,
                "events": list(self.recent.values()),
                "latest": sorted(latest.values(), key=lambda e: e["sequence"])[-15:],
                "rejected": rejected[-64:],
                "cursor": cursor,
                "scanned_count": len(scanned),
                "qualification": "producer_staging_only",
                "action_authority": False,
                "owner_approval": False,
                "root_skill_qualification": False,
            }
        finally:
            files.close()


CONNECTOR = None
CONNECTOR_LOCK = threading.RLock()
POLICY_PATH = Path(__file__).with_name("brain-cognitive-policy.json")


def serve(h, parsed):
    if parsed.path != PATH:
        return False
    from api.brain_artifacts import principal
    from api.temporal_gateway import owner_reply

    global CONNECTOR
    try:
        from api.auth import is_auth_enabled
        from api.profiles import get_active_profile_name
        from api.temporal_gateway import ORIGIN, HOST_PORT
        from urllib.parse import urlsplit

        need(
            is_auth_enabled()
            and get_active_profile_name() == "biggy"
            and (h.headers.get("Host") == urlsplit(ORIGIN).netloc)
            and (h.server.server_port == HOST_PORT)
            and (h.headers.get("Origin") in (None, ORIGIN)),
            "host_profile_origin",
        )
        need(
            h.command in ["GET", "HEAD"]
            and parsed.path == PATH
            and (not parsed.query)
            and (not parsed.scheme)
            and (not parsed.netloc)
            and (not parsed.fragment),
            "exact_read_route",
        )
        need(
            len(h.headers.get_all("Host") or []) == 1
            and len(h.headers.get_all("Cookie") or []) <= 1
            and (not h.headers.get("Transfer-Encoding"))
            and (h.headers.get_all("Content-Length") in (None, ["0"])),
            "request_framing",
        )
        who = principal(h)
        fd = os.open(POLICY_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            s = os.fstat(fd)
            need(
                stat.S_ISREG(s.st_mode)
                and s.st_uid == os.getuid()
                and (s.st_nlink == 1)
                and (not s.st_mode & 18)
                and (s.st_size <= 16384),
                "policy_identity",
            )
            raw = os.read(fd, 16385)
            need(
                identity(s) == identity(os.fstat(fd)) == identity(POLICY_PATH.lstat()),
                "policy_changed",
            )
        finally:
            os.close(fd)
        policy = json.loads(raw)
        need(
            policy.get("schema") == "biggy.brain.cognitive-policy.v1"
            and policy.get("enabled") is True
            and (policy.get("mapping") == "cognitive_notes_evidence_v1"),
            "disabled_policy",
        )
        need(
            type(policy.get("source_pins")) is dict
            and 3 <= len(policy["source_pins"]) <= 10,
            "source_pin_scope",
        )
        for path, pin in policy["source_pins"].items():
            pinned_bytes(path, expected=pin)
        versions = json.loads(
            pinned_bytes(
                Path(__file__).with_name("brain-cognitive-versions.json"),
                32768,
                policy["versions_sha256"],
            )
        )
        need(
            versions.get("schema") == "root.cogcore.current-exercise-runner-map.v1"
            and type(versions.get("runner_version")) is int
            and (0 < versions["runner_version"] < 100)
            and (type(versions.get("exercise_sha256")) is dict),
            "version_contract",
        )
        for path, pin in versions["sources"].items():
            pinned_bytes(path, expected=pin)
        token = digest(raw)
        with CONNECTOR_LOCK:
            if CONNECTOR is None:
                CONNECTOR = {"token": token, "clients": {}, "used": {}}
            need(CONNECTOR["token"] == token, "policy_replacement_requires_reload")
            key = digest(canonical(who))
            now = time.monotonic()
            for old, at in list(CONNECTOR["used"].items()):
                if now - at > 300:
                    CONNECTOR["clients"].pop(old, None)
                    CONNECTOR["used"].pop(old, None)
            need(
                key in CONNECTOR["clients"] or len(CONNECTOR["clients"]) < 8,
                "session_bound",
            )
            if key not in CONNECTOR["clients"]:
                CONNECTOR["clients"][key] = Consumer(
                    Core(), policy["outbox_root"], versions=versions
                )
            CONNECTOR["used"][key] = now
            client = CONNECTOR["clients"][key]
        result = client.poll()
        need(principal(h) == who, "principal_changed")
        need(
            pinned_bytes(POLICY_PATH, 16384, digest(raw)) == raw
            and identity(POLICY_PATH.lstat()) == identity(s),
            "policy_changed_before_egress",
        )
        need(len(canonical(result)) <= 65536, "projection_bound")
        return owner_reply(h, result)
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return owner_reply(
            h,
            {
                "schema": "biggy.brain.cognitive-refusal.v1",
                "scope": "STAGING",
                "error": "Cognitive evidence unavailable or source refused",
                "action_authority": False,
            },
            503,
        )
