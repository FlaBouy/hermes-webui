"""Biggy-owned finite static bundle worker. Never launches the target app or browser."""
from __future__ import annotations
import hashlib,json,os,plistlib,re,selectors,signal,stat,subprocess,sys,time
from pathlib import Path

APP = Path('/System/Applications/Notes.app')
NODE = Path('/Users/rick/.hermes/node/bin/node')
PACKAGE = Path('/Users/rick/Documents/Codex/2026-10-15/task/rea-sample-qualification/runtime/package')
LIMITS = {'wall_seconds':60,'command_seconds':20,'stdout_bytes':4194304,'stderr_bytes':16384,
          'max_entries':4096,'max_plugins':16,'max_resource_rows':128,'max_file_bytes':67108864,
          'max_text_bytes':131072}
OPS = ['inspect-plist','inspect-macho']


def sha_file(path, cap):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        before=os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size>cap:raise ValueError('Software input size/type changed')
        digest=hashlib.sha256();read=0
        while chunk:=os.read(fd,65536):
            read+=len(chunk)
            if read>cap:raise ValueError('Software input exceeds bound')
            digest.update(chunk)
        after=os.fstat(fd)
        if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('Software input changed during read')
        return digest.hexdigest(),read
    finally:os.close(fd)


def owned_file(path, root=None):
    root=root or APP
    path=Path(path)
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):raise ValueError('Only regular files inside the selected software bundle are permitted')
    return path


def read_plist(path, root=None):
    root=root or APP
    path=owned_file(path,root)
    if path.stat().st_size>LIMITS['max_text_bytes']:raise ValueError('Bundle metadata exceeds bound')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        data=os.read(fd,LIMITS['max_text_bytes']+1)
        if len(data)>LIMITS['max_text_bytes']:raise ValueError('Bundle metadata exceeds bound')
        return plistlib.loads(data)
    finally:os.close(fd)


def capture_target():
    """Actual fixed-target static metadata, hashes and bounded bundle inventory only."""
    root=APP
    info_path=owned_file(root/'Contents/Info.plist');info=read_plist(info_path)
    if info.get('CFBundleIdentifier')!='com.apple.Notes':raise ValueError('Apple Notes identity changed')
    executable=info.get('CFBundleExecutable')
    if not isinstance(executable,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',executable):raise ValueError('Invalid declared executable')
    main=owned_file(root/'Contents/MacOS'/executable)
    ih,ibytes=sha_file(info_path,LIMITS['max_text_bytes']);mh,mbytes=sha_file(main,LIMITS['max_file_bytes'])
    plugins=[];read_files=[{'path':str(info_path),'sha256':ih,'bytes':ibytes},{'path':str(main),'sha256':mh,'bytes':mbytes}]
    plugins_root=root/'Contents/PlugIns'
    if plugins_root.is_dir() and not plugins_root.is_symlink():
        for plugin in sorted(plugins_root.glob('*.appex'))[:LIMITS['max_plugins']]:
            if plugin.is_symlink():continue
            path=plugin/'Contents/Info.plist'
            if not path.is_file() or path.is_symlink():continue
            value=read_plist(path);h,n=sha_file(path,LIMITS['max_text_bytes']);read_files.append({'path':str(path),'sha256':h,'bytes':n})
            plugins.append({'path':str(plugin.relative_to(root)),'identifier':value.get('CFBundleIdentifier'),
                'executable':value.get('CFBundleExecutable'),'extension_point':(value.get('NSExtension')or{}).get('NSExtensionPointIdentifier'),
                'evidence_path':str(path.relative_to(root))})
    resources=[];seen=0;truncated=False;skipped_links=0;kind_counts={}
    resources_root=root/'Contents/Resources'
    if resources_root.is_symlink() or not resources_root.resolve().is_relative_to(root.resolve()):raise ValueError('Resource root leaves selected bundle')
    # Names/sizes only. No system frameworks, app state, personal DB or resource execution.
    for directory,dirs,files in os.walk(resources_root,followlinks=False):
        dirs[:]=sorted(d for d in dirs if not (Path(directory)/d).is_symlink())
        for name in sorted(files):
            seen+=1
            if seen>LIMITS['max_entries']:truncated=True;break
            path=Path(directory)/name
            if path.is_symlink():skipped_links+=1;continue
            owned_file(path);ext=path.suffix.lower();kind_counts[ext]=kind_counts.get(ext,0)+1
            if len(resources)<LIMITS['max_resource_rows']:
                resources.append({'path':str(path.relative_to(root)),'bytes':path.stat().st_size,'kind':ext})
        if truncated:break
    metadata={key:info.get(key) for key in ['CFBundleIdentifier','CFBundleName','CFBundleShortVersionString','CFBundleVersion','CFBundleExecutable','LSMinimumSystemVersion','NSMainNibFile','NSPrincipalClass','NSScriptingDefinition'] if key in info}
    return {'schema':'biggy.rea.software-target.v1','target_id':'apple_notes','name':'Apple Notes','bundle_path':str(root),
        'info_path':str(info_path),'main_path':str(main),'files':read_files,'metadata':metadata,
        'plugins':plugins,'resources':{'source':'Biggy bundle filename/size inventory, not REA or app runtime',
          'observed_entries':min(seen,LIMITS['max_entries']),'truncated':truncated,'retained_rows':len(resources),
          'rows':resources,'kind_counts':kind_counts,'skipped_links':skipped_links},
        'scope':['selected_bundle_Info.plist','declared_main_MachO','declared_Plugins_Info.plist','bounded_resource_names_sizes'],
        'exclusions':['app_launch','browser','native_UI','personal_Notes_database','iCloud_protocol','external_framework_bytes','disassembly','function_bodies']}


def compact(collection,cap=24):
    if not isinstance(collection,dict):return None
    return {'total':collection.get('total'),'exhaustive':collection.get('exhaustive'),
            'items':(collection.get('items')or[])[:cap], 'items_supplied':min(cap,len(collection.get('items')or[])),
            'limitations':collection.get('limitations') or []}


def run(config):
    out=Path(config['output']);manifest=config['manifest'];cancelled=False;current=None
    def emit(step,state='running',detail=''):print(json.dumps({'step':step,'state':state,'detail':detail}),flush=True)
    def group_alive(pid):
        try:os.killpg(pid,0);return True
        except ProcessLookupError:return False
    def stop_group(proc):
        if group_alive(proc.pid):
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
    def terminate(signum=None,frame=None):
        nonlocal cancelled
        cancelled=True
        if current:stop_group(current)
    signal.signal(signal.SIGTERM,terminate);signal.signal(signal.SIGINT,terminate)
    facts={'schema':'biggy.rea.software-evidence.v1','target':manifest,'rea_version':'6.5.0','operations':{},
        'limitations':['Static bundle evidence only; the application was not launched and runtime behavior was not observed.',
          'No disassembler or function-body analysis ran.', 'System framework contents outside the selected app bundle were not inspected.',
          'Personal Notes databases, accounts, note content and iCloud protocol were not observed.',
          'Resource inventory is bounded names/sizes; imports/exports may be incomplete.'], 'cleanup':{'worker_children_exited':True}}
    started=time.monotonic()
    try:
        emit('verify','running','Rechecking the exact selected bundle files')
        if capture_target()!=manifest:raise ValueError('Software target changed after authorization')
        emit('verify','completed')
        if json.loads((PACKAGE/'package.json').read_text()).get('version')!='6.5.0':raise ValueError('REA runtime version changed')
        for row in config['runtime']['paths'].values():
            if sha_file(Path(row['path']),134217728)[0]!=row['sha256']:raise ValueError('Core-bound runtime fingerprint changed')
        env={'PATH':str(NODE.parent)+':/usr/bin:/bin','HOME':str(out/'home'),'TMPDIR':str(out/'tmp'),
             'XDG_CACHE_HOME':str(out/'home/cache'),'HOPPER_LAUNCHER_PATH':str(out/'no-hopper-permitted'),'REA_LOG_LEVEL':'error','LANG':'en_US.UTF-8'}
        for d in ['home','tmp']:(out/d).mkdir(mode=0o700,exist_ok=True)
        results={}
        for operation in OPS:
            if cancelled:raise InterruptedError('Owner cancelled static analysis')
            emit(operation)
            extra=['--relative-path',manifest['info_path']] if operation=='inspect-plist' else []
            argv=[str(NODE),str(PACKAGE/'scripts/rea.mjs'),operation,manifest['main_path'],*extra,'--json']
            current=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,cwd=out,start_new_session=True)
            selector=selectors.DefaultSelector();buffers={'stdout':bytearray(),'stderr':bytearray()}
            for name,stream in [('stdout',current.stdout),('stderr',current.stderr)]:selector.register(stream,selectors.EVENT_READ,name)
            deadline=time.monotonic()+LIMITS['command_seconds'];stop=None
            try:
                while selector.get_map():
                    if cancelled or time.monotonic()>deadline or time.monotonic()-started>LIMITS['wall_seconds']:stop='Cancelled or static analysis deadline exceeded';break
                    for key,_ in selector.select(.1):
                        data=os.read(key.fileobj.fileno(),65536)
                        if not data:selector.unregister(key.fileobj);continue
                        cap=LIMITS[key.data+'_bytes']
                        if len(buffers[key.data])+len(data)>cap:stop='Static analysis output exceeded bound';break
                        buffers[key.data].extend(data)
                    if stop:break
            finally:selector.close()
            if stop:stop_group(current)
            try:current.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:os.killpg(current.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                current.wait(timeout=2);facts['cleanup']['worker_children_exited']=False
            if group_alive(current.pid):
                stop_group(current);end=time.monotonic()+2
                while group_alive(current.pid) and time.monotonic()<end:time.sleep(.05)
                if group_alive(current.pid):
                    try:os.killpg(current.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    facts['cleanup']['worker_children_exited']=False
            for name,value in buffers.items():(out/(operation+'.'+name)).write_bytes(value)
            result=None
            try:result=json.loads(buffers['stdout'])
            except Exception:pass
            ok=not stop and current.returncode==0 and isinstance(result,dict) and isinstance(result.get('normalized_result'),dict) and not result.get('error')
            facts['operations'][operation]={'ok':ok,'evidence':operation+'.stdout','exit_code':current.returncode,'error':stop}
            if result is not None:
                results[operation]=result;facts['operations'][operation].update(evidence_id=result.get('evidence_id'),provider=result.get('provider'),operation=result.get('operation'))
            emit(operation,'completed' if ok else 'partial',stop or 'Static REA evidence retained')
            if cancelled:raise InterruptedError('Owner cancelled static analysis')
        plist=(results.get('inspect-plist')or{}).get('normalized_result')or{}
        macho=(results.get('inspect-macho')or{}).get('normalized_result')or{}
        facts['bundle']={'source':'inspect-plist.stdout $.normalized_result','format':plist.get('format'),
            'bundle':plist.get('bundle'),'source_path':plist.get('source_path'),'limitations':plist.get('limitations')}
        facts['binary']={'source':'inspect-macho.stdout $.normalized_result','format':macho.get('format'),
            'selected_architecture':macho.get('selected_architecture'),'file_type':macho.get('file_type'),
            'architectures':compact(macho.get('architectures')),'dependencies':compact(macho.get('dependencies'),128),
            'imports':compact(macho.get('imports'),32),'exports':compact(macho.get('exports'),24),
            'segments':compact(macho.get('segments')),'build_metadata':macho.get('build_metadata'),'limitations':macho.get('limitations')}
        facts['provider']=(results.get('inspect-macho')or{}).get('provider')
        facts['subject']=(results.get('inspect-macho')or{}).get('subject')
        if capture_target()!=manifest:raise ValueError('Software target changed during analysis')
        facts['target_unchanged']=True
    except Exception as exc:
        facts['error']=str(exc)[:200];emit('finish','cancelled' if cancelled else 'error',facts['error'])
    finally:
        if current and current.poll() is None:
            stop_group(current)
            try:current.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:os.killpg(current.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                current.wait(timeout=2);facts['cleanup']['worker_children_exited']=False
        (out/'facts.json').write_text(json.dumps(facts,indent=2))
    return 1 if facts.get('error') else 0

if __name__=='__main__':
    os.umask(0o077)
    data=sys.stdin.read(131073)
    if len(data)>131072:raise ValueError('Input exceeded bound')
    sys.exit(run(json.loads(data)))
