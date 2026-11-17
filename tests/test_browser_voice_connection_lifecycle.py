from pathlib import Path
import subprocess

def test_connection_through_repeated_handoff_and_followup():
 root=Path(__file__).resolve().parents[1]
 result=subprocess.run(['node',str(root/'tests/browser_voice_connection_lifecycle.mjs'),str(root/'static/biggy-realtime.js')],capture_output=True,text=True)
 assert result.returncode==0,result.stdout+result.stderr
