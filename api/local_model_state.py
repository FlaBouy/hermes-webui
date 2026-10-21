"""Read-only loaded-instance observation from the fixed local LM Studio server."""
import http.client
import json
import threading
import time
_lock=threading.Lock()
_cached=None
_at=0.0

def observe_loaded_models():
    global _cached,_at
    with _lock:
        if _cached is not None and time.monotonic()-_at<3:
            return dict(_cached)
        connection=http.client.HTTPConnection('127.0.0.1',1234,timeout=1)
        try:
            connection.request('GET','/api/v1/models')
            response=connection.getresponse()
            if response.status!=200:raise ValueError('model state unavailable')
            data=json.loads(response.read(2*1024*1024))
            if not isinstance(data.get('models'),list):raise ValueError('invalid model state')
            loaded=[]
            for model in data['models']:
                if model.get('type')=='llm' and model.get('loaded_instances'):
                    for instance in model['loaded_instances']:
                        identifier=instance.get('id')
                        if isinstance(identifier,str) and identifier:loaded.append(identifier)
            result={'available':True,'loaded_models':list(dict.fromkeys(loaded)),'observed_at_ms':int(time.time()*1000)}
        except Exception:
            result={'available':False,'loaded_models':[],'observed_at_ms':int(time.time()*1000)}
        finally:connection.close()
        _cached=result;_at=time.monotonic()
        return dict(result)
