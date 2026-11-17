"""Resource-bounded, offline, source-pinned local detector subprocess."""
import hashlib
import json
from pathlib import Path
import threading
from .approval_store import Denied
from .limits import LIMITS
from .warm_process import WarmProcess


class LocalDetector:
    def __init__(self,python,model,*,timeout=120):
        self.python=Path(python);self.model=Path(model);self.timeout=timeout;self.lock=threading.Lock();self.last_receipt=None
        if not self.python.is_file() or not self.model.is_dir():raise Denied('Local detector runtime unavailable')
        self.version=self.code_version()
        manifest=json.loads(Path(__file__).with_name('model_manifest.json').read_text())
        for name,expected in manifest['files'].items():
            path=self.model/name
            if path.is_symlink() or not path.is_file() or path.stat().st_size!=expected['bytes'] or self.file_hash(path)!=expected['sha256']:raise Denied('Pinned local detector artifact mismatch')
        self.warm_process=WarmProcess(self.python,Path(__file__).with_name('detector_worker.py'),self.model,timeout=self.timeout)
    def close(self):self.warm_process.close()
    def warm(self):
        self('Local detector readiness check.')
        return {'ready':True,'receipt':self.last_receipt}
    @staticmethod
    def code_version():
        base=Path(__file__).parent
        return hashlib.sha256(b''.join((base/name).read_bytes() for name in ['model_manifest.json','detector_worker.py','detector_supervisor.py','detector.py','policy.py','inspection_limits.json','limits.py','raw_mail_reader.py','source_adapters.py','gmail_binding.py','owner_gateway.py','runtime.py','presentation.py','warm_process.py','warm_supervisor.py','warm_control.py','classification.py'])).hexdigest()
    @staticmethod
    def file_hash(path):
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(4*1024*1024),b''):digest.update(block)
        return digest.hexdigest()
    def __call__(self,text):
        if self.code_version()!=self.version:
            self.close();raise Denied('Local inspection code changed; restart required')
        if not isinstance(text,str) or len(text.encode())>LIMITS["scan_text_bytes"]:raise Denied('Inspection input exceeds bound')
        if not self.lock.acquire(False):raise Denied('Local inspection is already running')
        self.last_receipt=None
        try:
            value=self.warm_process.request(text);scan=value['scan'];receipt=value['receipt'];self.last_receipt=receipt
            if scan.get('complete') is not True or not isinstance(scan.get('spans'),list):raise Denied('Incomplete local inspection')
            labels={'private_person','private_email','private_phone','private_address','account_number','private_date','private_url','secret','other_pii'}
            for span in scan['spans']:
                if set(span)!={'start','end','label'} or type(span['start'])is not int or type(span['end'])is not int or not 0<=span['start']<span['end']<=len(text) or span['label']not in labels:raise Denied('Invalid detector result')
            receipt.update({k:scan.get(k) for k in ['device','mps_driver_bytes','inference_windows','cached_windows','representations','model_spans','deterministic_email_spans','deterministic_routing_spans']});self.last_receipt=receipt;scan['resource_receipt']=dict(receipt);return scan
        except Denied:
            self.warm_process._kill();raise
        except Exception:raise Denied('Local inspection unavailable') from None
        finally:
            self.lock.release()
