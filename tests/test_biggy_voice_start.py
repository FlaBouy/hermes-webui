from pathlib import Path
import subprocess

def test_voice_start_session_and_visible_failures():
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run(['node',str(root/'tests/test_biggy_voice_start.mjs'),str(root/'static/biggy-realtime.js')],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
