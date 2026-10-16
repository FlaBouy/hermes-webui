"""Owned actual published REA worker consumer. Only Jobs.claim_start may call it.
No full CLI/MCP/helper/model/provider or target-code evaluation.
"""

from pathlib import Path
import hashlib, json, os, resource, selectors, signal, subprocess, time, uuid
from api.rea_action_contract import digest, LIMITS
from api.rea_targets import read_bound_file

NODE = Path("/Users/rick/.hermes/node/bin/node")
PACKAGE = Path(
    "/Users/rick/Documents/Codex/2026-10-15/task/rea-sample-qualification/runtime/package"
)
WORKER = PACKAGE / "dist/composition/javascriptAnalysisWorkerProcess.js"
WORKER_SHA = "dce09f9721a5e82db8a39dd0f48bafc374b743108dc74ceedbc651851209c052"
NODE_SHA = "5d9d3872911e2340a43b707962e68143de8a4e8d54628845c0c4f2de1fb7cd5c"
POLICY = """(version 1)
(deny default)
(deny network*)
(deny process-fork)
(deny sysctl-read)
(allow process-exec (literal "{node}"))
(allow process-info* (target self))
(allow mach-lookup)
(allow dynamic-code-generation)
(allow file-map-executable (literal "{node}") (subpath "/System/Library") (subpath "/usr/lib"))
(allow file-read* (literal "{node}") (subpath "{package}") (subpath "{output}") (subpath "{tmp}")
 (subpath "/System/Library") (subpath "/usr/lib") (subpath "/Library/Apple/System/Library")
 (subpath "/private/var/db/dyld") (literal "/dev/urandom") (literal "/dev/null")
 (subpath "/System/Volumes/Preboot/Cryptexes/OS/System/Library") (subpath "/System/Volumes/Preboot/Cryptexes/OS/usr/lib")
 (subpath "/private/preboot/Cryptexes/OS/System/Library") (subpath "/private/preboot/Cryptexes/OS/usr/lib"))
(allow file-read-metadata)
(allow file-read-data (literal "/"))
(allow file-write* (subpath "{output}") (subpath "{tmp}") (literal "/dev/null"))
"""


def sha(b):
    return hashlib.sha256(b).hexdigest()


def policy_for(output_scope):
    p = Path(output_scope)
    if (
        not p.is_absolute()
        or '"' in str(p)
        or "\n" in str(p)
        or p.name != str(uuid.UUID(p.name))
    ):
        raise ValueError("rea_output_scope")
    return POLICY.format(node=NODE, package=PACKAGE, output=p / "output", tmp=p / "tmp")


PACKAGE_LINKS = {'node_modules/.bin/asar': '../@electron/asar/bin/asar.mjs', 'node_modules/.bin/canonicalize': '../canonicalize/bin/canonicalize.js', 'node_modules/.bin/cborg': '../cborg/lib/bin.js', 'node_modules/.bin/crc32': '../crc-32/bin/crc32.njs', 'node_modules/.bin/evmole': '../evmole/dist/evmole_cli.mjs', 'node_modules/.bin/incur': '../incur/dist/cli/index.js', 'node_modules/.bin/incur.src': '../incur/src/cli/index.ts', 'node_modules/.bin/isogit': '../isomorphic-git/cli.cjs', 'node_modules/.bin/node-which': '../which/bin/node-which', 'node_modules/.bin/parser': '../@babel/parser/bin/babel-parser.js', 'node_modules/.bin/pino': '../pino/bin.js', 'node_modules/.bin/playwright-core': '../playwright-core/cli.js', 'node_modules/.bin/semver': '../semver/bin/semver.js', 'node_modules/.bin/sha.js': '../sha.js/bin.js', 'node_modules/.bin/yaml': '../yaml/bin.mjs'}
PACKAGE_MAX_FILES = 8192
PACKAGE_MAX_ENTRIES = 16384

def package_snapshot(root, expected_links, *, max_files=PACKAGE_MAX_FILES,
                     max_entries=PACKAGE_MAX_ENTRIES):
    """Hash all regular bytes and reviewed literal aliases without following links.

    Hold the root descriptor, open every directory/file NOFOLLOW, and revalidate
    all entry identities through a second anchored walk. This captures metadata;
    it neither imports package code nor authorizes aliases as executable paths.
    """
    import posixpath
    import stat

    root = Path(root)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    def identity(value):
        return (value.st_dev, value.st_ino, value.st_mode, value.st_size,
                value.st_mtime_ns, value.st_ctime_ns)
    if not root.is_absolute() or '..' in root.parts or len(root.parts) > 128:
        raise ValueError('rea_runtime_package_root')
    if type(max_files) is not int or not 0 < max_files <= PACKAGE_MAX_FILES:
        raise ValueError('rea_runtime_package_file_limit')
    if type(max_entries) is not int or not 0 < max_entries <= PACKAGE_MAX_ENTRIES:
        raise ValueError('rea_runtime_package_entry_limit')
    for rel, text in expected_links.items():
        if (not isinstance(rel, str) or not rel.startswith('node_modules/.bin/')
                or len(Path(rel).parts) != 3 or not isinstance(text, str)
                or posixpath.isabs(text)):
            raise ValueError('rea_runtime_package_link_contract')
        target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), text))
        if target.startswith('../') or target in ('.', '..') or target.startswith('/'):
            raise ValueError('rea_runtime_package_link_escape')

    def open_root():
        fd = os.open('/', flags)
        try:
            for part in root.parts[1:]:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
            return fd
        except BaseException:
            os.close(fd)
            raise

    fd = open_root()
    try:
        root_identity = identity(os.fstat(fd))
        records, entries, seen_links = {}, [], {}
        total = 0

        def walk(directory, prefix, verify=False):
            nonlocal total
            before_dir = identity(os.fstat(directory))
            names = sorted(os.listdir(directory))
            if prefix and len(prefix.split('/')) > 64:
                raise ValueError('rea_runtime_package_depth')
            for name in names:
                rel = prefix + '/' + name if prefix else name
                value = os.stat(name, dir_fd=directory, follow_symlinks=False)
                stamp = identity(value)
                if verify:
                    if records.get(rel) != stamp:
                        raise ValueError('rea_runtime_package_changed')
                else:
                    if len(records) >= max_entries:
                        raise ValueError('rea_runtime_package_entry_limit')
                    records[rel] = stamp
                if stat.S_ISDIR(value.st_mode):
                    child = os.open(name, flags, dir_fd=directory)
                    try:
                        if identity(os.fstat(child)) != stamp:
                            raise ValueError('rea_runtime_package_changed')
                        walk(child, rel, verify)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(value.st_mode):
                    if not verify:
                        if len(entries) >= max_files or value.st_size > 33554432:
                            raise ValueError('rea_runtime_package_file_limit')
                        leaf = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                       dir_fd=directory)
                        try:
                            if identity(os.fstat(leaf)) != stamp:
                                raise ValueError('rea_runtime_package_changed')
                            h = hashlib.sha256()
                            size = 0
                            while True:
                                raw = os.read(leaf, 1048576)
                                if not raw:
                                    break
                                size += len(raw)
                                if size > value.st_size or total + size > 268435456:
                                    raise ValueError('rea_runtime_package_byte_limit')
                                h.update(raw)
                            if size != value.st_size or identity(os.fstat(leaf)) != stamp:
                                raise ValueError('rea_runtime_package_changed')
                            total += size
                            entries.append({'path': rel, 'sha256': h.hexdigest(), 'bytes': size})
                        finally:
                            os.close(leaf)
                elif stat.S_ISLNK(value.st_mode):
                    text = os.readlink(name, dir_fd=directory)
                    if expected_links.get(rel) != text:
                        raise ValueError('rea_runtime_package_link_not_reviewed')
                    if not verify:
                        seen_links[rel] = text
                else:
                    raise ValueError('rea_runtime_package_nonregular')
                if identity(os.stat(name, dir_fd=directory, follow_symlinks=False)) != stamp:
                    raise ValueError('rea_runtime_package_changed')
            if names != sorted(os.listdir(directory)) or before_dir != identity(os.fstat(directory)):
                raise ValueError('rea_runtime_package_changed')
            if verify:
                expected_names = sorted(p.rsplit('/', 1)[-1] for p in records
                                        if p.rpartition('/')[0] == prefix)
                if names != expected_names:
                    raise ValueError('rea_runtime_package_changed')

        walk(fd, '')
        if not entries or seen_links != expected_links:
            raise ValueError('rea_runtime_package_link_set')
        # Each alias's normalized target must itself be a captured regular file.
        # Intermediate components must be captured directories, never links.
        regular = {row['path'] for row in entries}
        for rel, text in seen_links.items():
            target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), text))
            if target not in regular:
                raise ValueError('rea_runtime_package_link_target')
            parts = target.split('/')
            for n in range(1, len(parts)):
                stamp = records.get('/'.join(parts[:n]))
                if stamp is None or not stat.S_ISDIR(stamp[2]):
                    raise ValueError('rea_runtime_package_secondary_link')
        walk(fd, '', True)
        current = open_root()
        try:
            if identity(os.fstat(current)) != root_identity or identity(os.fstat(fd)) != root_identity:
                raise ValueError('rea_runtime_package_root_changed')
        finally:
            os.close(current)
        return {'files': sorted(entries, key=lambda row: row['path']),
                'links': [{'path': p, 'link_text': seen_links[p]} for p in sorted(seen_links)]}
    finally:
        os.close(fd)


def package_revision():
    return digest(package_snapshot(PACKAGE, PACKAGE_LINKS))


def runtime_binding(profile_home, jid):
    root = Path(profile_home) / "webui-state" / "biggy-gpt" / "rea-jobs"
    policy = policy_for(str(root / jid))
    consumer = sha((Path(__file__).with_name("rea_execution.py")).read_bytes())
    supervisor = sha(Path(__file__).read_bytes())
    review_path = Path(profile_home) / "webui-state" / "rea-runtime-review.json"
    review = None
    review_hash = None
    if review_path.is_file() and not review_path.is_symlink():
        raw = read_bound_file(review_path, Path(profile_home) / "webui-state", 16384)
        review_hash = sha(raw)
        try:
            review = json.loads(raw)
        except (ValueError, TypeError):
            review = None
    expected = {
        "worker_sha256": WORKER_SHA,
        "node_sha256": NODE_SHA,
        "supervisor_sha256": supervisor,
        "consumer_sha256": consumer,
        "policy_template_sha256": sha(POLICY.encode()),
        "limits_hash": digest(LIMITS),
    }
    qualified = (
        isinstance(review, dict)
        and review.get("qualified") is True
        and all(review.get(k) == v for k, v in expected.items())
    )
    if qualified:
        qualified = (
            review.get("package_revision") == package_revision()
            and sha(NODE.read_bytes()) == NODE_SHA
            and sha(WORKER.read_bytes()) == WORKER_SHA
        )
    return {
        "schema": "biggy.rea.runtime-binding.v1",
        "qualified": qualified,
        "execution_interface": "qualified_rea_static_worker_v1",
        "worker_sha256": WORKER_SHA,
        "node_sha256": NODE_SHA,
        "policy_sha256": sha(policy.encode()),
        "supervisor_sha256": supervisor,
        "consumer_sha256": consumer,
        "limits": LIMITS,
        "output_root": str(root),
        "network": False,
        "target_execution": False,
        "host_process_inspection": False,
        "review_receipt_sha256": review_hash,
    }


def run_worker(slot, journal):
    body = slot["body"]
    rid = body["request_id"]
    manifest = body["target_manifest"]
    runtime = body["runtime_binding"]
    scope = Path(body["job_binding"]["output_scope"])
    if (
        slot["state"] != "launching"
        or runtime["qualified"] is not True
        or runtime["worker_sha256"] != WORKER_SHA
        or runtime["node_sha256"] != NODE_SHA
    ):
        raise ValueError("rea_worker_unqualified")
    if (
        scope.parent != journal.root / "rea-jobs"
        or scope.name != body["job_binding"]["job_id"]
    ):
        raise ValueError("rea_worker_output_binding")
    if (
        runtime_binding(journal.root.parent.parent, body["job_binding"]["job_id"])
        != runtime
    ):
        raise ValueError("rea_runtime_binding_drift")
    if (
        sha(WORKER.read_bytes()) != WORKER_SHA
        or sha(NODE.read_bytes()) != NODE_SHA
        or sha(Path(__file__).read_bytes()) != runtime["supervisor_sha256"]
    ):
        raise ValueError("rea_worker_pin_drift")
    policy = policy_for(str(scope))
    if sha(policy.encode()) != runtime["policy_sha256"]:
        raise ValueError("rea_policy_drift")
    for parent in [scope.parent, *scope.parent.parents]:
        if parent.is_symlink():
            raise ValueError("rea_output_parent_symlink")
        if parent == journal.root.parent.parent:
            break
    scope.parent.mkdir(mode=0o700, exist_ok=True)
    import stat

    mode = scope.parent.stat()
    if (
        not stat.S_ISDIR(mode.st_mode)
        or mode.st_uid != os.geteuid()
        or stat.S_IMODE(mode.st_mode) & 0o077
    ):
        raise ValueError("rea_output_parent_not_private")
    scope.mkdir(mode=0o700, exist_ok=False)
    output = scope / "output"
    tmp = scope / "tmp"
    output.mkdir(mode=0o700)
    tmp.mkdir(mode=0o700)
    (scope / "policy.sb").write_text(policy)
    argv = [
        "/usr/bin/sandbox-exec",
        "-f",
        str(scope / "policy.sb"),
        str(NODE),
        "--max-old-space-size=128",
        "--max-semi-space-size=8",
        "--v8-pool-size=1",
        "--expose-gc",
        "--stack_size=2048",
        str(WORKER),
    ]
    env = {
        "PATH": "/Users/rick/.hermes/node/bin:/usr/bin:/bin",
        "TMPDIR": str(tmp),
        "UV_THREADPOOL_SIZE": "1",
    }
    proc = None
    selector = None
    buffer = bytearray()
    stderr = bytearray()
    files = []
    failure = None
    exited = False
    start = time.monotonic()
    root = Path(manifest["root"])
    try:
        source = []
        for f in manifest["files"]:
            rel = Path(f["relative_path"])
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError("rea_relative_path")
            data = read_bound_file(root / rel, root)
            if sha(data) != f["sha256"] or len(data) != f["bytes"]:
                raise ValueError("rea_target_revision_changed")
            jid = str(
                uuid.uuid5(
                    uuid.NAMESPACE_URL, body["job_binding"]["job_id"] + ":" + str(rel)
                )
            )
            with (output / (jid + ".source")).open("xb") as stream:
                stream.write(data)
            source.append((jid, f))

        def limits():
            resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
            resource.setrlimit(resource.RLIMIT_FSIZE, (16777216, 16777216))

        # Journal authorization and runtime identity are reloaded immediately at use.
        journal.authorize(rid)
        proc = subprocess.Popen(
            argv,
            cwd=output,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            preexec_fn=limits,
            bufsize=0,
        )
        journal.bind_process(rid, proc)
        selector = selectors.DefaultSelector()
        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
        deadline = time.monotonic() + 30

        def frame():
            while b"\n" not in buffer:
                if time.monotonic() > deadline:
                    raise TimeoutError("rea_worker_deadline")
                if (
                    sum(p.stat().st_size for p in output.iterdir() if p.is_file())
                    > 67108864
                ):
                    raise ValueError("rea_output_budget")
                for key, _ in selector.select(0.1):
                    raw = os.read(key.fileobj.fileno(), 65536)
                    if not raw:
                        selector.unregister(key.fileobj)
                        if key.data == "stdout":
                            raise RuntimeError("rea_worker_closed")
                        continue
                    target = buffer if key.data == "stdout" else stderr
                    target.extend(raw)
                    if len(target) > 65536:
                        raise ValueError("rea_protocol_budget")
            line, _, rest = buffer.partition(b"\n")
            buffer[:] = rest
            return json.loads(line)

        def send(x):
            proc.stdin.write((json.dumps(x, separators=(",", ":")) + "\n").encode())
            proc.stdin.flush()

        first = frame()
        if (
            set(first) != {"kind", "heap_limit_bytes"}
            or first["kind"] != "ready"
            or first["heap_limit_bytes"] > 268435456
        ):
            raise ValueError("rea_worker_ready")
        for index, (jid, f) in enumerate(source):
            metadata = {
                "path": f["relative_path"],
                "sha256": f["sha256"],
                "container_sha256": manifest["manifest_revision"],
                "bytes": f["bytes"],
                "inventory_artifact_id": "art_" + digest(f),
                "kind": "javascript",
                "unpacked": False,
            }
            send(
                {
                    "id": jid,
                    "node_budget": 10000,
                    "text_sha256": f["sha256"],
                    "file": metadata,
                }
            )
            phases = []
            static_seen = False
            while True:
                value = frame()
                if value.get("id") != jid:
                    raise ValueError("rea_worker_request_mismatch")
                if value["kind"] == "phase":
                    phases.append(value["phase"])
                    journal.progress(rid, value["phase"], index)
                elif value["kind"] == "static":
                    raw = read_bound_file(
                        output / (jid + ".static.json"), output, 8388608
                    )
                    if len(raw) != value["bytes"] or sha(raw) != value["sha256"]:
                        raise ValueError("rea_static_hash")
                    json.loads(raw)
                    static_seen = True
                    send({"id": jid, "semantic_result_budget_bytes": 16777216})
                elif value["kind"] == "complete":
                    d = value["descriptor"]
                    raw = read_bound_file(output / (jid + ".records"), output, 16777216)
                    if (
                        not static_seen
                        or phases
                        != ["parse", "static", "semantic", "projection", "transfer"]
                        or len(raw) != d["bytes"]
                        or sha(raw) != d["sha256"]
                    ):
                        raise ValueError("rea_transfer_hash")
                    rows = [json.loads(row) for row in raw.splitlines()]
                    if len(rows) != d["records"]:
                        raise ValueError("rea_transfer_count")
                    files.append(
                        {
                            "relative_path": f["relative_path"],
                            "input_sha256": f["sha256"],
                            "records_sha256": d["sha256"],
                            "records": rows,
                            "phases": phases,
                        }
                    )
                    journal.progress(rid, "file_completed", index + 1)
                    break
                else:
                    raise ValueError("rea_worker_failure")
        proc.stdin.close()
        code = proc.wait(timeout=3)
        exited = True
        if code != 0:
            raise ValueError("rea_worker_exit")
        journal.authorize(rid)
        if journal.get(rid)["stop_acknowledged"]:
            raise RuntimeError("rea_stop_requested")
        counts = {
            k: sum(row["kind"] == k for f in files for row in f["records"])
            for k in sorted({row["kind"] for f in files for row in f["records"]})
        }
        artifact = {
            "schema": "rea.upstream-javascript-worker-result.v1",
            "job_id": body["job_binding"]["job_id"],
            "target_manifest_hash": body["target_manifest_hash"],
            "runtime_binding_hash": body["runtime_binding_hash"],
            "worker_sha256": WORKER_SHA,
            "files": files,
            "coverage": {"files": len(files), "record_kinds": counts},
            "target_executed": False,
            "network": False,
        }
        raw = json.dumps(
            artifact, sort_keys=True, ensure_ascii=False, allow_nan=False
        ).encode()
        if len(raw) > 67108864:
            raise ValueError("rea_artifact_budget")
        with (scope / "result.json").open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        journal.finish(
            rid,
            {
                "artifact_sha256": sha(raw),
                "bytes": len(raw),
                "coverage": artifact["coverage"],
                "worker_sha256": WORKER_SHA,
            },
            exited=True,
        )
    except Exception as exc:
        failure = type(exc).__name__
    finally:
        if proc:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                proc.wait(timeout=3)
                exited = True
            except subprocess.TimeoutExpired:
                exited = False
            for stream in [proc.stdin, proc.stdout, proc.stderr]:
                if stream and not stream.closed:
                    stream.close()
        if selector:
            selector.close()
        if failure:
            journal.finish(rid, error=failure, exited=exited)
        with (scope / "worker-receipt.json").open("xb") as f:
            f.write(
                json.dumps(
                    {
                        "failure": failure,
                        "duration_seconds": time.monotonic() - start,
                        "owned_process_exited": exited,
                        "argv": argv,
                        "worker_sha256": WORKER_SHA,
                        "automatic_retry": False,
                    }
                ).encode()
            )
