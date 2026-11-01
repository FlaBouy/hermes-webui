import importlib.util,sys,json,tempfile,unittest,copy
from pathlib import Path
from unittest.mock import patch
from api import biggy_gpt as m
class Save(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)/'conversation.json';self.original={'receiver':m.QUALIFIED_RECEIVER,'scope':'test','scopes':{},'requests':{'a':{'state':'complete','nested':{'values':[1]}},'b':{'state':'complete','nested':{'values':[2]}}},'admissions':{}};self.p.write_text(json.dumps(self.original));self.v=m._ScopedJournal(copy.deepcopy(self.original))
 def tearDown(self):self.tmp.cleanup()
 def read(self):return json.loads(self.p.read_text())
 def test_changed_row_and_other_writer_preserved(self):
  other=self.read();other['requests']['b']['nested']['values'].append(3);self.p.write_text(json.dumps(other));self.v['requests']['a']['nested']['values'].append(4);m._save(self.p,self.v);self.assertEqual(self.read()['requests']['b'],other['requests']['b']);self.assertEqual(self.read()['requests']['a']['nested']['values'],[1,4])
 def test_same_row_conflict_refused(self):
  other=self.read();other['requests']['a']['state']='changed';self.p.write_text(json.dumps(other));self.v['requests']['a']['state']='different';
  with self.assertRaises(ValueError):m._save(self.p,self.v)
  self.assertEqual(self.read(),other)
 def test_baseline_does_not_alias_caller_after_save(self):
  self.v['requests']['a']['nested']['values'].append(4);m._save(self.p,self.v);self.v['requests']['a']['nested']['values'].append(5);self.assertEqual(self.v.baseline['requests']['a']['nested']['values'],[1,4]);m._save(self.p,self.v);self.assertEqual(self.read()['requests']['a']['nested']['values'],[1,4,5])
 def test_failed_write_does_not_advance_baseline(self):
  before=copy.deepcopy(self.v.baseline);self.v['requests']['a']['state']='new'
  with patch.object(m.os,'replace',side_effect=OSError('injected')):
   with self.assertRaises(OSError):m._save(self.p,self.v)
  self.assertEqual(self.v.baseline,before);self.assertEqual(self.read(),self.original)
 def test_removal_refused(self):
  del self.v['requests']['a']
  with self.assertRaises(ValueError):m._save(self.p,self.v)
  self.assertEqual(self.read(),self.original)
 def test_identity_change_refused(self):
  self.v['scope']='different'
  with self.assertRaises(ValueError):m._save(self.p,self.v)
  self.assertEqual(self.read(),self.original)
 def test_new_row_is_private_snapshot(self):
  self.v['requests']['c']={'nested':[3]};m._save(self.p,self.v);self.v['requests']['c']['nested'].append(4);self.assertEqual(self.v.baseline['requests']['c'],{'nested':[3]})
 def test_validated_noop_does_not_replace_file(self):
  with patch.object(m.os,'replace',wraps=m.os.replace) as replace:
   m._save(self.p,self.v);replace.assert_not_called()
  self.assertEqual(self.read(),self.original)
if __name__=='__main__':unittest.main()
