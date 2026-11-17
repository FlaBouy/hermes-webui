"""One bounded child, one fixed DuckDuckGo attempt, no automatic retry."""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from .approval_store import Uncertain
from .ddg_worker import MAX_QUERY_BYTES


def version():
    return hashlib.sha256(b''.join(Path(__file__).with_name(name).read_bytes() for name in ['ddg_worker.py','ddg_connector.py','public_search.py','http.py','sessions.py','approval_store.py'])).hexdigest()


def search(query,attempt):
    if not isinstance(query,str) or not 0<len(query.encode())<=MAX_QUERY_BYTES:raise Uncertain('Public search unavailable')
    worker=Path(__file__).with_name('ddg_worker.py');fingerprint=hashlib.sha256(worker.read_bytes()).hexdigest();process=None
    try:
        with tempfile.TemporaryDirectory(prefix='gate-public-search-') as scratch:
            env={'PATH':'/usr/bin:/bin','HOME':scratch,'TMPDIR':scratch,'PYTHONNOUSERSITE':'1'}
            process=subprocess.Popen([sys.executable,'-I',str(worker)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,start_new_session=True)
            raw=json.dumps({'query':query,'attempt':attempt,'worker_sha256':fingerprint},ensure_ascii=False).encode()
            output,_=process.communicate(raw,timeout=35)
            if process.returncode or len(output)>65536:raise ValueError('Search child failed')
            value=json.loads(output)
            if set(value)!={'attempt','query_hash','worker_sha256','status','results'} or value['attempt']!=attempt or value['query_hash']!=hashlib.sha256(query.encode()).hexdigest() or value['worker_sha256']!=fingerprint or value['status'] not in {'ok','empty','challenge','provider_unavailable','unrecognized_response'}:raise ValueError('Search receipt mismatch')
            if not isinstance(value['results'],list) or len(value['results'])>5:raise ValueError('Result bound')
            for item in value['results']:
                if not isinstance(item,dict) or set(item)!={'title','url','snippet'} or any(not isinstance(item[k],str) or len(item[k])>limit for k,limit in [('title',512),('url',2048),('snippet',1000)]):raise ValueError('Result shape')
            return value
    except Exception:raise Uncertain('Public search attempt is unconfirmed; it will not be retried automatically') from None
    finally:
        if process is not None:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            if process.poll() is None:process.communicate()
