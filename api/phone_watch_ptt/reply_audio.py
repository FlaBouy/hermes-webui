"""Existing Biggy voice audio for one authorized retained watch reply. No model operation."""
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib,re,uuid,threading,time,struct,queue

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

def prepare_retained_reply(body,target,*,read_status,authorize,acquire_custody,speaker_for=lambda:'biggy',voice_key_for=lambda:'existing'):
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
    def check():
        assert_custody()
        if authorize(target) is not True:raise AudioRefused('authority_changed')
    meta=AudioResult(b'',rid,pid,target.conversation,target.epoch,fingerprint,speaker,profile,offset,end if end<len(text)else-1,'')
    return meta,spoken,key,check

def render_retained_reply(body,target,*,render_audio,cache=CACHE,**options):
    return render_prepared(prepare_retained_reply(body,target,**options),render_audio=render_audio,cache=cache)

def render_prepared(prepared,*,render_audio,cache=CACHE):
    meta,spoken,key,check=prepared
    with span(meta.request_id,'audio_render'):
        audio=cache.obtain(key,lambda:render_audio(spoken,check))
    check()
    return AudioResult(audio,meta.request_id,meta.playback_id,meta.conversation,meta.epoch,meta.reply_sha256,meta.speaker,meta.voice_profile,meta.offset,meta.next_offset,hashlib.sha256(audio).hexdigest())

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


# Negotiated only. Legacy phones retain the full-MP3/digest path above.
STREAM_TYPE='application/vnd.biggy.audio-stream-v1'
STREAM_CHUNK=4096
STREAM_MAX=2*1024*1024
STREAM_SECONDS=70
STREAM_SLOTS=threading.BoundedSemaphore(2)

def stream_identity(meta):
    # Fixed, newline-delimited UTF-8 fields, also verified by the phone against
    # its retained turn. UUID/digest/offset validation occurs before this point.
    return '\n'.join((meta.request_id,meta.playback_id,meta.conversation,meta.epoch,
        meta.reply_sha256,meta.speaker,meta.voice_profile,str(meta.offset),str(meta.next_offset))).encode()

def send_progressive_audio(handler,prepared,open_audio):
    """Bounded authenticated frames. Only handler thread reads authority/SQLite.

    Provider reader owns no authority/state APIs. A two-chunk queue lets the
    handler check custody/deadline every 100ms while provider I/O is blocked.
    No terminal means failure; after headers we close, never append JSON.
    """
    meta,spoken,_,check=prepared
    if not STREAM_SLOTS.acquire(blocking=False):raise AudioRefused('audio_busy')
    upstream=None;reader=None;headers=False;done=threading.Event();items=queue.Queue(2)
    started=time.monotonic();old_timeout=None
    def guard():
        if time.monotonic()-started>=STREAM_SECONDS:raise AudioRefused('audio_deadline')
        check()
    try:
        guard();upstream=open_audio(spoken,check);guard()
        kind=str(upstream.headers.get('Content-Type','')).split(';',1)[0].strip().lower()
        if kind not in {'audio/mpeg','audio/mp3'}:raise AudioRefused('existing_voice_format')
        def put(value):
            while not done.is_set():
                try:items.put(value,timeout=.1);return
                except queue.Full:pass
        def read_provider():
            try:
                read=getattr(upstream,'read1',None) or upstream.read
                while not done.is_set():
                    part=read(STREAM_CHUNK)
                    if not part:put(None);return
                    if not isinstance(part,bytes) or len(part)>STREAM_CHUNK:raise AudioRefused('audio_chunk')
                    put(part)
            except Exception:put(AudioRefused('audio_upstream'))
        reader=threading.Thread(target=read_provider,name='watch-audio-reader',daemon=True);reader.start()
        handler.close_connection=True
        if hasattr(handler,'connection'):
            old_timeout=handler.connection.gettimeout();handler.connection.settimeout(1)
        handler.send_response(200)
        fields={'Content-Type':STREAM_TYPE,'Cache-Control':'no-store','Connection':'close',
            'X-Biggy-Request':meta.request_id,'X-Biggy-Playback':meta.playback_id,
            'X-Biggy-Conversation':meta.conversation,'X-Biggy-Epoch':meta.epoch,
            'X-Biggy-Reply-SHA256':meta.reply_sha256,'X-Biggy-Speaker':meta.speaker,
            'X-Biggy-Voice-Profile':meta.voice_profile,'X-Biggy-Offset':str(meta.offset),
            'X-Biggy-Next-Offset':str(meta.next_offset)}
        for k,v in fields.items():handler.send_header(k,v)
        headers=True;handler.end_headers()
        seed=hashlib.sha256(stream_identity(meta)).digest();chain=seed;whole=hashlib.sha256();total=0;sequence=0
        handler.wfile.write(b'BAS1'+seed);handler.wfile.flush()
        while True:
            guard()
            try:part=items.get(timeout=.1)
            except queue.Empty:continue
            guard()
            if isinstance(part,Exception):raise part
            if part is None:break
            total+=len(part)
            if not 0<total<=STREAM_MAX or sequence>=4096:raise AudioRefused('audio_size')
            whole.update(part)
            prefix=struct.pack('>BII',1,sequence,len(part))
            digest=hashlib.sha256(part).digest()
            chain=hashlib.sha256(chain+prefix+digest).digest()
            handler.wfile.write(prefix+digest+chain+part);handler.wfile.flush();sequence+=1
        guard()
        if total==0:raise AudioRefused('audio_size')
        # Terminal binds full digest, byte count and number of verified chunks.
        prefix=struct.pack('>BII',2,sequence,total);digest=whole.digest()
        terminal=hashlib.sha256(chain+prefix+digest).digest()
        handler.wfile.write(prefix+digest+terminal);handler.wfile.flush()
        return True
    except Exception:
        if not headers:raise
        handler.close_connection=True
        return False
    finally:
        done.set()
        # HTTPResponse.close may block behind a concurrent read1. Never let
        # provider cleanup hold the authority/SQLite handler or emit late JSON.
        # Its slot is retained until both the reader and close actually exit.
        if upstream is not None:
            def cleanup():
                try:
                    try:upstream.close()
                    except Exception:pass
                    if reader is not None:reader.join()
                finally:STREAM_SLOTS.release()
            threading.Thread(target=cleanup,name='watch-audio-cleanup',daemon=True).start()
        else:STREAM_SLOTS.release()
        if hasattr(handler,'connection'):
            try:handler.connection.settimeout(old_timeout)
            except Exception:pass

def guarded_existing_voice(open_audio,check,*,clock=time.monotonic):
    """New GUI buffer: handler checks custody during blocked provider I/O.
    Reader/close threads own I/O only; shared bounded slot survives blocked close.
    Legacy Phone buffering remains unchanged.
    """
    if not STREAM_SLOTS.acquire(blocking=False):raise AudioRefused('audio_busy')
    started=clock();upstream=None;reader=None;done=threading.Event();items=queue.Queue(2)
    def guard():
        if clock()-started>=STREAM_SECONDS:raise AudioRefused('audio_deadline')
        check()
    def put(item):
        while not done.is_set():
            try:items.put(item,timeout=.1);return
            except queue.Full:pass
    try:
        guard();upstream=open_audio();guard()
        kind=str(upstream.headers.get('Content-Type','')).split(';',1)[0].strip().lower()
        if kind not in {'audio/mpeg','audio/mp3'}:raise AudioRefused('existing_voice_format')
        def read_provider():
            try:
                read=getattr(upstream,'read1',None)or upstream.read
                while not done.is_set():
                    part=read(STREAM_CHUNK)
                    if not part:put(None);return
                    if not isinstance(part,bytes)or len(part)>STREAM_CHUNK:raise AudioRefused('audio_chunk')
                    put(part)
            except Exception:put(AudioRefused('audio_upstream'))
        reader=threading.Thread(target=read_provider,name='gui-audio-reader',daemon=True);reader.start()
        out=bytearray();chunks=0
        while True:
            guard()
            try:part=items.get(timeout=.1)
            except queue.Empty:continue
            guard()
            if isinstance(part,Exception):raise part
            if part is None:break
            chunks+=1
            if len(out)+len(part)>STREAM_MAX or chunks>4096:raise AudioRefused('audio_size')
            out.extend(part)
        guard()
        if not out:raise AudioRefused('audio_size')
        return bytes(out)
    finally:
        done.set()
        if upstream is not None:
            def cleanup():
                try:
                    try:upstream.close()
                    except Exception:pass
                    if reader is not None:reader.join()
                finally:STREAM_SLOTS.release()
            threading.Thread(target=cleanup,name='gui-audio-cleanup',daemon=True).start()
        else:STREAM_SLOTS.release()
