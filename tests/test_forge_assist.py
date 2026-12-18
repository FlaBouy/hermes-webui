import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import forge_assist as fa


def test_parse_keeps_only_valid_ops():
    text = '<think>x</think>```json\n' + json.dumps({'answer': 'Done as asked.', 'ops': [
        {'op': 'add', 'args': {'kind': 'box', 'params': {'x': 40, 'y': 30, 'z': 10}, 'at': [110, 110, 0]}},
        {'op': 'add', 'args': {'kind': 'cyl', 'hole': True, 'params': {'d': 6, 'h': 12}, 'at': [110, 110, -1]}},
        {'op': 'select', 'args': {'names': ['Box 1', 'Cylinder 1']}},
        {'op': 'group', 'args': {}},
        {'op': 'slice', 'args': {}},                                  # not an editor operation
        {'op': 'rotate', 'args': {'axis': 'q', 'degrees': 90}},       # bad axis
        {'op': 'import_stl', 'args': {'file': '../etc/passwd'}},      # not a project file
        {'op': 'set_size', 'args': {'axis': 'x', 'value': 1e9}}]}) + '\n```'
    answer, ops, dropped = fa.parse(text, ['part.stl'])
    assert [o['op'] for o in ops] == ['add', 'add', 'select', 'group'] and dropped == 4
    assert ops[1]['args']['hole'] is True and ops[0]['args']['params'] == {'x': 40.0, 'y': 30.0, 'z': 10.0}


def test_parse_plain_text_gives_no_ops():
    answer, ops, dropped = fa.parse('I am not sure what you mean.', [])
    assert ops == [] and 'not sure' in answer


def test_flattened_args_accepted():
    _, ops, dropped = fa.parse('{"answer":"x","ops":[{"op":"add","kind":"cyl","name":"h1","hole":true,"params":{"d":6,"h":11},"at":[110,110,-0.5]},{"op":"select","names":["h1"]}]}', [])
    assert dropped == 0 and ops[0]['args']['name'] == 'h1' and ops[1]['args']['names'] == ['h1']
