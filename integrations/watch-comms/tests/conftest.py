# Isolated source checks: no server fixture, provider call, or production state.
import importlib.util,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
# Repository dependencies are supplied by the test runner's working directory.
import api,api.phone_watch_ptt
for name,relative,parent in [
 ('api.biggy_gpt','api/biggy_gpt.py',api),
 ('api.biggy_realtime','api/biggy_realtime.py',api),
 ('api.phone_watch_ptt.latency_trace','api/phone_watch_ptt/latency_trace.py',api.phone_watch_ptt),
 ('api.phone_watch_ptt.reply_audio','api/phone_watch_ptt/reply_audio.py',api.phone_watch_ptt),
 ('api.phone_watch_ptt.existing_webui','api/phone_watch_ptt/existing_webui.py',api.phone_watch_ptt)]:
 spec=importlib.util.spec_from_file_location(name,ROOT/relative);module=importlib.util.module_from_spec(spec);sys.modules[name]=module;setattr(parent,name.rsplit('.',1)[-1],module);spec.loader.exec_module(module)
