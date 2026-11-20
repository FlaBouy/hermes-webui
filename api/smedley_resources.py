"""Bounded read-only native Smedley metrics; shared two-second single-flight cache."""
import copy
import re
import subprocess
import threading
import time
import psutil

_lock = threading.Lock()
_cached = None
_at = 0.0
_cpu_previous = None


def native(command):
    raw = subprocess.run(command, capture_output=True, timeout=0.6, check=True).stdout
    if len(raw) > 65536:
        raise ValueError('oversized counter output')
    return raw.decode('utf-8', errors='strict')


def compressed_bytes(text):
    page = re.search(r'page size of (\d+) bytes', text)
    count = re.search(r'Pages occupied by compressor:\s+(\d+)\.', text)
    if not page or not count:
        raise ValueError('missing compressor counters')
    return int(page[1])*int(count[1])


def pressure_category(text):
    value = int(text.strip())
    return {1: 'normal', 2: 'warning', 4: 'critical'}.get(value, 'unavailable')


def unavailable():
    return {'schema': 'biggy.smedley_resources.v1', 'host': 'Smedley', 'available': False, 'sampled_at_ms': int(time.time()*1000), 'metrics': {}}


def observe_resources():
    global _cached, _at, _cpu_previous
    if not _lock.acquire(blocking=False):
        return copy.deepcopy(_cached) if _cached is not None else unavailable()
    try:
        if _cached is not None and time.monotonic()-_at < 2:
            return copy.deepcopy(_cached)
        result = unavailable()
        metrics = result['metrics']
        vm = None
        try:
            memory = psutil.virtual_memory()
            metrics.update(ram_total_bytes=memory.total, ram_available_bytes=memory.available,
                           ram_used_bytes=memory.total-memory.available)
        except Exception:
            pass
        try:
            swap = psutil.swap_memory()
            metrics.update(swap_total_bytes=swap.total, swap_used_bytes=swap.used)
        except Exception:
            pass
        try:
            vm = native(['/usr/bin/vm_stat'])
            metrics['compressed_physical_bytes'] = compressed_bytes(vm)
            page = re.search(r'page size of (\d+) bytes', vm)
            for label, key in [('Swapins', 'swapins_total_bytes'), ('Swapouts', 'swapouts_total_bytes')]:
                count = re.search(r'(?m)^'+label+r':\s+(\d+)\.', vm)
                if page and count:
                    metrics[key] = int(page[1])*int(count[1])
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        try:
            metrics['memory_pressure'] = pressure_category(native(['/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level']))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        try:
            current = psutil.cpu_times()
            now = time.monotonic()
            if _cpu_previous is not None:
                old, when = _cpu_previous
                elapsed = sum(current)-sum(old)
                if elapsed > 0 and now-when < 10:
                    metrics['cpu_percent'] = round(max(0, min(100, 100*(1-(current.idle-old.idle)/elapsed))), 1)
            _cpu_previous = (current, now)
        except Exception:
            pass
        result['available'] = bool(metrics)
        result['sampled_at_ms'] = int(time.time()*1000)
        result['semantics'] = 'GiB = 2³⁰ bytes. RAM used = physical total − available; macOS available = free + inactive (psutil). Cached/reclaimable pages may become available. Compressed is physical compressor occupancy, included in used; never added to RAM used. CPU is system-wide utilization between samples; first sample is unavailable.'
        from api.smedley_pressure import observe_breakdown
        result['pressure_breakdown'] = observe_breakdown(metrics)
        try:
            from api.smedley_overview import build
            result['overview'] = build(metrics, vm)
        except Exception:
            result['overview'] = None
        _cached = result
        _at = time.monotonic()
        return copy.deepcopy(result)
    finally:
        _lock.release()
