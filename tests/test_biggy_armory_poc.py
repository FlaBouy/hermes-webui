"""Read-only catalog contract; no app state, provider or credentials required."""
import ast
import importlib.util
from pathlib import Path
import sys
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]


def load_catalog():
    spec = importlib.util.spec_from_file_location('api.biggy_armory', ROOT/'api/biggy_armory.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_catalog_has_25_distinct_honest_entries():
    result = load_catalog().catalog()
    assert result['owner'] == 'biggy'
    assert result['schema'] == 'biggy.armory.catalog.v1'
    assert result['connections_available'] is False
    assert result['execution_available'] is False
    assert len(result['cards']) == len({c['id'] for c in result['cards']}) == 25
    assert {'canva', 'github', 'gmail', 'gcal', 'gdocs', 'gdrive', 'gsheets'} <= {c['id'] for c in result['cards']}
    assert all(set(c) == {'id', 'name', 'description', 'auth_type'} for c in result['cards'])


def test_read_does_not_share_mutable_state():
    module = load_catalog()
    first = module.catalog()
    first['cards'][0]['name'] = 'modified'
    first['cards'].clear()
    assert len(module.catalog()['cards']) == 25
    assert module.catalog()['cards'][0]['name'] == 'Canva'


def test_actual_catalog_route_is_independent_of_conversation(monkeypatch):
    import types
    calls=[]
    stub=types.ModuleType('api.biggy_armory_http')
    stub.handle=lambda handler,parsed,method,body,respond: calls.append((parsed.path,method,body)) or respond(handler,{'ok':True})
    monkeypatch.setitem(sys.modules,'api.biggy_armory_http',stub)
    tree=ast.parse((ROOT/'api/routes.py').read_text())
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='handle_get')
    namespace={'j':lambda handler,payload:payload}
    exec(compile(ast.Module(body=[function],type_ignores=[]),'api/routes.py','exec'),namespace)
    assert namespace['handle_get'](object(),urlparse('/api/biggy/armory/catalog'))=={'ok':True}
    assert calls==[('/api/biggy/armory/catalog','GET',None)]
