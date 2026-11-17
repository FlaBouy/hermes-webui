import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

MODULE=Path(__file__).with_name('chief_memory_inspector.py')
if not MODULE.exists():MODULE=Path(__file__).resolve().parents[1]/'api'/'chief_memory_inspector.py'
spec=importlib.util.spec_from_file_location('inspector_under_test',MODULE)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class ReaderTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  for name,_ in m.FILES.values():
   p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('Owner decision\n'+'evidence\n'*40)
 def tearDown(self):self.tmp.cleanup()
 def test_exact_bytes_and_dates_separate(self):
  result=m.read_source('readme',root=self.root)
  self.assertEqual(result['result'],'OK');self.assertEqual(result['citation']['lines'],[1,25])
  self.assertEqual(result['citation']['status'],'UNKNOWN');self.assertIsNone(result['citation']['source_at'])
  self.assertFalse(result['action_authority']);self.assertIsNotNone(result['citation']['storage_modified_at'])
 def test_bounded_next_excerpt(self):
  result=m.read_source('readme',root=self.root,start=26,end=50)
  self.assertEqual(result['citation']['lines'],[26,41]);self.assertEqual(len(result['excerpt'].splitlines()),16)
 def test_bad_paths_and_ranges_refused(self):
  for sid,start,end in [('../secret',1,25),('readme',0,25),('readme',1,201),('readme',True,2)]:
   with self.assertRaises(ValueError):m.read_source(sid,root=self.root,start=start,end=end)
 def test_symlink_and_oversize_unavailable(self):
  p=self.root/'README.md';p.unlink();p.symlink_to(self.root/'INDEX.md')
  self.assertEqual(m.read_source('readme',root=self.root)['result'],'UNAVAILABLE')
  (self.root/'INDEX.md').write_bytes(b'x'*(m.MAX_FILE+1))
  self.assertEqual(m.read_source('index',root=self.root)['result'],'UNAVAILABLE')
 def test_missing_not_success_or_empty_desk(self):
  (self.root/'README.md').unlink()
  result=m.snapshot('semantic',root=self.root)
  self.assertTrue(any(r['result']=='UNAVAILABLE' for r in result['rows']))
  self.assertFalse(result['complete'])
 def test_procedural_does_not_invent_adoption(self):
  result=m.snapshot('procedural',root=self.root)
  self.assertFalse(result['complete']);self.assertIn('No adopted',result['reason'])
 def test_working_injected_failure_retains_unknown(self):
  result=m.snapshot('working',working=lambda:{'result':'UNAVAILABLE','reason':'source denied','complete':False})
  self.assertEqual(result['working']['result'],'UNAVAILABLE');self.assertNotIn('tasks',result['working'])
 def test_reads_do_not_change_original_bytes(self):
  before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
  for view in ['semantic','decision','episodic','procedural']:m.snapshot(view,root=self.root)
  self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

class FakeHandler:
 def __init__(self):self.wfile=io.BytesIO();self.headers={};self.status=None
 def send_response(self,s):self.status=s
 def send_header(self,k,v):self.headers[k]=v
 def end_headers(self):pass

class HttpTests(unittest.TestCase):
 def call(self,url,profile='biggy'):
  h=FakeHandler();profiles=types.ModuleType('api.profiles');profiles.get_active_profile_name=lambda:profile
  def respond(handler,value,status=200):handler.status=status;handler.wfile.write(json.dumps(value).encode());return True
  with patch.dict(sys.modules,{'api.profiles':profiles}):m.handle(h,urlparse(url),respond)
  return h
 def test_foreign_profile_denied(self):self.assertEqual(self.call('/api/biggy/chief-memory',profile='other').status,403)
 def test_bad_and_duplicate_parameters_denied(self):
  for query in ['source=../../secrets','view=semantic&view=working','view=nope','command=promote','start=NaN&source=readme']:
   with self.subTest(query=query):self.assertEqual(self.call('/api/biggy/chief-memory?'+query).status,400)
 def test_no_store_success(self):
  h=self.call('/api/biggy/chief-memory?view=procedural')
  self.assertEqual(h.status,200);self.assertEqual(h.headers['Cache-Control'],'no-store')
  self.assertTrue(json.loads(h.wfile.getvalue())['read_only'])

if __name__=='__main__':unittest.main()
