"""Read and restore exact retained full-image previews; no generation or publication."""
import base64
import hashlib
import json
import uuid
from api import content_poc as core


def retained(store, entries, record_id, operation):
    if not isinstance(operation,str) or str(uuid.UUID(operation))!=operation:raise ValueError('Exact preview operation required')
    receipt=entries.get(operation) or {};result=receipt.get('result') or {}
    if (receipt.get('action')!='preview' or receipt.get('state')!='complete' or result.get('id')!=record_id
            or result.get('binding_id')!=store.content.binding_id or result.get('mock') is not False):
        raise core.Conflict('Exact completed real preview required')
    version=result.get('version')
    if type(version) is not int:raise core.Conflict('Historical version unavailable')
    with store.content._lock():
        db=store.content._read()
        try:original=store.content._record(db,record_id,version)
        finally:db.close()
    if (result.get('preview_hash')!=core.digest(core.preview_tuple(original,'local-export'))
            or result.get('headline')!=original['text']['headline'] or result.get('copy')!=original['text']['body']):
        raise core.Conflict('Historical preview tuple or copy changed')
    with store.db() as db:
        found=db.execute('SELECT payload FROM scenes WHERE record_id=? AND version<=? ORDER BY version DESC LIMIT 1',(record_id,version)).fetchone()
    if not found:raise core.Conflict('Historical scene missing')
    scene=json.loads(found[0]);scene_hash=core.digest({k:v for k,v in scene.items() if k not in {'record_id','version'}})
    if original['composition'].get('scene_sha256')!=scene_hash:raise core.Conflict('Historical scene changed')
    elements=scene['elements']
    if len(elements)!=1 or elements[0]['type']!='image' or elements[0]['name']!='graphic' or not elements[0]['visible']:
        raise core.Conflict('Only retained full-image previews support exact restoration')
    raw=base64.b64decode(result['png_base64'],validate=True)
    if store._render(original,scene,'png')!=raw:raise core.Conflict('Historical pixels changed')
    with store.db() as db:asset,asset_raw=store._object(db,elements[0]['value'],'asset')
    image_sha=hashlib.sha256(asset_raw).hexdigest()
    if asset['sha256']!=image_sha:raise core.Conflict('Historical image asset changed')
    source_ref=original['source_refs'][0]['reference']
    if source_ref.get('namespace')!='content_brief':raise core.Conflict('Historical brief unavailable')
    with store.db() as db:brief,_=store._object(db,source_ref['id'],'brief')
    restored_brief={k:brief[k] for k in ('headline','context','style','mood')}
    restored_brief.update(copy=original['text']['body'],comment='',reference_png='')
    if brief['reference_asset_id']:
        with store.db() as db:_,reference_raw=store._object(db,brief['reference_asset_id'],'asset')
        restored_brief['reference_png']=base64.b64encode(reference_raw).decode()
    return dict(result,restored_brief=restored_brief,operation_id=operation,graphic_sha256=image_sha,preview_png_sha256=hashlib.sha256(raw).hexdigest()),original,scene


def restore(workflow, values, operation):
    base=values['base'];core.exact(base,'id version')
    if values.get('image_revision') is True:raise ValueError('Restore never generates an image')
    unresolved=workflow.receipts.unresolved(operation) if hasattr(workflow.receipts,'unresolved') else any(op!=operation and row.get('result') is None and row.get('state')!='failed' for op,row in workflow.receipts.items())
    if unresolved:
        raise core.Conflict('An unresolved request remains; check its exact result before restoring')
    current=workflow.store.read(base['id'])['record']
    if current['version']!=base['version']:raise core.Conflict('Package changed; reload history before restoring')
    saved,original,scene=retained(workflow.store,workflow.receipts,base['id'],values['restore_operation'])
    if current['graphic']!=original['graphic']:raise core.Conflict('Graphic controls changed; exact restoration unavailable')
    from api.content_publication import Publication
    selected=Publication.validate_target(values.get('selection',saved['selection']))
    # All validation precedes native CAS mutations. Each native substep retains its own receipt.
    version=current['version']
    if current['text']['headline']!=original['text']['headline'] or current['text']['body']!=original['text']['body']:
        result=workflow.tool('text.update',{'id':current['id'],'version':version,'values':{k:original['text'][k] for k in ('headline','body')}},operation,'restore-text')
        version=result['record_version']
    if current['source_refs'][0]['reference']!=original['source_refs'][0]['reference']:
        result=workflow.tool('source.adopt',{'id':current['id'],'version':version,'source_ref':original['source_refs'][0]['reference']},operation,'restore-source')
        version=result['record_version']
    result=workflow.tool('populate',{'id':current['id'],'version':version,'template_id':scene['template']['id'],'fields':{'graphic':scene['elements'][0]['value']}},operation,'restore-scene')
    version=result['version'];rendered=workflow.tool('preview',{'id':current['id'],'version':version},operation,'restore-preview')
    if rendered['png_base64']!=saved['png_base64']:raise core.Conflict('Restored pixels differ; acceptance remains blocked')
    Publication(workflow).save_target({'id':current['id'],'version':version,'selection':selected})
    return {**saved,'version':version,'selection':selected,'preview_hash':core.digest(rendered['tuple']),
            'restored_from_operation':values['restore_operation'],'restored_from_version':original['version'],
            'external_write':False,'accepted':False,'notice':'Selected historical image and copy restored as a new version. Review and Accept separately. Nothing was generated or published.'}
