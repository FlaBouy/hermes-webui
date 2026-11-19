"""Staged fixed-loopback exact owner-example selector; returns no commands or new authority."""
import hashlib,json,urllib.request
PID='proc-ae736f10474b2e91'
REV='f269783ca0eb6ed3dfc0df51ffd6d21088eccbbc6b06381876bc29046f569d3c'
REVIEW='rev-822bd66b0b287061'
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def get(path):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open('http://127.0.0.1:8840'+path,timeout=1.5) as r:
        raw=r.read(131073)
        if r.status!=200 or len(raw)>131072:raise ValueError('bounded local source unavailable')
        return json.loads(raw)
def normalize(s):return s.strip().removesuffix('.').casefold()
def select(text,read=get):
    if not isinstance(text,str) or normalize(text)!='open sentinel':return None
    # A supported exact owner example only; not a keyword/topic router.
    status=read('/v1/status'); rows=read('/v1/procedures').get('procedures')
    if not isinstance(rows,list):raise ValueError('invalid procedure source')
    found=[p for p in rows if p.get('procedure_id')==PID]
    if len(found)!=1:raise ValueError('owner procedure unavailable')
    p=found[0]
    if normalize(text) not in [normalize(s) for s in p.get('example_requests',[]) if isinstance(s,str)]:raise ValueError('owner example changed')
    if p.get('owner_defined') is not True or p.get('task_key')!='open-sentinel':raise ValueError('owner definition changed')
    if p.get('revision')!=REV or p.get('approval_state')!='approved' or p.get('reviewed_by')!='owner':raise ValueError('procedure not currently approved')
    review=p.get('review') or {}
    if review.get('revision')!=REV or review.get('review_id')!=REVIEW or not p.get('verified_outcomes'):raise ValueError('review/evidence unavailable')
    # Store already qualifies evidence against the current subject. Pin and recheck it for delegation.
    subject=p.get('version',{}).get('subject')
    if not isinstance(subject,dict) or not all(subject.get(k) for k in ('voice_code_sha256','persona_sha256','tools_sha256')):raise ValueError('subject unavailable')
    if status.get('flags',{}).get('cognitive_reads') is not True or any(status.get('integrity',{}).get(k,{}).get('ok') is not True for k in ('outcomes','proposals','memories')):raise ValueError('Core integrity unavailable')
    keys=('voice_code_sha256','persona_sha256','tools_sha256')
    if any(status.get('subject',{}).get(k)!=subject[k] for k in keys):raise ValueError('subject mismatch')
    after=read('/v1/status')
    if any(after.get('subject',{}).get(k)!=subject[k] for k in keys):raise ValueError('subject changed')
    packet={'schema':'biggy.typed-owner-procedure.v1','procedure_id':PID,'revision':REV,'review_id':REVIEW,
        'subject':subject,'evidence':p['verified_outcomes'],'request_sha256':hashlib.sha256(text.encode()).hexdigest(),
        'memory_context':True,'no_effect':True,'source':'http://127.0.0.1:8840/v1/procedures'}
    return packet
