"""Disposable owner gateway using the existing auth primitives, no production registration."""
import hashlib,json
from .approval_store import Denied,Uncertain,hashed
from .policy import Gate,Denied as ScanDenied
class OwnerGateway:
    def __init__(self,store,auth,*,owner,profile,origin,source_resolver,connector):
        if not owner or profile!='biggy' or not (origin.startswith('http://127.0.0.1:') or origin.startswith('http://localhost:')):raise Denied('Explicit local fixture identity required')
        self.store=store;self.auth=auth;self.owner=owner;self.profile=profile;self.origin=origin;self.resolve=source_resolver;self.connector=connector
    def identity(self,cookie,*,csrf=None,origin=None,write=False):
        info=self.auth.get_session_info(cookie)
        if not info or info.get('auth_type')!='password' or info.get('username')!=self.owner or info.get('bound_profile')!=self.profile:raise Denied('Authenticated owner/profile required')
        if write and (origin!=self.origin or not self.auth.verify_csrf_token(cookie,csrf)):raise Denied('Origin or CSRF mismatch')
        return hashed({'owner':self.owner,'profile':self.profile}),hashlib.sha256(cookie.encode()).hexdigest()
    def verify_live_source(self,body):
        source=body['source'];live=self.resolve(source['source_id'])
        if not isinstance(live,dict) or any(live.get(k)!=source.get(k) for k in ('profile','account','scope','mime','revision','provenance_hash')) or hashed(live.get('payload'))!=source['payload_hash']:raise Denied('Source no longer matches approved snapshot')
    def policy_gate(self):return Gate()
    def prepare_from_adapter(self,source_id,scanner):
        # This trusted internal adapter method is deliberately not an HTTP route.
        live=self.resolve(source_id)
        if not isinstance(live,dict) or live.get('profile')!=self.profile or live.get('scope') not in ('public','private-pii') or live.get('mime') not in ('text/plain','application/json') or live.get('encoding','identity')!='identity' or live.get('attachments'):raise Denied('Trusted source is local-only or unsupported')
        payload=live['payload'];text=json.dumps(payload,ensure_ascii=False,sort_keys=True,allow_nan=False)
        try:scan=scanner(text)
        except Exception:raise Denied('Scanner failed') from None
        if not isinstance(scan,dict) or scan.get('complete') is not True:raise Denied('Complete scan required')
        gate=self.policy_gate()
        try:candidate=gate.prepare(text,scan.get('spans'),scope=live['scope'],destination='synthetic-local-sink',complete=True,scanner_ok=True)
        except ScanDenied as error:
            reasons={'Secret or engineering content requires local handling':'This email contains content reserved for separate local handling',
                     'Internal address requires local handling':'Private routing metadata requires local handling',
                     'Internal IPv6 address requires local handling':'Private routing metadata requires local handling',
                     'Private routing metadata was not fully masked':'Private routing metadata was not fully masked; nothing was released',
                     'No verified redaction; local review required':'No sensitive spans were verified; this source remains held',
                     'Input exceeds bound':'The complete inspection text exceeds the local budget; nothing was truncated'}
            raise Denied(reasons.get(str(error),'Local policy declined source')) from None
        except (TypeError,KeyError,ValueError):raise Denied('Local policy declined source') from None
        from .presentation import mail_presentation
        presentation=mail_presentation(payload,text,scan['spans'],scan=scan,receipt=scan.get('resource_receipt')) if isinstance(payload,dict) and 'messages' in payload else None
        self.store.publish_source(source_id,live['revision'],payload,profile=live['profile'],account=live['account'],scope=live['scope'],mime=live['mime'],provenance_hash=live.get('provenance_hash'))
        return self.store.stage(source_id,live['revision'],payload,candidate.payload,candidate.binding,presentation=presentation)
    def preview(self,candidate_id,cookie):
        self.identity(cookie);body=self.store.preview(candidate_id);self.verify_live_source(body)
        return {'id':body['id'],'preview_hash':body['binding'],'payload':body['payload'],'presentation':body.get('presentation'),'destination':body['destination'],'policy':body['policy'],'state':body['state']}
    def approve(self,candidate_id,preview_hash,cookie,csrf,origin,*,reviewed=False,ttl=60):
        if reviewed is not True:raise Denied('Explicit review acknowledgment required')
        actor,session=self.identity(cookie,csrf=csrf,origin=origin,write=True);body=self.store.preview(candidate_id);self.verify_live_source(body)
        self.store.approve(candidate_id,preview_hash,actor=actor,session=session,ttl=ttl)
    def export(self,candidate_id,cookie,csrf,origin):
        actor,session=self.identity(cookie,csrf=csrf,origin=origin,write=True);body=self.store.preview(candidate_id);self.verify_live_source(body)
        reserved=self.store.claim(candidate_id,actor=actor,session=session)
        try:
            receipt=self.connector(reserved['destination'],reserved['payload'],reserved['attempt'])
            if not isinstance(receipt,dict) or receipt.get('attempt')!=reserved['attempt'] or receipt.get('payload_hash')!=hashed(reserved['payload']) or receipt.get('accepted') is not True:raise ValueError('Endpoint acknowledgment mismatch')
            self.store.finish(candidate_id,reserved['attempt'],'SENT',hashed(receipt));return {'status':'sent','attempt':reserved['attempt']}
        except Exception:
            try:self.store.finish(candidate_id,reserved['attempt'],'UNCERTAIN')
            except Exception:pass  # Durable RESERVED also refuses any automatic resend.
            raise Uncertain('Delivery requires reconciliation; approval cannot be replayed') from None
