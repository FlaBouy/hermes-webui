"""Fixed read-only PLATO reporting; never commissions a worker or changes access."""
import asyncio
import hashlib
import time
from datetime import datetime, timezone

from .journal import canonical

PLATO_COMMAND = "hostname; zpool list -H -o name,health; docker ps --format '{{.Names}}: {{.Status}}'"


def parse_plato_report(raw):
    lines = raw.decode('utf-8', errors='strict').strip().splitlines()
    if not lines or lines[0].strip().lower() != 'plato':
        raise ValueError('ssh_host_identity_mismatch')
    pools, services = [], []
    for line in lines[1:]:
        if '\t' in line:
            name, health = line.split('\t', 1)
            if not name or health not in {'ONLINE', 'DEGRADED', 'FAULTED', 'OFFLINE', 'UNAVAIL', 'REMOVED', 'SUSPENDED'}:
                raise ValueError('storage_report_invalid')
            pools.append(dict(name=name, health=health))
        elif ': ' in line:
            name, status = line.split(': ', 1)
            if not name or not status.startswith('Up '):
                raise ValueError('service_report_invalid')
            services.append(dict(name=name, status=status))
        else:
            raise ValueError('ssh_report_invalid')
    if not pools or not services or len(pools) > 32 or len(services) > 128:
        raise ValueError('storage_or_service_report_missing')
    return dict(hostname='Plato', pools=pools, services=services)


async def plato_status(correlation, journal, mode):
    key = 'SMEDLEY:PLATO:' + correlation
    if mode == 'trace':
        evidence = journal.read(key)
        return evidence.get('outcome') or dict(role='PLATO', correlation_id=correlation,
            authority='transport_observation_only', state='unknown', reason='retained_ssh_report_missing')
    intent = dict(key=key, role='PLATO', correlation_id=correlation, action='storage_service_report')
    if not journal.reserve(key, intent):
        return await plato_status(correlation, journal, 'trace')
    start = time.monotonic()
    row = dict(role='PLATO', correlation_id=correlation, authority='transport_observation_only',
               transport='ssh', state='unavailable', reason='ssh_report_unavailable', nats_worker=False)
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec('/usr/bin/ssh', '-o', 'BatchMode=yes',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=5',
            'root@192.168.0.25', PLATO_COMMAND,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        async with asyncio.timeout(8):
            raw, _ = await proc.communicate()
        if proc.returncode != 0 or len(raw) > 32768:
            row['reason'] = 'existing_ssh_authorization_or_host_unavailable'
        else:
            report = parse_plato_report(raw)
            healthy = all(p['health'] == 'ONLINE' for p in report['pools']) and not any('unhealthy' in s['status'].lower() for s in report['services'])
            row.update(state='completed' if healthy else 'failed',
                reason=None if healthy else 'storage_or_service_health_failed', report=report, observed_at=time.time(), source_sha256=hashlib.sha256(raw).hexdigest())
    except TimeoutError:
        row['reason'] = 'ssh_report_timeout'
    except (OSError, ValueError, UnicodeError):
        row['reason'] = 'ssh_report_invalid_or_unavailable'
    finally:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
    row.update(elapsed_ms=(time.monotonic()-start)*1000,
               checked_at=datetime.now(timezone.utc).isoformat())
    # Persist the exact report for trace; a trace never executes another SSH read.
    journal.finish(key, row)
    return row


def public_plato_report(row):
    report = row.get('report')
    if not isinstance(report, dict) or set(report) != {'hostname', 'pools', 'services'}:
        raise ValueError('ssh_report_missing')
    # Reuse the same finite parser on the helper boundary, not an HTTP/port check.
    raw = ('Plato\n' + '\n'.join(p['name']+'\t'+p['health'] for p in report['pools']) + '\n' +
           '\n'.join(s['name']+': '+s['status'] for s in report['services'])).encode()
    if len(canonical(report)) > 16384 or parse_plato_report(raw) != report:
        raise ValueError('ssh_report_invalid')
    if report['hostname'] != 'Plato':
        raise ValueError('ssh_host_identity_mismatch')
    return dict(pool_count=len(report['pools']),
                pools_online=sum(p['health'] == 'ONLINE' for p in report['pools']),
                service_count=len(report['services']),
                unhealthy_services=sum('unhealthy' in s['status'].lower() for s in report['services']))
