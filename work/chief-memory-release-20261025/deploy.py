"""Run on Smedley only. Hash-guarded narrow release; no process control here."""
from pathlib import Path
import hashlib,json,os,shutil,datetime
ROOT=Path('/Users/rick/hermes-webui')
stage=ROOT/'work/chief-memory-release-20261025'
rows=json.loads((stage/'release-manifest.json').read_text())
backup=stage/('before-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
for row in rows:
 target=ROOT/row['path'];source=stage/row['local']
 assert target.is_relative_to(ROOT) and not target.is_symlink(),row['path']
 assert sha(target)==row['baseline_sha256'],'Concurrent source change: '+row['path']
 assert sha(source)==row['sha256'],'Staging integrity failure: '+row['path']
backup.mkdir()
for row in rows:
 target=ROOT/row['path']
 if target.exists():
  dest=backup/row['path'];dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,dest)
installed=[]
try:
 for row in rows:
  target=ROOT/row['path'];target.parent.mkdir(parents=True,exist_ok=True)
  assert sha(target)==row['baseline_sha256'],'Concurrent source change at write: '+row['path']
  temporary=target.with_name(target.name+'.chief-memory-release-tmp')
  with temporary.open('xb') as handle:
   handle.write((stage/row['local']).read_bytes());handle.flush();os.fsync(handle.fileno())
  if target.exists():os.chmod(temporary,target.stat().st_mode & 0o777)
  os.replace(temporary,target);installed.append(row)
except Exception:
 # Roll back only exact bytes installed by this invocation; never clobber a peer.
 for row in reversed(installed):
  target=ROOT/row['path']
  if sha(target)!=row['sha256']:continue
  old=backup/row['path']
  if old.exists():os.replace(old,target)
  else:target.unlink()
 raise
receipt={'release':'chief-memory-20261025.1','at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
         'backup':str(backup),'files':rows,'installed_hashes_verified':all(sha(ROOT/r['path'])==r['sha256'] for r in rows),
         'runtime_restarted':False,'production_memory_writes':False}
(stage/'deployment-receipt.json').write_text(json.dumps(receipt,indent=2))
print(json.dumps({'release':receipt['release'],'backup':str(backup),'files':len(rows),'source_installed':True}))
