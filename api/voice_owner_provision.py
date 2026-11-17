"""Explicit new-state preparation; never runs at service startup.

Creates only a previously nonexistent private local directory. It does not
inspect, migrate, clear or retire any existing audio or request state. A crash
leaves PREPARING in place; startup refuses that directory until reviewed.
"""
import ipaddress,json,os,secrets,stat
from pathlib import Path

class ProvisionRefused(ValueError):pass

def _fsync_dir(path):
 fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)

def _new(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  with os.fdopen(fd,'wb') as stream:
   fd=None;stream.write(data);stream.flush();os.fsync(stream.fileno())
 finally:
  if fd is not None:os.close(fd)

def initialize_new_state(destination,*,n8n_peer_ips):
 from api.voice_shared_config import _local_apfs
 from api.voice_managed_authority import Journal
 from api.voice_turn_ledger import Ledger
 from api.voice_realtime_core_journal import Journal as CoreJournal
 from api.voice_pull_bridge import PullBridge
 from api.voice_internal_rag_exchange import RagExchange
 if not isinstance(destination,str) or not os.path.isabs(destination):raise ProvisionRefused('destination_invalid')
 path=Path(destination);parent=path.parent
 before=parent.lstat()
 if (not stat.S_ISDIR(before.st_mode) or before.st_uid!=os.getuid() or before.st_mode&0o077
     or parent.resolve(strict=True)!=parent or not _local_apfs(parent)):raise ProvisionRefused('private_local_parent_required')
 if not isinstance(n8n_peer_ips,list) or not n8n_peer_ips:raise ProvisionRefused('peer_identity_required')
 try:peers=[str(ipaddress.ip_address(value)) for value in n8n_peer_ips]
 except (ValueError,TypeError):raise ProvisionRefused('peer_identity_required') from None
 if len(set(peers))!=len(peers):raise ProvisionRefused('peer_identity_required')
 after=parent.lstat()
 if (before.st_dev,before.st_ino,before.st_uid,before.st_mode)!=(after.st_dev,after.st_ino,after.st_uid,after.st_mode):raise ProvisionRefused('parent_changed')
 # No rename-over-existing and no cleanup of an interrupted directory.
 try:os.mkdir(path,0o700)
 except FileExistsError:raise ProvisionRefused('destination_already_exists') from None
 _fsync_dir(parent)
 _new(path/'PREPARING',b'Unfinished private voice setup; inspect before removal.\n');_fsync_dir(path)
 Journal.initialize(path/'shared-audio.sqlite3',schema=4)
 for cls,name in ((Ledger,'voice-turns.sqlite3'),(CoreJournal,'voice-realtime-core.sqlite3'),(PullBridge,'voice-pull.sqlite3'),(RagExchange,'voice-rag.sqlite3')):cls.initialize(path/name)
 names=('claim','pull','rag','phase','policy','pedal');paths={}
 for name in names:
  file=path/('credential-'+name);_new(file,secrets.token_urlsafe(48).encode('ascii'));paths[name]=str(file)
 config={'version':1,'port':8790,'state_dir':str(path),'secrets':{k:paths[k] for k in ('claim','pull','rag','phase','policy')},'n8n_peer_ips':peers}
 _new(path/'owner-config.json',json.dumps(config,sort_keys=True).encode('utf-8'));_fsync_dir(path)
 (path/'PREPARING').unlink();_fsync_dir(path);_fsync_dir(parent)
 return {'state':'prepared_new_private_directory','configuration_path':str(path/'owner-config.json'),'shared_journal_path':str(path/'shared-audio.sqlite3'),'pedal_credential_path':paths['pedal'],'legacy_state_modified':False}
