"""Bounded owner/session lock pairing for Realtime voice state mutations.

Never wait for a session writer while holding the owner lock: an existing
writer may itself need that lock. No network I/O is permitted in this scope.
"""
from contextlib import contextmanager
import threading,time

class VoiceSessionBusy(RuntimeError):pass

@contextmanager
def voice_session_locks(owner_lock,session_lock,*,timeout=.25,clock=time.monotonic):
    if not isinstance(timeout,(int,float)) or isinstance(timeout,bool) or not 0 < timeout <= 2:
        raise ValueError('invalid_lock_timeout')
    deadline=clock()+timeout;pause=threading.Event();owner_held=False;writer_held=False
    try:
        while True:
            remaining=deadline-clock()
            if remaining<=0:raise VoiceSessionBusy('voice_session_busy')
            owner_held=owner_lock.acquire(timeout=min(remaining,.05))
            if owner_held:
                try:writer_held=session_lock.acquire(blocking=False)
                except BaseException:
                    owner_lock.release();owner_held=False;raise
                if writer_held:break
                owner_lock.release();owner_held=False
            remaining=deadline-clock()
            if remaining<=0:raise VoiceSessionBusy('voice_session_busy')
            pause.wait(min(.01,remaining))
        yield
    finally:
        if writer_held:session_lock.release()
        if owner_held:owner_lock.release()
