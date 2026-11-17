"""Profile-owned lesson notes and finite, authenticated native retrieval.

Knowledge is untrusted data. This module grants no model write, path, tool or
policy authority. Root reviews provisioning bytes and exact CAS operation.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import re
import stat
import uuid

LESSON_ID = 'biggy-tools'
MAX_CONTENT = 12000
MAX_FILE = 24000


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r'[a-z][a-z0-9-]{0,63}', value) is not None


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _check_file(fd, limit):
    s = os.fstat(fd)
    if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid()
            or stat.S_IMODE(s.st_mode) & 0o077 or s.st_nlink != 1 or s.st_size > limit):
        raise ValueError('lesson_file_ownership_or_bound')


@contextmanager
def _directory(home, create=False):
    # home is server-derived from the authenticated profile, never model input.
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        home_stat = os.fstat(fd)
        if home_stat.st_uid != os.getuid() or stat.S_IMODE(home_stat.st_mode) & 0o022:
            raise ValueError('lesson_home_ownership')
        for name in ('memories', 'lessons'):
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            s = os.fstat(fd)
            if s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) & 0o022:
                raise ValueError('lesson_directory_ownership')
        yield fd
    finally:
        os.close(fd)


def _validate_note(note, lesson_id=LESSON_ID):
    if (not isinstance(note, dict) or set(note) != {'schema', 'lesson_id', 'revision', 'parent_revision', 'operation_id', 'content', 'provenance'}
            or not valid_id(lesson_id) or note['schema'] != 'biggy.profile_lesson.v1' or note['lesson_id'] != lesson_id
            or not isinstance(note['content'], str) or not 1 <= len(note['content'].encode()) <= MAX_CONTENT
            or any(ord(c) < 32 and c not in '\n\t' for c in note['content'])
            or not isinstance(note['parent_revision'], str)
            or (note['parent_revision'] != 'absent' and not re.fullmatch('[a-f0-9]{64}', note['parent_revision']))):
        raise ValueError('lesson_note_invalid')
    if str(uuid.UUID(note['operation_id'])) != note['operation_id']:
        raise ValueError('lesson_operation_invalid')
    p = note['provenance']
    if (not isinstance(p, dict) or set(p) != {'system', 'task_id', 'sources'}
            or p['system'] != 'Temporal' or not re.fullmatch(r'[A-Z0-9]+(?:-[A-Z0-9]+){1,15}', p['task_id'])
            or not isinstance(p['sources'], list) or not 1 <= len(p['sources']) <= 12):
        raise ValueError('lesson_provenance_invalid')
    for source in p['sources']:
        if (not isinstance(source, dict) or set(source) != {'identifier', 'sha256'}
                or not isinstance(source['identifier'], str) or not 1 <= len(source['identifier']) <= 300
                or not isinstance(source['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', source['sha256'])):
            raise ValueError('lesson_source_invalid')
    unsigned = {k: v for k, v in note.items() if k != 'revision'}
    if note['revision'] != digest(unsigned):
        raise ValueError('lesson_revision_mismatch')
    return note


def _read_at(fd, lesson_id=LESSON_ID):
    if not valid_id(lesson_id):
        raise ValueError("lesson_id_invalid")
    try:
        f = os.open(lesson_id + '.json', os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
        return None
    try:
        _check_file(f, MAX_FILE)
        data = os.read(f, MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError('lesson_file_bound')
        return _validate_note(json.loads(data), lesson_id)
    finally:
        os.close(f)


def read_note(home, lesson_id=LESSON_ID):
    try:
        with _directory(home) as fd:
            return _read_at(fd, lesson_id)
    except FileNotFoundError:
        return None


def provision_note(home, *, expected_revision, operation_id, content, provenance, lesson_id=LESSON_ID):
    """Coordinator-only CAS provisioning; not an HTTP or model tool.

    Caller must bind home to the current approved Biggy profile and supply the
    exact reviewed note bytes. A lost response is reconciled by read_note and
    operation_id; this function never invents a replacement operation.
    """
    if not valid_id(lesson_id):
        raise ValueError('lesson_id_invalid')
    note = {'schema': 'biggy.profile_lesson.v1', 'lesson_id': lesson_id,
            'parent_revision': expected_revision, 'operation_id': operation_id,
            'content': content, 'provenance': provenance}
    note['revision'] = digest(note)
    _validate_note(note, lesson_id)
    raw = canonical(note)
    if len(raw) > MAX_FILE:
        raise ValueError('lesson_file_bound')
    with _directory(home, create=True) as fd:
        lock = os.open('.' + lesson_id + '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            _check_file(lock, 0)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("lesson_update_busy") from exc
            prior = _read_at(fd, lesson_id)
            if prior is not None and prior['operation_id'] == operation_id:
                if prior != note:
                    raise ValueError('lesson_operation_conflict')
                return prior
            if (prior['revision'] if prior else 'absent') != expected_revision:
                raise ValueError('lesson_revision_conflict')
            tmp = '.lesson-' + uuid.uuid4().hex
            f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            try:
                with os.fdopen(f, 'wb') as out:
                    out.write(raw)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(tmp, lesson_id + '.json', src_dir_fd=fd, dst_dir_fd=fd)
                os.fsync(fd)
            finally:
                try:
                    os.unlink(tmp, dir_fd=fd)
                except FileNotFoundError:
                    pass
            if _read_at(fd, lesson_id) != note:
                raise ValueError('lesson_write_readback_unconfirmed')
            return note
        finally:
            os.close(lock)

