"""Authenticated route-owned lifetime for the existing model-chosen lesson read.
No new authority, transport, phrase router, prompt persistence or provider call.
"""
import copy
import hashlib
import threading
import uuid

_BIND_LOCK = threading.RLock()

class Turn:
    def __init__(self, handler, session, request_id, access, context):
        self.handler, self.session, self.request_id = handler, session, request_id
        self.session_id = session.session_id
        self.access, self.context = access, copy.deepcopy(context)
        self.token = str(uuid.uuid4())
        self.closed = False
        self.packet = None
        self.selected = False
        self._check_access = access.check
        # Runtime-only attributes: never add messages, saved state or history.
        with _BIND_LOCK:
            lock = getattr(session, '_lesson_route_lock', None)
            if lock is None:
                lock = threading.RLock()
                session._lesson_route_lock = lock
            self.lock = lock
            with lock:
                session._lesson_route_active = self.token
        access.check = self.check

    def check(self):
        from api.workspace_discussion import workspace_context_for_core
        with self.lock:
            if self.closed or getattr(self.session, '_lesson_route_active', None) != self.token:
                raise ValueError('lesson_route_replaced_or_closed')
            self._check_access()
            scope = 'biggy:' + self.session_id
            if (self.session.profile != 'biggy' or self.session.session_id != self.session_id
                    or workspace_context_for_core(self.session, self.request_id, scope) != self.context):
                raise ValueError('lesson_route_module_or_identity_changed')

    def select(self):
        self.check()
        self.selected = True

    def check_binding(self, binding):
        if not self.selected:
            return  # Unrelated operations retain their original lifecycle/results.
        self.check()
        if (binding.get('request_id') != self.request_id or binding.get('session_id') != self.session_id
                or binding.get('conversation_scope_hash') != hashlib.sha256(('biggy:'+self.session_id).encode()).hexdigest()
                or binding.get('module_context') != self.context):
            raise ValueError('lesson_route_binding_changed')

    def capture(self, packet):
        from api.profile_lesson_source import validate_packet, capability
        # Only a Core-selected profile lesson packet from this parent turn is
        # captured. Other namespaces retain their existing pipeline unchanged.
        if packet.get('namespace') != 'profile_lessons':
            return
        self.check()
        request={k:packet[k] for k in ('namespace','profile','session_id','request_id','operation_id')}
        request.update(packet['selection'])
        if request['request_id'] != self.request_id or request['session_id'] != self.session_id:
            raise ValueError('lesson_route_packet_identity')
        validate_packet(packet,request,[capability('biggy',self.session_id)])
        if self.packet is not None and self.packet != packet:
            raise ValueError('lesson_route_selection_replaced')
        self.packet=copy.deepcopy(packet)

    def check_evidence(self):
        from api.profile_lesson_source import load_reviews, canonical_hash, material_versions
        from api.biggy_lesson_memory import read_note, digest
        from pathlib import Path
        if not self.selected:
            return
        self.check()
        if self.packet is None:
            return
        from api import profile_lesson_source as source
        registry=load_reviews()
        if canonical_hash(registry) != self.packet['review_registry_revision']:
            raise ValueError('lesson_route_registry_changed')
        for row in self.packet['rows']:
            if row['availability'] != 'available':
                continue
            review=next((x for x in registry['lessons'] if x['lesson_id']==row['lesson_id']),None)
            if (review is None or material_versions(review,Path(source.__file__).resolve().parents[1])
                    != row['material_sources']['observed']):
                raise ValueError('lesson_route_material_changed')
            note=read_note(self.access.home,row['lesson_id'])
            if (note is None or note['revision'] != row['reviewed_revision']
                    or digest(note['provenance']) != review['provenance_sha256']):
                raise ValueError('lesson_route_note_changed')

    def close(self):
        with self.lock:
            self.closed=True
            self.packet=None
            if getattr(self.session,'_lesson_route_active',None)==self.token:
                delattr(self.session,'_lesson_route_active')


def bind_turn(handler, session, body, request_id):
    """Called by the actual authenticated dialog callback, never model inputs."""
    from api.routes import (_chat_body_biggy_local_voice, _chat_body_ptt_owned_tts,
                            _chat_body_physical_pedal_transport)
    from api.profile_lesson_source import bind
    from api.workspace_discussion import workspace_context_for_core
    if (not isinstance(body,dict) or body.get('dialog_operation','dialog_message')!='dialog_message'
            or _chat_body_biggy_local_voice(body) or _chat_body_ptt_owned_tts(body)
            or _chat_body_physical_pedal_transport(body) or session.profile!='biggy'):
        return None
    if (not isinstance(request_id,str) or not request_id
            or body.get('request_id',request_id)!=request_id):
        raise ValueError('lesson_route_request_identity')
    access=bind(handler,session)
    if access is None:
        return None
    context=workspace_context_for_core(session,request_id,'biggy:'+session.session_id)
    if context is not None:
        return None  # Preserve the existing conflicting-module exclusion.
    turn=Turn(handler,session,request_id,access,context)
    try:
        turn.check()
    except Exception:
        turn.close()
        raise
    return turn
