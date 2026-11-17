import json,urllib.request,urllib.error,uuid
base='http://127.0.0.1:18789'
def post(path,obj):
 req=urllib.request.Request(base+path,data=json.dumps(obj).encode(),headers={'Content-Type':'application/json','Origin':base},method='POST')
 try:
  with urllib.request.urlopen(req,timeout=8) as res:return res.status,json.load(res)
 except urllib.error.HTTPError as e:return e.code,json.load(e)
code,v=post('/api/session/new',{}); assert code==200,(code,v)
sid=v.get('session',{}).get('session_id') or v.get('session_id');assert sid,(code,v.keys())
code,v=post('/api/session/update',{'session_id':sid,'agent_runtime':'opencode'});assert code==200,(code,v)
rid=str(uuid.uuid4());chat={'session_id':sid,'request_id':rid,'message':'synthetic late arrival','model':'openai/gpt-5.4-mini','workspace':'/Users/rick/hermes-webui/work/opencode-live-harness/home','profile':'default'}
code,v=post('/api/opencode/start-reservation',{'chat':chat});print('prepare',code,v.get('state'));assert code==200 and v['state']=='prepared'
code,v=post('/api/opencode/start-cancel',{'chat':chat});print('cancel',code,v.get('state'));assert code==200 and v['state']=='cancelled'
code,v=post('/api/chat/start',chat);print('late start',code,'rejected',bool(v.get('error')));assert code==409
