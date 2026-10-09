"""Semantic tests: core-monitor map expectation for radar_view_model payloads."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE_MONITOR = REPO / "static" / "core-monitor.js"
NODE = shutil.which("node")


class CoreMonitorMapExpectationTests(unittest.TestCase):
    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_radar_only_fast_voice_keeps_row_pending_for_map(self) -> None:
        script = f"""
const fs = require('fs');
const path = {json.dumps(str(CORE_MONITOR))};
const src = fs.readFileSync(path, 'utf8');
const el = () => ({{
  style: {{}}, children: [], hidden: false,
  appendChild() {{}}, append() {{}}, setAttribute() {{}}, removeProperty() {{}},
  getBoundingClientRect: () => ({{left:0,right:0,top:0,bottom:0,width:0,height:0}}),
  querySelector: () => null, offsetParent: null,
}});
global.document = {{
  hidden: false,
  createElement: el,
  body: {{ appendChild() {{}} }},
  getElementById: () => null,
}};
global.window = global;
global.window.addEventListener = () => {{}};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.performance = {{ now: () => 1000 }};
global.setInterval = () => 0;
global.fetch = async () => ({{ ok: false }});
eval(src);
const sid = 'sess-1';
const id = global.__biggyRoundTrip.start(sid, 'typed');
global.__biggyRoundTrip.response(sid, {{
  biggy_fast_voice_route: true,
  correlation_id: 'corr-1',
  radar_view_model: {{ auto_open_in_gui_dialog: true, available: true }},
  delivery_presentation: 'gulf_storm_tracking_map',
}}, id);
const gen = global.__biggyRoundTrip.generation(sid);
console.log(JSON.stringify({{hasGen: !!gen, genId: gen && gen.id, corr: gen && gen.correlation}}));
"""
        result = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        out = json.loads(result.stdout)
        self.assertTrue(out["hasGen"])
        self.assertTrue(out["genId"])


if __name__ == "__main__":
    unittest.main()
