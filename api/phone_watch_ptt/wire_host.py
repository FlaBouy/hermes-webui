"""Candidate existing-host route callable, deliberately not registered/listening.
Caller supplies original authenticated handler and existing owner target resolver.
No new login/credentials/permissions/enrollment route is implemented here.
"""
import io,json,struct,uuid
from .ptt_contract.admission import Rejected

MAX_BODY=960044+16384+4
def read_utf(stream):
    prefix=stream.read(2)
    if len(prefix)!=2:raise Rejected('truncated_utf')
    size=struct.unpack('>H',prefix)[0]
    if size>128:raise Rejected('bounded_identity_required')
    value=stream.read(size)
    if len(value)!=size:raise Rejected('truncated_identity')
    # Identity fields are canonical UUID/hex ASCII, identical to Java modified UTF here.
    return value.decode('ascii')
def decode_audio(body):
    if not isinstance(body,bytes) or len(body)>MAX_BODY or len(body)<4:raise Rejected('bounded_body')
    stream=io.BytesIO(body);n=struct.unpack('>i',stream.read(4))[0]
    if not 1<=n<=16384:raise Rejected('bounded_metadata')
    header=io.BytesIO(stream.read(n))
    if header.read(5)!=bytes.fromhex('4250543101'):raise Rejected('protocol_version')
    request,epoch=read_utf(header),read_utf(header)
    fixed=header.read(16)
    if len(fixed)!=16:raise Rejected('truncated_metadata')
    created,duration,size=struct.unpack('>qii',fixed);sha=read_utf(header)
    if header.read(1):raise Rejected('trailing_metadata')
    if size!=44+duration*32 or duration not in range(250,30001):raise Rejected('bounded_audio')
    audio=stream.read(size)
    if len(audio)!=size or stream.read(1):raise Rejected('audio_boundary')
    return {'request':request,'epoch':epoch,'createdAt':created,'durationMs':duration,'wavBytes':size,'sha256':sha},audio

def handle_candidate(handler,operation,body,*,target,adapter,now):
    """Returned object is JSON-ready. Invoking this does not register an HTTP route.
    target is server-selected/admitted; never parse owner/profile/conversation from body.
    """
    if operation=='submit':
        envelope,audio=decode_audio(body);rid,epoch,sha=envelope['request'],envelope['epoch'],envelope['sha256']
        result=adapter.submit(handler,target,target.peer,envelope,audio,now=now)
    elif operation in {'status','cancel'}:
        if not isinstance(body,bytes) or len(body)>16384:raise Rejected('bounded_control')
        request=json.loads(body)
        if not isinstance(request,dict) or set(request)!={'request_id','enrollment_epoch','audio_sha256'}:raise Rejected('control_allowlist')
        rid,epoch,sha=(request[k] for k in ['request_id','enrollment_epoch','audio_sha256'])
        if str(uuid.UUID(rid))!=rid:raise Rejected('request_id')
        call=adapter.status if operation=='status' else adapter.cancel
        result=call(handler,target,target.peer,rid,epoch,sha,now=now)
    else:raise Rejected('operation_allowlist')
    return receipt_output(rid,epoch,sha,result)

def receipt_output(rid,epoch,sha,result):
    text=result.get('text','');complete=result.get('state')=='complete' and bool(text)
    # Scoped result has already passed adapter auth/binding/receipt checks.
    output={'request_id':rid,'enrollment_epoch':epoch,'audio_sha256':sha,'scope_verified':True,
            'state':result['state'],'final_answer_recorded':complete,'text':text,
            'detail':str(result.get('reason') or ('Existing scoped final answer' if complete else 'Existing scoped receipt'))[:256]}
    if len(json.dumps(output,ensure_ascii=False).encode())>16384:raise Rejected('bounded_response')
    return output
