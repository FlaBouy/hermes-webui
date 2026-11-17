"""Owner-scoped atomic Workshop records; model submission is never replayed."""
import base64
import copy
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import struct
import socket
import threading
import time
import uuid
from api.workshop_scene import DEPENDENCY, LIMITS, VERSION, digest, fixture, stl, validate

ID = re.compile(r'[0-9a-f]{32}\Z')
def stop_connection(connection):
    if connection and connection.sock:
        try: connection.sock.shutdown(socket.SHUT_RDWR)
        except OSError: pass
    if connection: connection.close()


ACTIVE = {'queued','running','cancel_requested'}


class Store:
    def __init__(self, root, model_id=None):
        self.root = Path(root); self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock(); self.running = {}; self.model_id = model_id
        # A restart cannot prove provider cancellation. Preserve evidence, never resubmit.
        for p in self.root.glob('*.json'):
            row = json.loads(p.read_text())
            if row['state'] in ACTIVE:
                row['state']='interrupted'; row['error']='Service restarted; no model retry performed'; self._write(row)

    def _write(self, row):
        data=json.dumps(row,sort_keys=True,allow_nan=False).encode()
        if sum(p.stat().st_size for p in self.root.iterdir() if p.is_file() and p.name!=row['id']+'.json')+len(data)>LIMITS['storage_bytes']:
            raise ValueError('Workshop storage quota reached')
        tmp=self.root/(uuid.uuid4().hex+'.tmp')
        try:
            with tmp.open('xb') as f:
                os.chmod(tmp,0o600); f.write(data); f.flush(); os.fsync(f.fileno())
            os.replace(tmp,self.root/(row['id']+'.json'))
        finally: tmp.unlink(missing_ok=True)

    def _read(self, job):
        if not isinstance(job,str) or not ID.fullmatch(job): raise ValueError('Invalid job ID')
        try: return json.loads((self.root/(job+'.json')).read_text())
        except FileNotFoundError: raise PermissionError('Build unavailable') from None

    def get(self, principal, job, mutable=False):
        with self.lock:
            row=self._read(job)
            if (row['owner'],row['profile']) != principal[:2] or (mutable and row['session']!=principal[2]):
                raise PermissionError('Build unavailable for this owner/profile/session')
            if row['dependency']!=DEPENDENCY: raise ValueError('Saved dependency mismatch; build quarantined')
            if row.get('scene'): validate(row['scene'])
            return row

    def listing(self,p):
        with self.lock:
            rows=[json.loads(f.read_text()) for f in self.root.glob('*.json')]
            return [dict(id=r['id'],state=r['state'],revision=r['revision'],saved=r['saved'],title=r['title']) for r in rows if (r['owner'],r['profile'])==p[:2]]

    def create(self,p,body):
        with self.lock:
            op=body.get('operation')
            if not isinstance(op,str) or not ID.fullmatch(op):raise ValueError('Operation ID required')
            for r in self.listing(p):
                row=self.get(p,r['id'])
                if row['operation']==op:
                    if row['input_hash']!=digest(body) or row['session']!=p[2]:raise ValueError('Operation reused with different input/session')
                    return row
            if len(self.listing(p))>=LIMITS['jobs_per_owner']:raise ValueError('Build quota reached')
            kind=body.get('kind')
            if kind not in ('machine','floor-plan','property','import','generate','edit'):raise ValueError('Unknown operation')
            if kind in ('generate','edit'):
                if not self.model_id:raise ValueError('Qualified local generation is unavailable')
                if len(self.running)>=LIMITS['active_global'] or any(x['owner']==p[0] for x in self.running.values()):raise ValueError('Generation busy; no queued submission')
                prompt=body.get('prompt')
                if not isinstance(prompt,str) or not 1<=len(prompt)<=1200:raise ValueError('Prompt must be 1–1200 characters')
            base=None
            if kind=='edit':
                base=self.get(p,body.get('job'),True)
                if not base['scene'] or not base['saved'] or body.get('part') not in [x['name'] for x in base['scene']['parts']]:raise ValueError('Save a build and choose one named part first')
            scene=validate(body.get('scene')) if kind=='import' else fixture(kind) if kind in ('machine','floor-plan','property') else None
            row=dict(id=uuid.uuid4().hex,owner=p[0],profile=p[1],session=p[2],project='biggy-3d-workshop',
                task='BIGGY-3D-WORKSHOP-20261111-ASTRA-03',revision=1,operation=op,input_hash=digest(body),
                dependency=DEPENDENCY,created=time.time(),state='succeeded' if scene else 'queued',scene=scene,
                scene_hash=digest(scene) if scene else None,part_hashes={x['name']:digest(x) for x in scene['parts']} if scene else {},
                title=kind,saved=False,error=None,artifacts=[],model=None,route='fixture' if scene else 'local-lm-studio',
                source_job=base['id'] if base else None)
            self._write(row)
            if scene is None:
                stop=threading.Event(); run=dict(owner=p[0],stop=stop,connection=None)
                self.running[row['id']]=run
                threading.Thread(target=self._generate,args=(row,body,base,run),daemon=True).start()
            return copy.deepcopy(row)

    def _generate(self,row,body,base,run):
        started=time.monotonic(); job=row['id']; connection=None; watchdog=None; submitted=False; response_complete=False; expired=threading.Event()
        try:
            with self.lock:
                if run['stop'].is_set():raise InterruptedError()
                row['state']='running';row['model']=self.model_id;self._write(row)
            schema={'schema':VERSION,'units':'mm','parts':[{'name':'Base','shape':'box','size':[100,10,80],'position':[0,5,0],'color':'#839ca8','role':'part'}]}
            system='Return ONLY valid JSON, no markdown or code. Create a simple concept model using this exact schema: '+json.dumps(schema)+'. Use 1 to 16 uniquely named box parts, finite positive sizes, mm units. No extra fields.'
            if base:
                system='Return ONLY one JSON part object, not a full scene, markdown or code. Edit only this named part while retaining its name, shape and role. Existing part: '+json.dumps(next(x for x in base['scene']['parts'] if x['name']==body['part']))+' Units: '+base['scene']['units']+'. Do not return any other parts.'
            if base and base['scene'].get('schema')=='biggy.workshop.property.v1':
                system='Return ONLY one JSON layer object with exactly name,visible,offset. Preserve name. offset is three finite metre offsets east,up,south within -10..10. Do not generate geometry or other layers. Existing layer: '+json.dumps(next(x for x in base['scene']['parts'] if x['name']==body['part']))
            payload=json.dumps(dict(model=self.model_id,messages=[dict(role='system',content=system),dict(role='user',content=body['prompt'])],temperature=0.1,max_tokens=LIMITS['generation_tokens'],stream=False,chat_template_kwargs={'enable_thinking':False})).encode()
            # Fixed loopback destination, no proxy, credentials, redirect or fallback.
            connection=http.client.HTTPConnection('127.0.0.1',1234,timeout=LIMITS['generation_seconds'])
            run['connection']=connection
            def deadline():
                expired.set(); stop_connection(connection)
            watchdog=threading.Timer(LIMITS['generation_seconds'],deadline);watchdog.daemon=True;watchdog.start()
            if run['stop'].is_set():raise InterruptedError()
            connection.request('GET','/api/v0/models',headers={'Accept':'application/json'})
            inventory=connection.getresponse(); inventory_bytes=inventory.read(262145)
            if inventory.status!=200 or len(inventory_bytes)>262144:raise ValueError('Local capability check failed')
            loaded=json.loads(inventory_bytes).get('data',[])
            if not any(m.get('id')==self.model_id and m.get('state')=='loaded' and m.get('type') in ('llm','vlm') for m in loaded):raise ValueError('Exact local model is not loaded')
            if run['stop'].is_set():raise InterruptedError()
            submitted=True
            connection.request('POST','/v1/chat/completions',body=payload,headers={'Content-Type':'application/json'})
            response=connection.getresponse(); raw=response.read(131073)
            if response.status!=200 or len(raw)>131072:raise ValueError('Local model returned an invalid bounded response')
            response_complete=True
            if expired.is_set():raise TimeoutError('Local deadline expired')
            answer=json.loads(raw);row.update(actual_model=answer.get('model'),usage=answer.get('usage'),response_sha256=hashlib.sha256(raw).hexdigest(),finish_reason=answer.get('choices',[{}])[0].get('finish_reason')); content=answer['choices'][0]['message']['content']; parsed=json.loads(content)
            if base and base['scene'].get('schema')=='biggy.workshop.property.v1':
                if not isinstance(parsed,dict) or parsed.get('name')!=body['part']:raise ValueError('Selected layer mismatch')
                scene=copy.deepcopy(base['scene']);scene['parts']=[parsed if x['name']==body['part'] else x for x in scene['parts']];scene=validate(scene)
            else:
                scene=validate({'schema':VERSION,'units':base['scene']['units'],'parts':[parsed]}) if base else validate(parsed)
                if base:
                    selected=[x for x in scene['parts'] if x['name']==body['part']]
                    if len(selected)!=1 or scene['units']!=base['scene']['units']:raise ValueError('Named part or units mismatch')
                    scene=copy.deepcopy(base['scene']);scene['parts']=[selected[0] if x['name']==body['part'] else x for x in scene['parts']];validate(scene)
            with self.lock:
                if run['stop'].is_set():raise InterruptedError()
                row.update(state='succeeded',scene=scene,scene_hash=digest(scene),part_hashes={x['name']:digest(x) for x in scene['parts']},
                           elapsed_seconds=round(time.monotonic()-started,3),actual_model=answer.get('model'),usage=answer.get('usage'),response_sha256=hashlib.sha256(raw).hexdigest())
                self._write(row)
        except Exception as exc:
            with self.lock:
                row['state']=('cancelled' if not submitted or response_complete else 'interrupted') if run['stop'].is_set() else ('interrupted' if expired.is_set() else 'failed')
                row['error']=('Cancelled; late results discarded' if row['state']=='cancelled' else 'Local transport stopped; provider cancellation unverified; no retry') if run['stop'].is_set() or expired.is_set() else 'Local generation failed validation or transport; no retry or fallback'
                row['elapsed_seconds']=round(time.monotonic()-started,3);row['error_type']=type(exc).__name__;self._write(row)
        finally:
            if watchdog:watchdog.cancel()
            if connection:connection.close()
            with self.lock:self.running.pop(job,None)

    def action(self,p,job,body):
        with self.lock:
            row=self.get(p,job,body.get('action')!='reopen')
            if body.get('revision')!=row['revision']:raise ValueError('Stale revision')
            action=body.get('action')
            if action=='cancel':
                run=self.running.get(job)
                if run:
                    run['stop'].set();row['state']='cancel_requested';self._write(row)
                    if run['connection']:stop_connection(run['connection'])
                return row
            if row['state']!='succeeded':raise ValueError('Build has no completed scene')
            if action=='clear-exports':
                for artifact in row['artifacts']:
                    artifact.pop('data',None);artifact['removed']=True
            elif action=='property-state':
                if row['scene'].get('schema')!='biggy.workshop.property.v1':raise ValueError('Property build required')
                from api.workshop_property import validate as validate_property
                row['scene']=validate_property(body.get('scene'));row['scene_hash']=digest(row['scene']);row['part_hashes']={x['name']:digest(x) for x in row['scene']['parts']};row['revision']+=1;row['saved']=False
            elif action=='save':row['saved']=True
            elif action=='reopen':
                if not row['saved']:raise PermissionError('Only saved builds may reopen in a new session')
                row['session']=p[2];row['revision']+=1
            else:raise ValueError('Unknown action')
            self._write(row);return row

    def export(self,p,job,body):
        with self.lock:
            row=self.get(p,job,True)
            if row['state']!='succeeded' or body.get('revision')!=row['revision']:raise ValueError('Stable completed revision required')
            op=body.get('operation')
            if not isinstance(op,str) or not ID.fullmatch(op):raise ValueError('Export operation required')
            for a in row['artifacts']:
                if a['operation']==op:
                    if a['kind']!=body.get('kind'):raise ValueError('Export operation conflict')
                    return {k:v for k,v in a.items() if k!='data'}
            if sum(not a.get('removed',False) for a in row['artifacts'])>=LIMITS['artifacts_per_job'] or len(row['artifacts'])>=48:raise ValueError('Artifact quota reached')
            kind=body.get('kind');manifest={'scene_sha256':row['scene_hash'],'revision':row['revision'],'dependency':DEPENDENCY}
            if kind=='property-archive':
                from api.workshop_property import archive
                data=archive(row['scene']);ext='zip';mime='application/zip';manifest.update(model_sha256=row['scene']['model_sha256'],source_units='m',layers=9,meshes=410,visibility='workshop-build.json; source GLB immutable')
            elif kind=='stl':data,geometry=stl(row['scene']);manifest.update(geometry);ext='stl';mime='model/stl'
            elif kind=='build':data=json.dumps(row['scene'],indent=2).encode();ext='json';mime='application/json'
            elif kind=='snapshot':
                try:data=base64.b64decode(body.get('data',''),validate=True)
                except Exception:raise ValueError('Invalid snapshot') from None
                if len(data)>LIMITS['snapshot_bytes'] or len(data)<33 or data[:8]!=b'\x89PNG\r\n\x1a\n' or data[12:16]!=b'IHDR':raise ValueError('Invalid PNG snapshot')
                width,height=struct.unpack('>II',data[16:24])
                if not 1<=width<=2048 or not 1<=height<=2048 or width*height>LIMITS['image_pixels']:raise ValueError('Snapshot dimensions exceed limit')
                ext='png';mime='image/png';manifest.update(width=width,height=height)
            else:raise ValueError('Unknown export')
            aid=uuid.uuid4().hex
            artifact=dict(id=aid,operation=op,kind=kind,name='workshop-'+aid+'.'+ext,mime=mime,size=len(data),sha256=hashlib.sha256(data).hexdigest(),manifest=manifest)
            # Artifact bytes live inside the same atomic record; no orphan or path traversal surface.
            row['artifacts'].append({**artifact,'data':base64.b64encode(data).decode()});self._write(row)
            return artifact

    def download(self,p,job,aid):
        row=self.get(p,job)
        for artifact in row['artifacts']:
            if artifact['id']==aid and not artifact.get('removed'):return base64.b64decode(artifact['data']),artifact
        raise PermissionError('Artifact unavailable')


def public(row):
    return {k:copy.deepcopy(v) for k,v in row.items() if k not in ('owner','session','artifacts')} | {'artifacts':[{k:v for k,v in a.items() if k!='data'} for a in row['artifacts']]}
