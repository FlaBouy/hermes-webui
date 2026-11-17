from pathlib import Path
import subprocess

def test_unidentified_status_failure_is_distinct_from_uncertain_work():
 root=Path(__file__).resolve().parents[1]
 result=subprocess.run(['node',str(root/'tests/opencode_status_classification.mjs'),str(root/'static/opencode-start-recovery.js')],capture_output=True,text=True)
 assert result.returncode==0,result.stdout+result.stderr
