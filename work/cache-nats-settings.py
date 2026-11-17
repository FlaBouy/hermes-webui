from pathlib import Path
import subprocess,shutil
r=Path('/Users/rick/hermes-webui');p=r/'static/index.html';backup=r/'.deployment-backups/nats-settings-20261025T180336Z/index.html';shutil.copy2(p,backup)
s=p.read_bytes();old=b'fleet-nats-status.js?v=20261025-status-v2';new=b'fleet-nats-status.js?v=20261025-settings-v3';assert s.count(old)==1;p.write_bytes(s.replace(old,new))
base=subprocess.check_output(['git','show','HEAD:static/index.html'],cwd=r)
tag=b'<script src="/static/fleet-nats-status.js?v=20261025-settings-v3" defer></script>\n'
assert b'fleet-nats-status.js' not in base
base=base.replace(b'</body>',tag+b'</body>')
blob=subprocess.check_output(['git','hash-object','-w','--stdin'],input=base,cwd=r).decode().strip()
subprocess.run(['git','update-index','--cacheinfo','100644,'+blob+',static/index.html'],cwd=r,check=True)
subprocess.run(['git','commit','-m','fix(ui): version the relocated NATS status asset'],cwd=r,check=True)
