"""Typed export adapters with trusted injected readers; live registration disabled."""
import copy,re
from .approval_store import Denied,hashed
class TypedAdapters:
    def __init__(self,ledger,*,expected_context,read_context,read_mail,read_record,record_policies=None,scan_version=None):
        self.scan_version=scan_version
        self.ledger=ledger;self.expected=copy.deepcopy(expected_context);self.context=read_context;self.mail=read_mail;self.record=read_record;self.policies=copy.deepcopy(record_policies or {})
        if set(self.expected)!={'profile','binding','account','generation'} or self.expected['profile']!='biggy' or not all(isinstance(x,str) and x for x in self.expected.values()):raise Denied('Qualified backend identity required')
    def _bound(self):
        value=self.context()
        if value!=self.expected:raise Denied('Source profile/account/authorization changed')
    def _revision(self,source_id,payload,provenance):
        with self.ledger.connection() as c:
            row=c.execute('SELECT * FROM sources WHERE id=?',(source_id,)).fetchone()
            if row is None:return 1
            old=self.ledger.source(c,source_id)
            return old['revision'] if old['payload_hash']==hashed(payload) and old.get('provenance_hash')==provenance else old['revision']+1
    def __call__(self,source_id):
        if not isinstance(source_id,str) or ':' not in source_id:raise Denied('Typed source identity required')
        kind,identity=source_id.split(':',1)
        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',identity):raise Denied('Invalid source identity')
        self._bound()
        if kind=='mail':
            result=self.mail(identity)
            if not isinstance(result,dict) or set(result)!={'packet','mime_attestation'}:raise Denied('Explicit trusted MIME attestation required')
            packet=result['packet'];attest=result['mime_attestation']
            if not isinstance(attest,dict) or attest.get('complete_mime_scan') is not True or type(attest.get('attachments_found')) is not int or attest['attachments_found']!=0 or attest.get('account')!=self.expected['account'] or attest.get('generation')!=self.expected['generation']:raise Denied('Uninspected MIME/attachments or foreign account')
            if not isinstance(packet,dict) or packet.get('schema')!='biggy.pa.mail.thread.v1' or packet.get('thread_id')!=identity or packet.get('operational_state')!='verified_read' or (type(packet.get('omitted_earlier')) is not int or packet['omitted_earlier']!=0) or packet.get('connected') is not True or bool(packet.get('error')):raise Denied('Unqualified/incomplete mail thread')
            if attest.get('schema')!='local.raw-mail-inspection.v1' or attest.get('packet_hash')!=hashed(packet):raise Denied('MIME inspection does not bind this exact packet')
            messages=packet.get('messages')
            if not isinstance(messages,list) or not messages or len(messages)>20 or type(packet.get('message_count')) is not int or packet['message_count']!=len(messages):raise Denied('Thread coverage mismatch')
            for message in messages:
                if not isinstance(message,dict) or message.get('body_truncated') is not False or message.get('body_mime')!='text/plain' or message.get('thread_id')!=identity or not isinstance(message.get('id'),str) or not message['id']:raise Denied('Uninspected body or message identity')
            payload={'thread_id':identity,'messages':copy.deepcopy(messages)};scope='private-pii';provenance=hashed({'context':self.expected,'kind':'mail-thread','id':identity,'mime':attest,'scan_policy':self.scan_version});revision=self._revision(source_id,payload,provenance)
        elif kind=='records':
            record=self.record(identity)
            if not isinstance(record,dict) or record.get('id')!=identity or type(record.get('revision')) is not int or record['revision']<1 or record.get('archived') is not False or record.get('kind') not in ('record','collection') or record.get('attachments')!=[]:raise Denied('Unqualified, archived or attached record')
            # An object's own "public" tag/field is data, never policy authority.
            scope=self.policies.get(record.get('collection_id'), 'engineering')
            if scope not in ('private-pii','engineering','financial','secret'):raise Denied('Unknown trusted project policy')
            payload=copy.deepcopy(record);revision=record['revision'];provenance=hashed({'context':self.expected,'kind':'shared-record','id':identity,'scope':scope})
        else:raise Denied('Unsupported source adapter')
        self._bound()
        return {'profile':self.expected['profile'],'account':self.expected['account'],'scope':scope,'mime':'application/json','revision':revision,'payload':payload,'provenance_hash':provenance,'encoding':'identity','attachments':[]}
