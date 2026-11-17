"""One approved immutable GLB; saved copies contain bounded layer overrides, never code."""
from pathlib import Path
import copy,hashlib,json,math
MODEL_SHA='a5fc0c80ae6ca45deba78d6a497b677768bc004b19c2bab5560aedfa3a7c7aee'
SCHEMA='biggy.workshop.property.v1'
LAYERS={'Base_ground_and_floors':26,'Walls_and_openings':67,'Roof_and_gutters':15,'Site_yard_and_structures':173,'Septic':3,'Fence_and_gates':10,'Furniture':55,'Fixtures_counters_appliances':29,'Computers_and_network':32}
ROOT=Path(__file__).resolve().parents[1]/'static/workshop/property'
def source():
 b=(ROOT/'2239-sewanee-model.glb').read_bytes()
 if len(b)!=5114444 or hashlib.sha256(b).hexdigest()!=MODEL_SHA:raise ValueError('Approved property source hash mismatch')
 return b
def fixture():return {'schema':SCHEMA,'units':'m','model_sha256':MODEL_SHA,'parts':[{'name':n,'visible':True,'offset':[0,0,0]} for n in LAYERS]}
def validate(scene):
 if not isinstance(scene,dict) or set(scene)!={'schema','units','model_sha256','parts'} or scene['schema']!=SCHEMA or scene['units']!='m' or scene['model_sha256']!=MODEL_SHA:raise ValueError('Approved immutable property model required')
 if not isinstance(scene['parts'],list) or len(scene['parts'])!=9 or [x.get('name') for x in scene['parts'] if isinstance(x,dict)]!=list(LAYERS):raise ValueError('All nine original layers in original order required')
 for p in scene['parts']:
  if set(p)!={'name','visible','offset'} or type(p['visible']) is not bool or not isinstance(p['offset'],list) or len(p['offset'])!=3 or any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>10 for x in p['offset']):raise ValueError('Bounded layer state required; offsets in metres within10')
 return copy.deepcopy(scene)
def archive(scene):
 import io,zipfile
 scene=validate(scene);out=io.BytesIO()
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('2239-sewanee-model.glb',source());z.writestr('workshop-build.json',json.dumps(scene,indent=2));z.writestr('2239-sewanee-layers.json',(ROOT/'2239-sewanee-layers.json').read_bytes());z.writestr('manifest.json',(ROOT/'manifest.json').read_bytes())
 return out.getvalue()
