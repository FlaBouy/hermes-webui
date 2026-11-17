import importlib.util,tempfile,pathlib,json

def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path); module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module
old=load('installed_recovery','/Users/rick/hermes-webui/api/opencode_recovery.py')
new=load('candidate_recovery','/Users/rick/hermes-webui/work/opencode-live-harness/app/api/opencode_recovery.py')
with tempfile.TemporaryDirectory() as td:
 root=pathlib.Path(td); old._directory=lambda profile:root; new._directory=lambda profile:root
 assert old.reserve('test','legacy-conversation','legacy-stream','/synthetic')
 a=new.status('test','legacy-conversation'); b=new.status('test','other-conversation')
 assert a['held'] and not b['held']
 print('legacy active: candidate retains matching hold; separate conversation free')
 # Separate fresh directory: candidate creates a per-conversation hold then old reader inspects it.
 with tempfile.TemporaryDirectory() as td2:
  root2=pathlib.Path(td2); old._directory=lambda profile:root2; new._directory=lambda profile:root2
  assert new.reserve('test','new-conversation','new-stream','/synthetic')
  candidate=new.status('test','new-conversation'); prior=old.status('test')
  assert candidate['held'] and not prior['held']
  print('rollback probe: candidate reports held; installed older reader reports no hold')
