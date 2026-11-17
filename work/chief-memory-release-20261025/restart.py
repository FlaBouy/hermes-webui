import json,urllib.request,subprocess,os,time
from pathlib import Path
stage=Path('/Users/rick/hermes-webui/work/chief-memory-release-20261025')
url='http://127.0.0.1:8790/health'
health=json.load(urllib.request.urlopen(url,timeout=5))
assert health.get('status')=='ok' and health.get('active_runs')==0 and health.get('active_streams')==0,'App busy; restart not performed'
subprocess.run(['launchctl','kickstart','-k',f'gui/{os.getuid()}/ai.biggy.webui'],check=True,timeout=15)
last=None
for attempt in range(15):
 try:
  last=json.load(urllib.request.urlopen(url,timeout=3))
  if last.get('status')=='ok' and last.get('server_started_at')!=health.get('server_started_at'):break
 except Exception:pass
 time.sleep(1)
assert last and last.get('status')=='ok' and last.get('server_started_at')!=health.get('server_started_at'),'Runtime restart not verified'
out={'before_started_at':health.get('server_started_at'),'after_started_at':last.get('server_started_at'),
     'active_runs':last.get('active_runs'),'active_streams':last.get('active_streams'),'status':last.get('status')}
(stage/'runtime-restart-receipt.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
