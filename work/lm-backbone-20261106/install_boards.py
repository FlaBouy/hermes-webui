import json,sys,os,plistlib,sqlite3,hashlib
from pathlib import Path
from datetime import datetime,timezone
repo=Path('/Users/rick/hermes-webui')
base=Path('/Users/rick/hermes-webui/work/lm-backbone-20261106')
base.mkdir(exist_ok=True)
settings=plistlib.loads(Path('/Users/rick/Library/LaunchAgents/ai.biggy.webui.plist').read_bytes())
env=settings['EnvironmentVariables']
expected='/Users/rick/.hermes/profiles/biggy/webui-state'
assert env['HERMES_WEBUI_STATE_DIR']==expected
assert env['HERMES_HOME']=='/Users/rick/.hermes/profiles/biggy'
os.environ['HERMES_WEBUI_STATE_DIR']=expected
sys.path.insert(0,str(repo))
from api.pa_visual import validate,store
bundle=json.loads((base/'lm-studio-boards.json').read_text())
for b in bundle['boards']: validate(b['plan'])
dbpath=Path(expected)/'office-planner/visual-plans.sqlite'
def read_rows():
 with sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True) as db:
  return {(r[0],r[1]):r[2] for r in db.execute('select id,version,payload from revisions')}
before=read_rows()
backup=base/'visual-plans-before.sqlite'
if not backup.exists():
 with sqlite3.connect(dbpath.as_uri()+'?mode=ro',uri=True) as src,sqlite3.connect(backup) as dst:src.backup(dst)
os.chmod(backup,0o600)
receipt={'origin':bundle['origin'],'scope':'Two content-only saved boards; no code/configuration/worker changes','at':datetime.now(timezone.utc).isoformat(),'backup':str(backup),'boards':[]}
receipt_path=base/'installation-receipt.json'
for b in bundle['boards']:
 existing=[json.loads(v) for (ident,rev),v in read_rows().items() if ident==b['id']]
 if existing:
  saved=max(existing,key=lambda x:x['version'])
  assert validate(saved)==validate(b['plan']),'Existing board content differs; stop rather than overwrite'
 else:
  receipt['attempting_id']=b['id']
  receipt_path.write_text(json.dumps(receipt,indent=2))
  saved=store().save(b)
 receipt['boards'].append({'id':saved['id'],'version':saved['version'],'title':saved['title'],'nodes':len(saved['tasks']),'sha256':hashlib.sha256(json.dumps(saved,sort_keys=True).encode()).hexdigest()})
 receipt.pop('attempting_id',None)
 receipt_path.write_text(json.dumps(receipt,indent=2))
after=read_rows()
assert all(after.get(k)==v for k,v in before.items()),'An existing revision changed'
listed=store().list()
assert all(any(x['id']==b['id'] and x['version']==1 for x in listed) for b in bundle['boards'])
receipt['verification']={'preexisting_revisions_unchanged':len(before),'new_revisions':len(after)-len(before),'native_store_list_contains_both':True,'browser_render':'not yet checked'}
receipt_path.write_text(json.dumps(receipt,indent=2))
print(json.dumps(receipt,indent=2))
