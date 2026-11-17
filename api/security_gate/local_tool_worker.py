"""One read-only built-in filesystem tool inside a no-network OS sandbox."""
import json
from pathlib import Path
import sys

try:
    raw=sys.stdin.buffer.read(8193)
    if len(raw)>8192:raise ValueError()
    data=json.loads(raw)
    if set(data)!={'name','args','hermes_root'} or data['name'] not in {'read_file','search_files'} or not isinstance(data['args'],dict):raise ValueError()
    root=Path(data['hermes_root'])
    if str(root)!='/Users/rick/.hermes/hermes-agent' or not root.is_dir():raise ValueError()
    sys.path.insert(0,str(root))
    import tools.file_tools as files
    handler={'read_file':files._handle_read_file,'search_files':files._handle_search_files}[data['name']]
    result=handler(data['args'])
    encoded=json.dumps({'result':result},ensure_ascii=False)
    if len(encoded.encode())>262144:raise ValueError()
    print(encoded,flush=True)
except Exception:
    print('{"error":"local_read_unavailable"}',flush=True);sys.exit(1)
