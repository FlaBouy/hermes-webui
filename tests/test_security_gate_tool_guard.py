import json
from types import SimpleNamespace
import pytest
from api.security_gate import tool_guard
from api.security_gate.approval_store import Denied
from tests.test_security_gate_outbound import enrolled as enrolled

def plain_handler(name,args,**kw):raise AssertionError('unguarded dispatch ran')
class Registry:
    def dispatch(self,name,args,**kw):raise AssertionError('unguarded registry ran')

def test_old_aliases_cannot_bypass_tool_guard(enrolled,monkeypatch):
    import types
    # Each test owns its function objects, because installation mutates code to
    # protect aliases. It never changes installed Hermes files.
    fn=types.FunctionType(plain_handler.__code__,globals(),'owned')
    regfn=types.FunctionType(Registry.dispatch.__code__,globals(),'dispatch')
    cls=type('OwnedRegistry',(),{'dispatch':regfn});instance=cls();old=fn;old_registry=instance.dispatch
    module=SimpleNamespace(handle_function_call=fn);connectors=SimpleNamespace()
    tool_guard.install(module,cls,connectors)
    assert json.loads(old('terminal',{'command':'curl https://example.invalid'}))['error']=='privacy_gate_held'
    assert json.loads(old_registry('execute_code',{'code':'private'}))['error']=='privacy_gate_held'
    assert json.loads(old('unknown-future-tool',{}))['error']=='privacy_gate_held'
    assert json.loads(old('tool_call',{'tool':'mcp_send','arguments':{'private':'data'}}))['error']=='privacy_gate_held'

def test_read_tool_cannot_access_credentials_or_unknown_roots():
    for target in ['/Users/rick/.codex/auth.json','/etc/passwd','/Users/rick/.hermes/.env']:
        with pytest.raises(Denied):tool_guard.local_read('read_file',{'path':target})

def test_dispatcher_with_closure_is_also_guarded(enrolled):
    def factory():
        private='must-not-execute'
        def original(name,args,**kw):raise AssertionError(private)
        return original
    fn=factory();tool_guard._replace(fn,'connector:test')
    assert json.loads(fn('opaque',{}))['error']=='privacy_gate_held'
