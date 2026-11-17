"""Preserve the separate governed Smedley review voice lane.

A prepared summary is metadata on its original completed assistant row. It is
never a new dialog turn, a Biggy ordinary row, or a caller supplied speech body.
"""
import hashlib,hmac,json
from api.project_review_speech import review_speech_candidate,SMEDLEY_REVIEW_VOICE_ID
class ReviewOutputRefused(ValueError):pass

def sha(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def prepared_record(project_id,session_id,candidate,speech):
    if (not isinstance(speech,dict) or speech.get('id')!=candidate.get('id') or speech.get('voice_id')!=SMEDLEY_REVIEW_VOICE_ID or speech.get('assistant_identity')!='smedley' or not isinstance(speech.get('text'),str) or not 1<=len(speech['text'])<=650):raise ReviewOutputRefused('Exact bounded prepared Smedley summary required.')
    value={'project_id':project_id,'session_id':session_id,'reply_id':candidate['id'],'candidate_sha256':sha(candidate),'text':speech['text'],'voice_id':SMEDLEY_REVIEW_VOICE_ID,'assistant_identity':'smedley'}
    return {**value,'prepared_sha256':sha(value)}

def retain(handler,project,session_id,candidate,speech):
    from api import routes
    writer=routes._get_session_agent_lock(session_id)
    if not writer.acquire(blocking=False):raise ReviewOutputRefused('Review writer is busy; no summary was admitted.')
    try:
        if not routes._authorize_biggy_smedley_review_dialog_access(handler,project,session_id,emit_error=False):raise ReviewOutputRefused('Review access changed.')
        session=routes.get_session(session_id);current=review_speech_candidate(routes._biggy_project_review_dialog_payload(session))
        if not current or current!=candidate or not session.messages or session.messages[-1].get('role')!='assistant':raise ReviewOutputRefused('Current completed review reply changed.')
        record=prepared_record(str(project['project_id']),session_id,candidate,speech)
        row=session.messages[-1]
        prior=row.get('review_prepared_speech')
        if prior and prior!=record:raise ReviewOutputRefused('This review reply already has a different prepared summary. No automatic replacement.')
        row['review_prepared_speech']=record;session.save()
        return {**speech,'session_id':session_id,'output_selector':{k:record[k] for k in ('project_id','reply_id','prepared_sha256')}}
    finally:writer.release()

def source(handler,sid,selector):
    from api import routes
    if not isinstance(selector,dict) or set(selector)!={'project_id','reply_id','prepared_sha256'}:raise ReviewOutputRefused('Exact prepared review selector required.')
    project=next((p for p in routes.load_projects() if str(p.get('project_id') or '')==selector['project_id']),None)
    if not routes._authorize_biggy_smedley_review_dialog_access(handler,project,sid,emit_error=False):raise ReviewOutputRefused('Current review access unavailable.')
    session=routes.get_session(sid);candidate=review_speech_candidate(routes._biggy_project_review_dialog_payload(session))
    if not candidate or candidate['id']!=selector['reply_id'] or not session.messages or session.messages[-1].get('role')!='assistant':raise ReviewOutputRefused('Current completed review candidate changed.')
    row=session.messages[-1];record=row.get('review_prepared_speech')
    if not isinstance(record,dict):raise ReviewOutputRefused('No retained prepared summary exists.')
    expected=prepared_record(selector['project_id'],sid,candidate,{'id':candidate['id'],'text':record.get('text'),'voice_id':record.get('voice_id'),'assistant_identity':record.get('assistant_identity')})
    if record!=expected or not isinstance(selector['prepared_sha256'],str) or not hmac.compare_digest(expected['prepared_sha256'],selector['prepared_sha256']):raise ReviewOutputRefused('Prepared review source identity changed.')
    return {'row':row,'index':len(session.messages)-1,'text':record['text'],'binding':sha({'prepared':record,'candidate':candidate}),'request_id':'review_speech:'+record['prepared_sha256']}

