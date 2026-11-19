"""Bounded local process accounting, not causal attribution or unique RAM totals."""
import copy
import ctypes
import threading
import time
import psutil

INTERVAL = 10
MAX_PROCESSES = 2048
MAX_SECONDS = .25
NAMES = ('Codex', 'LM Studio', 'Web browsers', 'WebKit services', 'Python services',
         'Node services', 'Hermes', 'Virtual machines', 'WindowServer', 'macOS services',
         'Other apps and services', 'LM Studio model runtimes', 'Local model runtimes', 'Claude', 'ChatGPT', 'Temporal', 'OpenCode', 'Finder', 'Spotlight', 'Terminal')
_lock = threading.Lock()
_cached = None
_previous = None
_started = 0.0

class Usage(ctypes.Structure):
    _fields_ = [('uuid', ctypes.c_ubyte * 16)] + [(n, ctypes.c_uint64) for n in
        ('user', 'system', 'wakeups', 'interrupts', 'pageins', 'wired', 'resident',
         'footprint', 'start', 'exit')]

try:
    _proc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True).proc_pid_rusage
    _proc.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    _proc.restype = ctypes.c_int
except (OSError, AttributeError):
    _proc = None


def family(name, parent_name=''):
    n = name.lower()
    parent = parent_name.lower()
    if n == 'llama-server': return 'LM Studio model runtimes' if parent == 'lm studio' else 'Local model runtimes'
    if n in ('node','nodejs') or n.startswith('python'):
        if 'codex' in parent: return 'Codex'
        if parent == 'lm studio': return 'LM Studio'
        if parent == 'chatgpt': return 'ChatGPT'
    if n.startswith('claude'): return 'Claude'
    if n == 'chatgpt' or n.startswith('chatgpt helper'): return 'ChatGPT'
    if n == 'temporal': return 'Temporal'
    if n == 'opencode': return 'OpenCode'
    if n == 'finder': return 'Finder'
    if n == 'spotlight': return 'Spotlight'
    if n == 'terminal': return 'Terminal'
    if 'codex' in n: return 'Codex'
    if 'lm studio' in n or n in ('llmster', 'lms', 'lmlink-connector'): return 'LM Studio'
    if any(x in n for x in ('chrome', 'firefox', 'safari', 'microsoft edge', 'brave browser')): return 'Web browsers'
    if 'webkit' in n: return 'WebKit services'
    if n.startswith('python'): return 'Python services'
    if n in ('node', 'nodejs'): return 'Node services'
    if n.startswith('hermes'): return 'Hermes'
    if any(x in n for x in ('qemu', 'virtualbox', 'vmware', 'parallels', 'docker', 'com.docker', 'virtualization', 'limactl')): return 'Virtual machines'
    if n == 'windowserver': return 'WindowServer'
    if n in ('kernel_task', 'launchd', 'runningboardd', 'mds', 'mds_stores', 'mdworker', 'mdworker_shared', 'sysmond', 'logd', 'configd', 'opendirectoryd', 'cfprefsd', 'distnoted', 'coreservicesd', 'powerd'): return 'macOS services'
    return 'Other apps and services'


def collect(metrics, previous=None):
    start = time.monotonic()
    now = int(time.time()*1000)
    measurement = 'physical_footprint' if _proc else 'rss'
    groups = {}
    instance_records = []
    observed = measured = unavailable = 0
    truncated = False
    try:
        pids = psutil.pids()
    except Exception:
        pids = []
    # Rotate no hidden process information into the source. PID/start identities stay local.
    for pid in pids[:MAX_PROCESSES]:
        if time.monotonic()-start > MAX_SECONDS:
            truncated = True
            break
        observed += 1
        name = None
        try:
            p = psutil.Process(pid)
            raw_name = p.name()
            parent_name = ''
            if raw_name.lower() in ('llama-server','node','nodejs') or raw_name.lower().startswith('python'):
                try:
                    parent = p.parent()
                    parent_name = parent.name() if parent else ''
                except psutil.Error:
                    pass
            name = family(raw_name, parent_name)
            if _proc:
                info = Usage()
                if _proc(pid, 0, ctypes.byref(info)) != 0: raise OSError('unavailable')
                size, identity = int(info.footprint), (pid, int(info.start))
                if not info.start: raise ValueError('missing process identity')
            else:
                # Recheck start time after RSS so a replaced process never supplies a false delta.
                created = p.create_time()
                size, identity = p.memory_info().rss, (pid, created)
                if p.create_time() != created: raise ValueError('process changed')
            if name in ('LM Studio model runtimes','Virtual machines','Python services'):
                instance_records.append({'family':name,'pid':pid,'identity':identity,'bytes':size})
            if not 0 <= size <= 2**64-1: raise ValueError('invalid count')
            row = groups.setdefault(name, {'name': name, 'process_count': 0, 'bytes': 0, '_identities': set()})
            row['process_count'] += 1
            row['bytes'] += size
            row['_identities'].add(identity)
            measured += 1
        except (psutil.Error, OSError, ValueError):
            unavailable += 1
            if name in ('LM Studio model runtimes','Virtual machines','Python services'):
                instance_records.append({'family':name,'pid':pid,'identity':None,'bytes':None})
                groups.setdefault(name, {'name':name,'process_count':0,'bytes':0,'_identities':set()})
    truncated |= len(pids) > MAX_PROCESSES
    prior_sample = previous if isinstance(previous,dict) else {}
    elapsed = now-prior_sample['sampled_at_ms'] if prior_sample else None
    comparable = bool(prior_sample and prior_sample['measurement'] == measurement and isinstance(elapsed,(int,float)) and 500 <= elapsed <= 30000)
    status = ('first_sample' if previous is None else 'comparable' if comparable else 'gap')
    if comparable and (unavailable or truncated or prior_sample['coverage']['unavailable_processes'] or prior_sample['coverage']['truncated']): status = 'partial'
    for target in ('LM Studio model runtimes','Virtual machines','Python services'):
        groups.setdefault(target, {'name':target,'process_count':0,'bytes':0,'_identities':set()})
    from api.smedley_instances import attach
    def verify(pid, identity):
        try:
            if _proc:
                info = Usage()
                return _proc(pid,0,ctypes.byref(info)) == 0 and identity == (pid,int(info.start))
            return identity == (pid,psutil.Process(pid).create_time())
        except (psutil.Error,OSError):
            return False
    # Metadata joins run on this background worker, never the 2s request/poll path.
    instances = attach(groups, instance_records, previous, measurement,
                       metrics.get('memory_pressure','unavailable'),comparable,elapsed,verify)
    old = prior_sample.get('_groups', {}) if comparable else {}
    public = []
    for name, row in groups.items():
        prior = old.get(name)
        delta_status = status if status in ('first_sample', 'gap') else 'membership_changed'
        delta = None
        if comparable and prior and row['_identities'] == prior['_identities']:
            delta_status = 'comparable'
            delta = row['bytes']-prior['bytes']
        public.append({'name':name,'process_count':row['process_count'],'bytes':row['bytes'] if row['process_count'] else None,'measurement_status':'measured' if row['process_count'] else 'unavailable' if row.get('instance_coverage',{}).get('observed') else 'no_processes_observed'} | {'delta_bytes': delta if row['process_count'] else None, 'delta_status': delta_status if row['process_count'] else 'unavailable'} | ({'instances':row['instances'],'instance_coverage':row['instance_coverage']} if 'instances' in row else {}))
    residual = groups.get('Other apps and services', {})
    public = [row for row in public if row['name'] != 'Other apps and services']
    public.sort(key=lambda r: (-(r['bytes'] or 0), r['name']))
    visible = public[:10] + [row for row in public[10:] if row['name'] in ('LM Studio model runtimes','Virtual machines','Python services')]
    totals = {k: metrics.get(k) for k in ('compressed_physical_bytes','swap_used_bytes')}
    for key, delta_key in [('compressed_physical_bytes','compressed_delta_bytes'),('swap_used_bytes','swap_delta_bytes')]:
        prior = prior_sample.get('totals',{}).get(key) if comparable else None
        totals[delta_key] = totals[key]-prior if isinstance(totals[key],int) and isinstance(prior,int) else None
    paging = {key: metrics.get(key) for key in ('swapins_total_bytes','swapouts_total_bytes')}
    paging_status = 'first_sample' if previous is None else 'unavailable'
    prior_paging = prior_sample.get('_paging',{}) if comparable else {}
    paging_valid = all(isinstance(paging[k],int) and isinstance(prior_paging.get(k),int) for k in paging)
    if paging_valid:
        paging_status = 'reset' if any(paging[k] < prior_paging[k] for k in paging) else 'comparable'
    totals['paging_status'] = paging_status
    for key, delta in [('swapins_total_bytes','swapin_delta_bytes'),('swapouts_total_bytes','swapout_delta_bytes')]:
        totals[delta] = paging[key]-prior_paging[key] if paging_status == 'comparable' else None
    pressure = metrics.get('memory_pressure','unavailable')
    guidance = ('Pressure is '+pressure+'. Review large or growing families and current work before deciding what to pause; this view changes nothing.' if pressure in ('warning','critical') else 'Pressure is normal; high occupancy alone does not call for action. Watch sustained growth and pressure changes.' if pressure == 'normal' else 'Native pressure is unavailable. Occupancy and rankings cannot establish pressure; review again when readings recover.')
    result = {'schema':'biggy.memory_pressure_breakdown.v1','available':bool(measured),'sampled_at_ms':now,'measurement':measurement,'pressure':pressure,'comparison':{'status':status,'previous_sampled_at_ms':prior_sample['sampled_at_ms'] if prior_sample else None,'elapsed_ms':elapsed},'coverage':{'observed_processes':observed,'measured_processes':measured,'unavailable_processes':unavailable,'truncated':truncated,'residual_processes':residual.get('process_count',0),'residual_bytes':residual.get('bytes',0)},'groups':visible,'totals':totals,'limitations':['Ranked process accounting is evidence of contributors, not proof of a cause.','Families are not a unique system RAM total; shared/kernel/unmeasured pages prevent reconciliation.','Apple unified memory is shared with GPU and devices; no specific GPU or model allocation is inferred.','Swap used is occupancy, not a current paging rate.','Physical footprint is native process ledger accounting, including compressed charge; do not add it to system compressed memory.' if measurement=='physical_footprint' else 'RSS can count shared pages more than once and excludes nonresident compressed charges.'],'guidance':guidance,'_groups':groups,'_paging':paging,'_instances':instances}
    return result


def _sample(metrics):
    global _cached, _previous
    try:
        result = collect(metrics, _previous)
        public = copy.deepcopy(result)
        public.pop('_groups')
        public.pop('_paging')
        public.pop('_instances')
        _previous, _cached = result, public
    except Exception:
        pass
    finally:
        _lock.release()


def observe_breakdown(metrics):
    global _started
    if time.monotonic()-_started >= INTERVAL and _lock.acquire(blocking=False):
        _started = time.monotonic()
        threading.Thread(target=_sample, args=(dict(metrics),), daemon=True, name='smedley-pressure-read').start()
    if _cached is not None:
        return copy.deepcopy(_cached)
    return {'schema':'biggy.memory_pressure_breakdown.v1','available':False,'sampled_at_ms':int(time.time()*1000),'measurement':'physical_footprint' if _proc else 'rss','pressure':metrics.get('memory_pressure','unavailable'),'comparison':{'status':'first_sample','previous_sampled_at_ms':None,'elapsed_ms':None},'coverage':{'observed_processes':0,'measured_processes':0,'unavailable_processes':0,'truncated':False},'groups':[],'totals':{},'limitations':['First contributor sample is being collected.'],'guidance':'Contributor readings are pending. Native pressure and aggregate readings remain separate.'}
