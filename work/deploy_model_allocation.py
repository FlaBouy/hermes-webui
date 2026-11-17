from pathlib import Path
import json,urllib.request
root=Path(__file__).parent
before=json.loads((root/'model-allocation-core-before.json').read_text());candidate=json.loads((root/'model-allocation-core-candidate.json').read_text())
headers={'X-N8N-API-KEY':Path('/Users/rick/biggy-pa-core/.n8n-api-key').read_text().strip(),'Content-Type':'application/json'}
url='http://127.0.0.1:5680/api/v1/workflows/'+before['id']
def call(path='',body=None,method='GET'):
 req=urllib.request.Request(url+path,headers=headers,data=json.dumps(body).encode() if body is not None else None,method=method)
 return json.load(urllib.request.urlopen(req,timeout=20))
current=call();assert current['versionId']==before['versionId'],'Workflow changed; refusing stale install'
body={k:candidate[k] for k in ['name','nodes','connections','settings']}
updated=call(body=body,method='PUT');active=call('/activate',{'versionId':updated['versionId']},'POST');verify=call()
assert verify['active'] and verify['activeVersionId']==verify['versionId']==updated['versionId']
for node in candidate['nodes']:
 assert next(n for n in verify['nodes'] if n['id']==node['id'])['parameters']==node['parameters']
receipt={'workflow_id':before['id'],'previous_version':before['versionId'],'active_version':verify['activeVersionId'],'scope':'Owner requested allocation: 9B helpers, 120B research and heavy work'}
(root/'model-allocation-core-deploy-receipt.json').write_text(json.dumps(receipt));print(json.dumps(receipt))
