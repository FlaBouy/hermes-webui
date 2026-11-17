from pathlib import Path
import subprocess

def test_complete_handoff_followup_lifecycle():
 root=Path(__file__).resolve().parents[1]
 result=subprocess.run(['node',str(root/'tests/browser_voice_lifecycle.mjs'),str(root/'static/biggy-realtime.js')],capture_output=True,text=True)
 assert result.returncode==0,result.stdout+result.stderr
