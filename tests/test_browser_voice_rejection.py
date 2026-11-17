from pathlib import Path
import subprocess

def test_correlated_rejection_followup_and_uncertainty():
 root=Path(__file__).resolve().parents[1]
 result=subprocess.run(['node',str(root/'tests/browser_voice_rejection.mjs'),str(root/'static/biggy-realtime.js')],capture_output=True,text=True)
 assert result.returncode==0,result.stdout+result.stderr
