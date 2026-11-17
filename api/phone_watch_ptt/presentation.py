"""Bounded presentation of the same canonical Biggy conversation, never chat selection."""
import time,re,uuid,json
STATES={'received','processing','ready','preparing','playing','completed','failed','paused'}
VOICES={'biggy_austin','argus_alistar','device_fallback','unknown'}
def ensure(db):
    db.execute('CREATE TABLE IF NOT EXISTS watch_delivery(owner TEXT,rid TEXT,conversation TEXT,epoch TEXT,sequence INTEGER,stage TEXT,code TEXT,voice TEXT,updated_ms INTEGER,PRIMARY KEY(owner,rid))')
def record(db,target,rid,sequence,stage,code,voice='unknown',*,now_ms=None):
    if str(uuid.UUID(rid))!=rid or stage not in STATES or voice not in VOICES or isinstance(sequence,bool)or not isinstance(sequence,int)or not 0<=sequence<=1000000 or not re.fullmatch('[a-z0-9_]{1,64}',code):raise ValueError('presentation_identity')
    row=db.execute('SELECT conversation,peer,profile FROM watch_binding WHERE owner=? AND rid=?',(target.owner,rid)).fetchone()
    if row is None or tuple(row)!=(target.conversation,target.peer,target.profile):raise ValueError('presentation_scope')
    ensure(db)
    old=db.execute('SELECT sequence,epoch FROM watch_delivery WHERE owner=? AND rid=?',(target.owner,rid)).fetchone()
    if old and old[1]==target.epoch and (old[0]>sequence or (sequence>0 and old[0]==sequence)):return False
    if old and old[1]==target.epoch and sequence==0:
        prior=db.execute('SELECT stage,code FROM watch_delivery WHERE owner=? AND rid=?',(target.owner,rid)).fetchone()
        if tuple(prior)==(stage,code):return False
    db.execute('INSERT OR REPLACE INTO watch_delivery VALUES(?,?,?,?,?,?,?,?,?)',(target.owner,rid,target.conversation,target.epoch,sequence,stage,code,voice,now_ms or int(time.time()*1000)))
    return True

def latest(db,*,get_session,session_visible,controller=None):
    # GUI authorization is its EXISTING ordinary session/profile visibility, not a fabricated watch grant.
    try:rows=db.execute('SELECT owner,rid,conversation,stage,code,voice,updated_ms FROM watch_delivery ORDER BY updated_ms DESC LIMIT 8').fetchall()
    except Exception:return None
    for owner,rid,sid,stage,code,voice,updated in rows:
        try:session=get_session(sid)
        except (KeyError,ValueError,TypeError):continue
        if getattr(session,'profile',None)!='biggy'or not session_visible(session):continue
        binding=db.execute('SELECT profile,conversation,native_thread_id,native_turn_id FROM watch_binding WHERE owner=? AND rid=?',(owner,rid)).fetchone()
        if binding is None or tuple(binding[:2])!=('biggy',sid):continue
        messages=getattr(session,'messages',[])or[];pair=None;matches=0
        for i,row in enumerate(messages):
            if i and isinstance(row,dict)and row.get('role')=='assistant'and(row.get('voice_timing')or{}).get('request_id')==rid:
                timing=row.get('voice_timing')or{}
                if any(binding[j]and timing.get(key)!=binding[j]for j,key in [(2,'native_thread_id'),(3,'native_turn_id')]):continue
                matches+=1
                before=messages[i-1]
                if before.get('role')=='user'and isinstance(before.get('content'),str)and isinstance(row.get('content'),str):pair=(before['content'],row['content'])
        if matches>1:continue
        if pair is None:
            if stage not in {'received','processing','failed'}:continue
            pair=('','')
        question,reply=pair
        # An assistant row alone can precede verified terminal settlement.
        # Keep text visible; promote it only with the exact completed ledger.
        if pair!=('','') and stage in {'received','processing','ready','completed'}:
            terminal=db.execute('SELECT state FROM requests WHERE owner=? AND rid=?',(owner,rid)).fetchone()
            if terminal is not None and terminal[0]=='complete':
                if stage in {'received','processing'}:stage='ready'
            elif stage in {'ready','completed'}:stage='processing'
        if len(reply.encode())>10000:continue
        from .existing_webui import Target
        from .output_selection import projection
        from datetime import datetime,timezone
        full=db.execute('SELECT peer,epoch FROM watch_binding WHERE owner=? AND rid=?',(owner,rid)).fetchone()
        target=Target(owner,'biggy',sid,full[0],full[1],datetime.fromtimestamp(0,timezone.utc))
        selected=projection(db,target,rid,controller)
        return {'schema':'biggy.watch.turn.v1','profile':'biggy','request_id':rid,'session_id':sid,'title':str(getattr(session,'title',sid))[:180],
            'question':question[:2000],'reply':reply,'stage':stage,'code':code,'voice':voice,'updated_at_ms':updated,'output':selected}
    return None
