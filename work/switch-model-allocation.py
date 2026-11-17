import json,urllib.request,shutil
from pathlib import Path
root=Path(__file__).parent;backup=root/'model-allocation-backup';backup.mkdir(exist_ok=True);backup.chmod(0o700)
repo=Path('/Users/rick/hermes-webui')
changes={'api/core_reflex.py': [('qwen/qwen3.5-35b-a3b','qwen/qwen3.5-9b')], 'api/biggy_voice_route.py':[('qwen/qwen3.5-35b-a3b','qwen/qwen3.5-9b')], 'api/biggy_workspace_embed.py':[('qwen/qwen3.5-35b-a3b','qwen/qwen3.5-9b')], 'api/pa_visual.py':[("('qwen/qwen3.5-35b-a3b', 'qwen/qwen3.8-27b', 'openai/gpt-oss-120b')","('openai/gpt-oss-120b', 'qwen/qwen3.5-9b')")]}
for rel,pairs in changes.items():
 p=repo/rel;s=p.read_text();dst=backup/rel;dst.parent.mkdir(exist_ok=True);shutil.copy2(p,dst)
 for old,new in pairs:assert old in s,(rel,old);s=s.replace(old,new)
 p.write_text(s)
p=Path('/Users/rick/.hermes/profiles/biggy/config.yaml');shutil.copy2(p,backup/'biggy-config.yaml');(backup/'biggy-config.yaml').chmod(0o600);s=p.read_text();assert 'default: qwen/qwen3.8-27b' in s;p.write_text(s.replace('default: qwen/qwen3.8-27b','default: openai/gpt-oss-120b'))
h={'X-N8N-API-KEY':Path('/Users/rick/biggy-pa-core/.n8n-api-key').read_text().strip()}
w=json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:5680/api/v1/workflows/cD6uUqpzXQl3n3iU',headers=h)))
(root/'model-allocation-core-before.json').write_text(json.dumps(w));(root/'model-allocation-core-before.json').chmod(0o600)
for n in w['nodes']:
 if n['name']=='Build Destination Extraction':n['parameters']['jsCode']=n['parameters']['jsCode'].replace('qwen/qwen3.5-35b-a3b','qwen/qwen3.5-9b')
 if n['name']=='Build Research Answer Request':
  n['parameters']['jsCode']=n['parameters']['jsCode'].replace('qwen/qwen3.8-27b','openai/gpt-oss-120b').replace("reasoning_effort:'none',chat_template_kwargs:{enable_thinking:false}","reasoning_effort:'low'")
(root/'model-allocation-core-candidate.json').write_text(json.dumps(w));(root/'model-allocation-core-candidate.json').chmod(0o600)
s=(root/'deploy_trip_core.py').read_text().replace('trip-followup-core','model-allocation-core').replace('Session-scoped active-trip request contract, existing saved conversation owns history; no booking/write grants','Owner requested allocation: 9B helpers, 120B research and heavy work')
(root/'deploy_model_allocation.py').write_text(s)
print('Staged 9B helpers and 120B heavy/default routing; private backups retained')
