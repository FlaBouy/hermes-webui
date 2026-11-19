"""Local metadata joins only; never publicize PID, argv, environment or paths."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import psutil

FAMILIES = {'LM Studio model runtimes', 'Virtual machines', 'Python services'}
LIMITS = {'LM Studio model runtimes':16,'Virtual machines':16,'Python services':128}
SERVICES = {
 'ai.biggy.webui':'Biggy WebUI', 'com.flabo.smedley.hermes-webui':'Hermes WebUI',
 'ai.jarvis.rag-core.vnext':'RAG Core vNext','com.flabo.smedley.rag-api':'RAG API',
 'com.flabo.smedley.rag-project-watch':'RAG project watcher','com.flabo.smedley.rag-library-watch':'RAG library watcher',
 'ai.argus.observability':'Argus observability','com.flabo.smedley.whisperd':'Whisper speech recognition',
 'ai.biggy.voicemodule':'Biggy Voice','ai.biggy.voicemodule-pedal':'Biggy Voice pedal',
 'ai.biggy.publisher-service':'Biggy Publisher','ai.hermes.gateway':'Hermes gateway',
 'ai.biggy.cognitive-core':'Biggy Cognitive Core','com.rick.argus-sentinel':'Argus Sentinel',
 'com.rick.argus-sentinel-weather':'Sentinel weather','ai.biggy.messaging-site':'Biggy messaging',
 'ai.biggy.a2a':'Biggy A2A','com.biggy.paperclip.worker-broker':'Paperclip worker broker',
 'com.biggy.paperclip.codex-egress':'Paperclip Codex egress','com.fleetcomms.agent':'Fleet Comms agent',
 'com.jarvis.v6poc':'Jarvis service','com.biggy.n8n-gate':'n8n gate',
 'com.flabo.smedley.sweep-collector':'Sweep collector','com.rick.smedley-cursor-mailbox-duty':'Cursor mailbox duty',
 'com.rick.cursor-status-bridge':'Cursor status bridge','com.rick.gpt-biggy-propose-tunnel':'GPT proposal tunnel',
 'com.flabo.smedley.feed-serve':'Feed service','com.flabo.smedley.mailbox-consumer':'Mailbox consumer',
 'com.flabo.smedley.mk2-panel':'MK2 panel','com.rick.biggy-media-control':'Biggy media control',
 'com.rick.hermes-cursor-dispatch':'Hermes Cursor dispatch','com.rick.cursor-ide-glass-observer':'Cursor glass observer',
 'com.rick.cursor-mailbox-share-wake-consumer':'Cursor mailbox wake consumer',
 'com.rick.gpt-biggy-propose-edge':'GPT proposal edge','com.rick.gpt-biggy-propose':'GPT proposal service',
 'com.rick.owner-ack-bridge':'Owner acknowledgment bridge','com.flabo.smedley.jarvis-tools-api':'Jarvis tools API',
 'com.flabo.smedley.board-server':'Board server','com.rick.temporal.standup.20261107':'Temporal worker',
 'com.openai.smedley-request-consumer':'Smedley request consumer',
}


def safe_name(value, model=False):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+ -]{0,99}',value): return None
    if '..' in value or re.search(r'(?i)(sk-|secret|password|token|api.?key|[a-f0-9]{32})',value): return None
    if model and not value.lower().endswith('.gguf'): return None
    return value


def command(args, timeout=.3, env=None):
    result = subprocess.run(args,capture_output=True,timeout=timeout,check=True,env=env)
    if len(result.stdout)>131072: raise ValueError('metadata bound')
    return result.stdout.decode('utf-8',errors='strict')


def model_name(pid, identity):
    raw=command(['/usr/sbin/lsof','-a','-p',str(pid),'-Fn'],.3)
    names={safe_name(Path(line[1:]).name,True) for line in raw.splitlines() if line.startswith('n') and line.lower().endswith('.gguf')}
    names.discard(None)
    label=next(iter(names)) if len(names)==1 else None
    return label


def service_names():
    result={}
    for line in command(['/bin/launchctl','list'],.3).splitlines():
        values=line.split(None,2)
        if len(values)==3 and values[0].isdigit() and values[2] in SERVICES:
            result[int(values[0])]=SERVICES[values[2]]
    return result


def vm_names():
    root=Path('/Users/rick/.colima/_lima')
    if not root.is_dir():return []
    env=os.environ.copy();env['LIMA_HOME']=str(root)
    rows=[]
    for line in command(['/opt/homebrew/bin/limactl','list','--json'],.4,env).splitlines()[:16]:
        row=json.loads(line);name=safe_name(row.get('name'))
        if not name or row.get('status')!='Running':continue
        # Only exact known local manager roots. Disk/configured sizes are never used as memory.
        directory=Path(row.get('dir',''))
        if directory!=root/name:continue
        rows.append({'name':name,'host':row.get('hostAgentPID'),'driver':row.get('driverPID'),
                     'disks':{str(directory/'disk'),str(root/'_disks'/name/'datadisk')}})
    return rows


def label(record, services, vms):
    family,pid,identity=record['family'],record['pid'],record['identity']
    if family=='LM Studio model runtimes':
        name=model_name(pid,identity)
        return (name,'mapped_model_file','model_runtime') if name else ('Unidentified local model runtime','unidentified','model_runtime')
    if family=='Python services':
        if pid in services:return services[pid],'launchd_service','service'
        p=psutil.Process(pid)
        for _ in range(4):
            p=p.parent()
            if p is None:break
            if p.pid in services:return services[p.pid]+' helper','known_parent','helper'
        return 'Unidentified Python process','unidentified','service'
    for vm in vms:
        if pid in (vm['host'],vm['driver']):return 'Colima: '+vm['name']+' host agent','vm_manager_pid','helper'
    files={f.path for f in psutil.Process(pid).open_files()}
    matches=[vm for vm in vms if files & vm['disks']]
    if len(matches)==1:return 'Colima: '+matches[0]['name']+' VM process','vm_disk_join','primary_vm'
    if any('/_networks/user-v2/' in p for p in files):return 'Lima shared network helper','local_network_files','helper'
    return 'Unidentified VM process','unidentified','primary_vm'


def attach(groups, records, previous, measurement, pressure, comparable, elapsed_ms, verify):
    """Verify identities around joins; add bounded rows without charging bytes twice."""
    started=time.monotonic()
    try:services=service_names()
    except (OSError,ValueError,subprocess.SubprocessError):services={}
    try:vms=vm_names()
    except (OSError,ValueError,subprocess.SubprocessError):vms=[]
    old=previous.get('_instances',{}) if previous else {}
    old_pressure=previous.get('pressure','unavailable') if previous else 'unavailable'
    state={}
    target=[r for r in records if r['family'] in FAMILIES]
    for family in FAMILIES:
        if family not in groups:continue
        family_rows=[]
        selected=[r for r in target if r['family']==family]
        # All bounded rows, not merely largest-size rows; small growers remain visible.
        for record in selected[:LIMITS[family]]:
            pid,identity=record['pid'],record['identity']
            token=hashlib.sha256((family+':'+str(pid)+':'+str(identity)).encode()).hexdigest()[:16]
            identified=False
            name='Unidentified '+('Python process' if family=='Python services' else 'VM process' if family=='Virtual machines' else 'local model runtime')
            source='unidentified';kind='service' if family=='Python services' else 'model_runtime' if family=='LM Studio model runtimes' else 'primary_vm'
            current_valid=identity is not None and record['bytes'] is not None
            if current_valid and time.monotonic()-started<1.2:
                try:
                    name,source,kind=label(record,services,vms)
                    if not verify(pid,identity):
                        current_valid=False;name='Process changed during identity lookup';source='unidentified'
                except (OSError,ValueError,psutil.Error,subprocess.SubprocessError):pass
            prior=old.get(token)
            status='first_sample' if previous is None else 'gap' if not comparable else 'new'
            delta=None
            if not current_valid:status='inaccessible'
            elif comparable and prior and prior['measurement']==measurement:
                if prior['label']==name and prior['source']==source:
                    status='comparable';delta=record['bytes']-prior['bytes']
                else:
                    status='identity_changed'
            elif comparable and any(x['pid']==pid or (source=='launchd_service' and x['label']==name) for x in old.values()):status='restarted'
            row={'id':token,'label':name,'identity_source':source,'kind':kind,'bytes':record['bytes'] if current_valid else None,'delta_bytes':delta,'delta_status':status,
                 'pressure_context':('elevated_both_samples' if old_pressure in ('warning','critical') and pressure in ('warning','critical') else 'elevated_now' if pressure in ('warning','critical') else 'normal_now' if pressure=='normal' else 'unavailable')}
            family_rows.append(row)
            if current_valid:state[token]={'pid':pid,'bytes':record['bytes'],'measurement':measurement,'label':name,'source':source}
        family_rows.sort(key=lambda r:(-(r['bytes'] or 0),r['id']))
        groups[family]['instances']=family_rows
        groups[family]['instance_coverage']={'observed':len(selected),'shown':len(family_rows),'unidentified':sum(r['identity_source']=='unidentified' for r in family_rows),'inaccessible':sum(r['bytes'] is None for r in family_rows),'truncated':len(selected)>LIMITS[family]}
    return state
