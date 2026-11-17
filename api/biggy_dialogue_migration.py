"""Bounded root-only publication of existing49/51 questions; never creates chat/turn/task."""
import argparse,json
from api.biggy_dialogue import Store,root_path,digest,matched
SID='32f148f3efe6'
SHA='97b2961fca0ca8ef968b7faac9333cf83d5f198964ce9bdc4f658f0e2a4a141e'
TASKS=['41278d3c-60d7-423f-a62b-e78896e6e8a7','ba82c9f4-bb52-40a2-acef-b1acf5b230fd']
def binding(session):
 if session.session_id!=SID or session.profile!='biggy' or session.title!='Sentinel Network review — GPT and Biggy':raise ValueError('migration_session')
 message=session.messages[9];timing=message.get('timing') or message.get('voice_timing') or {}
 if message.get('role')!='assistant' or digest(message.get('content',''))!=SHA or message.get('timestamp')!=1794845077:raise ValueError('migration_source')
 if timing.get('request_id')!='30b14d5e-ed30-44f3-96c8-166eb00dd7c8' or timing.get('native_turn_id')!='01a1e519-8a64-7f12-a60c-551489a5b538' or timing.get('response_id')!='msg_07ed8e5f5b9d2fa2016afb297105c487d2ae0b62bbdcefbf3c':raise ValueError('migration_native_identity')
 native={k:timing[k] for k in ['request_id','native_thread_id','native_turn_id']}
 return {'profile':'biggy','session_id':SID,'message_ref':{'index':9,'timestamp':1794845077,'response_id':timing['response_id']},'content_sha256':SHA,'task_ids':TASKS,'questions':[message['content']],'native':native}
def main():
 p=argparse.ArgumentParser();p.add_argument('--publish-root-reviewed-sentinel49-forward',action='store_true');args=p.parse_args()
 from api.models import get_session
 session=get_session(SID);value=binding(session)
 if not matched(value,session):raise ValueError('migration_unmatched')
 if args.publish_root_reviewed_sentinel49_forward:print(json.dumps(Store(root_path()).publish(value)))
 else:print(json.dumps({'check':'PASS','binding':value,'productionChanged':False,'lineage':{'49':'complete','50':'uncertain_no_artifact_preserved','51':'complete'},'publication':'defer until root reviewed source/voice release; no voice claim here'}))
if __name__=='__main__':main()
