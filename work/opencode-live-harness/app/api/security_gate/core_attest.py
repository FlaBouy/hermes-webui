"""Qualify the existing local Colima Core before sending private phase payloads.

A loopback address alone is insufficient. Bind the local Docker context, running
image, primary Node preload receipt and exact published Core graph. No tokens,
workflow bodies, or request text are returned or logged by qualification.
"""
import hashlib
import json
import subprocess
from pathlib import Path
import urllib.request
from .approval_store import Denied
from .runtime import private_json

URL='http://127.0.0.1:5680/webhook/pa-core'
POLICY_PATH='/home/node/.n8n/security-gate/core_egress.cjs'
SCHEMA='biggy.local-core.enrollment.v1'

def run(args,*,input=None):
    try:
        p=subprocess.run(args,input=input,capture_output=True,text=True,timeout=6)
        if p.returncode or len(p.stdout)>2*1024*1024:raise Denied('Local Core qualification unavailable')
        return p.stdout
    except Exception:raise Denied('Local Core qualification unavailable') from None

# Values are projected inside the container; private environment/credentials are
# never exported by inspect. The receipt must belong to the running n8n process.
PROBE=r'''const fs=require('fs'),crypto=require('crypto'),p='/home/node/.n8n/security-gate/core_egress.cjs';
const sha=crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');let main=null;
for(const id of fs.readdirSync('/proc').filter(x=>/^\d+$/.test(x))){try{const args=fs.readFileSync('/proc/'+id+'/cmdline','utf8').split('\0');if(args.some(x=>/\/bin\/n8n$/.test(x))&&!args.includes('export:workflow')){const file='/home/node/.n8n/security-gate/guard-active-'+id+'.json';const receipt=JSON.parse(fs.readFileSync(file,'utf8'));main={pid:Number(id),receipt};break;}}catch{}}
console.log(JSON.stringify({sha,main}));'''


def qualified(runtime,url,*,runner=run):
    if url!=URL:return False
    try:
        cfg=private_json(runtime.root/'core-local.json')
        if set(cfg)!={'schema','url','container','image_id','policy_sha256','workflow_id','workflow_version','workflow_sha256'} or cfg['schema']!=SCHEMA or cfg['url']!=URL or cfg['container']!='biggy-pa-core' or cfg['workflow_id']!='cD6uUqpzXQl3n3iU':raise Denied('Local Core enrollment mismatch')
        expected=hashlib.sha256(Path(__file__).with_name('core_egress.cjs').read_bytes()).hexdigest()
        if cfg['policy_sha256']!=expected:raise Denied('Core policy source changed')
        endpoint=runner(['docker','context','inspect','colima','--format','{{ .Endpoints.docker.Host }}']).strip()
        if endpoint!='unix:///Users/rick/.colima/default/docker.sock':raise Denied('Core context is not the existing local VM')
        meta=json.loads(runner(['docker','--context','colima','inspect','biggy-pa-core','--format','{"image":{{json .Image}},"running":{{json .State.Running}},"started":{{json .State.StartedAt}},"ports":{{json .NetworkSettings.Ports}}}']))
        if not meta['running'] or meta['image']!=cfg['image_id'] or not any(x.get('HostPort')=='5680' for x in meta['ports'].get('5678/tcp',[])):raise Denied('Core runtime binding changed')
        probe=json.loads(runner(['docker','--context','colima','exec','biggy-pa-core','node','-e',PROBE]));main=probe.get('main')
        if probe['sha']!=expected or not main or main['receipt']['pid']!=main['pid'] or main['receipt']['policy_sha256']!=expected:raise Denied('Core primary process has no qualified gate receipt')
        from datetime import datetime
        started=datetime.fromisoformat(meta['started'].replace('Z','+00:00')).timestamp()*1000
        if not started<=main['receipt']['started']<=started+60000:raise Denied('Core gate receipt is stale')
        sql="SELECT json_build_object('version',w.\"activeVersionId\",'nodes',h.nodes,'connections',h.connections) FROM workflow_entity w JOIN workflow_history h ON h.\"versionId\"=w.\"activeVersionId\" WHERE w.id='cD6uUqpzXQl3n3iU' AND w.active=true;"
        graph=json.loads(runner(['docker','--context','colima','exec','-i','biggy-pa-core-postgres','sh','-c','exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -XAt'],input=sql))
        digest=hashlib.sha256(json.dumps({'nodes':graph['nodes'],'connections':graph['connections']},sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if graph['version']!=cfg['workflow_version'] or digest!=cfg['workflow_sha256']:raise Denied('Published Core graph changed')
        runtime.context();return True
    except Exception:return False


def allowed(url=URL):
    try:
        from .http import runtime
        return qualified(runtime(),url)
    except Exception:return False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def opener():return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open
