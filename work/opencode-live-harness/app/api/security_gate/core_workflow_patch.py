"""Surgical source transform; carries no credentials or production state."""
import copy
import re
from .approval_store import Denied

TARGET='http://host.docker.internal:8790/api/jarvis-ii/security-gate/research'
NAMES={'Research Destination Sources':'$json.query','Research Official Destination Sources':'$json.official_query','Research General Sources':'$json.query'}

def patch(workflow):
    out=copy.deepcopy(workflow);nodes=out['nodes'];bridge=next((n for n in nodes if n['name']=='Load Durable Context'),None)
    if bridge is None:raise Denied('Existing Core bridge authentication is unavailable')
    headers=bridge['parameters'].get('headerParameters')
    if not headers or not any(x.get('name','').lower()=='authorization' for x in headers.get('parameters',[])):raise Denied('Existing authenticated bridge is required')
    changed=[]
    for n in nodes:
        if n['name'] not in NAMES:continue
        p=n['parameters']
        if n['type']!='n8n-nodes-base.httpRequest' or p.get('url')!='https://api.firecrawl.dev/v2/search':raise Denied('Core research source changed; review again')
        query=NAMES[n['name']]
        if not re.search(r'query:\s*'+re.escape(query)+r'\b',p.get('jsonBody','')):raise Denied('Core research query binding changed')
        n['parameters']={'method':'POST','url':TARGET,'sendHeaders':True,'headerParameters':copy.deepcopy(headers),'sendBody':True,'contentType':'json','specifyBody':'json','jsonBody':'={{ JSON.stringify({query: '+query+'}) }}','options':{'timeout':150000}}
        n.pop('credentials',None);n['retryOnFail']=False;changed.append(n['name'])
    if set(changed)!=set(NAMES):raise Denied('Expected exact Core research boundary set')
    return out
