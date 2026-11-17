"""Directory-descriptor-bound adapter for the EXISTING conversation journal.

No import/construction IO, bootstrap, root discovery, permission changes or
authority. The caller qualifies the server profile; this adapter pins every
directory/link/lock/leaf and never reopens an absolute writer path. A change
after replacement is uncertain, never rolled back over a foreign file.
"""

from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import stat
import uuid

MAX_JOURNAL_BYTES = 64 * 1024 * 1024


def directory_identity(st):
    return st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid


def file_identity(st):
    return directory_identity(st) + (
        st.st_nlink,
        st.st_size,
        st.st_mtime_ns,
        st.st_ctime_ns,
    )


def regular(st):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.geteuid():
        raise PermissionError("shelf_journal_file_identity")


class BoundJournal:
    """One locked descriptor lease. Every name is relative to a held parent FD."""

    def __init__(
        self, root, *, qualify_current_home, expected_chain=None, expected_lock=None, observer=None
    ):
        self.observer = observer
        self.root = Path(root)
        self.qualify = qualify_current_home
        self.expected_chain = expected_chain
        self.expected_lock = expected_lock
        self.stack = ExitStack()
        self.chain = []
        self.lock_fd = None
        self.leaf_fd = None
        self.leaf_name = "conversation.json"
        self.row_store = False

    def _own(self, fd):
        self.stack.callback(os.close, fd)
        return fd

    def __enter__(self):
        try:
            self.qualify()
            parts = self.root.parts
            if (
                not self.root.is_absolute()
                or ".." in parts
                or "." in parts
                or len(parts) > 64
            ):
                raise ValueError("shelf_journal_root_components")
            current = self._own(
                os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            )
            self.base_fd = current
            self.base_identity = directory_identity(os.fstat(current))
            for name in parts[1:]:
                before = os.stat(name, dir_fd=current, follow_symlinks=False)
                if not stat.S_ISDIR(before.st_mode):
                    raise PermissionError("shelf_journal_parent_not_directory")
                child = self._own(
                    os.open(
                        name,
                        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                        dir_fd=current,
                    )
                )
                identity = directory_identity(os.fstat(child))
                if identity != directory_identity(before):
                    raise PermissionError("shelf_journal_parent_changed")
                self.chain.append((current, name, child, identity))
                current = child
            self.directory_fd = current
            self.chain_identity = (self.base_identity,) + tuple(
                row[3] for row in self.chain
            )
            if (
                self.expected_chain is not None
                and self.chain_identity != self.expected_chain
            ):
                raise PermissionError("shelf_journal_registered_chain_changed")
            self.guard()
            before = os.stat("conversation.lock", dir_fd=current, follow_symlinks=False)
            regular(before)
            self.lock_fd = self._own(
                os.open("conversation.lock", os.O_RDWR | os.O_NOFOLLOW, dir_fd=current)
            )
            regular(os.fstat(self.lock_fd))
            self.lock_identity = directory_identity(before) + (before.st_nlink,)
            if self._lock_identity() != self.lock_identity or (
                self.expected_lock is not None
                and self.lock_identity != self.expected_lock
            ):
                raise PermissionError("shelf_journal_lock_changed")
            self._observe('lock_wait')
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX)
            self._observe('lock_acquired')
            self.guard()
            return self
        except BaseException:
            self.stack.close()
            raise

    def _observe(self, value):
        if self.observer is not None:
            try:self.observer.stage(value)
            except Exception:pass

    def __exit__(self, *args):
        return self.stack.__exit__(*args)

    def _lock_identity(self):
        st = os.fstat(self.lock_fd)
        regular(st)
        return directory_identity(st) + (st.st_nlink,)

    def guard(self):
        self.qualify()
        if directory_identity(os.fstat(self.base_fd)) != self.base_identity:
            raise PermissionError("shelf_journal_anchor_changed")
        for parent, name, child, identity in self.chain:
            named = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if (
                not stat.S_ISDIR(named.st_mode)
                or directory_identity(named) != identity
                or directory_identity(os.fstat(child)) != identity
            ):
                raise PermissionError("shelf_journal_parent_changed")
        if self.lock_fd is not None:
            named = os.stat(
                "conversation.lock", dir_fd=self.directory_fd, follow_symlinks=False
            )
            regular(named)
            if (
                directory_identity(named) + (named.st_nlink,) != self.lock_identity
                or self._lock_identity() != self.lock_identity
            ):
                raise PermissionError("shelf_journal_lock_changed")

    def _guard_original_leaf(self):
        self.guard()
        if self.row_store:
            from api.original_directory_row_recovery import _format_guard
            _format_guard(self)
        named = os.stat(
            self.leaf_name, dir_fd=self.directory_fd, follow_symlinks=False
        )
        regular(named)
        if (
            file_identity(named) != self.original_leaf
            or file_identity(os.fstat(self.leaf_fd)) != self.original_leaf
        ):
            raise PermissionError("shelf_journal_leaf_changed")

    def _read_bytes(self):
        self.guard()
        before = os.stat(
            self.leaf_name, dir_fd=self.directory_fd, follow_symlinks=False
        )
        regular(before)
        if not 0 <= before.st_size <= MAX_JOURNAL_BYTES:
            raise ValueError("shelf_journal_size_bound")
        self.leaf_fd = self._own(
            os.open(
                self.leaf_name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=self.directory_fd,
            )
        )
        if file_identity(os.fstat(self.leaf_fd)) != file_identity(before):
            raise PermissionError("shelf_journal_leaf_changed")
        self.original_leaf = file_identity(before)
        chunks = []
        remaining = MAX_JOURNAL_BYTES + 1
        while remaining:
            chunk = os.read(self.leaf_fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) > MAX_JOURNAL_BYTES:
            raise ValueError("shelf_journal_size_bound")
        self._guard_original_leaf()

        return raw

    def read_json(self):
        before=os.stat("conversation.json",dir_fd=self.directory_fd,follow_symlinks=False)
        if stat.S_ISDIR(before.st_mode):
            from api.original_directory_row_recovery import read_bound
            self.row_store=True
            self.leaf_name="conversation.sqlite3"
            return read_bound(self)
        return self._read_legacy_json()

    def _read_legacy_json(self):
        raw=self._read_bytes()
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("shelf_journal_duplicate_key")
                result[key] = value
            return result

        def no_constant(_):
            raise ValueError("shelf_journal_nonfinite")

        try:
            return json.loads(
                raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=no_constant
            )
        except (ValueError, UnicodeError):
            raise ValueError("shelf_journal_json") from None

    def revalidate_read(self):
        self._guard_original_leaf()

    def revalidate_committed(self):
        self.guard()
        if self.row_store:
            from api.original_directory_row_recovery import _format_guard
            _format_guard(self)
        if (
            file_identity(
                os.stat(
                    self.leaf_name, dir_fd=self.directory_fd, follow_symlinks=False
                )
            )
            != self.committed_leaf
        ):
            raise PermissionError("shelf_journal_postcommit_changed")

    def replace_json(self, store):
        if self.row_store:
            from api.original_directory_row_recovery import replace_bound
            return replace_bound(self,store)
        raw=json.dumps(store,ensure_ascii=False,allow_nan=False).encode("utf-8")
        return self._replace_bytes(raw)

    def _replace_bytes(self,raw):
        if len(raw) > MAX_JOURNAL_BYTES:
            raise ValueError("shelf_journal_size_bound")
        self._guard_original_leaf()
        temp = ".conversation.shelf-" + uuid.uuid4().hex + ".tmp"
        fd = None
        created = None
        renamed = False
        try:
            fd = os.open(
                temp,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=self.directory_fd,
            )
            created = directory_identity(os.fstat(fd))
            regular(os.fstat(fd))
            offset = 0
            while offset < len(raw):
                count = os.write(fd, raw[offset:])
                if count <= 0:
                    raise OSError("shelf_journal_short_write")
                offset += count
            os.fsync(fd)
            regular(os.fstat(fd))
            ready = file_identity(os.fstat(fd))
            self._guard_original_leaf()
            if (
                file_identity(
                    os.stat(temp, dir_fd=self.directory_fd, follow_symlinks=False)
                )
                != ready
            ):
                raise PermissionError("shelf_journal_temp_changed")
            os.replace(
                temp,
                self.leaf_name,
                src_dir_fd=self.directory_fd,
                dst_dir_fd=self.directory_fd,
            )
            renamed = True
            self.guard()
            installed = file_identity(os.fstat(fd))
            if installed[:-1] != ready[:-1]:
                raise PermissionError("shelf_journal_postcommit_changed")
            os.lseek(fd, 0, os.SEEK_SET)
            committed = []
            remaining = len(raw) + 1
            while remaining:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                committed.append(chunk)
                remaining -= len(chunk)
            if (
                b"".join(committed) != raw
                or file_identity(
                    os.stat(
                        self.leaf_name,
                        dir_fd=self.directory_fd,
                        follow_symlinks=False,
                    )
                )
                != installed
                or file_identity(os.fstat(fd)) != installed
            ):
                raise PermissionError("shelf_journal_postcommit_changed")
            os.fsync(self.directory_fd)
            self.guard()
            # Last name check before returning any saved result or RPC grant.
            if (
                file_identity(
                    os.stat(
                        self.leaf_name,
                        dir_fd=self.directory_fd,
                        follow_symlinks=False,
                    )
                )
                != installed
            ):
                raise PermissionError("shelf_journal_postcommit_changed")
            self.committed_leaf = installed
        finally:
            if fd is not None:
                os.close(fd)
            if created is not None and not renamed:
                try:
                    current = os.stat(
                        temp, dir_fd=self.directory_fd, follow_symlinks=False
                    )
                    if directory_identity(current) == created:
                        os.unlink(temp, dir_fd=self.directory_fd)
                except FileNotFoundError:
                    pass
