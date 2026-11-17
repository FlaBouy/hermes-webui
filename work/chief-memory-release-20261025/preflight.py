import json,urllib.request,urllib.error,hashlib
root='http://127.0.0.1:8790'
health=json.load(urllib.request.urlopen(root+'/health',timeout=8))
result={'health':{k:health.get(k) for k in ['status','active_runs','active_streams','server_started_at']}}
payload=json.dumps({'schema':'chief.gui-relay.v1','room':'212320ea54408196a7cdc61cb03f148a'}).encode()
req=urllib.request.Request(root+'/api/chief-gui/read',data=payload,headers={'Origin':root,'Content-Type':'application/json'},method='POST')
try:
 with urllib.request.urlopen(req,timeout=12) as response:raw=response.read(1_000_001)
 data=json.loads(raw)
 result['chief_read']={'http':200,'sha256':hashlib.sha256(raw).hexdigest(),'keys':list(data),
   'flags':{k:data.get(k) for k in ['connected','pending','state','status','auto_resend'] if isinstance(data.get(k),(str,bool,int,type(None)))}}
 for name in ['connection','job','call_readiness','capabilities','capability_gap']:
  item=data.get(name)
  if isinstance(item,dict):
   result['chief_read'][name]={'keys':list(item),'safe':{k:v for k,v in item.items() if k in {'state','status','request_id','job_id','id','room','thread_id','conversation_id','profile','verified','connected','pending','ready','text_ready','native_ready','reason','code'} and isinstance(v,(str,bool,int,type(None)))}}
  elif isinstance(item,(str,bool,type(None))):result['chief_read'][name]=item
except urllib.error.HTTPError as error:result['chief_read']={'http':error.code}
except Exception as error:result['chief_read']={'error_type':type(error).__name__}
print(json.dumps(result,indent=2))
