import json,urllib.request,urllib.error,hashlib
from pathlib import Path
stage=Path('/Users/rick/hermes-webui/work/chief-memory-release-20261025');origin='http://127.0.0.1:8790'
result={'views':{},'files':{}}
for view in ['semantic','decision','episodic','procedural','working']:
 try:
  with urllib.request.urlopen(origin+'/api/biggy/chief-memory?view='+view,timeout=25) as response:body=response.read(600000)
  data=json.loads(body);result['views'][view]={'http':200,'release':data.get('release'),'read_only':data.get('read_only'),
       'sources':[{'id':r.get('citation',{}).get('source_id',r.get('source_id')),'result':r.get('result'),
         'sha256':r.get('citation',{}).get('sha256'),'lines':r.get('citation',{}).get('lines')} for r in data.get('rows',[])],
       'working_status':data.get('working',{}).get('result'),'working_reason':data.get('working',{}).get('reason')}
 except Exception as error:result['views'][view]={'error_type':type(error).__name__}
for path in ['/chief-memory/','/static/chief-memory.js?v=20261025-1','/static/chief-memory.css?v=20261025-1']:
 with urllib.request.urlopen(origin+path,timeout=8) as response:body=response.read();result['files'][path]={'status':response.status,'sha256':hashlib.sha256(body).hexdigest()}
manifest=json.loads((stage/'release-manifest.json').read_text())
result['source_hashes_match']=all(hashlib.sha256((Path('/Users/rick/hermes-webui')/r['path']).read_bytes()).hexdigest()==r['sha256'] for r in manifest)
result['write_probe']={}
req=urllib.request.Request(origin+'/api/biggy/chief-memory',data=b'{}',headers={'Origin':origin,'Content-Type':'application/json'},method='POST')
try:urllib.request.urlopen(req,timeout=8);result['write_probe']['status']='unexpected_success'
except urllib.error.HTTPError as error:result['write_probe']['status']=error.code
(stage/'live-verification.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
