from pathlib import Path
import subprocess

def test_result_player_identity_and_ended_observation():
 root=Path(__file__).resolve().parents[1]
 result=subprocess.run(['node',str(root/'tests/browser_result_player.mjs'),str(root/'static/biggy-realtime.js')],capture_output=True,text=True)
 assert result.returncode==0,result.stdout+result.stderr
