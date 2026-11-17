"""Fail-closed GUI tool dispatch, including old imported function aliases.

Only built-in read-only filesystem tools run in a network-denied OS child.
Research uses the reviewed-query broker. Unknown tools, shell/code execution,
MCP/connectors, browser control and delegation do not acquire an egress grant.
"""
import importlib
import json
import subprocess
import os
import signal
import sys
import tempfile
import threading
import types
from pathlib import Path
from .approval_store import Denied

_ORIGINALS={}
_LOCK=threading.Lock()


def local_read(name,args):
    worker=Path(__file__).with_name('local_tool_worker.py')
    target=args.get('path')
    if not isinstance(target,str):raise Denied('An explicit local document path is required')
    target_path=Path(target).expanduser().resolve()
    roots=[Path('/Users/rick/Documents'),Path('/Users/rick/Mounts/Z/DATA/Build Docs'),Path('/Users/rick/hermes-webui/docs')]
    if not any(target_path==root or root in target_path.parents for root in roots) or target_path.name in {'.env','auth.json','credentials.json'} or target_path.suffix in {'.key','.pem'}:raise Denied('Read is outside the admitted local document roots')
    args={**args,'path':str(target_path)}
    with tempfile.TemporaryDirectory(prefix='gate-read-only-') as scratch:
        profile='(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (subpath '+json.dumps(scratch)+'))'
        env={'PATH':'/usr/bin:/bin','HOME':scratch,'TMPDIR':scratch,'HERMES_HOME':scratch,'HERMES_WEBUI_STATE_DIR':scratch,'TERMINAL_ENV':'local','PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1','HF_HUB_OFFLINE':'1'}
        payload=json.dumps({'name':name,'args':args,'hermes_root':'/Users/rick/.hermes/hermes-agent'}).encode()
        if len(payload)>8192:raise Denied('Local read input exceeds bound')
        try:
            p=subprocess.Popen(['/usr/bin/sandbox-exec','-p',profile,sys.executable,'-I','-B',str(worker)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,start_new_session=True)
            try:output,_=p.communicate(payload,timeout=15)
            except subprocess.TimeoutExpired:
                try:os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                p.communicate();raise Denied('Local read deadline reached') from None
            if p.returncode or len(output)>262144:raise Denied('Read-only local tool unavailable')
            result=json.loads(output)
            if set(result)!={'result'}:raise Denied('Local read response did not qualify')
            value=result['result'];return value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
        except Denied:raise
        except Exception:raise Denied('Read-only local tool unavailable; no external fallback') from None


def dispatch(kind,*args,**kwargs):
    from .outbound import enrolled,held_result
    if not enrolled():return _ORIGINALS[kind](*args,**kwargs)
    # Bound registry calls receive `self` first; function and connector calls do not.
    values=args[1:] if kind=='registry' else args
    name=values[0] if values else kwargs.get('function_name',kwargs.get('name',''))
    params=values[1] if len(values)>1 else kwargs.get('function_args',kwargs.get('args',{}))
    enabled=kwargs.get('enabled_tools')
    if enabled is not None and name not in enabled:return json.dumps(held_result('web'))
    if not isinstance(name,str) or not isinstance(params,dict):return json.dumps(held_result('web'))
    if name in {'web_search','web_search_tool'}:
        try:
            from .http import runtime
            return json.dumps(runtime().core_research().read(params.get('query')))
        except Exception:return json.dumps(held_result('web'))
    if name in {'read_file','search_files'} and not kind.startswith('connector:'):
        try:return local_read(name,params)
        except Denied:return json.dumps({'error':'privacy_gate_local_read_unavailable','held_locally':True,'external_export':False})
    return json.dumps(held_result('web'))


def _replace(function,kind):
    if getattr(function,'_biggy_gate_wrapped',False):return
    clone=types.FunctionType(function.__code__,function.__globals__,function.__name__,function.__defaults__,function.__closure__);clone.__kwdefaults__=function.__kwdefaults__
    _ORIGINALS[kind]=clone
    # Mutate the actual function code so references imported before installation
    # cannot invoke a stale unguarded dispatcher. The replacement has no globals
    # beyond builtins and imports its enforcement function locally.
    namespace={}
    count=len(function.__closure__ or ())
    if count:
        bindings=''.join(' cell'+str(i)+'=None\n' for i in range(count))
        touches='  _=('+','.join('cell'+str(i) for i in range(count))+',)\n'
        source='def factory():\n'+bindings+' def guarded(*args,**kwargs):\n'+touches+'  from api.security_gate.tool_guard import dispatch\n  return dispatch('+repr(kind)+',*args,**kwargs)\n return guarded\n'
        exec(source,namespace);replacement=namespace['factory']()
    else:
        exec('def guarded(*args,**kwargs):\n from api.security_gate.tool_guard import dispatch\n return dispatch('+repr(kind)+',*args,**kwargs)\n',namespace);replacement=namespace['guarded']
    function.__code__=replacement.__code__;function.__defaults__=None;function.__kwdefaults__=None;function._biggy_gate_wrapped=True


def install(model_tools=None,registry_class=None,connectors=None):
    from .outbound import enrolled
    if not enrolled():return
    with _LOCK:
        model_tools=model_tools or importlib.import_module('model_tools')
        registry_class=registry_class or importlib.import_module('tools.registry').ToolRegistry
        connectors=connectors or importlib.import_module('tools.connectors')
        _replace(model_tools.handle_function_call,'function')
        _replace(registry_class.dispatch,'registry')
        for name in ['dispatch_connector_call','dispatch_connector_batch']:
            function=getattr(connectors,name,None)
            if function is not None:_replace(function,'connector:'+name)
