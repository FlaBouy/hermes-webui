"""Node VM semantic tests for owned fast-voice map handoff guards."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HELPER_JS = REPO / "static" / "biggy_fast_voice_completion.js"
NODE = shutil.which("node")

RADAR = {
    "schema": "argus.nowcoast_view_model.v1",
    "available": True,
    "auto_open_in_gui_dialog": True,
}


def _run_node(script: str) -> dict:
    assert NODE, "node is required for fast-voice completion semantic tests"
    result = subprocess.run([NODE, "-e", script], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)


class FastVoiceCompletionSemanticTests(unittest.TestCase):
    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_fast_voice_map_handoff_semantic_guards(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox, {{filename: 'biggy_fast_voice_completion.js'}});
const api = sandbox.BiggyFastVoiceCompletion;
const radar = {json.dumps(RADAR)};
const sid = 'sess-live';
const corr = 'corr-live-1';
const baseStart = {{
  session_id: sid,
  correlation_id: corr,
  delivery_presentation: 'gulf_storm_tracking_map',
  radar_view_model: radar,
  backend: 'governed_pa',
}};
const assistant = {{
  role: 'assistant',
  biggy_fast_voice_route: true,
  _correlation_id: corr,
  content: 'briefing',
}};
let opens = 0;
const hooks = {{
  handoffTravelVisuals() {{ opens++; }},
  tryNowcoastAutoOpen() {{ opens++; }},
}};
function ctx(overrides) {{
  return Object.assign({{
    activeSid: sid,
    currentSessionId: sid,
    startData: baseStart,
    messages: [assistant],
    duplicateReceipt: false,
    bootHydration: false,
    coreMonitorId: '7',
    roundTripGeneration: {{id: '7', correlation: corr}},
  }}, overrides || {{}});
}}
const live = api.runFastVoiceMapHandoff(ctx(), hooks);
const staleSession = api.runFastVoiceMapHandoff(ctx({{currentSessionId: 'other-home'}}), hooks);
const stalePayloadSid = api.runFastVoiceMapHandoff(ctx({{startData: Object.assign({{}}, baseStart, {{session_id: 'wrong'}})}}), hooks);
const nullScoped = api.runFastVoiceMapHandoff(ctx({{messages: []}}), hooks);
const duplicate = api.runFastVoiceMapHandoff(ctx({{duplicateReceipt: true}}), hooks);
const textOnly = api.runFastVoiceMapHandoff(ctx({{
  messages: [{{role:'assistant', biggy_fast_voice_route:true, _correlation_id: corr}}],
  startData: Object.assign({{}}, baseStart, {{delivery_presentation:'text_only', radar_view_model: {{available:true, auto_open_in_gui_dialog:false}}}}),
}}), hooks);
const homeBlocked = api.runFastVoiceMapHandoff(ctx({{
  homeDismissBaselineAt: 100,
  homeDismissPeek: {{session: sid, at: 200}},
}}), hooks);
const homeFresh = api.runFastVoiceMapHandoff(ctx({{
  homeDismissBaselineAt: 200,
  homeDismissPeek: {{session: sid, at: 200}},
}}), hooks);
console.log(JSON.stringify({{live, staleSession, stalePayloadSid, nullScoped, duplicate, textOnly, homeBlocked, homeFresh}}));
"""
        out = _run_node(script)
        self.assertTrue(out["live"]["opened"])
        for key in ("staleSession", "stalePayloadSid", "nullScoped", "duplicate", "textOnly", "homeBlocked"):
            self.assertFalse(out[key]["opened"])
        self.assertTrue(out["homeFresh"]["opened"])

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_merge_start_data_speaker_identity(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const base = {{ role: 'assistant', content: 'x' }};
const storm = api.mergeStartDataOntoAssistant(base, {{
  backend: 'governed_pa',
  voice_personality: 'argus',
  delivery_presentation: 'gulf_storm_tracking_map',
}}, 'c1');
const cal = api.mergeStartDataOntoAssistant(base, {{
  backend: 'governed_pa',
  direct_governed_read: true,
  voice_personality: 'biggy',
  delivery_presentation: 'text_only',
}}, 'c2');
const statusStorm = api.composeFastVoiceStatus({{ voice_personality: 'argus' }});
const statusCal = api.composeFastVoiceStatus({{ backend: 'governed_pa', voice_personality: 'biggy' }});
console.log(JSON.stringify({{
  stormArgus: storm.assistant_identity === 'argus' && storm.argus_response === true,
  calBiggy: cal.assistant_identity === 'biggy' && !cal.argus_response,
  statusStorm, statusCal,
}}));
"""
        out = _run_node(script)
        self.assertTrue(out["stormArgus"])
        self.assertTrue(out["calBiggy"])
        self.assertEqual(out["statusStorm"], "Biggy · GPT → A.R.G.U.S.")
        self.assertEqual(out["statusCal"], "Biggy · governed read")

    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_should_not_apply_returned_session_when_user_left(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const ok = api.shouldApplyReturnedSession({{activeSid:'a', currentSessionId:'b', startData:{{session_id:'a'}}}});
const ok2 = api.shouldApplyReturnedSession({{activeSid:'a', currentSessionId:'a', startData:{{session_id:'a'}}}});
console.log(JSON.stringify({{mismatch: ok, match: ok2}}));
"""
        out = _run_node(script)
        self.assertFalse(out["mismatch"])
        self.assertTrue(out["match"])


    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_fast_voice_post_start_branch_hook_guards(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox, {{filename: 'biggy_fast_voice_completion.js'}});
const api = sandbox.BiggyFastVoiceCompletion;
const sid = 'sess-a';
const startData = {{
  session_id: sid,
  backend: 'governed_pa',
  reply: 'late assistant',
  session: {{ session_id: sid, messages: [{{role:'assistant', content:'late'}}] }},
}};
const hooks = {{
  counts: {{ render: 0, lane: 0, status: 0, read: 0, list: 0, removeThinking: 0, setBusy: 0, updateSendBtn: 0 }},
  removeThinking() {{ hooks.counts.removeThinking++; }},
  setBusy() {{ hooks.counts.setBusy++; }},
  updateSendBtn() {{ hooks.counts.updateSendBtn++; }},
  renderMessages() {{ hooks.counts.render++; }},
  renderArgusLane() {{ hooks.counts.lane++; }},
  setComposerStatus() {{ hooks.counts.status++; }},
  autoReadLastAssistant() {{ hooks.counts.read++; }},
  renderSessionList() {{ hooks.counts.list++; }},
}};
function run(overrides) {{
  const ctx = Object.assign({{
    activeSid: sid,
    currentSessionId: sid,
    startData,
    homeDismissBaselineAt: 0,
    homeDismissPeek: {{ session: '', at: 0 }},
  }}, overrides || {{}});
  const state = {{ messages: [], session: {{ session_id: ctx.currentSessionId }} }};
  const out = api.runFastVoicePostStartBranch(ctx, {{
    getMessages: () => state.messages,
    setMessages: (m) => {{ state.messages = m; }},
    getSession: () => state.session,
    setSession: (s) => {{ state.session = s; }},
    messages: state.messages,
    session: state.session,
  }}, hooks);
  return {{ out, counts: Object.assign({{}}, hooks.counts) }};
}}
const owned = run();
hooks.counts = {{ render: 0, lane: 0, status: 0, read: 0, list: 0, removeThinking: 0, setBusy: 0, updateSendBtn: 0 }};
const staleSession = run({{ currentSessionId: 'sess-b' }});
hooks.counts = {{ render: 0, lane: 0, status: 0, read: 0, list: 0, removeThinking: 0, setBusy: 0, updateSendBtn: 0 }};
const homeAfterPending = run({{
  homeDismissBaselineAt: 100,
  homeDismissPeek: {{ session: sid, at: 200 }},
}});
console.log(JSON.stringify({{ owned, staleSession, homeAfterPending }}));
"""
        out = _run_node(script)
        self.assertTrue(out["owned"]["out"]["presented"])
        self.assertEqual(out["owned"]["counts"]["render"], 1)
        self.assertEqual(out["owned"]["counts"]["read"], 1)
        self.assertFalse(out["staleSession"]["out"]["presented"])
        self.assertEqual(out["staleSession"]["counts"]["render"], 0)
        self.assertEqual(out["staleSession"]["counts"]["read"], 0)
        self.assertFalse(out["homeAfterPending"]["out"]["presented"])
        self.assertEqual(out["homeAfterPending"]["counts"]["read"], 0)
        self.assertEqual(out["owned"]["counts"]["setBusy"], 1)
        self.assertEqual(out["owned"]["counts"]["removeThinking"], 1)
        self.assertEqual(out["staleSession"]["counts"]["setBusy"], 0)
        self.assertEqual(out["staleSession"]["counts"]["removeThinking"], 0)
        self.assertEqual(out["homeAfterPending"]["counts"]["setBusy"], 0)


    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_post_start_merge_uses_live_getSession(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const sid = 'sess-live';
let live = {{ session_id: sid, title: 'keep-me', extra_field: 42 }};
const startData = {{
  session_id: sid,
  session: {{ session_id: sid, messages: [{{role:'assistant', content:'x'}}] }},
}};
const ctx = {{ activeSid: sid, currentSessionId: sid, startData, homeDismissBaselineAt: 0, homeDismissPeek: {{session:'',at:0}} }};
api.runFastVoicePostStartBranch(ctx, {{
  getSession: () => live,
  setSession: (s) => {{ live = s; }},
  getMessages: () => [],
  setMessages: () => {{}},
}}, {{ removeThinking(){{}}, setBusy(){{}}, updateSendBtn(){{}}, renderSessionList(){{}} }});
console.log(JSON.stringify({{ title: live.title, extra: live.extra_field, sid: live.session_id }}));
"""
        out = _run_node(script)
        self.assertEqual(out["title"], "keep-me")
        self.assertEqual(out["extra"], 42)
        self.assertEqual(out["sid"], "sess-live")



    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_fast_voice_post_start_owned_ui_cleanup_only(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const INFLIGHT = {{ 'old-sess': true }};
const S = {{
  activeStreamId: 'stream-owner',
  session: {{ session_id: 'new-sess', active_stream_id: 'stream-owner' }},
  messages: [],
}};
const activeSid = 'old-sess';
const startData = {{ session_id: activeSid, backend: 'gpt' }};
delete INFLIGHT[activeSid];
const ctx = {{
  activeSid,
  currentSessionId: S.session.session_id,
  startData,
  homeDismissBaselineAt: 0,
  homeDismissPeek: {{ session: '', at: 0 }},
}};
const hooks = {{ counts: {{ busy: 0 }}, setBusy() {{ this.counts.busy++; }}, removeThinking() {{}}, updateSendBtn() {{}} }};
const branch = api.runFastVoicePostStartBranch(ctx, {{
  getSession: () => S.session,
  setSession: (s) => {{ S.session = s; }},
  getMessages: () => S.messages,
  setMessages: (m) => {{ S.messages = m; }},
}}, hooks);
if (branch && branch.presented) {{
  S.activeStreamId = null;
  if (S.session && S.session.session_id === activeSid) S.session.active_stream_id = null;
}}
console.log(JSON.stringify({{
  inflightCleared: !INFLIGHT[activeSid],
  stream: S.activeStreamId,
  sessionStream: S.session.active_stream_id,
  busy: hooks.counts.busy,
  presented: !!(branch && branch.presented),
}}));
"""
        out = _run_node(script)
        self.assertTrue(out["inflightCleared"])
        self.assertFalse(out["presented"])
        self.assertEqual(out["stream"], "stream-owner")
        self.assertEqual(out["sessionStream"], "stream-owner")
        self.assertEqual(out["busy"], 0)


    @unittest.skipIf(NODE is None, "node not on PATH")
    def test_owned_completion_clears_active_stream(self) -> None:
        helper = json.dumps(str(HELPER_JS))
        script = f"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync({helper}, 'utf8');
const sandbox = {{}};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const api = sandbox.BiggyFastVoiceCompletion;
const sid = 'sess-owned';
const S = {{
  activeStreamId: 'stream-live',
  session: {{ session_id: sid, active_stream_id: 'stream-live' }},
  messages: [],
}};
const startData = {{ session_id: sid, backend: 'gpt', session: {{ session_id: sid, messages: [] }} }};
const branch = api.runFastVoicePostStartBranch({{
  activeSid: sid,
  currentSessionId: sid,
  startData,
  homeDismissBaselineAt: 0,
  homeDismissPeek: {{ session: '', at: 0 }},
}}, {{
  getSession: () => S.session,
  setSession: (s) => {{ S.session = s; }},
  getMessages: () => S.messages,
  setMessages: (m) => {{ S.messages = m; }},
}}, {{ removeThinking(){{}}, setBusy(){{}}, updateSendBtn(){{}}, renderSessionList(){{}} }});
if (branch && branch.presented) {{
  S.activeStreamId = null;
  if (S.session && S.session.session_id === sid) S.session.active_stream_id = null;
}}
console.log(JSON.stringify({{
  presented: !!(branch && branch.presented),
  stream: S.activeStreamId,
  sessionStream: S.session.active_stream_id,
}}));
"""
        out = _run_node(script)
        self.assertTrue(out["presented"])
        self.assertEqual(out["stream"], None)
        self.assertEqual(out["sessionStream"], None)


if __name__ == "__main__":
    unittest.main()
