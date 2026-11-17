"""Exact installed auth source, disposable config and state only."""
import importlib.util
from pathlib import Path
import sys
import types
import uuid


def load_auth(state,settings):
    state.mkdir(mode=0o700,parents=True)
    path=Path(__file__).resolve().parents[1]/'api/auth.py'
    config=types.ModuleType('api.config');config.STATE_DIR=state;config.load_settings=lambda:dict(settings);config.get_config=lambda:None
    previous=sys.modules.get('api.config');sys.modules['api.config']=config
    try:
        spec=importlib.util.spec_from_file_location('gate_disposable_auth_'+uuid.uuid4().hex,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    finally:
        if previous is None:sys.modules.pop('api.config',None)
        else:sys.modules['api.config']=previous
    return module
