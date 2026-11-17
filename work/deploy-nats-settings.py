from pathlib import Path
import hashlib,shutil,datetime,json
root=Path('/Users/rick/hermes-webui'); target=root/'static/fleet-nats-status.js'; candidate=root/'work/fleet-nats-settings-candidate.js'
expected='42853cd118476c28ef0f3c70993846d741e005e48a3996a5b7c87d3d9b2d11cc'
assert hashlib.sha256(target.read_bytes()).hexdigest()==expected,'Source changed since inspection; deployment stopped'
backup=root/'.deployment-backups'/('nats-settings-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'));backup.mkdir()
shutil.copy2(target,backup/target.name)
shutil.copyfile(candidate,target)
assert target.read_bytes()==candidate.read_bytes()
print(json.dumps({'backup':str(backup/target.name),'deployed':str(target),'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}))

