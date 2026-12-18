"""Simple owner Content actions on the existing authenticated typed adapter."""
from pathlib import Path
from api import content_poc as core
from api.content_receipts import Receipts

def retained_preview(store,row,entries):
    """Read-only reuse of pixels only when their source/graphic/scene is unchanged."""
    if row is None:return None
    best=None
    ordered=isinstance(entries,Receipts) and entries.indexed()
    source=entries.preview_candidates(row['id'],store.content.binding_id,row['version']) if isinstance(entries,Receipts) else entries.items()
    for operation,receipt in source:
        result=receipt.get('result') or {}
        if result.get('id')!=row['id'] or not result.get('png_base64') or result.get('binding_id')!=store.content.binding_id:continue
        version=result.get('version')
        if type(version) is not int or not 1<=version<=row['version']:continue
        with store.content._lock():
            db=store.content._read()
            try:
                current=store.content._record(db,row['id'])
                if current['version']!=row['version']:raise core.Conflict('Content changed while loading; retry loading')
                original=store.content._record(db,row['id'],version)
            finally:db.close()
        if any(original[key]!=row[key] for key in ['graphic','composition','source_refs']):continue
        if result.get('preview_hash')!=core.digest(core.preview_tuple(original,'local-export')):continue
        view={**result,'operation_id':operation,'version':row['version'],
              'headline':row['text']['headline'],'copy':row['text']['body'],
              'preview_hash':core.digest(core.preview_tuple(row,'local-export'))}
        if version!=row['version']:
            view.update(retained_image_version=version,notice='Your saved image and current copy are ready to review.')
        if ordered:return view
        if best is None or version>best[0]:best=(version,view)
    return best[1] if best else None


def dedicated_capabilities(store):
    from api.content_publication import Publication
    from api.content_publish_connection import session_status
    from api.content_publish_execution import permission
    connection=session_status(store.content.binding_id)
    try:qualified=permission(store.content.home,store.content.binding_id) is not None
    except (core.Unavailable,ValueError,TypeError):qualified=False
    ready=qualified and connection.get('execution_transport_ready') is True
    reason=('Publisher service is available. Your exact Publish approval will prepare its publishing page and verify the account and target.' if ready and connection.get('browser_start_pending') is True else 'Review and explicitly approve this exact package for one public post.' if ready
            else 'Publisher controls need real-site qualification before upload or Post.' if not qualified
            else 'The dedicated publisher service is unavailable; your accepted package is kept.' if not connection.get('connected') else 'The connected publisher needs its installed execution protocol update.')
    destinations=Publication.catalog()
    for destination in destinations:
        if destination['id']=='ai-workshop-bones':
            destination.update(reason=reason,available=ready,browser_start_pending=connection.get('browser_start_pending') is True)
            for account in destination['accounts']:account.update(machine='Smedley',verified=False,inspected=True)
    return {'external_publication_enabled':ready,'owner_guided':False,'dedicated_publication':True,
            'dedicated_readonly':False,'exact_package_consent_required':True,
            'control_contract_qualified':qualified,'destinations':destinations,'connection':connection}


def dedicated_publisher(workflow):
    from api.content_publish_execution import Publisher
    from api.content_publish_session import request,execution_request
    return Publisher(workflow,execution_request,request)

def dedicated_job(store,operation):
    import json,uuid
    if not isinstance(operation,str):return False
    try:
        if str(uuid.UUID(operation))!=operation:return False
    except ValueError:return False
    with store.db() as db:row=db.execute('SELECT payload FROM jobs WHERE id=?',(operation,)).fetchone()
    if not row:return False
    value=json.loads(row[0])
    if value.get('kind')!='dedicated_browser_publication':return False
    if value.get('profile_binding')!=store.content.binding_id:raise core.Conflict('Publication belongs to another profile')
    return True

def dispatch(store,tool,values,operation_id,capability):
    from api.content_artifacts import Adapter
    from api.content_image import capability as image_capability,CodexImage
    from api.content_simple_engine import Workflow,retained_outcome
    from api.content_publication import Publication,owner_reported_publications
    adapter=Adapter(store.content,capability=capability)
    if tool=='content.simple.editor_status':
        core.exact(values,'')
        from api.content_editor_state import state_token
        return {'state_token':state_token(store),'binding_id':store.content.binding_id}
    if tool=='content.simple.storage':
        core.exact(values,'')
        from api.content_editor_state import storage_status
        return {'storage':storage_status(store),'binding_id':store.content.binding_id}
    if tool=='content.simple.editor_save':
        if capability!='approve':raise PermissionError('Owner action required')
        from api.content_editor_state import Editor,current_package
        root=store.content.home/'webui-state/content/simple-workflow'
        with store.content._lock(True):pass
        workflow=Workflow(root,adapter=adapter,allow_mock=False)
        with workflow.operation_lock():
            return Editor(store.content).save_locked(values,operation_id,current_package(store))
    if tool=='content.simple.seed':
        core.exact(values,'')
        from api.content_editor_state import state_token
        token=state_token(store)
        rows=store.content.snapshot()['records']
        row=max(rows,key=lambda r:r['updated_at']) if rows else None
        brief=None
        if row and row['source_refs'][0]['reference']['namespace']=='content_brief':
            identity=row['source_refs'][0]['reference']['id']
            brief=next((obj for obj in store.library()['objects'] if obj['kind']=='brief' and obj['id']==identity),None)
        targets=[obj for obj in store.library()['objects'] if row and obj['kind']=='publication_selection' and obj.get('record_id')==row['id'] and obj.get('record_version')==row['version']]
        selected=targets[-1]['selection'] if targets else dict(Publication.TARGET)
        saved_preview=None
        receipts_path=store.content.home/'webui-state/content/simple-workflow/receipts.json'
        if row:saved_preview=retained_preview(store,row,Receipts(receipts_path.parent))
        manual=next((r for r in owner_reported_publications(receipts_path.parent) if row and r['record_id']==row['id'] and r['record_version']==row['version']),None)
        seed={'publication_status':manual,'headline':row['text']['headline'] if row else '',
                'context':brief['context'] if brief else row['text']['body'] if row else '',
                'style':brief['style'] if brief else 'Bones workshop','mood':brief['mood'] if brief else '',
                'copy':row['text']['body'] if brief else '',
                'saved_preview':saved_preview,'selection':selected,'binding_id':store.content.binding_id}
        from api.content_editor_state import Editor,accepted_projection,storage_status
        seed['state_token']=token
        seed['editor']=Editor(store.content).project(seed)
        seed['accepted_package']=accepted_projection(store,seed)
        seed['storage']=storage_status(store)+[seed['editor']['storage'],seed['editor']['draft_storage']]
        return seed
    if tool=='content.simple.history':
        core.exact(values,'id'+(' operation_id' if 'operation_id' in values else ''))
        root=store.content.home/'webui-state/content/simple-workflow'
        store.read(values['id'])
        entries=Receipts(root)
        from api.content_preview_history import retained
        if 'operation_id' in values:
            result,_,_=retained(store,entries,values['id'],values['operation_id'])
            return {'preview':result,'binding_id':store.content.binding_id}
        return {'previews':entries.history(values['id'],store.content.binding_id),'binding_id':store.content.binding_id}
    if tool=='content.simple.capabilities':
        core.exact(values,'')
        result=image_capability()
        return {'workflow_version':2,'generation':{k:result.get(k) for k in ['available','reason']},
                'publication':dedicated_capabilities(store), 'binding_id':store.content.binding_id}
    if tool=='content.simple.publisher_status':
        core.exact(values,'')
        from api.content_publish_connection import session_status
        return session_status(store.content.binding_id)
    if tool=='content.simple.outcome':
        # Read a retained result without resubmitting work or initializing state.
        root=store.content.home/'webui-state/content/simple-workflow'
        core.exact(values,'operation_id action values')
        if values['action'] not in {'preview','accept'}:raise ValueError('Unknown saved action')
        if not isinstance(values['operation_id'],str) or len(values['operation_id'])>200:raise ValueError('Invalid saved request')
        receipt=Receipts(root).get(values['operation_id'])
        if receipt is None:
            # 2026-12-16 (Rick: the routine stuck every morning): a request the server refused before it started (a
            # 409/400 answered before any receipt) left the page's retained request 'unknown' forever, which locked
            # Generate, Revise and Accept. With no receipt and no operation holding the workflow, nothing was started.
            if _workflow_idle(root):
                return {'state':'failed','not_started':True,'operation_id':values['operation_id'],'action':values['action'],
                        'binding_id':store.content.binding_id}
            return {'state':'unknown','binding_id':store.content.binding_id}
        if receipt['hash']!=core.digest({'action':values['action'],'values':values['values']}):raise core.Conflict('Saved request does not match this draft')
        return {'state':retained_outcome(root,receipt,values['operation_id']),'result':receipt.get('result'),'operation_id':values['operation_id'],'action':values['action'],'binding_id':store.content.binding_id}
    if tool=='content.simple.publication_status':
        core.exact(values,'attempt_id')
        root=store.content.home/'webui-state/content/simple-workflow'
        if not root.exists():raise core.Conflict('Publication request not found')
        workflow=Workflow(root,adapter=adapter,allow_mock=False)
        if dedicated_job(store,values['attempt_id']):return dedicated_publisher(workflow).status(values['attempt_id'])
        from api.content_owner_publish import OwnerPublication
        return OwnerPublication(workflow).status(values['attempt_id'])
    if tool=='content.simple.publication_connection_status':
        core.exact(values,'connection_id')
        from api.content_publish_connection import Connection
        root=store.content.home/'webui-state/content/simple-workflow'
        if not root.exists():raise core.Conflict('Connection check not found')
        return Connection(Workflow(root,adapter=adapter,allow_mock=False)).status(values['connection_id'])
    if tool=='content.simple.draft_status':
        core.exact(values,'draft_id')
        from api.content_publish_draft_api import DraftAPI
        root=store.content.home/'webui-state/content/simple-workflow'
        return DraftAPI(Workflow(root,adapter=adapter,allow_mock=False)).read(values['draft_id'])
    if capability!='approve':raise PermissionError('Owner action required')
    if tool in {'content.simple.publication_finish','content.simple.publication_resume','content.simple.publish'}:
        raise core.Unavailable('Legacy publication and replay are disabled. Historical attempts are preserved.')
    if tool=='content.simple.publication_begin':
        from api.content_publish_execution import permission
        if permission(store.content.home,store.content.binding_id) is None:
            raise core.Unavailable('Live publication is disabled. Connection approval is not post approval.')
    if tool=='content.simple.publication_reconcile' and not dedicated_job(store,values.get('attempt_id')):
        raise core.Unavailable('Legacy browser reconciliation is disabled; retain and inspect the original result.')
    root=store.content.home/'webui-state/content/simple-workflow'
    if not root.resolve().is_relative_to(store.content.home.resolve()):raise core.Unavailable('Content workspace is outside the current profile')
    from api.pa_planner_passive_cache import _safe_path
    _safe_path(root/'receipts.json')
    generator=None
    def image_preflight():
        caps=image_capability()
        if not caps['available']:raise core.Unavailable(caps['reason'])
        return CodexImage(root/'image-jobs',caps['account_binding'])
    # Let the existing Content authority create/check its private parent first;
    # a nested workflow directory must not create a permissive parent on a new
    # profile. Reads above never initialize Content state.
    with store.content._lock(True):pass
    workflow=Workflow(root,adapter=adapter,image_generator=generator,allow_mock=False)
    if tool=='content.simple.draft_prepare':
        from api.content_publish_draft_api import DraftAPI
        return DraftAPI(workflow).start(operation_id,values)
    if tool=='content.simple.draft_reconcile':
        core.exact(values,'draft_id')
        from api.content_publish_draft_api import DraftAPI
        return DraftAPI(workflow).reconcile(values['draft_id'])
    if tool=='content.simple.publication_begin':return dedicated_publisher(workflow).begin(operation_id,values)
    if tool=='content.simple.publication_reconcile':
        core.exact(values,'attempt_id')
        return dedicated_publisher(workflow).reconcile(values['attempt_id'])
    if tool=='content.simple.publication_connection':
        from api.content_publish_connection import Connection
        return Connection(workflow).check(operation_id,values)
    if tool=='content.simple.accept_recover':return workflow.recover_accept(values)
    if tool=='content.simple.preview':workflow.image_preflight=image_preflight
    if tool in {'content.simple.preview','content.simple.accept'}:
        return workflow.execute(tool.rsplit('.',1)[1],{'operation_id':operation_id,'values':values})
    if tool.startswith('content.simple.publication_') and tool.rsplit('_',1)[-1] in {'begin','finish','resume','cancel','reconcile','archive','restore'}:
        from api.content_owner_publish import OwnerPublication
        flow=OwnerPublication(workflow)
        action=tool.rsplit('_',1)[-1]
        if action=='restore':return flow.restore_queue(operation_id,values)
        if action=='archive':return flow.archive_queue(operation_id,values)
        if action=='begin':return flow.begin(operation_id,values)
        if action=='resume':
            core.exact(values,'attempt_id confirmed personal_login_confirmed')
            return flow.resume(values['attempt_id'],operation_id,{k:values[k] for k in ['confirmed','personal_login_confirmed']})
        if action=='finish':
            core.exact(values,'attempt_id personal_login_confirmed confirmed')
            return flow.finish(values['attempt_id'],{k:values[k] for k in ['personal_login_confirmed','confirmed']})
        core.exact(values,'attempt_id')
        return flow.cancel(values['attempt_id']) if action=='cancel' else flow.reconcile(values['attempt_id'])
    publication=Publication(workflow)  # no unqualified live destination adapter
    if tool=='content.simple.selection_save':return publication.save_target(values)
    if tool=='content.simple.publication_review':return publication.review(values)
    if tool=='content.simple.publish':
        core.exact(values,'selection review_hash confirmed')
        return publication.publish({'operation_id':operation_id,'values':values['selection'],'review_hash':values['review_hash'],'confirmed':values['confirmed']})
    raise ValueError('Unsupported simple Content action')


def _workflow_idle(root):
    """True when no Content operation holds the workflow lock (nothing can be starting or running)."""
    import fcntl,os
    from pathlib import Path
    root=Path(root)
    if (root/'active-operation.json').exists():return False
    path=root/'workflow.lock'
    if not path.exists():return True
    try:fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    except OSError:return False
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return False
        fcntl.flock(fd,fcntl.LOCK_UN);return True
    finally:os.close(fd)
