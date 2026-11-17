"""Staged server-owned per-page conversation selection; never auto-installed.

This object grants no input, model, output or Core authority. HTTP wiring must
authenticate and CSRF-check every mutation, and the browser must invalidate
before changing the selected conversation or profile. A page capability is
returned once and is never written to URLs, logs, persistent storage or rows.
"""
import hashlib
import hmac
import math
import re
import secrets
import threading
import time


class SelectionRefused(ValueError):
    pass


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value) is not None


def _hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


class SelectionActor:
    """Capture the existing authenticated cookie without retaining a handler."""
    def __init__(self, handler, session, *, visible, clock=time.time):
        from api import auth
        profile = getattr(session, 'profile', None)
        if profile not in {'biggy', 'smedley'} or getattr(session, 'read_only', False) or not visible(profile, handler):
            raise SelectionRefused('selection_profile_unavailable')
        cookie = auth.parse_cookie(handler)
        initial = auth.get_session_info(cookie) if cookie else None
        if not isinstance(initial, dict) or initial.get('auth_type') == 'trusted':
            raise SelectionRefused('selection_auth_unavailable')
        info = auth.ensure_trusted_auth_session(handler)
        if (not isinstance(info, dict) or info.get('token') != initial.get('token')
                or not auth.trusted_session_allows_active_profile(info)):
            raise SelectionRefused('selection_auth_unavailable')
        token, expiry = info.get('token'), info.get('expiry')
        if not isinstance(token, str) or type(expiry) not in (int, float) or not math.isfinite(expiry) or expiry <= clock():
            raise SelectionRefused('selection_auth_expired')
        bound = info.get('bound_profile')
        if bound not in (None, '', profile):
            raise SelectionRefused('selection_profile_unavailable')
        self._cookie, self._fingerprint, self._expiry = cookie, _hash(token), expiry
        self._auth_type, self._bound, self.profile, self.clock = info.get('auth_type'), bound, profile, clock

    def current(self):
        from api.voice_rea_auth_fast import current_info
        info = current_info(self._cookie)
        if not isinstance(info, dict):
            return None
        token, expiry = info.get('token'), info.get('expiry')
        return bool(isinstance(token, str) and type(expiry) in (int, float) and math.isfinite(expiry)
                    and min(expiry, self._expiry) > self.clock()
                    and info.get('auth_type') == self._auth_type
                    and info.get('bound_profile') == self._bound
                    and hmac.compare_digest(_hash(token), self._fingerprint))

    def same_actor(self, other):
        return (isinstance(other, SelectionActor) and self.profile == other.profile
                and self._auth_type == other._auth_type and self._bound == other._bound
                and hmac.compare_digest(self._fingerprint, other._fingerprint))

    def close(self):
        self._cookie = None


class SelectionRegistry:
    """OWNER-ordered mutation, nonblocking exact read, bounded memory."""
    def __init__(self, owner, *, session_current_fast, clock=time.monotonic, capacity=128, lease_seconds=120):
        if not callable(session_current_fast) or not callable(clock) or not isinstance(capacity, int) or capacity < 1 or type(lease_seconds) not in (int,float) or not 5<=lease_seconds<=120:
            raise SelectionRefused('selection_configuration_unavailable')
        self.owner, self.current_session, self.clock, self.capacity, self.lease_seconds = owner, session_current_fast, clock, capacity, lease_seconds
        self.lock = threading.Lock()
        self.stop_lock = threading.Lock()
        self.rows = {}
        self.request_owners = {}
        self.retired = {}
        self.ready = False
        self.authority = None
        self.monitor = None

    def install(self):
        """Explicit composition only; never creates a service or persistent file."""
        with self.owner.lock:
            if getattr(self.owner, 'native_selection_registry', None) is not None:
                raise SelectionRefused('selection_already_installed')
            self.owner.native_selection_registry = self
        return self

    def activate_if_clear(self):
        """Only startup recovery may enable new selections after a journal check."""
        authority=getattr(self.owner,'managed_audio',None)
        if authority is None:raise SelectionRefused('selection_audio_unavailable')
        with self.owner.lock,self.lock,authority.store.transaction():
            if self.ready or self.rows:raise SelectionRefused('selection_recovery_not_startup')
            active=authority.store.read().get('active') or {}
            origins={'native_journal_ack','native_saved','smedley_saved','ui_weather_ack','ui_weather_output'}
            if active.get('origin') in origins:raise SelectionRefused('selection_audio_unconfirmed')
            if authority.store._db().execute("SELECT 1 FROM output_progress WHERE origin IN ('native_saved','smedley_saved','ui_weather_output') AND state IN ('running','unknown') LIMIT 1").fetchone():raise SelectionRefused('selection_audio_unconfirmed')
            self.authority=authority;self.ready=True
        return True

    def register(self, actor, session):
        if (not isinstance(actor, SelectionActor) or not _identifier(getattr(session, 'session_id', None))
                or getattr(session, 'profile', None) != actor.profile or getattr(session, 'read_only', False)):
            raise SelectionRefused('selection_identity_invalid')
        # Mutation is linearized with audio admission and Stop on OWNER.
        with self.owner.lock, self.lock:
            if not self.ready or getattr(self.owner,'managed_audio',None) is not self.authority:raise SelectionRefused('selection_recovery_pending')
            if actor.current() is not True or self.current_session(session) is not True:
                raise SelectionRefused('selection_actor_unavailable')
            if len(self.rows) >= self.capacity:
                raise SelectionRefused('selection_capacity_unavailable')
            client_id, capability, epoch = 'page_' + secrets.token_hex(16), secrets.token_urlsafe(32), secrets.token_hex(16)
            self.rows[client_id] = {'actor': actor, 'session': session, 'epoch': epoch,
                                    'capability_hash': _hash(capability), 'valid': True, 'requests': set(),
                                    'deadline': self.clock()+self.lease_seconds}
            return {'client_id': client_id, 'capability': capability, 'selection_epoch': epoch,
                    'session_id': session.session_id, 'profile': actor.profile, 'lease_ms': round(self.lease_seconds*1000)}

    def renew(self, actor, session, *, client_id, capability, epoch):
        """Renew only a still-live exact page; expiry never reopens authority."""
        if not _identifier(client_id) or not _identifier(capability) or not isinstance(epoch,str):
            raise SelectionRefused('selection_identity_invalid')
        with self.owner.lock, self.lock:
            row=self.rows.get(client_id)
            if (not self.ready or getattr(self.owner,'managed_audio',None) is not self.authority or not row or not row['valid'] or row['session'] is not session or row['epoch']!=epoch
                    or self.clock()>=row['deadline'] or not hmac.compare_digest(row['capability_hash'],_hash(capability))
                    or not row['actor'].same_actor(actor) or actor.current() is not True
                    or self.current_session(session) is not True or getattr(session,'read_only',False)):
                raise SelectionRefused('selection_changed')
            row['deadline']=self.clock()+self.lease_seconds
            return {'renewed':True,'client_id':client_id,'selection_epoch':epoch,'session_id':session.session_id,
                    'profile':actor.profile,'lease_ms':round(self.lease_seconds*1000)}

    def invalidate(self, actor, *, client_id, capability, epoch):
        """Retire only the exact page selection; a caller still must Stop audio."""
        if not _identifier(client_id) or not _identifier(capability) or not re.fullmatch(r'[a-f0-9]{32}', str(epoch or '')):
            raise SelectionRefused('selection_identity_invalid')
        with self.owner.lock, self.lock:
            row = self.rows.get(client_id)
            if row is None:
                prior = self.retired.get(client_id)
                if (prior and prior['epoch'] == epoch and hmac.compare_digest(prior['capability_hash'], _hash(capability))
                        and prior['actor'].same_actor(actor) and actor.current() is True):
                    return {'invalidated': True, 'duplicate': True, 'already_retired': True,
                            'client_id': client_id, 'selection_epoch': epoch,
                            'session_id': prior['session_id'], 'profile': prior['actor'].profile}
            if (not row or row['epoch'] != epoch
                    or not hmac.compare_digest(row['capability_hash'], _hash(capability))
                    or not row['actor'].same_actor(actor) or actor.current() is not True):
                raise SelectionRefused('selection_changed')
            duplicate = not row['valid']
            row['valid'] = False
            return {'invalidated': True, 'duplicate': duplicate, 'client_id': client_id, 'selection_epoch': epoch,
                      'session_id': row['session'].session_id, 'profile': row['actor'].profile}

    def bind_request(self, session, request_id, *, client_id, capability, epoch, actor=None):
        """Bind an actual server-generated request to its still-current page."""
        if not _identifier(request_id):
            raise SelectionRefused('selection_request_invalid')
        # The native entry may already own a session writer. Never wait for
        # OWNER here: other routes acquire OWNER before that writer.
        if not self.owner.lock.acquire(blocking=False):
            raise SelectionRefused('selection_owner_busy')
        try:
            valid = self.verify(session, client_id=client_id, capability=capability, epoch=epoch, actor=actor)
            if valid is not True:
                raise SelectionRefused('selection_changed')
            with self.lock:
                row = self.rows.get(client_id)
                if not row or not row['valid'] or row['epoch'] != epoch:
                    raise SelectionRefused('selection_changed')
                if request_id in row['requests']:
                    raise SelectionRefused('selection_request_already_bound')
                # The shared audio journal keys by session/request across all
                # profiles; selection ownership must be at least as strict.
                request_key = (session.session_id, request_id)
                if request_key in self.request_owners:
                    raise SelectionRefused('selection_request_owned_elsewhere')
                if len(row['requests']) >= 256:
                    raise SelectionRefused('selection_request_capacity')
                row['requests'].add(request_id)
                self.request_owners[request_key] = client_id
        finally:
            self.owner.lock.release()

    def retire(self, actor, *, client_id, capability, epoch, owned_audio_clear):
        """Drop invalidated page only after caller verifies exact audio is clear."""
        if not callable(owned_audio_clear):
            raise SelectionRefused('selection_cleanup_unavailable')
        with self.owner.lock, self.lock:
            row = self.rows.get(client_id)
            if (not row or row['valid'] or row['epoch'] != epoch
                    or not isinstance(capability, str) or not hmac.compare_digest(row['capability_hash'], _hash(capability))
                    or not row['actor'].same_actor(actor) or actor.current() is not True):
                raise SelectionRefused('selection_changed')
            if owned_audio_clear(row['session'], frozenset(row['requests'])) is not True:
                return {'retired': False, 'state': 'audio_unconfirmed'}
            self._archive_locked(client_id,row)
            return {'retired': True, 'state': 'cleared'}

    def _archive_locked(self,client_id,row):
        self.rows.pop(client_id)
        for request_id in row['requests']:
            key=(row['session'].session_id,request_id)
            if self.request_owners.get(key)==client_id:self.request_owners.pop(key)
        row['actor'].close()
        self.retired[client_id]={'actor':row['actor'],'session_id':row['session'].session_id,
                                 'epoch':row['epoch'],'capability_hash':row['capability_hash']}
        while len(self.retired)>self.capacity*2:self.retired.pop(next(iter(self.retired)))

    def verify(self, session, *, client_id, capability, epoch, request_id=None, actor=None):
        """Called with OWNER held; never wait on the registry or session cache."""
        if not _identifier(client_id) or not _identifier(capability) or not isinstance(epoch, str):
            return False
        if not self.lock.acquire(blocking=False):
            return None
        try:
            row = self.rows.get(client_id)
            if (not self.ready or getattr(self.owner,'managed_audio',None) is not self.authority or not row or not row['valid'] or row['session'] is not session or row['epoch'] != epoch or self.clock()>=row['deadline']
                    or getattr(session, 'read_only', False) or getattr(session, 'profile', None) != row['actor'].profile
                    or not hmac.compare_digest(row['capability_hash'], _hash(capability))
                    or actor is not None and not row['actor'].same_actor(actor)
                    or request_id is not None and request_id not in row['requests']):
                return False
            actor, current = row['actor'].current(), self.current_session(session)
            if actor is None or current is None:
                return None
            return actor is True and current is True
        finally:
            self.lock.release()


def recover_orphaned_selection_audio(registry, *, destination=None, request=None):
    """At startup, stop an exact orphaned selection-managed operation once.

    The fresh registry is closed to registrations until this check succeeds.
    No other origin, retained browser receipt, or unrelated audio is touched.
    """
    from api.voice_managed_authority import stop_exact_visible
    owner=registry.owner;authority=getattr(owner,'managed_audio',None)
    if authority is None or getattr(owner,'native_selection_registry',None) is not registry:return {'state':'audio_unconfirmed','acoustic_delivery_verified':False}
    origins={'native_journal_ack','native_saved','smedley_saved','ui_weather_ack','ui_weather_output'}
    try:
        with owner.lock,registry.lock,authority.store.transaction():
            if registry.ready or registry.rows:raise SelectionRefused('selection_recovery_not_startup')
            active=authority.store.read().get('active') or {}
            identity=(active.get('session_id'),active.get('operation_id')) if active.get('origin') in origins else None
        if identity:
            try:stop_exact_visible(authority,identity[0],identity[1],destination=destination,request=request)
            except Exception:pass
        registry.activate_if_clear()
        return {'state':'orphan_stopped' if identity else 'clear','acoustic_delivery_verified':False}
    except Exception:
        return {'state':'audio_unconfirmed','acoustic_delivery_verified':False}


def invalidate_and_stop(registry, actor, *, client_id, capability, epoch, destination=None, request=None):
    """Invalidate one page, then stop only its exact owned managed operation.

    OWNER and the selection registry are never held over the sidecar call.
    This does not stop unrelated/legacy audio, or prove acoustic delivery.
    """
    from api.voice_managed_authority import stop_exact_visible
    args = {'client_id': client_id, 'capability': capability, 'epoch': epoch}
    invalidation = registry.invalidate(actor, **args)
    if invalidation.get('already_retired') is True:
        return {'invalidated': True, 'state': 'selected_managed_audio_cleared', 'acoustic_delivery_verified': False}
    owner = registry.owner
    authority = getattr(owner, 'managed_audio', None)
    if authority is None or authority is not registry.authority:
        return {'invalidated': True, 'state': 'audio_unconfirmed'}
    origins = frozenset({'native_journal_ack', 'native_saved', 'smedley_saved', 'ui_weather_ack', 'ui_weather_output'})
    if not registry.stop_lock.acquire(blocking=False):
        return {'invalidated': True, 'state': 'audio_unconfirmed', 'acoustic_delivery_verified': False}
    try:
        with owner.lock, registry.lock:
            row = registry.rows.get(client_id)
            if not row or row['valid'] or row['epoch'] != epoch or not hmac.compare_digest(row['capability_hash'], _hash(capability)):
                raise SelectionRefused('selection_changed')
            sid, requests = row['session'].session_id, frozenset(row['requests'])
            with authority.store.transaction():
                active = authority.store.read().get('active')
                exact = (isinstance(active, dict) and active.get('origin') in origins
                         and active.get('session_id') == sid and active.get('request_id') in requests)
                if exact:
                    check = getattr(owner, 'smedley_selection_owns' if active.get('origin') == 'smedley_saved' else 'native_selection_owns', None)
                    if not callable(check) or check(row['session'], active['request_id'], client_id, capability, epoch) is not True:
                        return {'invalidated': True, 'state': 'audio_unconfirmed', 'acoustic_delivery_verified': False}
                operation_id = active.get('operation_id') if exact else None
        if operation_id:
            try:
                stop_exact_visible(authority, sid, operation_id, destination=destination, request=request)
            except Exception:
                # It may have settled concurrently; the durable recheck below
                # is authoritative, never the exception or an idle timer.
                pass

        def owned_audio_clear(session, bound_requests):
            # Called under OWNER/selection locks. No network, no session writer.
            with authority.store.transaction():
                active = authority.store.read().get('active') or {}
                if (active.get('origin') in origins and active.get('session_id') == session.session_id
                        and active.get('request_id') in bound_requests):
                    return False
                db = authority.store._db()
                for rid in bound_requests:
                    if db.execute("SELECT 1 FROM output_progress WHERE session_id=? AND request_id=? AND origin IN ('native_saved','smedley_saved','ui_weather_output') AND state IN ('running','unknown') LIMIT 1", (session.session_id, rid)).fetchone():
                        return False
                return True
        retired = registry.retire(actor, **args, owned_audio_clear=owned_audio_clear)
        return {'invalidated': True, 'state': 'selected_managed_audio_cleared' if retired['retired'] else 'audio_unconfirmed',
                'acoustic_delivery_verified': False}
    except Exception:
        return {'invalidated': True, 'state': 'audio_unconfirmed', 'acoustic_delivery_verified': False}
    finally:
        registry.stop_lock.release()


def reconcile_expired(registry, *, destination=None, request=None):
    """Revoke expired pages and reconcile only their exact owned operation."""
    from api.voice_managed_authority import stop_exact_visible
    owner=registry.owner;authority=getattr(owner,'managed_audio',None)
    if authority is None or authority is not registry.authority or not registry.ready:
        return {'state':'audio_unconfirmed'}
    if not registry.stop_lock.acquire(blocking=False):return {'state':'busy'}
    origins={'native_journal_ack','native_saved','smedley_saved','ui_weather_ack','ui_weather_output'}
    try:
        with owner.lock,registry.lock:
            expired={client for client,row in registry.rows.items() if registry.clock()>=row['deadline']}
            if not expired:return {'state':'no_expired','expired_pages':0}
            for client in expired:registry.rows[client]['valid']=False
            with authority.store.transaction():
                active=authority.store.read().get('active') or {};client=registry.request_owners.get((active.get('session_id'),active.get('request_id')))
                row=registry.rows.get(client) if client in expired else None
                exact=bool(row and active.get('origin') in origins and active.get('request_id') in row['requests'])
                if exact:
                    check=getattr(owner,'smedley_selection_owns_hash' if active.get('origin')=='smedley_saved' else 'native_selection_owns_hash',None)
                    if not callable(check) or check(row['session'],active['request_id'],client,row['capability_hash'],row['epoch']) is not True:
                        return {'state':'audio_unconfirmed'}
                    if row.get('expired_stop_operation')==active['operation_id']:
                        return {'state':'audio_unconfirmed'}
                    row['expired_stop_operation']=active['operation_id']
                    identity=(active['session_id'],active['operation_id'])
                else:identity=None
        if identity:
            try:stop_exact_visible(authority,identity[0],identity[1],destination=destination,request=request)
            except Exception:pass
        with owner.lock,registry.lock,authority.store.transaction():
            active=authority.store.read().get('active') or {};db=authority.store._db();remaining=0
            for client in expired:
                row=registry.rows.get(client)
                if row is None or registry.clock()<row['deadline']:continue
                sid=row['session'].session_id;requests=row['requests']
                pending=(active.get('origin') in origins and active.get('session_id')==sid and active.get('request_id') in requests)
                if not pending:
                    pending=any(db.execute("SELECT 1 FROM output_progress WHERE session_id=? AND request_id=? AND origin IN ('native_saved','smedley_saved','ui_weather_output') AND state IN ('running','unknown') LIMIT 1",(sid,rid)).fetchone() for rid in requests)
                if pending:remaining+=1
                else:registry._archive_locked(client,row)
        return {'state':'audio_unconfirmed' if remaining else 'reconciled','expired_pages':len(expired),'acoustic_delivery_verified':False}
    except Exception:
        return {'state':'audio_unconfirmed'}
    finally:
        registry.stop_lock.release()


def start_expiry_monitor(registry, *, interval=2, destination=None, request=None):
    """Explicit runtime lifecycle; no monitor is started by importing this module."""
    if type(interval) not in (int,float) or not .25<=interval<=30:raise SelectionRefused('selection_monitor_invalid')
    with registry.owner.lock:
        if getattr(registry.owner,'native_selection_registry',None) is not registry or not registry.ready or registry.monitor is not None:
            raise SelectionRefused('selection_monitor_unavailable')
        stop=threading.Event()
        def run():
            while not stop.wait(interval):reconcile_expired(registry,destination=destination,request=request)
        thread=threading.Thread(target=run,daemon=True,name='native-selection-expiry')
        registry.monitor=(stop,thread)
        try:thread.start()
        except Exception:registry.monitor=None;raise
    return stop,thread


def handle_http(handler, operation, body, *, respond):
    """Authenticated, same-origin page registration or exact invalidation."""
    from api.auth import is_auth_enabled
    from api.biggy_realtime import OWNER
    from api.routes import _check_same_origin_browser_request, _check_csrf, _session_visible_to_active_profile, get_session
    if (not is_auth_enabled() or not _check_same_origin_browser_request(handler, require_provenance=True)
            or not _check_csrf(handler)):
        return respond(handler, {'error': 'Authenticated selection required.'}, status=403)
    required = {'session_id'} if operation == 'register' else {'session_id', 'client_id', 'capability', 'selection_epoch'} if operation in {'invalidate','renew'} else None
    if required is None or not isinstance(body, dict) or set(body) != required or not all(isinstance(v, str) and 1 <= len(v) <= 128 for v in body.values()):
        return respond(handler, {'error': 'Exact selection identity required.'}, status=400)
    registry = getattr(OWNER, 'native_selection_registry', None)
    if not isinstance(registry, SelectionRegistry):
        return respond(handler, {'error': 'Selection authority is unavailable.'}, status=503)
    try:
        session = get_session(body['session_id'])
        if not _session_visible_to_active_profile(getattr(session, 'profile', None), handler):
            raise SelectionRefused('selection_profile_unavailable')
        actor = SelectionActor(handler, session, visible=_session_visible_to_active_profile)
    except Exception:
        return respond(handler, {'error': 'Authenticated conversation selection is unavailable.'}, status=404)
    try:
        if operation == 'register':
            return respond(handler, {'ok': True, **registry.register(actor, session)})
        if operation == 'renew':
            return respond(handler, registry.renew(actor, session, client_id=body['client_id'], capability=body['capability'], epoch=body['selection_epoch']))
        result = invalidate_and_stop(registry, actor, client_id=body['client_id'], capability=body['capability'], epoch=body['selection_epoch'])
        return respond(handler, result, status=200 if result.get('state') == 'selected_managed_audio_cleared' else 409)
    except Exception:
        if operation == 'register':actor.close()
        return respond(handler, {'error': 'Selection or exact audio cleanup is unconfirmed.', 'replayed': False}, status=409)
    finally:
        if operation != 'register':actor.close()
