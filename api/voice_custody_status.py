"""Read-only process custody facts. Never claim, prune, recover or reconcile."""
import time,hashlib

_CHIEF_STAGES=frozenset({'helper_load','coherent_read','connection_gate'})
_CHIEF_CLASSES=frozenset({'OSError','FileNotFoundError','PermissionError','BlockingIOError','TimeoutError','ValueError','TypeError','RuntimeError','HandoffError','JSONDecodeError','UnicodeDecodeError','ImportError','ModuleNotFoundError','AttributeError'})
_CHIEF_FAILURES=frozenset({'custody_lock_unavailable','custody_lock_budget_exceeded','custody_file_unavailable','custody_file_changed','custody_changed_during_observation','custody_lock_replaced'})

def _chief_unknown(stage,error,path_hashes=None):
    code=error.args[0] if len(error.args)==1 and type(error.args[0]) is str and error.args[0] in _CHIEF_FAILURES else 'unclassified_read_failure'
    name=type(error).__name__
    diagnostic={'stage':stage if stage in _CHIEF_STAGES else 'coherent_read','exception_class':name if name in _CHIEF_CLASSES else 'OtherException','failure_code':code}
    if path_hashes is not None:diagnostic.update(path_hashes)
    return {'state':'unknown','reason':'custody_read_unavailable','diagnostic':diagnostic}

def _coherent_chief_snapshot(installed,connection_active,*,custody=None):
    """Observe under the existing writer lock, without creating/reconciling it."""
    import fcntl,os,stat,hashlib
    if custody is None:custody=installed.Store()
    deadline=time.monotonic()+.1
    fd=os.open(custody.lock_path,os.O_RDONLY|os.O_NOFOLLOW)
    locked=False
    try:
        original=os.fstat(fd)
        if not stat.S_ISREG(original.st_mode) or original.st_uid!=os.getuid() or original.st_mode&0o077 or original.st_nlink!=1:raise ValueError('custody_lock_unavailable')
        while True:
            if time.monotonic()>=deadline:raise TimeoutError('custody_lock_budget_exceeded')
            try:fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);locked=True;break
            except BlockingIOError:time.sleep(min(.002,max(0,deadline-time.monotonic())))
        def identity(path,limit):
            handle=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
            with os.fdopen(handle,'rb') as f:
                before=os.fstat(f.fileno())
                if not stat.S_ISREG(before.st_mode) or before.st_uid!=os.getuid() or before.st_mode&0o077 or before.st_size>limit:raise ValueError('custody_file_unavailable')
                data=f.read(limit+1);after=os.fstat(f.fileno())
            current=path.lstat()
            fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
            if len(data)>limit or any(getattr(before,key)!=getattr(after,key) or getattr(before,key)!=getattr(current,key) for key in fields):raise ValueError('custody_file_changed')
            return tuple(getattr(before,key) for key in fields)+(hashlib.sha256(data).hexdigest(),)
        files_before=(identity(custody.path,16384),identity(installed.CONTROL_PATH,262144))
        before=custody._read();recovery=custody.recovery_active();after=custody._read()
        if files_before!=(identity(custody.path,16384),identity(installed.CONTROL_PATH,262144)):raise ValueError('custody_file_changed')
        if (before.get('phase'),before.get('revision'))!=(after.get('phase'),after.get('revision')):raise ValueError('custody_changed_during_observation')
        current=custody.lock_path.lstat()
        if (current.st_dev,current.st_ino,current.st_mode,current.st_uid,current.st_nlink)!=(original.st_dev,original.st_ino,original.st_mode,original.st_uid,original.st_nlink):raise ValueError('custody_lock_replaced')
        if time.monotonic()>=deadline:raise TimeoutError('custody_lock_budget_exceeded')
    finally:
        if locked:fcntl.flock(fd,fcntl.LOCK_UN)
        os.close(fd)
    return {'state':'observed','phase':after.get('phase'),'recovery_active':recovery,'connection_gate_active':connection_active()}

def snapshot(*,owner=None,controllers=None,chief_reader=None):
    if owner is None:
        from api.biggy_realtime import OWNER
        owner=OWNER
    if controllers is None:
        from api.voice_selection import CONTROLLERS
        controllers=CONTROLLERS
    result={'schema':'biggy.voice-custody.v1','read_only':True,'observed_at_ms':int(time.time()*1000),'idle_verified':False}
    if not owner.lock.acquire(timeout=.1):return {**result,'owner':{'state':'unknown','reason':'owner_lock_busy'}}
    try:
        now=owner.clock();lease=dict(owner.lease or {});intent=dict(owner.physical_intent or {});device=dict(getattr(owner.device_output,'active',None) or {})
        before_signature=(lease,intent,frozenset(owner.native_pending),frozenset(owner.handoffs),device)
        def facts(value):
            return {'present':bool(value),'expired_retained':bool(value and now>=value.get('expires',0)),'remaining_ms':round(max(0,value.get('expires',0)-now)*1000) if value else None}
        result['owner']={'state':'observed','lease':{**facts(lease),'transport':lease.get('transport'),'turn_present':bool(lease.get('turn')),'handoff_present':bool(lease.get('handoff'))},
            'physical_intent':{**facts(intent),'controller_acknowledged':intent.get('controller_acknowledged') is True,'audio_acknowledged':intent.get('acknowledged') is True},
            'native_pending_count':len(owner.native_pending),'registered_handoff_count':len(owner.handoffs),
            'watch_output':facts(device),'used_result_attempt_count':len(owner.result_attempts)}
    finally:owner.lock.release()
    if not controllers.lock.acquire(timeout=.1):result['controller']={'state':'unknown','reason':'controller_lock_busy'}
    else:
        try:
            current=controllers.current
            result['controller']={'state':'observed','stream_present':current is not None,'expired_retained':bool(current and time.monotonic()>=current['deadline']),
                                  'press_nonce_present':bool(current and current.get('press_nonce')),'remaining_ms':round(max(0,current['deadline']-time.monotonic())*1000) if current else None,
                                  'authorization':'not_revalidated_by_observation'}
        finally:controllers.lock.release()
    if chief_reader is None:
        def chief_reader():
            stage='helper_load';path_hashes={}
            try:
                from api.chief_gui.native_call import helper
                from api.chief_gui.startup_connect import connection_active
                installed=helper();custody=installed.Store()
                for name,path in [('custody_path_sha256',custody.path),('lock_path_sha256',custody.lock_path),('control_path_sha256',installed.CONTROL_PATH)]:path_hashes[name]=hashlib.sha256(str(path).encode()).hexdigest()
                stage='coherent_read'
                def read_connection_gate():
                    nonlocal stage
                    stage='connection_gate'
                    return connection_active()
                # Never call Store.peek/snapshot/_locked: those create/chmod.
                return _coherent_chief_snapshot(installed,read_connection_gate,custody=custody)
            except Exception as error:return _chief_unknown(stage,error,path_hashes)
    try:result['chief']=chief_reader()
    except Exception as error:result['chief']=_chief_unknown('coherent_read',error)
    # Chief is read without holding OWNER over file I/O. Revalidate process
    # facts afterward; mixed-time observations must never claim idle.
    if not owner.lock.acquire(timeout=.1):result['owner']['state']='unknown_after_chief_read'
    else:
        try:
            after_signature=(dict(owner.lease or {}),dict(owner.physical_intent or {}),frozenset(owner.native_pending),frozenset(owner.handoffs),dict(getattr(owner.device_output,'active',None) or {}))
            if before_signature!=after_signature:result['owner']['state']='changed_during_observation'
        finally:owner.lock.release()
    own=result['owner'];chief=result['chief']
    result['idle_verified']=bool(own['state']=='observed' and not own['lease']['present'] and not own['physical_intent']['present'] and not own['watch_output']['present'] and own['native_pending_count']==0 and own['registered_handoff_count']==0 and chief.get('state')=='observed' and chief.get('phase') in {'idle','refused'} and chief.get('recovery_active') is False and chief.get('connection_gate_active') is False)
    result['idle_scope']='Voice leases, pending work, physical intent, Watch output and Chief custody at observation time; controller routing stream and historical result-attempt counters are not active audio; registered unresolved handoffs veto idle.'
    return result
