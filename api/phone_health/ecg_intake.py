"""Qualified ECG exports from a named owner inbox. No private phone app access."""
import os
from pathlib import Path
import re
import shlex
import stat
from .ecg_store import ingest
from .local_monitor import LocalUnavailable, _adb, _private_dir, _private_file, _transport
from .store import Identity, MAX_BYTES, Refused

_DEVICE = "/sdcard/Download/BiggyHealth/ECG"
_FILE = re.compile(r"[A-Za-z0-9 _().+-]{1,160}\.csv", re.IGNORECASE)


def _local(root):
    inbox = root / "ecg-inbox-v1"
    if not inbox.exists():
        return
    _private_dir(inbox)
    for item in sorted(inbox.iterdir(), key=lambda path: path.name, reverse=True)[:30]:
        if _FILE.fullmatch(item.name):
            try:
                yield _private_file(item, MAX_BYTES)
            except (OSError, Refused):
                continue


def _paired(root, owner):
    from . import _decode
    try:
        config = _decode(_private_file(root / "paired-monitor-v1.json", 4096))
        from .selected_phone import allows
        if config.get("owner") != owner or not allows(root, owner, config.get("device")):
            return
        route, _ = _transport(config)
        names = _adb([*route, "shell", "find", _DEVICE, "-maxdepth", "1", "-type", "f"], bound=8192)
    except (FileNotFoundError, LocalUnavailable):
        return
    for line in names.decode("utf-8", "replace").splitlines()[:30]:
        name = line.removeprefix(_DEVICE + "/")
        if name == line or not _FILE.fullmatch(name):
            continue
        exact = _DEVICE + "/" + name
        try:
            yield _adb([*route, "exec-out", "cat", shlex.quote(exact)], timeout=8, bound=MAX_BYTES)
        except (LocalUnavailable, Refused):
            continue


def reconcile(root, owner, *, local_enabled, phone_enabled):
    identity = Identity(owner, None)
    identity.require()
    available = 0
    new = 0
    invalid = 0
    sources = []
    if local_enabled:
        sources.append(_local(root))
    if phone_enabled:
        sources.append(_paired(root, owner))
    for lane in sources:
        for raw in lane:
            try:
                result = ingest(root, identity, raw, qualified_export=True)
                available += 1
                new += not result["duplicate"]
            except (Refused, ValueError, OSError):
                invalid += 1
    return {"state": "available" if available else "export_required",
            "accepted_exports": available, "new_exports": new, "refused_exports": invalid}
