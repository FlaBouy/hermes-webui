"""Fixed private Monitor capture over the existing loopback ADB daemon."""
import base64
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import selectors
import socket
import sqlite3
import stat
import subprocess
import time
import uuid

from .store import Identity, MAX_BYTES, fields, reject, stamp, uid
from .samsung_store import MONITOR_BP_ORIGIN, SamsungStore

_PACKAGE = "local.biggy.companion"
_URI = "content://local.biggy.companion.monitor-local/v1/"
_TLS_NAME = re.compile(r"[A-Za-z0-9-]{1,100}\._adb-tls-connect\._tcp")
_HASH = re.compile(r"[a-f0-9]{64}")
_APK_PATH = re.compile(r"/data/app/[A-Za-z0-9_./=~-]{5,400}/base\.apk")
_CONFIG = "paired-monitor-v1.json"
_SIGN = "paired-monitor-sign.pem"
_WRAP = "paired-monitor-wrap.pem"
_MAX_ENVELOPE = MAX_BYTES + 256 + 12 + 16


class LocalUnavailable(Exception):
    """The local carrier or native read is temporarily unavailable."""


def digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _private_dir(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        reject("local_monitor_policy_rejected", 403)


def _private_file(path, bound):
    _private_dir(path.parent)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as fp:
        info = os.fstat(fp.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            reject("local_monitor_policy_rejected", 403)
        if not 0 < info.st_size <= bound:
            reject("local_monitor_policy_rejected", 403)
        return fp.read(bound + 1)


@dataclass(frozen=True)
class Admission:
    who: Identity
    epoch: str
    days: int


def current_admission(root, owner, now):
    """Metadata-only discovery under the authenticated canonical owner."""
    Identity(owner, None).require()
    selected = root.absolute() / "samsung-direct"
    path = selected / "samsung-health.sqlite3"
    if not path.exists():
        return None
    _private_dir(root)
    _private_dir(selected)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        reject("local_monitor_policy_rejected", 403)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT a.device,a.epoch,a.metrics,COALESCE(c.days,7) AS days
               FROM admission AS a
               LEFT JOIN coverage AS c ON c.owner=a.owner AND c.device=a.device
                   AND c.origin=a.origin AND c.metric='blood_pressure'
               WHERE a.owner=? AND a.origin=? AND a.active=1
                   AND (a.expires IS NULL OR a.expires>?)""",
            (owner, MONITOR_BP_ORIGIN, now.timestamp()),
        ).fetchall()
    from . import _decode
    from .selected_phone import allows
    rows = [row for row in rows if "blood_pressure" in _decode(row["metrics"])
            and allows(root, owner, row["device"])]
    if len(rows) != 1 or rows[0]["days"] not in (7, 30):
        return None
    row = rows[0]
    who = Identity(owner, row["device"])
    who.require(True)
    return Admission(who, uid(row["epoch"]), row["days"])


def _policy(root, admission):
    from . import _decode
    try:
        config = _decode(_private_file(root / _CONFIG, 4096))
    except FileNotFoundError:
        raise LocalUnavailable() from None
    fields(config, {"schema", "owner", "device", "epoch", "days", "serial_sha256",
                    "tls_transport_sha256", "apk_sha256"})
    # No adb pairing for the current phone/admission (S26 has none; Rick: no adb in daily use) -> companion route.
    if config.get("device") != admission.who.device or config.get("epoch") != admission.epoch or config.get("days") != admission.days:
        raise LocalUnavailable()
    if (config["schema"] != "biggy.paired-monitor.v1" or
            config["owner"] != admission.who.owner or config["device"] != admission.who.device or
            config["epoch"] != admission.epoch or config["days"] != admission.days or
            any(not isinstance(config[key], str) or not _HASH.fullmatch(config[key])
                for key in ("serial_sha256", "tls_transport_sha256", "apk_sha256"))):
        reject("local_monitor_binding_changed", 403)
    return config


def _adb(args, *, timeout=8, bound=16_384):
    """Never read unbounded subprocess output or expose command/payload errors."""
    from api.pa_phone_device import adb_path
    binary = adb_path()
    if not binary:
        raise LocalUnavailable()
    env = {**os.environ, "ADB_LIBUSB": "1"}
    for key in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT", "ANDROID_SERIAL"):
        env.pop(key, None)
    try:
        with socket.create_connection(("127.0.0.1", 5037), timeout=1):
            pass
        with subprocess.Popen([binary, "-H", "127.0.0.1", "-P", "5037", *args],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env) as proc:
            limit = time.monotonic() + timeout
            try:
                output = bytearray()
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = limit - time.monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            raise LocalUnavailable()
                        block = os.read(proc.stdout.fileno(), min(65536, bound + 1 - len(output)))
                        if not block:
                            break
                        output.extend(block)
                        if len(output) > bound:
                            reject("local_monitor_response_bound")
                if proc.wait(timeout=max(0.01, limit - time.monotonic())) != 0:
                    raise LocalUnavailable()
                return bytes(output)
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, subprocess.TimeoutExpired):
        raise LocalUnavailable() from None


def _transport(config):
    # Reuse an already authorized live handle. No connect/pair/scan/server restart.
    live = _adb(["devices", "-l"]).decode("ascii", "replace").splitlines()[1:]
    candidates = []
    for line in live:
        cols = line.split()
        if len(cols) < 3 or cols[1] != "device":
            continue
        name = cols[0]
        tls = bool(_TLS_NAME.fullmatch(name)) and digest(name) == config["tls_transport_sha256"]
        usb = (bool(re.fullmatch(r"[A-Za-z0-9]{6,50}", name)) and
               digest(name) == config["serial_sha256"] and
               any(re.fullmatch(r"usb:[0-9A-Za-z._-]+", field) for field in cols[2:]))
        handle = next((field[13:] for field in cols[2:] if re.fullmatch(r"transport_id:[0-9]{1,10}", field)), None)
        if handle and (tls or usb):
            candidates.append((not tls, handle))
    for usb, handle in sorted(candidates):
        route = ["-t", handle]
        try:
            serial = _adb([*route, "shell", "getprop", "ro.serialno"]).decode("ascii").strip()
            if not re.fullmatch(r"[A-Za-z0-9]{6,50}", serial) or digest(serial) != config["serial_sha256"]:
                continue
            pkg = _adb([*route, "shell", "pm", "path", _PACKAGE]).decode("ascii").strip()
            path = pkg.removeprefix("package:")
            if path == pkg or not _APK_PATH.fullmatch(path) or ".." in Path(path).parts:
                reject("local_monitor_package_rejected", 403)
            proof = _adb([*route, "shell", "sha256sum", path], timeout=12).decode("ascii").split()
            if proof != [config["apk_sha256"], path]:
                reject("local_monitor_package_rejected", 403)
            return route, "paired_usb" if usb else "paired_adb_tls"
        except (LocalUnavailable, UnicodeError):
            continue
    raise LocalUnavailable()


def _keys(root):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    try:
        sign = load_pem_private_key(_private_file(root / _SIGN, 4096), password=None)
        wrap = load_pem_private_key(_private_file(root / _WRAP, 4096), password=None)
    except (FileNotFoundError, ValueError, TypeError):
        reject("local_monitor_keys_rejected", 403)
    if (not isinstance(sign, ec.EllipticCurvePrivateKey) or sign.curve.name != "secp256r1" or
            not isinstance(wrap, rsa.RSAPrivateKey) or wrap.key_size != 2048):
        reject("local_monitor_keys_rejected", 403)
    return sign, wrap


def _urlpart(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _challenge(config, action, nonce, issued):
    binding = digest("|".join(config[k] for k in ("owner", "device", "epoch", "serial_sha256")))
    return "|".join(("monitor-local-v1", action, binding, digest(config["epoch"]), str(config["days"]),
                     str(issued), str(issued + 80_000), nonce)).encode("ascii")


def _unwrap(envelope, challenge, nonce, wrap):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from . import _decode
    if not 284 < len(envelope) <= _MAX_ENVELOPE:
        reject("local_monitor_envelope_rejected", 403)
    try:
        alg = hashes.SHA256()
        key = wrap.decrypt(envelope[:256], padding.OAEP(mgf=padding.MGF1(alg), algorithm=alg, label=None))
        if len(key) != 32:
            reject("local_monitor_envelope_rejected", 403)
        response = _decode(AESGCM(key).decrypt(envelope[256:268], envelope[268:], challenge))
    except (ValueError, InvalidTag):
        reject("local_monitor_envelope_rejected", 403)
    if not isinstance(response, dict) or response.get("nonce") != nonce:
        reject("local_monitor_receipt_rejected", 403)
    return response


def exchange(policy, config, request_id, action):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    if str(uuid.UUID(request_id, version=4)) != request_id:
        reject("local_monitor_receipt_rejected")
    if action not in {"bind", "read", "bind_hc", "read_hc", "bind_cuff", "read_cuff"}:
        reject("local_monitor_operation_rejected")
    route, carrier = _transport(config)
    sign, wrap = _keys(policy)
    issued = time.time_ns() // 1_000_000
    challenge = _challenge(config, action, request_id, issued)
    signature = sign.sign(challenge, ec.ECDSA(hashes.SHA256()))
    uri = _URI + _urlpart(challenge) + "/" + _urlpart(signature)
    envelope = _adb([*route, "exec-out", "content", "read", "--uri", uri],
                    timeout=50, bound=_MAX_ENVELOPE)
    if envelope.startswith((b"Error", b"Exception", b"SecurityException")) or not envelope:
        raise LocalUnavailable()
    result = _unwrap(envelope, challenge, request_id, wrap)
    if time.time_ns() // 1_000_000 > issued + 80_000:
        reject("local_monitor_receipt_expired", 403)
    return result, carrier, issued


def dispatch(root, admission, request_id, *, bind=False, policy_root=None):
    """Bind only on an exact private deployment call. Browser requests can only read."""
    if policy_root is not None and not bind:
        reject("local_monitor_binding_changed", 403)
    policy = policy_root if policy_root is not None else root
    from .selected_phone import allows
    if not allows(root, admission.who.owner, admission.who.device):
        reject("selected_phone_enrollment_pending", 409)
    config = _policy(policy, admission)
    result, carrier, issued = exchange(policy, config, request_id, "bind" if bind else "read")
    checked = datetime.now(timezone.utc)
    if (time.time_ns() // 1_000_000 > issued + 80_000 or
            current_admission(root, admission.who.owner, checked) != admission):
        reject("local_monitor_binding_changed", 403)
    if bind:
        fields(result, {"nonce", "state"})
        if result["state"] != "local_bound":
            raise LocalUnavailable()
        return {"transport": carrier, "state": "bound"}
    if result.get("state") in {"local_monitor_busy", "local_monitor_unavailable",
                                "local_read_unavailable", "local_deadline"}:
        fields(result, {"nonce", "state"})
        raise LocalUnavailable()
    fields(result, {"nonce", "state", "export"})
    export = result["export"]
    if (result["state"] != "read_complete" or not isinstance(export, dict) or
            export.get("window_days") != admission.days or
            stamp(export.get("end")) != datetime.fromtimestamp(issued / 1000, timezone.utc)):
        reject("local_monitor_snapshot_rejected", 403)
    store = SamsungStore(root / "samsung-direct")
    try:
        accepted = store.ingest(admission.who, {"batch_id": request_id, "admission_epoch": admission.epoch,
                                                "export": export, "retain_unseen": True}, checked)
    finally:
        store.close()
    return {"transport": carrier, "state": "accepted", "sample_count": accepted["sample_count"]}
