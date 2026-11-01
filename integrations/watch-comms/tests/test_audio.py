import importlib.util,sys,unittest,types,io
from pathlib import Path
P=Path(__file__).resolve().parents[1]
def load(name,path):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);sys.modules[name]=m;s.loader.exec_module(m);return m
from api.phone_watch_ptt import reply_audio as A
class Tests(unittest.TestCase):
 def setUp(self):
  self.target=types.SimpleNamespace(owner='owner',profile='biggy',conversation='2b2f43a33884',peer='watch',epoch='85f99b40-e546-4c44-871b-63a9855129cf')
  self.body={'request_id':'eca39ddf-a43c-40f2-96aa-18a1a12522e0','enrollment_epoch':'411a9b7e-49cd-4227-b2e4-417ec33f3719','audio_sha256':'a'*64,'current_epoch':self.target.epoch,'playback_id':'50adc821-410f-4517-aa04-9515a268fa4d','offset':0};self.calls=0;self.cache=A.BoundedAudioCache();self.text='Retained Biggy reply.'
 def render(self,text,check):
  check();self.calls+=1;return b'ID3'+text.encode()
 def run_audio(self,**kw):
  options=dict(read_status=lambda d:{'state':'complete','text':self.text},authorize=lambda t:True,render_audio=self.render,acquire_custody=lambda *args:lambda:True,cache=self.cache);options.update(kw);return A.render_retained_reply(self.body,self.target,**options)
 def test_only_verified_saved_reply_no_other_operation(self):
  r=self.run_audio();self.assertEqual(r.request_id,self.body['request_id']);self.assertEqual(r.voice_profile,'austin');self.assertEqual(r.next_offset,-1);self.assertEqual(self.calls,1)
 def test_idempotent_scoped_cache(self):
  self.run_audio();self.body['playback_id']='238a1011-2935-4b4b-a601-baf8dc49c4b8';self.run_audio();self.assertEqual(self.calls,1)
  self.target.owner='other';self.run_audio();self.assertEqual(self.calls,2)
 def test_voice_selection_change_invalidates_cache(self):
  self.run_audio(voice_key_for=lambda:'voice1');self.run_audio(voice_key_for=lambda:'voice2');self.assertEqual(self.calls,2)
 def test_authority_denied_before_render(self):
  with self.assertRaises(A.AudioRefused):self.run_audio(authorize=lambda t:False)
  self.assertEqual(self.calls,0)
 def test_revoke_during_render_never_delivers(self):
  checks=iter([True,False])
  with self.assertRaises(A.AudioRefused):self.run_audio(authorize=lambda t:next(checks))
 def test_no_unconfirmed_failed_cancelled_or_blank_reply(self):
  for state in ['uncertain','processing','cancelled','failed']:
   with self.assertRaises(A.AudioRefused):self.run_audio(read_status=lambda d:{'state':state,'text':'never speak'})
  for value in ['',None,'x'*10001]:
   with self.assertRaises(A.AudioRefused):self.run_audio(read_status=lambda d:{'state':'complete','text':value})
  self.assertEqual(self.calls,0)
 def test_wrong_identity_or_caller_text_refused(self):
  for key,value in [('request_id','bad'),('audio_sha256','bad'),('current_epoch','411a9b7e-49cd-4227-b2e4-417ec33f3719'),('offset',True),('offset',9999),('text','caller injection')]:
   original=dict(self.body);self.body[key]=value
   with self.assertRaises((A.AudioRefused,ValueError)):self.run_audio()
   self.body=original
  self.assertEqual(self.calls,0)
 def test_segments_exact_canonical_text(self):
  self.text=('same canonical context. '*70);parts=[]
  while True:
   r=self.run_audio();parts.append(r.audio[3:].decode());self.assertLessEqual(len(parts[-1]),A.SEGMENT_CHARS)
   if r.next_offset<0:break
   self.body['offset']=r.next_offset
  self.assertEqual(''.join(parts),self.text)
 def test_native_custody_denial_prevents_provider_and_cached_output(self):
  def denied(*args):raise A.AudioRefused("native_custody_required")
  with self.assertRaises(A.AudioRefused):self.run_audio(acquire_custody=denied)
  self.assertEqual(self.calls,0)
  self.run_audio()
  with self.assertRaises(A.AudioRefused):self.run_audio(acquire_custody=denied)
  self.assertEqual(self.calls,1)
 def test_audio_bounds(self):
  for value in [b'',b'x'*(A.MAX_AUDIO+1)]:
   with self.assertRaises(A.AudioRefused):self.run_audio(render_audio=lambda text,check:value)
 def test_cache_busy_and_ttl_and_capacity(self):
  clock=[0];c=A.BoundedAudioCache(limit=2,ttl=5,clock=lambda:clock[0]);c.obtain('a',lambda:b'a');c.obtain('b',lambda:b'b');c.obtain('c',lambda:b'c');self.assertEqual(len(c.rows),2);clock[0]=6;c.obtain('d',lambda:b'd');self.assertEqual(len(c.rows),1)
 def test_provider_response_type_size(self):
  class Response(io.BytesIO):headers={'Content-Type':'audio/mpeg'}
  self.assertEqual(A.buffer_existing_voice(Response(b'ID3')) ,b'ID3')
  class Bad(Response):headers={'Content-Type':'text/html'}
  with self.assertRaises(A.AudioRefused):A.buffer_existing_voice(Bad(b'no'))
if __name__=='__main__':unittest.main()
