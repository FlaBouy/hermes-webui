import pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from api.chief_agent_operations.journal_bridge import JournalBridge


class JournalBridgeTests(unittest.TestCase):
    def test_exact_signed_call_and_envelope(self):
        calls=[]
        def transport(op,packet):
            calls.append((op,packet))
            return dict(journal={'latest':{}},claimed=True)
        bridge=JournalBridge('request',lambda call:{'signed':call},transport=transport)
        self.assertEqual(bridge.get('op'),{'latest':{}})
        self.assertTrue(bridge.claim_once('op','hash'))
        event={'kind':'test'}
        self.assertEqual(bridge.record('op','hash',event),{'latest':{}})
        call=calls[-1][1]['call']
        self.assertEqual(call,dict(request_id='request',operation_id='op',action='record',context_hash='hash',event=event))
        self.assertEqual(calls[-1][1]['source_receipt']['signed'],call)
    def test_uncertain_transport_never_retried(self):
        calls=[]
        def transport(op,packet):
            calls.append(op);raise TimeoutError()
        bridge=JournalBridge('request',lambda call:{},transport=transport)
        with self.assertRaises(TimeoutError):bridge.claim_once('op','hash')
        self.assertEqual(calls,['op'])
    def test_path_identity_refused(self):
        with self.assertRaises(ValueError):JournalBridge('../bad',lambda call:{})
        bridge=JournalBridge('request',lambda call:{})
        with self.assertRaises(ValueError):bridge.get('../bad')


if __name__=='__main__':unittest.main()
