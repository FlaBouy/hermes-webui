"""Existing Biggy voice audio for one authorized retained watch reply. No model operation."""
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib,re,uuid,threading,time

from .latency_trace import span

MAX_AUDIO=5*1024*1024
SEGMENT_CHARS=650
class AudioRefused(ValueError):pass
@dataclass(frozen=True)
class AudioResult:
    audio:bytes
    request_id:str
    playback_id:str
    conversation:str
    epoch:str
    reply_sha256:str
    speaker:str
    voice_profile:str
    offset:int
    next_offset:int
    audio_sha256:str

class BoundedAudioCache:
    def __init__(self,limit=8,ttl=300,clock=time.monotonic):
        self.limit,self.ttl,self.clock=limit,ttl,clock;self.rows={};self.lock=threading.RLock();self.busy=set()
    def obtain(self,key,render):
        with self.lock:
            now=self.clock();self.rows={k:v for k,v in self.rows.items()if now-v[0]<self.ttl}
            if key in self.rows:return self.rows[key][1]
            if key in self.busy or len(self.busy)>=2:raise AudioRefused('audio_busy')
            self.busy.add(key)
        try:
            audio=render()
            if not isinstance(audio,bytes)or not 0<len(audio)<=MAX_AUDIO:raise AudioRefused('audio_size')
            with self.lock:
                while len(self.rows)>=self.limit:self.rows.pop(min(self.rows,key=lambda k:self.rows[k][0]))
                self.rows[key]=(self.clock(),audio)
            return audio
        finally:
            with self.lock:self.busy.discard(key)

CACHE=BoundedAudioCache()
def _uuid(value):
    if not isinstance(value,str)or str(uuid.UUID(value))!=value:raise AudioRefused('identity')
    return value

def render_retained_reply(body,target,*,read_status,authorize,render_audio,acquire_custody,speaker_for=lambda:'biggy',voice_key_for=lambda:'existing',cache=CACHE):
    if not isinstance(body,dict)or set(body)!={'request_id','enrollment_epoch','audio_sha256','current_epoch','playback_id','offset'}:raise AudioRefused('fields')
    rid=_uuid(body['request_id']);_uuid(body['enrollment_epoch']);_uuid(body['current_epoch']);pid=_uuid(body['playback_id'])
    if body['current_epoch']!=target.epoch or not re.fullmatch('[0-9a-f]{64}',str(body['audio_sha256'])):raise AudioRefused('scope')
    offset=body['offset']
    if isinstance(offset,bool)or not isinstance(offset,int)or not 0<=offset<=10000:raise AudioRefused('offset')
    if authorize(target) is not True:raise AudioRefused('current_authority')
    with span(rid,'status_receipt'):
        result=read_status(body)
    text=result.get('text')if isinstance(result,dict)else None
    if not isinstance(result,dict)or result.get('state')!='complete'or not isinstance(text,str)or not text.strip()or len(text.encode())>10000:raise AudioRefused('verified_completed_reply_required')
    if offset>=len(text):raise AudioRefused('offset')
    # Exact canonical reply, segmented without a second model or arbitrary device voice.
    end=min(len(text),offset+SEGMENT_CHARS)
    if end<len(text):
        cut=max(text.rfind(mark,offset+SEGMENT_CHARS//2,end)for mark in ['. ','! ','? ','\n',' '])
        if cut>offset:end=cut+1
    spoken=text[offset:end]
    speaker=speaker_for();profile='alistar'if speaker=='argus'else'austin'
    if speaker not in {'biggy','argus'}:raise AudioRefused('speaker')
    fingerprint=hashlib.sha256(text.encode()).hexdigest()
    key=(target.owner,target.profile,target.conversation,target.peer,rid,fingerprint,profile,voice_key_for(),offset,end)
    with span(rid,'audio_authority'):
        assert_custody=acquire_custody(rid,pid,fingerprint)
        assert_custody()
    with span(rid,'audio_render'):
        audio=cache.obtain(key,lambda:render_audio(spoken,assert_custody))
    assert_custody()
    if authorize(target) is not True:raise AudioRefused('authority_changed')
    return AudioResult(audio,rid,pid,target.conversation,target.epoch,fingerprint,speaker,profile,offset,end if end<len(text)else-1,hashlib.sha256(audio).hexdigest())

def buffer_existing_voice(upstream):
    with upstream:
        kind=str(upstream.headers.get('Content-Type','')).split(';',1)[0].strip().lower()
        if kind not in {'audio/mpeg','audio/mp3'}:raise AudioRefused('existing_voice_format')
        out=bytearray()
        while True:
            part=upstream.read(8192)
            if not part:break
            if len(out)+len(part)>MAX_AUDIO:raise AudioRefused('audio_size')
            out.extend(part)
    return bytes(out)

def send_audio(handler,result):
    handler.send_response(200)
    headers={'Content-Type':'audio/mpeg','Content-Length':str(len(result.audio)),'Cache-Control':'no-store',
        'X-Biggy-Request':result.request_id,'X-Biggy-Playback':result.playback_id,'X-Biggy-Conversation':result.conversation,
        'X-Biggy-Epoch':result.epoch,'X-Biggy-Reply-SHA256':result.reply_sha256,'X-Biggy-Audio-SHA256':result.audio_sha256,
        'X-Biggy-Speaker':result.speaker,'X-Biggy-Voice-Profile':result.voice_profile,'X-Biggy-Offset':str(result.offset),'X-Biggy-Next-Offset':str(result.next_offset)}
    for key,value in headers.items():handler.send_header(key,value)
    with span(result.request_id,'audio_response_write'):
        handler.end_headers();handler.wfile.write(result.audio)
