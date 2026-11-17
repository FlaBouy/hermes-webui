"""Explicit local shared audio journal preflight; never creates or migrates it.

The caller must perform this at controlled startup outside OWNER locks. A
successful check is a point-in-time filesystem observation, not authorization
to switch the running services or discard an existing audio obligation.
"""
from __future__ import annotations
import os, plistlib, re, stat, subprocess, sys
from contextlib import contextmanager
from pathlib import Path
from api.voice_managed_authority import AuthorityRefused, Journal, ManagedTurnAuthority


def _local_apfs(parent: Path) -> bool:
    if sys.platform != 'darwin':
        return False
    try:
        df = subprocess.run(['/bin/df', '-P', str(parent)], check=True,
                            capture_output=True, text=True, timeout=5)
        lines = df.stdout.splitlines()
        fields = lines[-1].split(None, 5) if len(lines) >= 2 else []
        if len(fields) != 6 or not fields[0].startswith('/dev/'):
            return False
        info = subprocess.run(['/usr/sbin/diskutil', 'info', '-plist', fields[5]],
                              check=True, capture_output=True, timeout=5)
        value = plistlib.loads(info.stdout)
        return (isinstance(value, dict) and value.get('FilesystemType') == 'apfs'
                and value.get('DeviceNode') == fields[0] and value.get('MountPoint') == fields[5])
    except (OSError, ValueError, subprocess.SubprocessError, plistlib.InvalidFileException):
        return False


def open_configured_shared_journal(path: str) -> Journal:
    """Open an explicitly configured, already-initialized schema-4 journal."""
    if not isinstance(path, str) or not path or not os.path.isabs(path):
        raise AuthorityRefused('shared_journal_configuration_required')
    candidate = Path(path)
    try:
        parent = candidate.parent
        before = parent.lstat()
        if (not stat.S_ISDIR(before.st_mode) or before.st_uid != os.getuid()
                or before.st_mode & 0o077 or parent.resolve(strict=True) != parent
                or not _local_apfs(parent)):
            raise AuthorityRefused('shared_journal_local_private_directory_required')
        after = parent.lstat()
        if (before.st_dev, before.st_ino, before.st_uid, before.st_mode) != (after.st_dev, after.st_ino, after.st_uid, after.st_mode):
            raise AuthorityRefused('shared_journal_directory_changed')
        journal = Journal(candidate, schema=4)
        with journal.transaction():
            journal.shared_turn()
            columns=journal._db().execute('PRAGMA table_info(audio_edge)').fetchall()
            if [row[1] for row in columns]!=['operation_id','boot_id','admitted_ns'] or columns[0][5]!=1:
                raise AuthorityRefused('shared_journal_schema_incompatible')
        return journal
    except (OSError, RuntimeError) as error:
        if isinstance(error, AuthorityRefused):
            raise
        raise AuthorityRefused('shared_journal_unavailable') from None


class UnavailableSharedJournal:
    """No voice admission or legacy per-profile fallback after startup failure."""
    schema = 4
    @contextmanager
    def transaction(self):
        raise AuthorityRefused('shared_journal_unavailable')
        yield  # pragma: no cover


def compose_shared_authority(owner, path: str) -> ManagedTurnAuthority:
    """Compose only an explicitly initialized shared store; never create one.

    A missing, incompatible or inaccessible store blocks shared voice safely;
    it is not silently replaced with a per-profile journal. Non-voice startup
    can continue so existing drafts and other UI remain available.
    """
    try:
        instance=getattr(owner,'shared_owner_instance',None)
        if (getattr(owner,'shared_owner_pid',None)!=os.getpid() or not isinstance(instance,str)
                or not re.fullmatch(r'[a-f0-9]{32}',instance)):
            raise AuthorityRefused('shared_owner_process_invalid')
        store=open_configured_shared_journal(path)
        owner._shared_audio_startup_state='ready'
    except Exception:
        store=UnavailableSharedJournal()
        owner._shared_audio_startup_state='unavailable'
    return ManagedTurnAuthority(owner,store)
