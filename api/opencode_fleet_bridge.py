"""Read-only OpenCode access to Biggy's existing Office Planner store."""
import re
import logging
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone


def office_planner_snapshot(native_session_id):
    from api import config
    from api.models import get_session
    from api.opencode_transport import OpenCodeProcess
    from api.office_planner import store
    if not isinstance(native_session_id, str) or not re.fullmatch(r'ses_[A-Za-z0-9]+', native_session_id):
        raise PermissionError('invalid native session identity')
    with config.STREAMS_LOCK:
        matches = [(stream_id, agent.session_id) for stream_id, agent in config.AGENT_INSTANCES.items()
                   if isinstance(agent, OpenCodeProcess) and agent.native_session_id == native_session_id]
    if len(matches) != 1:
        logging.getLogger(__name__).warning('Office Planner binding found %d matching native agents', len(matches))
        raise PermissionError('active Biggy OpenCode conversation required')
    stream_id, gui_id = matches[0]
    with config._get_session_agent_lock(gui_id):
        session = get_session(gui_id)
        if session.profile != 'biggy' or session.agent_runtime != 'opencode' or session.active_stream_id != stream_id:
            logging.getLogger(__name__).warning('Office Planner binding mismatch: profile=%s runtime=%s stream_current=%s', session.profile, session.agent_runtime, session.active_stream_id == stream_id)
            raise PermissionError('active Biggy OpenCode conversation required')
        path = store().path
        # The standard snapshot initializes missing stores; this tool must not.
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)) as db:
            db.execute('PRAGMA query_only=ON')
            tasks = [json.loads(row[0]) for row in db.execute('SELECT payload FROM tasks ORDER BY id')]
    return {'schema': 'biggy.opencode.office-planner.v1', 'source': 'office_planner',
            'gui_session_id': gui_id, 'native_session_id': native_session_id,
            'observed_at': datetime.now(timezone.utc).isoformat(), 'task_count': len(tasks), 'tasks': tasks}
