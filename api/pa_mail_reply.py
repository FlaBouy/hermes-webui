"""Bounded Gmail reply metadata; no caller-supplied recipient or thread headers."""
import base64,hashlib,json,re
from email.mime.text import MIMEText

ACCOUNT='flabouy@gmail.com'
HEADER_NAMES=('From','Reply-To','Subject','Message-ID','References','In-Reply-To')
MESSAGE_ID=re.compile(r"<[A-Za-z0-9.!#$%&'*+\-/=?^_`{|}~]+@[A-Za-z0-9.-]+>")
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def _ids(text):
    if not isinstance(text,str) or len(text)>16000 or any(ord(c)<32 and c not in '\t' for c in text):raise ValueError('Unsupported reply references')
    parts=text.split()
    if len(parts)>50 or any(not MESSAGE_ID.fullmatch(x) for x in parts):raise ValueError('Unsupported reply references')
    return parts

def _metadata(source,thread_id,message_id=None):
    thread_id=source._safe_id(thread_id,'thread id')
    thread=source._google_service('gmail','v1').users().threads().get(userId='me',id=thread_id,format='metadata',metadataHeaders=list(HEADER_NAMES)).execute(num_retries=0)
    if not isinstance(thread,dict) or thread.get('id')!=thread_id:raise ValueError('Thread identity mismatch')
    messages=thread.get('messages')
    if not isinstance(messages,list) or not 0<len(messages)<=100:raise ValueError('Choose a bounded nonempty thread')
    ids=[]
    for item in messages:
        if not isinstance(item,dict) or item.get('threadId')!=thread_id:raise ValueError('Message thread mismatch')
        ids.append(source._safe_id(item.get('id'),'message id'))
    if len(set(ids))!=len(ids):raise ValueError('Ambiguous message identity')
    if message_id is None:
        # Gmail returns the ordered thread. Drafts are not incoming reply targets.
        incoming=[m for m in messages if 'DRAFT' not in m.get('labelIds',[])]
        if not incoming:raise ValueError('Choose a received message')
        item=incoming[-1]
    else:
        message_id=source._safe_id(message_id,'message id')
        matches=[m for m in messages if m['id']==message_id]
        if len(matches)!=1:raise ValueError('Selected message no longer belongs to this thread')
        item=matches[0]
    if 'DRAFT' in item.get('labelIds',[]):raise ValueError('A draft is not a reply target')
    headers={}
    raw=(item.get('payload')or{}).get('headers')
    if not isinstance(raw,list):raise ValueError('Reply headers unavailable')
    for h in raw:
        if not isinstance(h,dict) or not isinstance(h.get('name'),str) or not isinstance(h.get('value'),str):raise ValueError('Malformed reply headers')
        name=h['name'].lower()
        if name in {n.lower() for n in HEADER_NAMES}:
            if name in headers:raise ValueError('Duplicate reply headers')
            value=h['value']
            if len(value)>16000 or any(ord(c)<32 or ord(c)==127 for c in value):raise ValueError('Unsupported reply header')
            headers[name]=value
    senders=source._email_list(headers.get('from',''),'original sender',required=True)
    if len(senders)!=1:raise ValueError('Ambiguous original sender')
    recipients=source._email_list(headers.get('reply-to',headers.get('from','')),'reply recipient',required=True)
    if len(recipients)!=1 or recipients[0].casefold()==ACCOUNT:raise ValueError('Choose a received message with one reply recipient')
    parent=headers.get('message-id','')
    if not MESSAGE_ID.fullmatch(parent):raise ValueError('A valid original Message-ID is required')
    references=_ids(headers.get('references','')) or _ids(headers.get('in-reply-to',''))
    references=list(dict.fromkeys(references+[parent]))
    subject=headers.get('subject','')
    if len(subject)>998:raise ValueError('Subject too long')
    # Preserve the exact trusted Subject, including an existing Re: prefix.
    projection={'thread_id':thread_id,'message_id':item['id'],'history_id':thread.get('historyId'),
                'thread_messages':ids,'headers':headers,'to':recipients[0],'subject':subject,
                'in_reply_to':parent,'references':' '.join(references)}
    return projection

def context(source,thread_id,message_id=None):
    from api.profiles import get_active_hermes_home
    home=get_active_hermes_home();binding=source._daily_profile(home);fence=source._daily_fence();account=source._daily_account()
    if account!='google:'+hashlib.sha256(ACCOUNT.encode()).hexdigest()[:24]:raise PermissionError('Existing FlaBouy Gmail account required')
    meta=_metadata(source,thread_id,message_id);source._mail_panel_bound(home,binding,account,fence)
    expected={'binding_id':binding,'account_id':account,'generation':source._daily_generation(home,account,fence)}
    return {'schema':'biggy.mail.reply-context.v1','expected':expected,'thread_id':meta['thread_id'],
            'message_id':meta['message_id'],'metadata_hash':digest(meta),'to':meta['to'],'subject':meta['subject']}

def build(source,ref,body,expected):
    if not isinstance(ref,dict) or set(ref)!={'schema','expected','thread_id','message_id','metadata_hash','to','subject'} or ref.get('schema')!='biggy.mail.reply-context.v1':raise ValueError('Exact selected reply context required')
    current=context(source,ref['thread_id'],ref['message_id'])
    if current!=ref or current['expected']!=expected:raise PermissionError('Selected message or account changed; read it again')
    meta=_metadata(source,ref['thread_id'],ref['message_id'])
    if digest(meta)!=ref['metadata_hash']:raise PermissionError('Selected message changed; read it again')
    if not isinstance(body,str):raise ValueError('Plain-text reply body required')
    text=source._clean_text(body,'body',maximum=50000,required=True)
    message=MIMEText(text,'plain','utf-8');message['To']=meta['to'];message['Subject']=meta['subject']
    message['In-Reply-To']=meta['in_reply_to'];message['References']=meta['references']
    return {'raw':base64.urlsafe_b64encode(message.as_bytes()).decode('ascii'),'threadId':meta['thread_id']},meta

def verify_review(review,meta):
    if not review['supported'] or any(review.get(k)!=meta[k] for k in ('thread_id','to','subject','in_reply_to','references')):raise ValueError('Created reply threading could not be verified')
