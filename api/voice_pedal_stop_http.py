"""Exact local pedal Stop transport; no general sidecar or WebUI authority."""
import ipaddress,json
from api.voice_pedal_stop_gate import PedalStopRefused

def _object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('duplicate JSON key')
        result[key]=value
    return result

def handle(handler,path,registry,*,respond):
    try:local=ipaddress.ip_address(handler.client_address[0]).is_loopback
    except Exception:local=False
    if (not local or '?' in handler.path or any(handler.headers.get(k) is not None for k in ('Origin','Referer','Forwarded','X-Forwarded-For','X-Real-IP'))
        or any(key.lower().startswith('sec-fetch-') for key in handler.headers)):
        return respond(403,{'error':'Local pedal control required.','auto_resend':False})
    auth=handler.headers.get_all('Authorization') or []
    lengths=handler.headers.get_all('Content-Length') or []
    if (len(auth)!=1 or not auth[0].startswith('Bearer ') or len(lengths)!=1 or not lengths[0].isascii()
        or not lengths[0].isdecimal() or not 0<int(lengths[0])<=4096 or handler.headers.get('Transfer-Encoding') is not None
        or handler.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/json'):
        return respond(400,{'error':'Invalid pedal control request.','auto_resend':False})
    if registry is None:return respond(503,{'error':'Pedal control unavailable.','auto_resend':False})
    try:
        credential=auth[0][7:];registry._auth(credential)
        body=json.loads(handler.rfile.read(int(lengths[0])),object_pairs_hook=_object)
        value=registry.register(credential,body) if path=='/ptt/pedal-stop/register' else registry.stop(credential,body) if path=='/ptt/pedal-stop/edge' else None
        if value is None:raise ValueError('path')
        return respond(200,value)
    except PedalStopRefused:return respond(403,{'error':'Pedal control was not accepted.','auto_resend':False})
    except Exception:return respond(503,{'error':'Pedal stop is unconfirmed.','auto_resend':False})
