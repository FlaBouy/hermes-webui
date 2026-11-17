"""Routes must be mounted after existing check_auth and POST CSRF gate."""
import json
from urllib.parse import parse_qs
from api.chief_call import store, CallStore

def strict_json(handler, safe_content_length):
    length=safe_content_length(handler,9000)
    def pairs(values):
        result={}
        for key,value in values:
            if key in result:raise ValueError('duplicate_call_body_key')
            result[key]=value
        return result
    try:return json.loads(handler.rfile.read(length).decode('utf-8'),object_pairs_hook=pairs)
    except ValueError:raise ValueError('invalid_or_duplicate_call_json')

def handle(handler, parsed, method, read_json, respond):
    try:
        service=store(); suffix=parsed.path.removeprefix('/api/chief/call')
        if method=='POST':
            if handler.headers.get('Transfer-Encoding'):
                handler.close_connection=True;raise ValueError('call_transfer_encoding_not_allowed')
            body=read_json(handler)
            if not isinstance(body,dict):raise ValueError('invalid_call_body')
            if suffix in ('/start','/end') and set(body)=={'call_id'}:
                job=getattr(service,suffix[1:])(body['call_id'])
            elif suffix=='/turn' and set(body)=={'call_id','turn_id','text'}:
                job=service.turn(body['call_id'],body['turn_id'],body['text'])
            elif suffix=='/core-turn':job=service.core_turn(body)
            else:raise ValueError('invalid_call_action')
        elif method=='GET' and suffix=='/turn':
            values=parse_qs(parsed.query)
            if set(values)!={'call_id','turn_id'} or any(len(v)!=1 for v in values.values()):raise ValueError('invalid_call_query')
            job=service.get(values['call_id'][0],values['turn_id'][0])
        else:raise ValueError('invalid_call_action')
        return respond(CallStore.public(job),200)
    except ValueError as exc:
        handler.close_connection=True
        return respond({'error':str(exc),'auto_resend':False},409)
    except Exception:
        handler.close_connection=True
        return respond({'error':'chief_call_unavailable','auto_resend':False},503)
