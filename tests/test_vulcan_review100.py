"""GPT review 100 (hermes side): per-heater marking of terminal commands (the conditional runner cutoff was withdrawn in 103), the WebSocket
Connection field, the microscope route behind the same-origin check, and stop checks on the page."""
from pathlib import Path

from api import vulcan_controls as vc

ROOT = Path(__file__).resolve().parents[1]


def test_terminal_commands_mark_only_their_heaters():
    assert vc._gcode_heaters({'commands': ['M105']}) == ()
    assert vc._gcode_heaters({'commands': ['G28', 'M114']}) == ()
    assert vc._gcode_heaters({'commands': ['M104 S200']}) == ('tool',)
    assert vc._gcode_heaters({'command': 'M190 S60'}) == ('bed',)
    assert vc._gcode_heaters({'commands': ['M303 E0 S200']}) == ('bed', 'tool')
    assert vc._gcode_heaters({'commands': ['@pause']}) == ('tool', 'bed')      # unreadable counts as both
    assert vc._gcode_heaters({'commands': ['M105 ; temps']}) == ()


def test_resend_outcome_survives_confirmation_record():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert src.count("kept = {k: v for k, v in (_cutoff.get(h) or {}).items() if k == 'resend'}") == 2


def test_connection_fields_combine():
    src = (ROOT / 'api' / 'vulcan_controls.py').read_text(encoding='utf-8')
    assert "if key == b'connection' and key in fields:" in src


def test_microscope_route_is_behind_same_origin():
    src = (ROOT / 'api' / 'routes.py').read_text(encoding='utf-8')
    i = src.index("if parsed.path == '/api/biggy/lab/microscope/open':")
    block = src[i:i + 600]
    assert 'read_body(handler)' in block and '_check_same_origin_browser_request' in block
    assert src.index("_csrf_rejection_error(handler)") < i                      # after the shared CSRF check


def test_page_asks_before_acting():
    glue = (ROOT / 'static' / 'voicemodule-glue.js').read_text(encoding='utf-8')
    assert "spec.act.op !== 'lockout' && !(await liveTurn())" in glue
    assert 'window.__biggyBatchLive = live;' in glue
    for f in ('biggy-siggen.js', 'biggy-scope.js'):
        assert "window.__biggyBatchLive()" in (ROOT / 'static' / f).read_text(encoding='utf-8')
