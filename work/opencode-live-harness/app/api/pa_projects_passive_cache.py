"""Bounded read of an explicitly qualified, authoritative projects.json.

No config/models imports, migration, provider calls, directory creation or writes.
Observation time means this local saved-state read, never project change time.
Milestones, private review sources and cross-profile records are not projected.
"""
import hashlib
import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path


def _gap(reason):
    return {'schema': 'projects-passive-cache-v1', 'observation_kind': 'source',
            'source_observed_at': None, 'revision': None, 'complete': False,
            'collection_success': False, 'rows': [], 'gaps': [reason]}


def read_projects_cache(path: Path, *, state_root: Path, profile_id: str,
                        qualified: bool, row_limit=100, max_bytes=1_048_576,
                        clock=None):
    """Caller must qualify actual PROJECTS_FILE/state root; no default guesses.

    Only explicit exact profile membership is admitted. Legacy missing-profile
    entries produce a coverage gap. Trusted filesystem assumption: ancestor
    path checks are not an OS-level defense against hostile directory swaps.
    """
    if qualified is not True:
        return _gap('projects_authority_unqualified')
    if (not isinstance(profile_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', profile_id)
            or type(row_limit) is not int or not 1 <= row_limit <= 200
            or type(max_bytes) is not int or not 100 <= max_bytes <= 4_194_304):
        return _gap('invalid_bounds_or_profile')
    try:
        if (not isinstance(path, Path) or not isinstance(state_root, Path)
                or not path.is_absolute() or not state_root.is_absolute()
                or '..' in path.parts or '..' in state_root.parts
                or path != state_root / 'projects.json'):
            return _gap('outside_qualified_projects_path')
        for item in (path, *path.parents):
            if stat.S_ISLNK(item.lstat().st_mode):
                return _gap('symlink_path')
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return _gap('not_regular_projects_file')
        if info.st_size > max_bytes:
            return _gap('projects_size_limit')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino):
                return _gap('projects_identity_changed')
            raw = stream.read(max_bytes + 1)
            ended = os.fstat(stream.fileno())
        after = path.stat()
        signature = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
        if signature(opened) != signature(ended) or signature(ended) != signature(after):
            return _gap('projects_changed_during_read')
        if len(raw) > max_bytes:
            return _gap('projects_size_limit')
        records = json.loads(raw)
        if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
            return _gap('invalid_projects_schema')
        rows, gaps, seen = [], set(), set()
        for record in records:
            if not isinstance(record.get('profile'), str) or not record['profile']:
                gaps.add('project_profile_unqualified')
                continue
            if record['profile'] != profile_id:
                continue
            ident, name = record.get('project_id'), record.get('name')
            if (not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', ident)
                    or not isinstance(name, str) or not name.strip() or len(name) > 240
                    or any(ord(c) < 32 for c in name)):
                gaps.add('invalid_selected_project_fields')
                continue
            if ident in seen:
                gaps.add('duplicate_project_identity')
                continue
            seen.add(ident)
            if len(rows) >= row_limit:
                gaps.add('project_row_limit')
                continue
            rows.append({'kind': 'fact', 'source_id': f'project:{profile_id}:{ident}', 'project_id':ident,'project_name':name.strip(),
                         'text': f'Saved project: {name.strip()}. Progress and milestones not qualified.'})
        rows.sort(key=lambda row: row['source_id'])
        observed = (clock or (lambda: datetime.now(timezone.utc)))()
        if not isinstance(observed, datetime) or observed.tzinfo is None or observed.utcoffset() is None:
            return _gap('invalid_observation_clock')
        revision = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        return {'schema': 'projects-passive-cache-v1', 'observation_kind': 'source',
                'source_observed_at': observed.astimezone(timezone.utc).isoformat(),
                'observation_scope': 'authoritative_local_saved_state_read_not_project_change',
                'revision': revision, 'complete': not gaps, 'collection_success': True,
                'rows': rows, 'gaps': sorted(gaps)}
    except FileNotFoundError:
        return _gap('projects_missing')
    except PermissionError:
        return _gap('projects_permission_denied')
    except (OSError, ValueError, UnicodeError):
        return _gap('projects_read_unavailable')
