from pathlib import Path
import subprocess

def test_exact_voice_draft_retention_and_retirement():
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run(['node',str(root/'tests/voice_draft_retention.mjs'),str(root/'static/biggy-brand.js'),str(root/'static/biggy-realtime.js')],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
