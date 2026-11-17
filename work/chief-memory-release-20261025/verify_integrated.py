import json,urllib.request,hashlib,re
from pathlib import Path
origin='http://127.0.0.1:8790';root=Path('/Users/rick/hermes-webui')
def get(path):
 with urllib.request.urlopen(origin+path,timeout=25) as response:return response.read(1_000_000)
publication=json.loads((root/'work/chief-memory-integration-20261025/publication-receipt.json').read_text())
correction=Path(__file__).with_name('html-fingerprint-receipt.json')
chain=None
if correction.exists():
 chain=json.loads(correction.read_text())
 assert chain['file']=='static/chief-memory.html' and chain['before']==publication['hashes'][chain['file']]
 publication['hashes'][chain['file']]=chain['sha256']
summary={'release_expected':publication['release'],'source_hashes_match':all(hashlib.sha256((root/p).read_bytes()).hexdigest()==h for p,h in publication['hashes'].items()),'views':{}}
summary['html_correction_chain']=chain
for view in ['semantic','working','episodic','procedural','decision','index','library']:
 data=json.loads(get('/api/biggy/chief-memory?view='+view))
 summary['views'][view]={'release':data.get('release'),'rows':len(data.get('rows',[])),
   'read_only':data.get('read_only'),'result':data.get('result'),'reason':data.get('reason')}
 if view=='working':
  w=data.get('working',{});summary['views'][view].update(result=w.get('result'),freshness=w.get('freshness'),age_seconds=w.get('age_seconds'),
    task_count=len(w.get('snapshot',{}).get('tasks',[])),source_observed_at=w.get('snapshot',{}).get('observed_at'),coverage=w.get('coverage'))
 if view=='episodic':
  summary['views'][view]['retained_checkpoint_found']='memory-bb30762d-ace4-4899-ab01-bfe18e535573' in json.dumps(data.get('armory',{}))
query=json.loads(get('/api/biggy/chief-memory?q=OWNER%20REJECTS'))
summary['canonical_search']={'release':query.get('release'),'backend':query.get('backend'),
 'handoff_hit':[{'sha256':r.get('citation',{}).get('sha256'),'lines':r.get('citation',{}).get('lines')} for r in query.get('rows',[]) if r.get('citation',{}).get('source_id')=='handoff'],
 'source_errors':query.get('source_errors',[]),'read_only':query.get('read_only')}
html=get('/chief-memory/').decode();summary['served_assets']={}
for path in re.findall(r'(?:src|href)="(/static/chief-memory\.[^" ]+)"',html):
 data=get(path);plain=path.split('?')[0].removeprefix('/')
 summary['served_assets'][path]={'sha256':hashlib.sha256(data).hexdigest(),'matches_publication':hashlib.sha256(data).hexdigest()==publication['hashes'][plain]}
health=json.loads(get('/health'));summary['health']={k:health.get(k) for k in ['status','active_runs','active_streams','server_started_at']}
target=root/'work/chief-memory-release-20261025/integrated-verification.json';target.write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
