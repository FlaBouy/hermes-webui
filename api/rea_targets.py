"""Server-owned target selection. No caller path, symlink traversal or target execution."""

from pathlib import Path
import os, stat
from api.rea_action_contract import digest, clock

TARGETS = {
    "original-v8-viewer": {
        "label": "Original Jarvis V8 viewer JavaScript",
        "root": Path(
            "/Users/rick/Mounts/Z/DATA/Build Docs/Javis v8/brain-jarvis-skill-v8-mac/brain-jarvis/viewer"
        ),
    }
}


def list_targets():
    return [{"target_id": k, "label": v["label"]} for k, v in TARGETS.items()]


def read_bound_file(path, root, limit=1048576):
    """Descriptor-anchored snapshot; never resolve an outside alias into scope."""
    p, root = Path(path), Path(root)
    if type(limit) is not int or not 0 < limit <= 67108864:
        raise ValueError("rea_file_limit")
    if (
        not p.is_absolute()
        or not root.is_absolute()
        or ".." in p.parts
        or ".." in root.parts
    ):
        raise ValueError("rea_target_scope")
    try:
        relative = p.relative_to(root)
    except ValueError:
        raise ValueError("rea_target_scope") from None
    if not relative.parts or len(root.parts) + len(relative.parts) > 128:
        raise ValueError("rea_target_path_depth")
    if root.resolve(strict=True) != root or p.resolve(strict=True) != p:
        raise ValueError("rea_target_alias")
    fds = []
    try:
        # Start at / and open EVERY component with NOFOLLOW. A raced ancestor
        # alias cannot redirect a later pathname open outside the approved root.
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        anchor = os.open("/", directory_flags)
        fds.append(anchor)
        for component in root.parts[1:]:
            anchor = os.open(component, directory_flags, dir_fd=anchor)
            fds.append(anchor)
        root_identity = os.fstat(anchor)
        for component in relative.parts[:-1]:
            anchor = os.open(component, directory_flags, dir_fd=anchor)
            fds.append(anchor)
        leaf = relative.parts[-1]
        before = os.stat(leaf, dir_fd=anchor, follow_symlinks=False)
        fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=anchor)
        fds.append(fd)
        first = os.fstat(fd)
        identity = lambda value: (
            value.st_dev,
            value.st_ino,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
            value.st_mode,
        )
        if (
            not stat.S_ISREG(first.st_mode)
            or identity(first) != identity(before)
            or first.st_size > limit
        ):
            raise ValueError("rea_target_identity")
        chunks, remaining = [], limit + 1
        while remaining:
            part = os.read(fd, min(remaining, 1048576))
            if not part:
                break
            chunks.append(part)
            remaining -= len(part)
        raw = b"".join(chunks)
        after = os.fstat(fd)
        current = os.stat(leaf, dir_fd=anchor, follow_symlinks=False)
        current_root = root.lstat()
        if (
            len(raw) != first.st_size
            or len(raw) > limit
            or identity(first) != identity(after)
            or identity(after) != identity(current)
            or (current_root.st_dev, current_root.st_ino)
            != (root_identity.st_dev, root_identity.st_ino)
            or root.resolve(strict=True) != root
            or p.resolve(strict=True) != p
            or identity(p.stat(follow_symlinks=False)) != identity(after)
        ):
            raise ValueError("rea_target_changed")
        return raw
    finally:
        for fd in reversed(fds):
            os.close(fd)


def capture_manifest(target_id, *, profile, sid, targets=None):
    from hashlib import sha256

    if profile != "biggy":
        raise ValueError("rea_target_profile")
    allowed = TARGETS if targets is None else targets
    if target_id not in allowed:
        raise ValueError("rea_target_not_approved")
    root = allowed[target_id]["root"]
    resolved = root.resolve(strict=True)
    if root != resolved:
        raise ValueError("rea_target_root_alias")
    files = []
    total = 0
    entries = sorted(root.rglob("*"))
    if len(entries) > 4096 or any(p.is_symlink() for p in entries):
        raise ValueError("rea_target_tree_limit_or_symlink")
    for p in (p for p in entries if p.is_file() and p.suffix == ".js"):
        if any(q.is_symlink() for q in [p, *p.parents] if q.is_relative_to(root)):
            raise ValueError("rea_target_symlink")
        raw = read_bound_file(p, root)
        total += len(raw)
        if len(files) >= 128 or total > 8388608:
            raise ValueError("rea_target_budget")
        files.append(
            {
                "relative_path": str(p.relative_to(root)),
                "sha256": sha256(raw).hexdigest(),
                "bytes": len(raw),
                "kind": "javascript",
            }
        )
    if not files:
        raise ValueError("rea_target_no_javascript")
    return {
        "schema": "biggy.rea.target-manifest.v1",
        "profile": profile,
        "session_id": sid,
        "target_id": target_id,
        "root": str(root),
        "files": files,
        "manifest_revision": digest(files),
        "captured_at": clock(),
    }
