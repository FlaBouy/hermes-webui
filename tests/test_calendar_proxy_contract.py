import copy
import pytest
from api.voicemodule_proxy import page_command

def command():
 return {'id':'command1','module':'calendar','action':'calendar','payload':{'schema':'biggy.calendar.gui-request.v1','request_id':'a'*32,'turn_id':'b'*12,'phase':'action','owner':{'account':'owner-account','session_id':'biggy-session'},'request':{'action':'create'}}}

def test_calendar_passthrough_is_fixed_and_preserves_owned_payload():
 c=command();assert page_command(c)==c

@pytest.mark.parametrize('field,value',[('schema','wrong'),('request_id','not-an-id'),('turn_id','wrong'),('phase','delete'),('owner',{}),('request','bad')])
def test_malformed_calendar_command_refused(field,value):
 c=command();c['payload'][field]=value;assert page_command(c)['refused']=='invalid bound Calendar request'

def test_other_gui_action_contract_stays_unchanged():
 assert page_command({'module':'cockpit','action':'home'})['executor_action']=='cockpit_home'
