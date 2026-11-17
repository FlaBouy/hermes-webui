import json,time,urllib.request
for model in ['qwen/qwen3.5-9b','openai/gpt-oss-120b']:
 body={'model':model,'temperature':0,'max_tokens':128,'reasoning_effort':'low' if '120b' in model else 'none','messages':[{'role':'user','content':'Reply with exactly MODEL_READY. No explanation.'}]}
 if '9b' in model:body['chat_template_kwargs']={'enable_thinking':False}
 start=time.monotonic()
 req=urllib.request.Request('http://127.0.0.1:1234/v1/chat/completions',data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
 r=json.load(urllib.request.urlopen(req,timeout=45));c=r['choices'][0];print(json.dumps({'model':model,'elapsed_seconds':round(time.monotonic()-start,2),'answer':c['message'].get('content'),'finish_reason':c.get('finish_reason')}))
