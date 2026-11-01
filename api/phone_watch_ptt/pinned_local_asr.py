"""Prepared pinned existing-cache ASR handler; not instantiated/executed on live audio.
No package install, model download, config/environment change or new ASR service.
"""
from pathlib import Path
from tempfile import NamedTemporaryFile

BASE_SNAPSHOT=Path('/Users/rick/.cache/huggingface/hub/models--Systran--faster-whisper-base/snapshots/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66')

class PinnedCachedAsr:
    def __init__(self,*,snapshot,installed,parse_multipart,transcribe_existing,respond):
        self.snapshot=Path(snapshot);self.installed=installed;self.parse=parse_multipart
        self.transcribe=transcribe_existing;self.respond=respond
    def ready(self):
        return (self.installed is True and self.snapshot.is_absolute() and self.snapshot.is_dir()
                and all((self.snapshot/name).is_file() and (self.snapshot/name).stat().st_size>0
                        for name in ['model.bin','config.json','tokenizer.json']))
    def __call__(self,handler):
        # Absolute existing directory is critical: faster-whisper uses this local
        # directory directly, rather than download_model(repo_id). Missing/corrupt
        # data fails; no alternate model/repo/config/provider is selected here.
        if not self.ready():return self.respond(handler,{'ok':False,'error':'Existing local ASR cache unavailable','error_code':'asr_cache_unavailable'},status=503)
        length=int(handler.headers.get('Content-Length') or 0)
        if not 0<length<=1000000:return self.respond(handler,{'ok':False,'error':'Bounded WAV request required'},status=400)
        fields,files=self.parse(handler.rfile,handler.headers.get('Content-Type',''),length)
        if set(fields)!={'local_only'} or fields['local_only']!='true' or set(files)!={'file'}:
            return self.respond(handler,{'ok':False,'error':'Local-only WAV form required'},status=400)
        _name,audio=files['file']
        if not isinstance(audio,bytes) or not 8044<=len(audio)<=960044:
            return self.respond(handler,{'ok':False,'error':'Bounded WAV required'},status=400)
        path=None
        try:
            with NamedTemporaryFile(prefix='biggy-watch-local-',suffix='.wav',delete=False) as f:
                path=Path(f.name);f.write(audio)
            result=self.transcribe(str(path),model=str(self.snapshot))
            if not isinstance(result,dict) or result.get('success') is not True:
                return self.respond(handler,{'ok':False,'error':'Existing local ASR failed','error_code':'local_asr_failed'},status=503)
            return self.respond(handler,{'ok':True,'transcript':result.get('transcript','')})
        except Exception:
            return self.respond(handler,{'ok':False,'error':'Existing local ASR unavailable','error_code':'local_asr_exception'},status=503)
        finally:
            if path:path.unlink(missing_ok=True)

def prepare_pinned_existing_asr(*,production_activation=False):
    if production_activation is not True:raise RuntimeError('production_activation_not_approved')
    from api.upload import parse_multipart
    from api.helpers import j
    from tools import transcription_tools as stt
    return PinnedCachedAsr(snapshot=BASE_SNAPSHOT,installed=stt._HAS_FASTER_WHISPER,
                           parse_multipart=parse_multipart,transcribe_existing=stt.transcribe_audio_local_fallback,respond=j)
