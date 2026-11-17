"""Simple owner Content actions on the existing authenticated typed adapter."""
from pathlib import Path
from api import content_poc as core

def retained_preview(store,row,entries):
    """Read-only reuse of pixels only when their source/graphic/scene is unchanged."""
    if row is None:return None
    candidates=[]
    for operation,receipt in entries.items():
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
        candidates.append((version,view))
    return max(candidates,key=lambda item:item[0])[1] if candidates else None

def dispatch(store,tool,values,operation_id,capability):
    from api.content_artifacts import Adapter
    from api.content_image import capability as image_capability,CodexImage
    from api.content_simple_engine import Workflow
    from api.content_publication import Publication
    adapter=Adapter(store.content,capability=capability)
    if tool=='content.simple.seed':
        core.exact(values,'')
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
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(receipts_path)
        if row and receipts_path.exists():
            import json,os,stat
            info=receipts_path.lstat()
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o600 or info.st_uid!=os.getuid() or info.st_size>128*1024*1024:raise core.Unavailable('Saved preview unavailable; your draft is kept')
            entries=json.loads(receipts_path.read_text())
            saved_preview=retained_preview(store,row,entries)
        return {'headline':row['text']['headline'] if row else '',
                'context':brief['context'] if brief else row['text']['body'] if row else '',
                'style':brief['style'] if brief else 'Bones workshop','mood':brief['mood'] if brief else '',
                'copy':row['text']['body'] if brief else '',
                'saved_preview':saved_preview,'selection':selected,'binding_id':store.content.binding_id}
    if tool=='content.simple.capabilities':
        core.exact(values,'')
        result=image_capability()
        return {'workflow_version':2,'generation':{k:result.get(k) for k in ['available','reason']},
                'publication':{'external_publication_enabled':False,'owner_guided':True,'destinations':Publication.catalog()},'binding_id':store.content.binding_id}
    if tool=='content.simple.outcome':
        # Read a retained result without resubmitting work or initializing state.
        import json,os,stat
        path=store.content.home/'webui-state/content/simple-workflow/receipts.json'
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(path)
        core.exact(values,'operation_id action values')
        if values['action'] not in {'preview','accept'}:raise ValueError('Unknown saved action')
        if not path.exists():return {'state':'unknown','binding_id':store.content.binding_id}
        before=path.lstat()
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode)!=0o600 or before.st_uid!=os.getuid() or before.st_size>128*1024*1024:raise core.Unavailable('Saved result needs review')
        if not isinstance(values['operation_id'],str) or len(values['operation_id'])>200:raise ValueError('Invalid saved request')
        rows=json.loads(path.read_text());after=path.lstat()
        if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino):raise core.Unavailable('Saved result changed; try again')
        receipt=rows.get(values['operation_id'])
        if receipt is None:return {'state':'unknown','binding_id':store.content.binding_id}
        if receipt['hash']!=core.digest({'action':values['action'],'values':values['values']}):raise core.Conflict('Saved request does not match this draft')
        return {'state':'complete' if receipt.get('result') else 'pending','result':receipt.get('result'),'binding_id':store.content.binding_id}
    if tool=='content.simple.publication_status':
        core.exact(values,'attempt_id')
        root=store.content.home/'webui-state/content/simple-workflow'
        if not root.exists():raise core.Conflict('Publication request not found')
        from api.content_owner_publish import OwnerPublication
        return OwnerPublication(Workflow(root,adapter=adapter,allow_mock=False)).status(values['attempt_id'])
    if capability!='approve':raise PermissionError('Owner action required')
    root=store.content.home/'webui-state/content/simple-workflow'
    if not root.resolve().is_relative_to(store.content.home.resolve()):raise core.Unavailable('Content workspace is outside the current profile')
    from api.pa_planner_passive_cache import _safe_path
    _safe_path(root/'receipts.json')
    generator=None
    if tool=='content.simple.preview':
        caps=image_capability()
        if not caps['available']:raise core.Unavailable(caps['reason'])
        generator=CodexImage(root/'image-jobs',caps['account_binding'])
    # Let the existing Content authority create/check its private parent first;
    # a nested workflow directory must not create a permissive parent on a new
    # profile. Reads above never initialize Content state.
    with store.content._lock(True):pass
    workflow=Workflow(root,adapter=adapter,image_generator=generator,allow_mock=False)
    if tool=='content.simple.accept_recover':return workflow.recover_accept(values)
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
