"""REA workspace beneath existing authenticated/CSRF-protected Biggy routes."""
import hashlib
import json
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs
from api.biggy_rea_workspace import Workspace, digest
from api.biggy_rea_workspace_core import authorize_workspace

PREFIX = '/api/biggy/rea/workspace/'
_MANAGERS, _LOCK = {}, threading.RLock()


def handle_http(handler, parsed, method, body, *, get_session, visible, respond):
    if not parsed.path.startswith(PREFIX):
        return False
    try:
        name = parsed.path[len(PREFIX):]
        allowed = {'GET': {'catalog', 'targets', 'history', 'result', 'members'},
                   'POST': {'import', 'execute', 'cancel', 'close-session'}}
        if name not in allowed.get(method, set()):
            raise ValueError('Unknown REA workspace action.')
        if method == 'GET':
            query = parse_qs(parsed.query)
            if any(len(values) != 1 for values in query.values()):
                raise ValueError('Duplicate request fields.')
            data = {key: values[0] for key, values in query.items()}
        else:
            data = body
        if not isinstance(data, dict):
            raise ValueError('Invalid workspace request.')
        sid = data.get('session_id')
        session = get_session(sid)
        if session.profile != 'biggy' or not visible(session.profile, handler) or getattr(session, 'read_only', False):
            raise PermissionError('Select a writable Biggy conversation.')
        from api.profiles import get_active_hermes_home, get_hermes_home_for_profile
        from api.config import STATE_DIR
        from api.auth import ensure_trusted_auth_session, trusted_session_allows_active_profile
        from api.local_trust import local_access_view
        home = Path(get_hermes_home_for_profile('biggy'))
        if home != Path(get_active_hermes_home()) or Path(STATE_DIR) != home / 'webui-state':
            raise PermissionError('Biggy profile changed.')
        info = ensure_trusted_auth_session(handler)
        local = local_access_view(handler)
        scope_hash = hashlib.sha256(('biggy:' + sid).encode()).hexdigest()
        if info and trusted_session_allows_active_profile(info) and float(info.get('expiry', 0)) > time.time():
            actor = digest({'server_session': info.get('token'), 'profile': 'biggy'})
            auth_type, expiry = 'biggy_session', int(info['expiry'])
        elif local.get('local_access') is True:
            actor = digest({'server_local_actor': local.get('user'), 'profile': 'biggy'})
            auth_type, expiry = 'trusted_local', int(time.time()) + 600
        else:
            raise PermissionError('Existing Biggy authentication is required.')
        owner = {'actor_hash': actor, 'qualified': True, 'auth_type': auth_type,
                 'scope_hash': scope_hash, 'expires_at': expiry}
        with _LOCK:
            manager = _MANAGERS.get(str(STATE_DIR))
            if manager is None:
                # This server-owned file contains reviewed provider paths/readiness,
                # never a browser-supplied command or inherited environment dump.
                config_path = Path(STATE_DIR) / 'rea-workspace-settings.json'
                config = json.loads(config_path.read_text()) if config_path.is_file() else {}
                manager = Workspace(Path(STATE_DIR) / 'rea-workspace',
                    package=config.get('runtime_package', '/Users/rick/Library/Application Support/Biggy/REA/runtime/6.5.0'),
                    node=config.get('runtime_node', '/Users/rick/.hermes/node/bin/node'),
                    bridge=Path(__file__).parent.parent / 'tools/mcp_bridge.mjs',
                    catalog=Path(__file__).with_name('rea_catalog.json'), authorize=authorize_workspace,
                    provider_environment=config.get('provider_environment'), readiness=config.get('readiness'),
                    provider_artifacts=config.get('provider_artifacts'), provider_inventory=config.get('provider_inventory'))
                _MANAGERS[str(STATE_DIR)] = manager
        fields = {'catalog': {'session_id'}, 'targets': {'session_id'}, 'history': {'session_id'},
            'result': {'session_id', 'request_id'}, 'members': {'session_id', 'target_id'}, 'import': {'session_id', 'path'},
            'execute': {'session_id', 'request_id', 'operation', 'arguments', 'target_id', 'effects_confirmed'},
            'cancel': {'session_id', 'request_id'}, 'close-session': {'session_id'}}
        if set(data) != fields[name] and not (name == 'history' and set(data) == {'session_id', 'cursor'}) and not (name == 'members' and {'session_id', 'target_id'} <= set(data) <= {'session_id', 'target_id', 'cursor', 'query'}):
            raise ValueError('Unexpected workspace request fields.')
        if name == 'catalog':
            result = manager.catalog_view(sid=sid, actor=actor)
        elif name == 'targets':
            result = {'targets': manager.targets(sid=sid, actor=actor)}
        elif name == 'members':
            result = manager.members_page(sid=sid, actor=actor, target_id=data['target_id'], cursor=data.get('cursor'), query=data.get('query', ''))
        elif name == 'history':
            result = manager.history_page(sid=sid, actor=actor, cursor=data.get('cursor'))
        elif name == 'result':
            result = manager.public(manager.owned(data['request_id'], sid, actor))
        elif name == 'import':
            result = manager.import_target(sid=sid, actor=actor, path=data['path'])
        elif name == 'execute':
            if getattr(session, 'is_streaming', False) or getattr(session, 'active_stream_id', None):
                raise ValueError('Finish the conversation reply before starting analysis.')
            result = manager.start(sid=sid, actor=actor, owner=owner,
                **{key: data[key] for key in fields[name] - {'session_id'}})
        elif name == 'cancel':
            result = manager.cancel(sid=sid, actor=actor, request_id=data['request_id'])
        else:
            result = manager.close_session(sid=sid, actor=actor)
        return respond(handler, result)
    except PermissionError:
        return respond(handler, {'error': 'Current Biggy authentication and writable conversation are required.', 'execution_started': False}, status=403)
    except (KeyError, ValueError, FileNotFoundError) as exc:
        return respond(handler, {'error': str(exc)[:500], 'automatic_retry': False}, status=409)
    except Exception:
        return respond(handler, {'error': 'REA workspace is unavailable. Nothing was automatically retried.', 'automatic_retry': False}, status=503)
