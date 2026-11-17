"""Standalone stdlib tests: does not import repository conftest or production services."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from api.workshop_scene import fixture,validate,LIMITS,stl,digest
from api.workshop_service import Store

class Workshop(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.p=('rick','biggy','session1');self.row=self.store.create(self.p,{'operation':uuid.uuid4().hex,'kind':'machine'})
 def tearDown(self):self.tmp.cleanup()
 def test_two_fixtures_and_stl_reimport(self):
  for name,span in [('machine',[200,160,140]),('floor-plan',[6000,3000,4000])]:
   scene=fixture(name);data,m=stl(scene);pts=[[float(v) for v in l.split()[1:]] for l in data.decode().splitlines() if l.startswith('vertex')]
   actual=[max(v[i] for v in pts)-min(v[i] for v in pts) for i in range(3)]
   self.assertEqual(actual,span);self.assertEqual(len(pts),216);self.assertEqual(m['triangles'],72)
 def test_untrusted_shapes(self):
  for field,value in [('code','while(true){}'),('url','https://example.test'),('owner','other')]:
   s=fixture('machine');s[field]=value
   with self.assertRaises(ValueError):validate(s)
 def test_limit_and_plus_one(self):
  s=fixture('machine');s['parts']=[dict(s['parts'][0],name='Part '+str(i)) for i in range(64)];validate(s);s['parts'].append(dict(s['parts'][0],name='Part 64'))
  with self.assertRaises(ValueError):validate(s)
 def test_invalid_coordinates_names_materials(self):
  for field,value in [('size',[0,1,1]),('size',[float('inf'),1,1]),('position',[1e9,0,0]),('name','<script>'),('color','url(x)'),('shape','sphere')]:
   s=fixture('machine');s['parts'][0][field]=value
   with self.assertRaises(ValueError):validate(s)
 def test_owner_profile_session_isolation(self):
  for p in [('other','biggy','session1'),('rick','other','session1')]:
   with self.assertRaises(PermissionError):self.store.get(p,self.row['id'])
   self.assertEqual(self.store.listing(p),[])
  with self.assertRaises(PermissionError):self.store.action(('rick','biggy','session2'),self.row['id'],{'action':'save','revision':1})
 def test_saved_reopen_revokes_old_session(self):
  self.store.action(self.p,self.row['id'],{'action':'save','revision':1});r=self.store.action(('rick','biggy','session2'),self.row['id'],{'action':'reopen','revision':1});self.assertEqual(r['scene'],self.row['scene'])
  with self.assertRaises(PermissionError):self.store.action(self.p,r['id'],{'action':'save','revision':2})
 def test_atomic_failed_save(self):
  before=Path(self.tmp.name,self.row['id']+'.json').read_bytes()
  with patch('api.workshop_service.os.replace',side_effect=OSError('interrupted')):
   with self.assertRaises(OSError):self.store.action(self.p,self.row['id'],{'action':'save','revision':1})
  self.assertEqual(Path(self.tmp.name,self.row['id']+'.json').read_bytes(),before);self.assertFalse(list(Path(self.tmp.name).glob('*.tmp')))
 def test_restart_no_replay(self):
  r=self.row;r['state']='running';self.store._write(r);other=Store(self.tmp.name);self.assertEqual(other.get(self.p,r['id'])['state'],'interrupted')
 def test_export_auth_idempotency_and_nonoverwrite(self):
  body={'revision':1,'kind':'stl','operation':uuid.uuid4().hex};a=self.store.export(self.p,self.row['id'],body);b=self.store.export(self.p,self.row['id'],body);self.assertEqual(a['id'],b['id'])
  c=self.store.export(self.p,self.row['id'],dict(body,operation=uuid.uuid4().hex));self.assertNotEqual(a['id'],c['id'])
  self.assertEqual(self.store.download(self.p,self.row['id'],a['id'])[0],self.store.download(self.p,self.row['id'],c['id'])[0])
  with self.assertRaises(PermissionError):self.store.download(('other','biggy','session1'),self.row['id'],a['id'])
 def test_bad_ids_revision_snapshot(self):
  with self.assertRaises(ValueError):self.store.get(self.p,'../../private')
  with self.assertRaises(ValueError):self.store.action(self.p,self.row['id'],{'action':'save','revision':0})
  with self.assertRaises(ValueError):self.store.export(self.p,self.row['id'],{'kind':'snapshot','data':'invalid','revision':1,'operation':uuid.uuid4().hex})
 def test_no_model_fallback(self):
  with patch('api.workshop_service.http.client.HTTPConnection') as connection:
   with self.assertRaises(ValueError):self.store.create(self.p,{'operation':uuid.uuid4().hex,'kind':'generate','prompt':'small table'})
   connection.assert_not_called()
 def test_export_cleanup_retains_manifest(self):
  a=self.store.export(self.p,self.row['id'],{'kind':'build','revision':1,'operation':uuid.uuid4().hex})
  r=self.store.action(self.p,self.row['id'],{'action':'clear-exports','revision':1})
  self.assertEqual(r['artifacts'][0]['sha256'],a['sha256']);self.assertTrue(r['artifacts'][0]['removed']);self.assertEqual(r['scene'],self.row['scene'])
  with self.assertRaises(PermissionError):self.store.download(self.p,self.row['id'],a['id'])
 def test_dependency_quarantine(self):
  r=self.row;r['dependency']='other';self.store._write(r)
  with self.assertRaises(ValueError):self.store.get(self.p,r['id'])
 def test_operation_conflict(self):
  with self.assertRaises(ValueError):self.store.create(self.p,{'operation':self.row['operation'],'kind':'floor-plan'})
 def test_artifact_limit_plus_one(self):
  for i in range(LIMITS['artifacts_per_job']):self.store.export(self.p,self.row['id'],{'kind':'build','revision':1,'operation':uuid.uuid4().hex})
  with self.assertRaises(ValueError):self.store.export(self.p,self.row['id'],{'kind':'build','revision':1,'operation':uuid.uuid4().hex})
if __name__=='__main__':unittest.main(verbosity=2)
