"""Fixed accepted-request browser ACK under the existing API lease only."""
import hashlib,hmac,time
from pathlib import Path
from api.result_audio_chunks import ChunkStore,ChunkRefused
TEXT='Got it.'
class AckRefused(ValueError):pass

class AckGate:
    def __init__(self,owner,store,*,chief_active=lambda:True):self.owner=owner;self.store=store;self.chief_active=chief_active
    def current(self,session,body,*,receipt_only=False):
        lease=self.owner.lease or {};rid=body.get('request_id')
        if (lease.get('transport')!='browser' or lease.get('sid')!=session.session_id or body.get('session_id')!=session.session_id or lease.get('handoff')!=rid
                or not isinstance(body.get('lease'),str) or not hmac.compare_digest(lease.get('token',''),body['lease'])
                or (not receipt_only and self.owner.clock()>=lease.get('expires',0))
                or (session.session_id,rid) not in self.owner.handoffs or (self.owner.handoff_origins.get((session.session_id,rid)) or {}).get('transport')!='browser'):
            raise AckRefused('Exact admitted API browser request/lease required for its fixed ACK.')
        if not receipt_only and self.chief_active():raise AckRefused('Chief custody is active or unknown.')
        return lease
    @staticmethod
    def identity(lease):return {'sid':lease['sid'],'transport':'browser_ack','request_id':lease['handoff'],'lease_sha256':hashlib.sha256(lease['token'].encode()).hexdigest()}
    def reserve(self,session,body):
        if not isinstance(body,dict) or set(body)!={'session_id','lease','request_id'}:raise AckRefused('Fixed ACK accepts only its exact request identity.')
        with self.owner.lock:
            from api.voice_managed_authority import audio_unsettled
            if audio_unsettled(self.owner):raise AckRefused('Managed audio is active or unresolved.')
            lease=self.current(session,body)
            if lease.get('quick_ack'):raise AckRefused('Acknowledgment was already attempted. Nothing was replayed.')
            if lease.get('final_audio_started'):raise AckRefused('Final audio was already reserved; late ACK was not replayed.')
            if (session.session_id,body['request_id']) in self.owner.result_attempts:raise AckRefused('Final playback already began; late ACK was not replayed.')
            rows=[r for r in session.messages if r.get('role')=='assistant' and (r.get('voice_timing') or {}).get('request_id')==body['request_id']]
            if any((r.get('biggy_result_audio_delivery') or {}).get('state') not in (None,'not_attempted') for r in rows):raise AckRefused('Final playback already has a disposition.')
            lease['quick_ack']={'request_id':body['request_id'],'state':'attempted_unknown','stopped':False}
            self.store.reserve(session.session_id,body['request_id'],TEXT,0,self.identity(lease))
            return lease
    def check(self,session,body):
        with self.owner.lock:
            lease=self.current(session,body);ack=lease.get('quick_ack') or {}
            if ack.get('request_id')!=body['request_id'] or ack.get('state')!='attempted_unknown' or ack.get('stopped'):raise AckRefused('Acknowledgment output was stopped or changed.')
    def finish(self,session,body):
        if not isinstance(body,dict) or set(body)!={'session_id','lease','request_id','state','stopped'} or body.get('stopped') is not True or body.get('state') not in {'completed','interrupted','unknown'}:raise AckRefused('Exact ended/stopped ACK receipt required.')
        with self.owner.lock:
            lease=self.current(session,body,receipt_only=True);ack=lease.get('quick_ack') or {}
            if ack.get('request_id')!=body['request_id']:raise AckRefused('ACK was never assigned to this request.')
            if ack.get('stopped'):
                if ack.get('state')!=body['state']:raise AckRefused('ACK disposition already settled.')
                return {'ok':True,'session_id':session.session_id,'request_id':body['request_id'],'state':ack['state'],'duplicate_receipt':True,'acoustic_delivery_verified':False}
            try:self.store.finish(session.session_id,body['request_id'],TEXT,0,len(TEXT),body['state'],self.identity(lease))
            except Exception:
                if body['state']!='unknown':raise
                # No audio bytes can be retried after an uncertain generation
                # or broken journal. A stopped/unknown receipt releases only
                # this short ACK phase so the real business reply can proceed.
            ack.update(state=body['state'],stopped=True,evidence='browser_reported_playback_only')
            return {'ok':True,'session_id':session.session_id,'request_id':body['request_id'],'state':body['state'],'acoustic_delivery_verified':False}

def gate():
    from api.biggy_realtime import OWNER
    from api.config import STATE_DIR
    from api.chief_gui.native_call import call_active
    return AckGate(OWNER,ChunkStore(Path(STATE_DIR)/'biggy-realtime-ack-audio'),chief_active=call_active)

def handle(handler,operation,session,body,*,respond):
    current=gate();sent=False
    try:
        if operation=='quick-ack-finish':return respond(handler,current.finish(session,body))
        current.reserve(session,body)
        from api.biggy_realtime import open_existing_speech_audio
        check=lambda:current.check(session,body)
        deadline=time.monotonic()+40
        with open_existing_speech_audio(TEXT,{'voice_personality':'biggy'},assert_custody=check) as upstream:
            from api.complete_audio import read_complete
            audio=read_complete(upstream,max_bytes=1024*1024,check=check,deadline=deadline)
            check();handler.send_response(200);handler.send_header('Content-Type','audio/mpeg');handler.send_header('Content-Length',str(len(audio)));handler.send_header('Cache-Control','no-store');handler.send_header('X-Biggy-Ack-Request-Id',body['request_id']);handler.send_header('X-Biggy-Ack-Template-Sha256',hashlib.sha256(TEXT.encode()).hexdigest());handler.end_headers();sent=True
            for offset in range(0,len(audio),8192):check();handler.wfile.write(audio[offset:offset+8192])
        return True
    except Exception:
        if sent:handler.close_connection=True;return True
        rid=body.get('request_id') if isinstance(body,dict) else None
        with current.owner.lock:
            ack=(current.owner.lease or {}).get('quick_ack') or {};assigned=bool(rid and ack.get('request_id')==rid)
        return respond(handler,{'error':'Short accepted-request ACK is unavailable or uncertain; actual business progress is independent. Stop this ACK and do not retry it.','request_id':rid,'auto_resend':False,'business_not_cancelled':True,'ack_attempted':assigned,'ack_finish_required':assigned and not ack.get('stopped')},status=409)
