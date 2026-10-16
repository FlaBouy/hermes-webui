"""Root-operated audio-only diagnostic; supervisor bounds native audio child."""
import json, os, subprocess, sys, threading, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def child():
    sys.path.insert(0,str(ROOT/'pedal'))
    import numpy as np
    import sounddevice as sd
    from quiescent_input import QuiescentInput,run_input_cycle
    stop=threading.Event();ready=threading.Event();closed=threading.Event();errors=[]
    def output():
        try:
            d=sd.query_devices(0)
            rate=int(float(d.get('default_samplerate') or 48000));channels=min(2,int(d.get('max_output_channels') or 0))
            if channels<=0:raise RuntimeError('output unavailable')
            silence=np.zeros((2048,channels),dtype=np.float32)
            with sd.OutputStream(device=0,channels=channels,samplerate=rate,dtype='float32',blocksize=2048,latency='high') as stream:
                stream.write(silence);ready.set()
                while not stop.is_set():stream.write(silence)
            closed.set()
        except Exception as error:errors.append(type(error).__name__);ready.set()
    thread=threading.Thread(target=output,daemon=True);thread.start()
    if not ready.wait(5) or errors:raise RuntimeError('output start failed')
    for cycle in range(8):
        start=time.monotonic();until=start+.35;acks=[]
        boundary=QuiescentInput(sd.InputStream,lambda *args:None,sd.CallbackAbort,
            device=4,channels=1,samplerate=16000,blocksize=512,dtype='float32')
        def fault(reason):raise RuntimeError(reason)
        run_input_cycle(boundary,lambda:time.monotonic()<until,lambda:None,
                        lambda:acks.append(True),fault,time.sleep)
        if not boundary.closed or acks!=[True] or errors:raise RuntimeError('cycle not closed')
        print(json.dumps({'cycle':cycle+1,'input_closed':True,'output_running':not closed.is_set(),'elapsed_ms':round((time.monotonic()-start)*1000)}),flush=True)
    stop.set();thread.join(5)
    if thread.is_alive() or not closed.is_set() or errors:raise RuntimeError('output close incomplete')
    print(json.dumps({'pass':True,'cycles':8,'output_closed':True}),flush=True)

if __name__=='__main__':
    if '--audio-child' in sys.argv:
        child()
    else:
        if sys.argv[1:]!=['--confirm-pedal-stopped']:raise SystemExit('Requires --confirm-pedal-stopped; operator must first stop existing pedal job')
        process=subprocess.Popen([sys.executable,'-u',str(Path(__file__).resolve()),'--audio-child'],start_new_session=True)
        try:code=process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill();process.wait(timeout=5)
            raise SystemExit('FAIL native audio child exceeded60s; killed/reaped; no release readiness claimed')
        raise SystemExit(code)
