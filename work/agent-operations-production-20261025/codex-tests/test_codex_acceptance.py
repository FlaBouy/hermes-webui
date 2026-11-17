import copy,hashlib,json,pathlib,sys,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from api.chief_agent_operations.policy_acceptance import verify_policy_analysis, EXPECTED
from api.chief_agent_operations.codex_observations import native_observation
from api.chief_agent_operations.exact_task_adapter import Refused


class CodexAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.source='A sufficiently long exact source quotation from the supplied policy code.'
        self.sha=hashlib.sha256(self.source.encode()).hexdigest()
        findings=[dict(check=k,answer=v,quote=self.source,reasoning='This explanation refers to the supplied code behavior.') for k,v in EXPECTED.items()]
        self.state=dict(request_id='r',operation_id='o',latest=dict(thread_id='t',turn_id='u'),events=[
            dict(event_id='start',kind='turn_started',provider='codex',thread_id='t',turn_id='u'),
            dict(event_id='output',kind='turn_event',provider='codex',thread_id='t',turn_id='u',payload=dict(method='item/completed',params=dict(item=dict(type='agentMessage',text=json.dumps(dict(findings=findings)))))),
            dict(event_id='terminal',kind='terminal',provider='codex',thread_id='t',turn_id='u',payload=dict(status='completed'))])
    def test_native_completion_and_host_source_checks(self):
        self.assertTrue(verify_policy_analysis(self.state,self.source,self.sha)['accepted'])
        observation=native_observation(self.state)
        self.assertIsNone(observation['heartbeat_at']);self.assertIsNone(observation['lease_until'])
    def test_output_without_native_terminal_is_not_completion(self):
        self.state['events'].pop()
        with self.assertRaises(Refused):verify_policy_analysis(self.state,self.source,self.sha)
    def test_interrupted_is_cancellation_not_success(self):
        self.state['events'][-1]['payload']['status']='interrupted'
        self.assertEqual(native_observation(self.state)['cancellation_observation'],'cancellation_confirmed')
        with self.assertRaises(Refused):verify_policy_analysis(self.state,self.source,self.sha)
    def test_wrong_turn_terminal_is_not_completion(self):
        self.state['events'][-1]['turn_id']='different'
        with self.assertRaises(Refused):verify_policy_analysis(self.state,self.source,self.sha)
    def test_source_change_or_tool_event_denied(self):
        with self.assertRaises(Refused):verify_policy_analysis(self.state,self.source+'changed',self.sha)
        self.state['events'][1]['payload']['params']['item']['type']='mcpToolCall'
        with self.assertRaises(Refused):verify_policy_analysis(self.state,self.source,self.sha)
    def test_duplicate_check_or_invented_quote_denied(self):
        item=self.state['events'][1]['payload']['params']['item'];output=json.loads(item['text'])
        output['findings'][1]=copy.deepcopy(output['findings'][0]);item['text']=json.dumps(output)
        with self.assertRaises(Refused):verify_policy_analysis(self.state,self.source,self.sha)


if __name__=='__main__':unittest.main()
