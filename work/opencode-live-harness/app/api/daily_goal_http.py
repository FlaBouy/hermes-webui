"""Existing authenticated router calls this only after auth, POST after CSRF."""
import json,sqlite3
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo
from api.daily_goal import GoalStore,Conflict,MAX_BYTES,digest,valid_day,tracking_rows,work_source_version,work_requirements

PATH='/api/biggy/pa/daily-goal'
def captured():
    from api.profiles import get_active_hermes_home,get_hermes_home_for_profile,get_active_profile_name
    home=Path(get_active_hermes_home())
    if get_active_profile_name()!='biggy' or home!=Path(get_hermes_home_for_profile('biggy')): raise PermissionError('Configured Biggy profile required')
    return GoalStore(home)

def retired_copy(ident,title,status,assignee,comment,target,replacement):
    expected={'t_1c16a7a0':'t_017ab137','t_2d88d0da':'t_1052bece'}
    return expected.get(ident)==target and status=='scheduled' and not assignee and isinstance(comment,str) and comment.startswith('Correct fleet-coordination replacement: '+target+'. Original remains superseded/unassigned;') and replacement is not None and replacement[0]==title and replacement[1]=='archived'

def reconcile_worker_tasks(tasks):
    """An explicitly bound progress feed is context for its native task, not another task."""
    native={(t.get('board'),t['ref']['id']):t for t in tasks if t['ref']['namespace']=='hermes_kanban'}
    out=[]
    for task in tasks:
        binding=task.get('canonical_source')
        target=native.get((binding.get('board'),binding.get('id'))) if isinstance(binding,dict) else None
        if task['ref']['namespace']=='worker_task' and target and task['ref']['id']==binding['id']:
            target['description']+='\nWorker update: '+task['description']
            target['held']=target.get('held') is True or task.get('held') is True
            target['needs_review']=target.get('needs_review') is True or task.get('needs_review') is True
            continue
        out.append(task)
    return out

def collect_sources(home,now=None):
    """Fixed server sources, readonly; keep missing sources explicit."""
    from api.shared_tasks import WorkspaceRPC,OfficeAuthority
    from api.pa_planner_passive_cache import _safe_path
    now=now or datetime.now(timezone.utc);stamp=now.isoformat();tasks=[];gaps=[];excluded=[]
    try:
        source=WorkspaceRPC();offset=0
        while True:
            page=source.catalog(limit=200,offset=offset)
            for item in page['tasks']:
                r=item['record'];tasks.append({'ref':{k:item['ref'][k] for k in ['namespace','account_id','id']},'title':r['title'],'status':r['status'],'synthetic':r['provenance']=='synthetic','held':r['status']=='waiting','observed_at':stamp,'updated_at':r['updated_at'],'revision':r['revision'],'priority':r['priority'],'due':r.get('due_on') or ''})
            offset=page['pagination']['next_offset']
            if offset is None: break
            if offset>5000: raise ValueError('Workspace source limit reached')
    except (ValueError,OSError,RuntimeError): gaps.append('workspace_read_unavailable')
    try:
        page=OfficeAuthority(home).catalog(limit=200,offset=0)
        if page['pagination']['next_offset'] is not None: raise ValueError('Office source limit reached')
        for item in page['rows']:
            r=item['record'];tasks.append({'ref':{k:item['ref'][k] for k in ['namespace','account_id','id']},'title':r['title'],'status':r['status'],'synthetic':False,'held':r['status']=='waiting' or bool(r.get('snoozed_until')),'observed_at':stamp,'updated_at':r['updated'],'revision':r['version'],'priority':r['priority'],'due':r.get('due') or ''})
    except (ValueError,OSError,sqlite3.Error): gaps.append('office_read_unavailable')
    # Existing fixed boards only. No browser, worker execution or lifecycle writes.
    root=Path(home).parent.parent
    for board,path in [('default',root/'kanban.db'),('fleet-coordination',root/'kanban/boards/fleet-coordination/kanban.db')]:
        try:
            _safe_path(path)
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                rows=db.execute("SELECT id,title,status,body,created_at,assignee FROM tasks WHERE status NOT IN ('done','archived','cancelled') ORDER BY id LIMIT 501").fetchall()
            if len(rows)>500: raise ValueError('Tracking source limit reached')
            retired=set()
            if board=='default':
                replacements={'t_1c16a7a0':'t_017ab137','t_2d88d0da':'t_1052bece'}
                replacement_path=root/'kanban/boards/fleet-coordination/kanban.db';_safe_path(replacement_path)
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as source_db,closing(sqlite3.connect(replacement_path.as_uri()+'?mode=ro',uri=True,timeout=3)) as target_db:
                    for ident,title,status,body,created_at,assignee in rows:
                        target=replacements.get(ident)
                        if not target or status!='scheduled' or assignee: continue
                        comment=source_db.execute('SELECT body FROM task_comments WHERE task_id=? ORDER BY id DESC LIMIT 1',(ident,)).fetchone()
                        replacement=target_db.execute('SELECT title,status FROM tasks WHERE id=?',(target,)).fetchone()
                        if retired_copy(ident,title,status,assignee,comment[0] if comment else None,target,replacement):
                            retired.add(ident);excluded.append({'namespace':'hermes_kanban','board':'default','id':ident,'replacement_board':'fleet-coordination','replacement_id':target,'disposition':'superseded_wrong_board_copy; replacement archived','observed_at':stamp})
            for ident,title,status,body,created_at,assignee in rows:
                if ident in retired: continue

                tasks.append({'ref':{'namespace':'hermes_kanban','account_id':board+':'+digest(str(path))[:24],'id':ident},'title':title,'status':status,'synthetic':False,'held':(board=='fleet-coordination' and status=='scheduled') or status in ['blocked','held','paused','waiting','attention'],'observed_at':stamp,'updated_at':None,'created_at':datetime.fromtimestamp(created_at,timezone.utc).isoformat(),'revision':None,'needs_review':now.timestamp()-created_at>86400,'description':body[:6000],'source_url':'/api/kanban/tasks/'+ident+'?board='+board,'board':board})
        except (ValueError,OSError,sqlite3.Error): gaps.append(board+'_read_unavailable')
    # Existing task-specific worker feeds; terminal receipts are not pending work.
    feed_root=Path.home()/'Library/Application Support/HAL Operator Glass/Smedley Worker Publisher/explicit-feeds'
    try:
        for path in sorted(feed_root.glob('*.json')):
            _safe_path(path)
            if path.stat().st_size>256000: raise ValueError('Worker feed limit reached')
            packet=json.loads(path.read_text())
            if packet.get('schema')!='fleet_agent_projection_v1': continue
            for row in packet.get('tasks',[]):
                state=row.get('source_status')
                if row.get('source_system')!='gpt_work' or row.get('observed') is False or row.get('synthetic') is True or state in {'done','archived','cancelled'}: continue
                if state not in {'running','blocked','scheduled','paused','held','attention','open'}: continue
                ident=row.get('id');title=row.get('title');updated=row.get('updated') or row.get('heartbeat_at')
                if not isinstance(ident,str) or not ident or not isinstance(title,str): raise ValueError('Worker task identity missing')
                try: age=(now-datetime.fromisoformat(updated.replace('Z','+00:00'))).total_seconds();old=age>86400 or age<0
                except (ValueError,TypeError,AttributeError): old=True;updated=None;age=float('inf')
                held=state in {'blocked','held','paused','attention'}
                unconfirmed=state=='running' and (age>120 or age<0 or row.get('heartbeat_stale') is True)
                if unconfirmed: state='attention';old=True
                tasks.append({'ref':{'namespace':'worker_task','account_id':'smedley-worker-feed','id':ident},'title':title,'status':'active' if state=='running' else state,'source_status':state,'synthetic':False,'held':held,'observed_at':stamp,'updated_at':updated,'revision':None,'needs_review':old,'description':str(row.get('description') or '')[:3000]+'\n'+str(row.get('attention_reason') or row.get('activity') or '')[:3000],'source_name':'Smedley worker tracking'})
                if unconfirmed: tasks[-1]['description']='Activity needs confirmation. '+tasks[-1]['description']
                binding=row.get('source_refs') or {}
                if row.get('canonical_task_id')==ident and binding.get('canonical_task_id')==ident and binding.get('board') in {'default','fleet-coordination'}:
                    tasks[-1]['canonical_source']={'board':binding['board'],'id':ident}
    except (ValueError,OSError,TypeError,KeyError): gaps.append('worker_tracking_read_unavailable')
    # Healthy recurring routines are not undone tasks. Surface held/failed jobs only.
    for profile,base in [('default',root)]+[(p.name,p) for p in sorted((root/'profiles').iterdir()) if p.is_dir()]:
        path=base/'cron/jobs.json'
        if not path.exists(): continue
        try:
            _safe_path(path)
            if path.stat().st_size>1024000: raise ValueError('Cron source limit reached')
            for row in json.loads(path.read_text()).get('jobs',[]):
                held=row.get('enabled') is False or row.get('paused') is True or row.get('state') in {'paused','held','blocked'}
                failed=row.get('last_status') in {'error','failed'}
                if row.get('synthetic') is True or row.get('state') in {'done','archived','cancelled'} or not (held or failed): continue
                ident=row.get('id');title=row.get('name')
                if not isinstance(ident,str) or not ident or not isinstance(title,str): raise ValueError('Scheduled job identity missing')
                tasks.append({'ref':{'namespace':'scheduled_job','account_id':'hermes-cron:'+profile+':'+digest(str(path))[:16],'id':ident},'title':title,'status':'held' if held else 'attention','source_status':row.get('state','scheduled'),'synthetic':False,'held':held,'observed_at':stamp,'updated_at':row.get('last_run_at'),'revision':None,'needs_review':False,'description':'Paused scheduled work.' if held else 'Latest scheduled check failed; review is needed.','source_name':'Scheduled checks'})
        except (ValueError,OSError,TypeError,KeyError): gaps.append('cron_'+profile+'_read_unavailable')
    tasks=reconcile_worker_tasks(tasks)
    projects=[]
    try:
        registry=Path(home)/'webui-state/projects.json';_safe_path(registry)
        if registry.stat().st_size>1024*1024: raise ValueError('Project registry limit reached')
        for row in json.loads(registry.read_text()):
            if row.get('profile')=='biggy': projects.append({'project_id':row['project_id'],'name':row['name'],'review_state':row.get('review',{}).get('state'),'progress':'unqualified','accepted_milestones':'unqualified'})
    except (ValueError,OSError,KeyError,TypeError):gaps.append('project_registry_unavailable')
    return {'observed_at':stamp,'tasks':tasks,'coverage':{'complete':not gaps,'gaps':gaps,'saved_projects':projects,'project_clock_meaning':'registry_read_not_project_change','project_source_observed_at':stamp,'excluded_task_dispositions':excluded}}

def contribute(request,*,store=None,collector=collect_sources):
    store=store or captured()
    if request.get('action')!='contribute': raise ValueError('Contribution action required')
    if request.get('date')!=datetime.now(ZoneInfo('America/Chicago')).date().isoformat(): raise ValueError('Contribution must use the current Chicago date')
    # Check retained receipt BEFORE source reads; never reconstruct/replay changed evidence.
    prior=store.receipt(request.get('operation_id'),digest(request))
    if prior.get('state')=='saved': return prior
    snapshot=collector(store.home)
    if 'work_requirements' not in request:
        retained=store.latest_work_requirements()
        present={digest(t['ref']) for t in snapshot['tasks'] if t.get('synthetic') is False and t['status'] not in {'done','archived','cancelled'}}
        retained=[entry for entry in retained if digest(entry['ref']) in present]
        if retained: snapshot['coverage']['work_requirements']=work_requirements(retained,snapshot['tasks'])
    if 'fleet_report' in request:
        from api.smedley_brief_display import normalize_fleet
        normalize_fleet(request['fleet_report'],request['date'],datetime.now(timezone.utc))
        snapshot['coverage']['fleet_report']=request['fleet_report']
    return store.write(request,generated=snapshot)

def planner_work(day,*,store=None,collector=collect_sources,now=None):
    """Read-only ongoing-work snapshot for the existing Daily Planner dialog."""
    day=valid_day(day);store=store or captured();now=now or datetime.now(timezone.utc)
    record=store.read(day)
    if day==now.astimezone(ZoneInfo('America/Chicago')).date().isoformat():
        snapshot=collector(store.home,now)
    else:
        snapshot=record.get('generated')
    if not snapshot:
        return {'schema':'biggy.daily.work.v1','profile':'biggy','date':day,'binding_id':store.binding,'rows':[],'state':'unavailable','coverage':{'complete':False,'gaps':['dated_work_unavailable']},'observed_at':None}
    rows=tracking_rows(snapshot['tasks'])
    titles={digest(t['ref']):t['title'] for t in snapshot['tasks']}
    requirements=(record.get('generated') or {}).get('coverage',{}).get('work_requirements',[])
    points={digest(entry['ref']):entry['points'] for entry in requirements}
    tasks={digest(t['ref']):t for t in snapshot['tasks']}
    for row in rows:
        key=digest(row['source_reference']);row['title']=titles[key];row['source_version']=work_source_version(tasks[key]);row['review_points']=points.get(key,[])
        row['owner_decision']=(record.get('work_decisions') or {}).get(key)
        row['owner_decision_current']=bool(row['owner_decision'] and row['owner_decision']['source_version']==row['source_version'])
    return {'schema':'biggy.daily.work.v1','profile':'biggy','date':day,'binding_id':store.binding,'store_identity':record['store_identity'],'revision':record['revision'],'owner_revision':record['owner_revision'],'rows':rows,'state':'ready' if snapshot['coverage']['complete'] else 'partial','coverage':{'complete':snapshot['coverage']['complete'],'gaps':snapshot['coverage']['gaps']},'observed_at':snapshot['observed_at']}

def handle(handler,parsed,*,post=False):
    from api.helpers import j
    if parsed.path!=PATH: return False
    try:
        store=captured()
        if not post:
            q=parse_qs(parsed.query,keep_blank_values=True,max_num_fields=3)
            if set(q)=={'date','view'} and len(q['date'])==len(q['view'])==1 and q['view'][0]=='work': return j(handler,planner_work(q['date'][0],store=store))
            if set(q)=={'date'} and len(q['date'])==1: return j(handler,store.read(q['date'][0]))
            if set(q)=={'operation_id','payload_hash'} and all(len(v)==1 for v in q.values()): return j(handler,store.receipt(q['operation_id'][0],q['payload_hash'][0]))
            raise ValueError('Exact date or receipt query required')
        if (handler.headers.get('Content-Type') or '').split(';')[0]!='application/json': raise ValueError('JSON required')
        length=int(handler.headers.get('Content-Length','0'))
        if not 0<length<=MAX_BYTES: raise ValueError('Invalid Goal request size')
        request=json.loads(handler.rfile.read(length))
        if request.get('action')=='contribute': result=contribute(request,store=store)
        elif request.get('action')=='work_decision':
            prior=store.receipt(request.get('operation_id'),digest(request))
            result=prior if prior.get('state')=='saved' else store.write(request,generated=collect_sources(store.home))
        else: result=store.write(request)
        return j(handler,result)
    except PermissionError as exc: return j(handler,{'error':str(exc)},status=403)
    except Conflict as exc: return j(handler,{'error':str(exc),'effect_started':False},status=409)
    except (ValueError,TypeError,KeyError,AttributeError) as exc: return j(handler,{'error':str(exc)},status=400)
    except (OSError,sqlite3.Error): return j(handler,{'error':'Goal storage unavailable. Check the original receipt before retrying.'},status=503)
