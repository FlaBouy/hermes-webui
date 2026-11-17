"""Durable at-most-once synthesis chunks of one exact retained result.

Unknown attempts never grant a retry. Only contiguous completed chunks count as
heard; text and boundaries are derived on the server, never from client prose.
"""
from __future__ import annotations
import hashlib,json,os,re,threading,uuid
from pathlib import Path
MAX_SEGMENT=2500
MAX_RESULT=24000
_LOCK=threading.RLock()
class ChunkRefused(ValueError):pass

def segment(text,offset,*,limit=MAX_SEGMENT):
    if not isinstance(text,str) or not text.strip() or len(text)>MAX_RESULT:raise ChunkRefused('Retained speech text is empty or oversized.')
    if type(offset) is not int or not 0<=offset<len(text):raise ChunkRefused('Invalid retained-result offset.')
    if type(limit) is not int or not 1<=limit<=MAX_SEGMENT:raise ChunkRefused('Invalid server speech segment bound.')
    end=min(offset+limit,len(text))
    if end<len(text):
        matches=list(re.finditer(r'[.!?](?:\s|$)|\n|\s',text[offset:end]))
        if matches and matches[-1].end()>=limit//2:end=offset+matches[-1].end()
    return text[offset:end],end

def identity(lease):
    return {k:lease.get(k) for k in ('sid','transport','press_id','selection_epoch','transferred_turn_id')}
class ChunkStore:
    def __init__(self,root):self.root=Path(root)
    def path(self,sid,rid):return self.root/(hashlib.sha256((sid+':'+rid).encode()).hexdigest()+'.json')
    def _read(self,sid,rid):
        p=self.path(sid,rid)
        try:
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(fd) as f:
                st=os.fstat(f.fileno())
                if st.st_size>65536 or st.st_uid!=os.getuid() or st.st_mode&0o077:raise ChunkRefused('Audio receipt custody unavailable.')
                v=json.load(f)
        except FileNotFoundError:return None
        if not isinstance(v,dict) or v.get('session_id')!=sid or v.get('request_id')!=rid or not isinstance(v.get('chunks'),list):raise ChunkRefused('Audio receipt identity unavailable.')
        return v
    def _save(self,v,*,initial=False):
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700);p=self.path(v['session_id'],v['request_id'])
        if initial:
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w') as f:json.dump(v,f);f.flush();os.fsync(f.fileno())
        else:
            tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
            try:
                fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,'w') as f:json.dump(v,f);f.flush();os.fsync(f.fileno())
                os.replace(tmp,p)
            finally:
                try:tmp.unlink()
                except FileNotFoundError:pass
        fd=os.open(self.root,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def reserve(self,sid,rid,text,offset,owner,*,mode="chunks"):
        part,end=segment(text,offset,limit=760 if owner.get('engine')=='sidecar' else MAX_SEGMENT) # Validate before creating/reserving anything.
        if mode not in {"chunks","legacy"} or mode=="legacy" and (offset!=0 or end!=len(text)):raise ChunkRefused("Legacy result requires one bounded complete segment.")
        with _LOCK:
            v=self._read(sid,rid);digest=hashlib.sha256(text.encode()).hexdigest()
            if v is None:
                if offset!=0:raise ChunkRefused('First retained-result offset must be zero.')
                v={'version':1,'mode':mode,'session_id':sid,'request_id':rid,'text_sha256':digest,'total_chars':len(text),'owner':owner,'chunks':[]}
                self._save(v,initial=True)
            if v.get('mode')!=mode:raise ChunkRefused('Result playback mode already reserved; nothing was replayed.')
            if v['owner']!=owner or v['text_sha256']!=digest or v['total_chars']!=len(text):raise ChunkRefused('Retained result or selection changed.')
            chunks=v['chunks']
            if chunks and (chunks[-1]['state']!='completed' or offset!=chunks[-1]['next_offset']):raise ChunkRefused('Prior chunk is uncertain, duplicate or out of order. Nothing was replayed.')
            if not chunks and offset!=0:raise ChunkRefused('Missing completed speech prefix.')
            chunks.append({'offset':offset,'next_offset':end,'state':'attempted_unknown'});self._save(v)
            return {'text':part,'offset':offset,'next_offset':end,'total_chars':len(text)}
    def finish(self,sid,rid,text,offset,next_offset,state,owner):
        if state not in {'completed','interrupted','unknown'}:raise ChunkRefused('Invalid chunk playback disposition.')
        _,end=segment(text,offset,limit=760 if owner.get('engine')=='sidecar' else MAX_SEGMENT)
        if type(next_offset) is not int or next_offset!=end:raise ChunkRefused('Chunk boundary changed.')
        with _LOCK:
            v=self._read(sid,rid)
            if not v or v['owner']!=owner or v['text_sha256']!=hashlib.sha256(text.encode()).hexdigest():raise ChunkRefused('Chunk playback identity unavailable.')
            matches=[r for r in v['chunks'] if r['offset']==offset and r['next_offset']==end]
            if len(matches)!=1:raise ChunkRefused('Chunk playback was never attempted.')
            r=matches[0]
            if r['state']!='attempted_unknown' and r['state']!=state:raise ChunkRefused('Chunk playback already terminal.')
            r['state']=state;self._save(v)
            return self.progress(sid,rid,text)
    def progress(self,sid,rid,text):
        with _LOCK:
            v=self._read(sid,rid)
            if v is None:return None
            if v['text_sha256']!=hashlib.sha256(text.encode()).hexdigest() or v['total_chars']!=len(text):raise ChunkRefused('Retained speech changed.')
            end=0
            for r in v['chunks']:
                if r['offset']!=end or r['state']!='completed':break
                end=r['next_offset']
            return {'mode':v.get('mode'),'completed_chars':end,'total_chars':len(text),'complete':end==len(text),'completed_playback_text':text[:end]}
    def reserve_generation(self,sid,rid,text,offset,next_offset,owner):
        """One server generation for an already reserved output-only segment."""
        _,end=segment(text,offset,limit=760 if owner.get('engine')=='sidecar' else MAX_SEGMENT)
        if next_offset!=end:raise ChunkRefused('Output generation boundary changed.')
        with _LOCK:
            value=self._read(sid,rid)
            if not value or value['owner']!=owner or value['text_sha256']!=hashlib.sha256(text.encode()).hexdigest():raise ChunkRefused('Output generation identity changed.')
            matches=[r for r in value['chunks'] if r['offset']==offset and r['next_offset']==end]
            if len(matches)!=1 or matches[0]['state']!='attempted_unknown' or matches[0].get('generation_state'):raise ChunkRefused('Audio generation was already attempted or never reserved; no replay.')
            matches[0]['generation_state']='attempted_unknown';self._save(value)
    def attach_sidecar_operation(self,sid,rid,offset,operation):
        with _LOCK:
            value=self._read(sid,rid)
            rows=[r for r in (value or {}).get('chunks',[]) if r['offset']==offset]
            if len(rows)!=1 or not rows[0].get('generation_state') or rows[0].get('sidecar_operation'):raise ChunkRefused('Managed sidecar generation is unavailable or already assigned.')
            rows[0]['sidecar_operation']={**operation,'offset':rows[0]['offset'],'next_offset':rows[0]['next_offset']};self._save(value)
    def sidecar_operations(self,sid,rid):
        with _LOCK:
            value=self._read(sid,rid)
            return [dict(row['sidecar_operation']) for row in (value or {}).get('chunks',[]) if row.get('sidecar_operation')]
    def record_sidecar_terminal(self,sid,rid,operation_id,receipt):
        with _LOCK:
            value=self._read(sid,rid)
            rows=[row for row in (value or {}).get('chunks',[]) if (row.get('sidecar_operation') or {}).get('operation_id')==operation_id]
            if len(rows)!=1:raise ChunkRefused('Managed sidecar operation is not retained.')
            op=rows[0]['sidecar_operation']
            if receipt.get('terminal') is not True or any(receipt.get(k)!=op.get(k) for k in ('operation_id','request_digest','reservation_epoch')):raise ChunkRefused('Managed sidecar terminal proof mismatch.')
            op['terminal_receipt']={k:receipt.get(k) for k in ('operation_id','request_digest','reservation_epoch','state','terminal','waited','returncode','playback_started_at','evidence')};self._save(value)

def store():
    from api.config import STATE_DIR
    return ChunkStore(Path(STATE_DIR)/'biggy-realtime-result-audio')
