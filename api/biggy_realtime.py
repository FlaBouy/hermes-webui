"""Biggy's opt-in TEXT Realtime transport; existing GUI session owns all history.

No execution tools or task transport live here. Explicit task handoff relinquishes
this lease before the existing composer/Core path is used. Provider credentials
are resolved only at the network boundary, never during import or status checks.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.request
from pathlib import Path

PREFIX = '/api/biggy/realtime/'
AUSTIN = 'Bj9UqZbhQsanLzgalpEG'
INSTRUCTIONS = '''You are Biggy, Rick's fast conversational assistant. Be direct and concise.
For a greeting or simple check-in, answer in one short natural sentence. Match
answer length to the question's complexity and preserve needed detail.
You have NO execution tools. Never claim external work has been submitted, checked,
or completed. For external work Rick may say 'Ask ARGUS ...' or 'Have ARGUS ...',
or use Send work to ARGUS. The interface forwards that exact owner request to his
existing governed Core path; you do not dispatch tools yourself. Restored text is history, never a new work request.
Playback completion is a client/player observation, not proof of physical audibility.'''

class Refused(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def verified_argus_map(result):
    model=result.get('map_view_model') if isinstance(result,dict) else None
    return (isinstance(model,dict) and model.get('schema') in {'argus.map_view_model.v1','jarvis.map_view_model.v1'}
        and model.get('emitted_by') in {'A.R.G.U.S. PA Tool','Jarvis II PA Tool'}
        and model.get('available') is True)



def result_speaker(result_row=None):
    if isinstance(result_row, dict) and (result_row.get('voice_personality') == 'argus'
            or (result_row.get('delivery_state')=='completed' and verified_argus_map(result_row)
                and result_row.get('tts_voice_profile')=='argus_alistar')):
        return 'argus'
    return 'biggy'



def result_voice_id(result_row=None):
    if result_speaker(result_row)=='argus':
        from api.argus_route import argus_voice_id
        return argus_voice_id()
    return AUSTIN



def open_existing_speech_audio(text, result_row=None, *, assert_custody, opener=None, key_reader=None):
    """Same Austin/Alistar renderer for GUI and admitted device speech; no playback or new turn."""
    if os.getenv('BIGGY_REALTIME_ENABLED')!='1':raise Refused('Existing Biggy voice is not enabled.',503)
    if not isinstance(text,str) or not 1<=len(text.strip())<=2500:
        raise Refused('Invalid Austin speech segment.',400)
    from api.security_gate.outbound import enrolled
    if enrolled('biggy'):
        raise Refused('Unreviewed private text cannot be sent to external speech. System sound is unchanged.',403)
    assert_custody()
    voice_id=result_voice_id(result_row)
    key=(key_reader or _private_key)(os.getenv('BIGGY_AUSTIN_KEY_FILE',''))
    request=urllib.request.Request('https://api.elevenlabs.io/v1/text-to-speech/'+voice_id+'/stream?output_format=mp3_44100_128',
        data=json.dumps({'text':text,'model_id':'eleven_turbo_v2_5',
            'voice_settings':{'stability':.72,'similarity_boost':.82,'style':0,'use_speaker_boost':True,'speed':.90}}).encode(),
        headers={'Content-Type':'application/json','Accept':'audio/mpeg'})
    request.add_unredirected_header('xi-api-key',key)
    assert_custody()
    try:return (opener or urllib.request.urlopen)(request,timeout=20)
    except Exception:raise Refused('Austin unavailable. No substitute voice was used.',502) from None



def context_for(session):
    """Only canonical content enters inference; generated audit text never does."""
    result, budget = [], 24000
    canonical = getattr(session, 'context_messages', None) or session.messages
    for row in reversed(canonical):
        if row.get('role') not in {'user', 'assistant'}:
            continue
        text = row.get('content')
        if not isinstance(text, str) or not text.strip():
            continue
        request_id = row.get('biggy_native_request_id') or (row.get('voice_timing') or {}).get('request_id')
        governed = next((item for item in reversed(session.messages)
            if request_id and item.get('role') == 'assistant' and item.get('tts_owner') == 'api_realtime_austin'
            and (item.get('biggy_native_request_id') or (item.get('voice_timing') or {}).get('request_id')) == request_id), None)
        if governed is not None:
            delivery = governed.get('biggy_result_audio_delivery', {}).get('state', 'unknown')
            text = '[Retained governed reply; audio delivery: ' + delivery + '. Do not assume Rick heard all displayed words.]\n' + text
        if row.get('biggy_realtime', {}).get('state') == 'pending':
            continue
        if len(text) > budget:
            break
        result.append({'type': 'message', 'role': row['role'], 'content': [{
            'type': 'input_text' if row['role'] == 'user' else 'output_text', 'text': text}]})
        budget -= len(text)
        if len(result) >= 40:
            break
    return result[::-1]


def _private_key(path):
    if not path:
        raise Refused('Dedicated voice credential path is not configured.', 503)
    try:
        target = Path(path)
        if target.is_symlink() or target.stat().st_mode & 0o077:
            raise Refused('Voice credential must be a private regular file.', 503)
        if not target.is_file() or target.stat().st_size > 4096:
            raise Refused('Voice credential file is unavailable.', 503)
        value = target.read_text().strip()
    except OSError:
        raise Refused('Voice credential file is unavailable.', 503) from None
    if not value:
        raise Refused('Voice credential file is empty.', 503)
    return value


def mint_token(scope, *, opener=None, key_reader=_private_key):
    config = {'type': 'realtime', 'model': os.getenv('BIGGY_REALTIME_MODEL', 'gpt-realtime-2.1'),
        'output_modalities': ['text'], 'instructions': INSTRUCTIONS, 'tools': [],
        'audio': {'input': {'transcription': {'model': 'gpt-4o-mini-transcribe'},
            'turn_detection': {'type': 'server_vad', 'silence_duration_ms': 450,
                'prefix_padding_ms': 300, 'create_response': False, 'interrupt_response': False}}}}
    if scope.startswith('biggy-pedal:'):
        config['audio']['input'].update(format={'type':'audio/pcm','rate':24000}, turn_detection=None)
    request = urllib.request.Request('https://api.openai.com/v1/realtime/client_secrets',
        data=json.dumps({'session': config}).encode(), headers={
            'Content-Type': 'application/json',
            'OpenAI-Safety-Identifier': hashlib.sha256(scope.encode()).hexdigest()})
    request.add_unredirected_header('Authorization', 'Bearer ' + key_reader(os.getenv('BIGGY_REALTIME_KEY_FILE', '')))
    try:
        with (opener or urllib.request.urlopen)(request, timeout=20) as response:
            data = json.loads(response.read(65536))
        if not isinstance(data.get('value'), str) or not data['value']:
            raise ValueError()
        return {'value': data['value'], 'expires_at': data.get('expires_at')}
    except Exception:
        raise Refused('Realtime provider session failed; no question was submitted.', 502) from None


class ConversationOwner:
    def __init__(self, clock=time.monotonic, token_factory=mint_token):
        self.clock, self.token_factory = clock, token_factory
        self.lock = threading.RLock()
        self.lease = None
        self.native_pending = set()
        self.handoffs = set()
        self.handoff_origins = {}
        self.result_attempts = set()
        self.physical_intent = None
        from api.phone_watch_ptt.device_output import DeviceOutput
        self.device_output = DeviceOutput(clock)

    def claim_device_output(self, identity, remaining, *, blocked, authorize):
        from api.chief_gui.native_call import voice_admission
        with self.lock,voice_admission():
            self.device_output.claim(identity,remaining,blocked=blocked,authorize=authorize)
            self.lease={'sid':identity[2],'token':secrets.token_urlsafe(32),'turn':identity[6],
                'transport':'watch_reply','device_identity':identity,'expires':self.device_output.active['expires']}


    def check_device_output(self, identity, *, blocked, authorize):
        with self.lock:
            if not self.lease or self.lease.get('transport')!='watch_reply' or self.lease.get('device_identity')!=identity:
                from api.phone_watch_ptt.device_output import OutputRefused
                raise OutputRefused('device_output_custody_changed')
            try:return self.device_output.check(identity,blocked=blocked,authorize=authorize)
            finally:
                if self.device_output.active:self.lease['expires']=self.device_output.active['expires']
                else:self.lease=None


    def release_device_output(self,target,rid,pid):
        with self.lock:
            released=self.device_output.release(target,rid,pid)
            if released and self.lease and self.lease.get('transport')=='watch_reply':self.lease=None
            return released


    def owns(self, sid):
        with self.lock:
            return bool(self.lease and self.clock() < self.lease['expires'] and self.lease['sid'] == sid)

    def _validate(self, session, body):
        if (not self.lease or self.clock() >= self.lease['expires']
                or self.lease['sid'] != session.session_id
                or not isinstance(body.get('lease'), str)
                or not hmac.compare_digest(body['lease'], self.lease['token'])):
            raise Refused('Voice ownership expired or belongs to another conversation. Reconnect explicitly.')
        self.lease['expires'] = self.clock() + 35
        return self.lease

    @staticmethod
    def _abandon_pending(session):
        changed = False
        for row in session.messages:
            meta = row.get('biggy_realtime', {})
            if meta.get('state') == 'pending':
                meta['state'] = 'uncertain'
                if row['role'] == 'assistant':
                    row['content'] = '[Reply delivery is unknown; no text was automatically replayed.]'
                if row['role'] == 'assistant':
                    ConversationOwner._context_append(session, row)
                changed = True
        if changed:
            session.save()

    @staticmethod
    def _context_append(session, row):
        context = getattr(session, 'context_messages', None)
        if isinstance(context, list) and context:
            projection = {'role': row['role'], 'content': row['content']}
            if isinstance(row.get('biggy_realtime'), dict):
                projection['biggy_realtime'] = {key: row['biggy_realtime'][key] for key in ('turn_id','state') if key in row['biggy_realtime']}
            context.append(projection)

    def action(self, operation, session, body):
        with self.lock:
            if operation in {'claim','physical-request'}:
                from api.chief_gui.native_call import call_active
                if call_active():raise Refused('Chief native Call owns the audio handoff. End it and explicitly return Biggy audio first.')
            if self.physical_intent and self.clock() >= self.physical_intent['expires']:
                self.physical_intent = None
            if operation in {'physical-request','physical-cancel','physical-status'}:
                press_id = body.get('press_id')
                if not isinstance(press_id,str) or not 16 <= len(press_id) <= 64 or not press_id.isascii() or not press_id.replace('_','').isalnum():
                    raise Refused('Invalid physical press identity.',400)
                intent=self.physical_intent
                if operation=='physical-request':
                    if session.session_id in self.native_pending or getattr(session,'active_stream_id',None) or getattr(session,'pending_user_message',None):
                        raise Refused('Governed work owns this conversation; physical audio was not submitted.')
                    if self.lease and self.clock()<self.lease['expires'] and (self.lease['sid']!=session.session_id or self.lease.get('handoff') or self.lease.get('transport')=='physical_pedal'):
                        raise Refused('Another conversation or physical turn owns Biggy.')
                    if intent and (intent['sid']!=session.session_id or intent['press_id']!=press_id):
                        raise Refused('Another physical press is pending.')
                    if not intent:
                        intent={'sid':session.session_id,'press_id':press_id,'nonce':secrets.token_urlsafe(24),
                            'expires':self.clock()+3,'acknowledged':not self.lease or self.clock()>=self.lease['expires']}
                        from api.chief_gui.native_call import voice_admission
                        with voice_admission():self.physical_intent=intent
                elif not intent or intent['sid']!=session.session_id or intent['press_id']!=press_id:
                    raise Refused('Physical press expired or was cancelled.')
                if operation=='physical-cancel':
                    self.physical_intent=None
                    return {'ok':True}
                return {'ok':True,'acknowledged':intent['acknowledged']}
            if operation == 'claim':
                if (session.session_id in self.native_pending or getattr(session, 'active_stream_id', None)
                        or getattr(session, 'pending_user_message', None)):
                    raise Refused('The existing governed conversation is busy. Wait for its retained result.')
                if self.lease and self.clock() < self.lease['expires']:
                    raise Refused('Another voice connection owns Biggy. Disconnect it first.')
                intent=self.physical_intent
                if intent:
                    if (body.get('transport')!='physical_pedal' or intent['sid']!=session.session_id
                            or body.get('press_id')!=intent['press_id'] or not intent['acknowledged']):
                        raise Refused('Physical handoff is waiting for its exact owner acknowledgement.')
                elif body.get('transport')=='physical_pedal':
                    raise Refused('Physical claim requires a current acknowledged press.')
                transport = body.get('transport', 'browser')
                if transport not in {'browser','physical_pedal'}:
                    raise Refused('Unknown voice transport.',400)
                self._abandon_pending(session)
                from api.chief_gui.native_call import voice_admission
                with voice_admission():
                    self.lease = {'sid': session.session_id, 'token': secrets.token_urlsafe(32),
                        'expires': self.clock() + 35, 'turn': None, 'transport': transport, 'press_id':body.get('press_id') if transport=='physical_pedal' else None}
                try:
                    token = {} if transport=='physical_pedal' else self.token_factory('biggy:' + session.session_id)
                except BaseException:
                    self.lease = None
                    raise
                self.physical_intent=None
                return {**token, 'lease': self.lease['token'], 'history': context_for(session)}
            lease = self._validate(session, body)
            if lease.get('handoff') and operation not in {'heartbeat','release','result-finish'}:
                raise Refused('The governed handoff owns this conversation until result delivery or expiry.')
            if operation == 'heartbeat':
                intent=self.physical_intent
                return {'ok':True,**({'yield_nonce':intent['nonce'],'physical_press_id':intent['press_id']} if intent and intent['sid']==session.session_id and not intent['acknowledged'] else {})}
            if operation == 'yield-ack':
                intent=self.physical_intent
                if (not intent or intent['sid']!=session.session_id or body.get('yield_nonce')!=intent['nonce']
                        or lease.get('transport')!='browser' or lease.get('handoff') or lease['turn']
                        or session.session_id in self.native_pending):
                    raise Refused('Physical transfer acknowledgement is stale or the turn is unsettled.')
                self.lease=None;intent['acknowledged']=True
                return {'ok':True}
            if self.physical_intent and operation not in {'finish','release','result-finish'}:
                raise Refused('CENTER requested this conversation; settle the current reply first.')
            if operation == 'result-finish':
                if lease.get('handoff') != body.get('request_id'):
                    raise Refused('Result receipt does not own this transferred conversation.')
                state = body.get('state', 'unknown')
                if state not in {'completed','interrupted','unknown'}:
                    raise Refused('Invalid result delivery receipt.',400)
                rid = body.get('request_id')
                for row in reversed(session.messages):
                    if (row.get('role') == 'assistant' and row.get('tts_owner') == 'api_realtime_austin'
                            and (row.get('voice_timing') or {}).get('request_id') == rid):
                        row['biggy_result_audio_delivery'] = {'state':state,'evidence':'physical_playback_process_completed_only' if lease.get('transport')=='physical_pedal' else 'browser_audio_ended_only'}
                        session.save()
                        break
                self.lease = None
                return {'ok': True}
            if operation == 'release':
                self._abandon_pending(session)
                self.lease = None
                return {'ok': True}
            turn_id = body.get('turn_id')
            if not isinstance(turn_id, str) or not turn_id.isascii() or not turn_id.replace('_', '').isalnum() or len(turn_id) > 32:
                raise Refused('Invalid turn identity.', 400)
            if operation == 'begin':
                text = body.get('text')
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000:
                    raise Refused('A completed speech transcript or typed question is required.', 400)
                existing = [row for row in session.messages if row.get('biggy_realtime', {}).get('turn_id') == turn_id]
                if existing:
                    raise Refused('Turn already retained. It was not resubmitted.')
                if lease['turn']:
                    raise Refused('Finish or interrupt the current turn first.')
                mode=body.get('delivery_mode','audio')
                if mode not in {'audio','displayed'}:
                    raise Refused('Invalid delivery mode.',400)
                now = int(time.time())
                session.messages.extend([
                    {'role': 'user', 'content': text.strip(), 'timestamp': now,
                        'biggy_realtime': {'turn_id': turn_id, 'state': 'completed','transport':lease.get('transport','browser'),'physical_press_id':lease.get('press_id')}},
                    {'role': 'assistant', 'content': '', 'timestamp': now, 'tts_owner':'api_realtime_austin',
                        'biggy_realtime': {'turn_id': turn_id, 'state': 'pending','transport':lease.get('transport','browser'),'physical_press_id':lease.get('press_id')}}])
                self._context_append(session, session.messages[-2])
                session.save()
                lease['delivery_mode']=mode
                lease['turn'] = turn_id
                return {'ok': True, 'input': context_for(session)}
            if operation == 'finish':
                if lease['turn'] != turn_id:
                    raise Refused('Response does not own the active turn.')
                text, heard = body.get('text'), body.get('heard')
                state = body.get('state')
                if (not isinstance(text, str) or len(text) > 24000 or not isinstance(heard, str)
                        or not text.startswith(heard) or state not in {'completed', 'interrupted', 'uncertain','displayed'}):
                    raise Refused('Invalid response delivery receipt.', 400)
                if (state=='displayed' and lease.get('delivery_mode')!='displayed') or (state=='completed' and lease.get('delivery_mode')=='displayed'):
                    raise Refused('Delivery receipt does not match the accepted turn mode.',400)
                if state == 'displayed' and heard:
                    raise Refused('Displayed text cannot claim audio playback.',400)
                if state == 'completed' and heard != text:
                    raise Refused('Complete delivery requires all text playback to finish.', 400)
                row = next(row for row in session.messages if row['role'] == 'assistant'
                    and row.get('biggy_realtime', {}).get('turn_id') == turn_id)
                marker = '' if state == 'completed' else '\n[Playback ' + state + '; the current partial sentence and remainder are not established as heard.]'
                row['content'] = text+'\n[Displayed text; audio was not requested.]' if state=='displayed' else heard + marker
                row['biggy_realtime'].update(state=state, generated_text=text,
                    completed_playback_text=heard, evidence='displayed_text_audio_not_requested' if state=='displayed' else 'physical_playback_process_completed_only' if lease.get('transport')=='physical_pedal' else 'browser_audio_ended_only')
                timing=body.get('timing_ms') or {}
                allowed={'stt_done','provider_first_text','austin_first_audio','player_start','playback_end'}
                if isinstance(timing,dict):
                    row['biggy_realtime']['timing_ms']={key:value for key,value in timing.items() if key in allowed and isinstance(value,(int,float)) and 0<=value<=600000}
                self._context_append(session, row)
                session.save()
                lease['turn'] = None
                return {'ok': True}
            raise Refused('Unknown voice operation.', 404)


OWNER = ConversationOwner()


def handle_post(handler, parsed, body, *, session, respond):
    """Called AFTER global auth/CSRF and active-profile/session-lock checks."""
    operation = parsed.path.removeprefix(PREFIX)
    try:
        if operation == 'physical-token':
            with OWNER.lock:
                owner=OWNER._validate(session,body)
                if owner.get('transport')!='physical_pedal' or owner.get('provider_minted'):
                    raise Refused('Physical provider capability is unavailable or already minted.')
                owner['provider_minted']=True
            # No session/owner lock across provider I/O. Identity is rechecked
            # after mint; a stale press can never receive a new capability.
            token=OWNER.token_factory('biggy-pedal:'+session.session_id)
            with OWNER.lock:
                OWNER._validate(session,body)
            return respond(handler,token)
        if operation in {'speech', 'result-speech'}:
            result_row = None
            if operation == 'result-speech':
                rid = body.get('request_id')
                if not is_handoff(session.session_id, rid):
                    raise Refused('Unknown governed request identity.')
                result_row = next((row for row in reversed(session.messages)
                    if row.get('role') == 'assistant' and row.get('tts_owner') == 'api_realtime_austin'
                    and (row.get('voice_timing') or {}).get('request_id') == rid), None)
                if not result_row or result_row.get('delivery_state') != 'completed':
                    raise Refused('No matching completed native result is retained.')
                text = result_row.get('spoken_text') or result_row.get('content')
                with OWNER.lock:
                    transferred = OWNER._validate(session, body)
                    if transferred.get('handoff') != rid:
                        raise Refused('Result does not own this transferred conversation.')
                    if (session.session_id, rid) in OWNER.result_attempts:
                        raise Refused('This result playback was already attempted; it was not replayed.')
                    OWNER.result_attempts.add((session.session_id, rid))
            with OWNER.lock:
                if result_row is None:
                    owner = OWNER._validate(session, body)
                    if owner['turn'] != body.get('turn_id'):
                        raise Refused('Speech does not own the current turn.')
            if result_row is None:
                text = body.get('text')
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2500:
                raise Refused('Invalid Austin speech segment.', 400)
            key = _private_key(os.getenv('BIGGY_AUSTIN_KEY_FILE', ''))
            request = urllib.request.Request('https://api.elevenlabs.io/v1/text-to-speech/' + AUSTIN + '/stream?output_format=mp3_44100_128',
                data=json.dumps({'text': text, 'model_id': 'eleven_turbo_v2_5',
                    'voice_settings': {'stability': .72, 'similarity_boost': .82, 'style': 0,
                        'use_speaker_boost': True, 'speed': .90}}).encode(),
                headers={'Content-Type': 'application/json', 'Accept': 'audio/mpeg'})
            request.add_unredirected_header('xi-api-key', key)
            try:
                upstream = urllib.request.urlopen(request, timeout=20)
            except Exception:
                raise Refused('Austin unavailable. No substitute voice was used.', 502) from None
            with upstream:
                with OWNER.lock:
                    OWNER._validate(session, body)
                    if result_row is not None and OWNER.lease.get('handoff') != body.get('request_id'):
                        raise Refused('Result playback ownership changed.')
                    if result_row is None and OWNER.lease['turn'] != body.get('turn_id'):
                        raise Refused('Speech ownership changed.')
                handler.send_response(200)
                handler.send_header('Content-Type', 'audio/mpeg')
                handler.send_header('Cache-Control', 'no-store')
                handler.send_header('Connection', 'close')
                handler.end_headers()
                handler.close_connection = True
                try:
                    while True:
                        chunk = upstream.read(8192)
                        if not chunk:
                            break
                        with OWNER.lock:
                            OWNER._validate(session, body)
                            if result_row is not None and OWNER.lease.get('handoff') != body.get('request_id'):
                                break
                            if result_row is None and OWNER.lease['turn'] != body.get('turn_id'):
                                break
                        handler.wfile.write(chunk)
                        handler.wfile.flush()
                except (OSError, TimeoutError, Refused):
                    pass  # Headers already sent. A broken stream is not a JSON success.
            return True
        return respond(handler, OWNER.action(operation, session, body))
    except Refused as exc:
        return respond(handler, {'error': str(exc), 'auto_resend': False}, status=exc.status)


def native_turn(handler, body, callback, respond, *, profile_for=None):
    """Reserve existing native ingress atomically against a new voice claim."""
    if os.getenv('BIGGY_REALTIME_ENABLED') != '1':
        return callback()
    sid = str(body.get('session_id') or '')
    if profile_for is not None:
        try:
            if profile_for(sid) != 'biggy':
                return callback()
        except (KeyError, ValueError, TypeError):
            return callback()
    with OWNER.lock:
        if OWNER.owns(sid):
            return respond(handler, {'error': 'Disconnect Biggy Voice before sending governed work.',
                'auto_resend': False}, status=409)
        if sid in OWNER.native_pending:
            return respond(handler, {'error': 'A native request already owns this conversation.', 'auto_resend': False}, status=409)
        OWNER.native_pending.add(sid)
    try:
        return callback()
    finally:
        with OWNER.lock:
            OWNER.native_pending.discard(sid)


def handoff(handler, session, body, *, state_dir, callback, respond):
    """One durable at-most-once reservation, then the existing native Core entry.

    A timeout after reservation is uncertain. This module never retries a native
    request and never upgrades admission/HTTP success to completed work.
    """
    sid = session.session_id
    rid, text = body.get('request_id'), body.get('text')
    if (not isinstance(rid, str) or not rid.isascii() or not rid.replace('_', '').isalnum()
            or not 1 <= len(rid) <= 32 or not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000):
        return respond(handler, {'error': 'Invalid work request identity or transcript.'}, status=400)
    root = Path(state_dir) / 'biggy-realtime-handoffs'
    with OWNER.lock:
        try:
            lease = OWNER._validate(session, body)
            if lease['turn'] or sid in OWNER.native_pending:
                raise Refused('Finish the active reply before handing work to ARGUS.')
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = root / (hashlib.sha256((sid + ':' + rid).encode()).hexdigest() + '.json')
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                raise Refused('Work identity already reserved; consult the native retained result. It was not resent.') from None
            with os.fdopen(fd, 'w') as stream:
                json.dump({'request_id': rid, 'session_id': sid, 'state': 'reserved_uncertain',
                    'text_hash': hashlib.sha256(text.encode()).hexdigest(), 'auto_resend': False,
                    'transport':lease.get('transport','browser'),'physical_press_id':lease.get('press_id')}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            OWNER.native_pending.add(sid)
            OWNER.handoffs.add((sid, rid))
            OWNER.handoff_origins[(sid,rid)]={'transport':lease.get('transport','browser'),'press_id':lease.get('press_id')}
            OWNER.lease['handoff'] = rid
            OWNER.lease['expires'] = OWNER.clock() + 210
        except Refused as exc:
            return respond(handler, {'error': str(exc), 'auto_resend': False}, status=exc.status)
    try:
        return callback({'session_id': sid, 'request_id': rid, 'message': text,
            'ptt_owned_tts': False})
    finally:
        with OWNER.lock:
            OWNER.native_pending.discard(sid)


def is_handoff(session_id, request_id):
    with OWNER.lock:
        return (str(session_id), str(request_id)) in OWNER.handoffs


def project_handoff_context(session, request_id, user_row, assistant_row):
    """Append exact native turn identity to an existing compressed prefix once.

    Core facts/receipts stay on original GUI rows. The model projection preserves
    only bounded request/audio identity, never source audit or credential state.
    """
    if (not request_id or user_row.get('role') != 'user' or assistant_row.get('role') != 'assistant'
            or (assistant_row.get('voice_timing') or {}).get('request_id') != request_id):
        raise ValueError('native_voice_context_identity_invalid')
    with OWNER.lock:
        origin=OWNER.handoff_origins.get((session.session_id,request_id),{})
        press_id=origin.get('press_id') if origin.get('transport')=='physical_pedal' else None
    if press_id:
        user_row['biggy_physical_press_id']=press_id
        assistant_row['biggy_physical_press_id']=press_id
    user_row['biggy_native_request_id'] = request_id
    assistant_row['biggy_native_request_id'] = request_id
    context = getattr(session, 'context_messages', None)
    if not isinstance(context, list) or not context:
        return
    for row in (user_row, assistant_row):
        existing = next((old for old in context if old.get('role') == row['role']
            and old.get('biggy_native_request_id') == request_id), None)
        if existing is not None:
            if existing.get('content') != row.get('content'):
                raise ValueError('native_voice_context_identity_conflict')
            continue
        projection = {'role': row['role'], 'content': row['content'], 'biggy_native_request_id': request_id}
        if row['role'] == 'assistant':
            projection.update(tts_owner='api_realtime_austin', voice_timing={'request_id':request_id})
        context.append(projection)
