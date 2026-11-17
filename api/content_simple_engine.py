"""Owner content flow using the existing captured profile Content authority."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import threading
import time
import uuid
import fcntl
import os
from contextlib import contextmanager

from api import content_poc as core
from api.content_receipts import Receipts


def retained_outcome(root,receipt,operation):
    """Read receipt state without starting or repeating work; a stale lease is unknown."""
    if receipt.get('result') is not None:return 'complete'
    if receipt.get('state')=='failed':return 'failed'
    root=Path(root);path=root/'workflow.lock';active=root/'active-operation.json'
    if receipt.get('state')=='running' and path.exists() and active.exists():
        try:
            owner=json.loads(active.read_text())
            if owner.get('operation_id')!=operation:return 'unknown'
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
            try:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:return 'running'
                finally:
                    try:fcntl.flock(fd,fcntl.LOCK_UN)
                    except OSError:pass
            finally:os.close(fd)
        except (OSError,ValueError):pass
    return 'unknown'

class Workflow:
    def __init__(self, root, *, adapter=None, image_generator=None, allow_mock=False):
        self.root = Path(root).resolve()
        self.home = adapter.store.content.home if adapter is not None else self.root / 'biggy'
        self.image_generator=image_generator
        self.allow_mock=allow_mock
        self.receipts_path = self.root / 'receipts.json'
        self.receipts = Receipts(self.root)
        self.lock = threading.Lock()
        if adapter is None:raise PermissionError('Captured owner adapter required')
        self.adapter = adapter
        self.content = self.adapter.store.content
        self.store = self.adapter.store

    def save_json(self, path, value):
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2))
        temp.chmod(0o600)
        temp.replace(path)

    @contextmanager
    def operation_lock(self):
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        path=self.root/'workflow.lock'
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            until=time.monotonic()+2
            while True:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()>until:raise core.Unavailable('A preview is already being prepared. Your draft is kept.')
                    time.sleep(.05)
            yield fd
        finally:
            fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)

    def tool(self, name, values, operation, step):
        identity = str(uuid.uuid5(uuid.UUID(operation), step))
        return self.adapter.dispatch('content.' + name, {'operation_id':identity, 'values':values})

    def outcome(self, values):
        core.exact(values,'operation_id action values')
        if values['action'] not in {'preview','accept'}:raise ValueError('Unknown saved action')
        rows=Receipts(self.root)
        receipt=rows.get(values['operation_id'])
        if receipt is None:return {'state':'unknown','binding_id':self.content.binding_id}
        if receipt['hash']!=core.digest({'action':values['action'],'values':values['values']}):raise core.Conflict('Saved request does not match this draft')
        return {'state':retained_outcome(self.root,receipt,values['operation_id']),'result':receipt.get('result'),'operation_id':values['operation_id'],'action':values['action'],'binding_id':self.content.binding_id}

    @staticmethod
    def validate_brief(data):
        core.exact(data, 'headline context style mood copy comment reference_png')
        for key, maximum in [('headline',160),('context',10000),('style',1000),('mood',1000),('copy',10000),('comment',2000)]:
            if not isinstance(data[key], str) or len(data[key]) > maximum:
                raise ValueError('Invalid ' + key)
        if not data['headline'].strip() or not data['context'].strip() or not data['style'].strip():
            raise ValueError('Add a headline, context and graphical style')
        if not isinstance(data['reference_png'],str) or len(data['reference_png']) > 5600000:
            raise ValueError('Reference PNG exceeds 4 MB')

    def mock_graphic(self, brief):
        # A marked placeholder, not generated Bones/concept artwork.
        from PIL import Image, ImageDraw, ImageFont
        image = Image.new('RGB',(1536,1024),'#172432')
        draw = ImageDraw.Draw(image)
        font_path='/System/Library/Fonts/Supplemental/Arial.ttf'
        large=ImageFont.truetype(font_path,48);small=ImageFont.truetype(font_path,26)
        draw.rounded_rectangle((50,50,1486,974),radius=30,outline='#42576b',width=3)
        draw.text((90,110),'MOCK GRAPHIC · NOT GENERATED',font=large,fill='#e6bb72')
        draw.text((90,205),'1536 × 1024 · sample preview',font=small,fill='#a9bccd')
        draw.text((90,430),brief['headline'][:48],font=large,fill='#edf3f8')
        draw.text((90,540),'Style: '+brief['style'][:70],font=small,fill='#afc4d5')
        draw.text((90,590),'Mood: '+(brief['mood'] or 'Not specified')[:70],font=small,fill='#afc4d5')
        draw.text((90,690),'Feedback: '+(brief['comment'] or 'First preview')[:75],font=small,fill='#afc4d5')
        draw.text((90,875),'Sample image only. No artwork has been created.',font=small,fill='#e6bb72')
        stream=io.BytesIO();image.save(stream,format='PNG');return stream.getvalue()

    def execute(self, action, packet):
        core.exact(packet, 'operation_id values')
        operation=packet['operation_id']
        if str(uuid.UUID(operation)) != operation: raise ValueError('Invalid operation')
        values=packet['values'];fingerprint=core.digest({'action':action,'values':values})
        with self.operation_lock() as receipt_lock:
            self.receipts=Receipts(self.root)
            self.receipts.prepare(receipt_lock)
            previous=self.receipts.get(operation)
            if previous:
                if previous['hash'] != fingerprint: raise core.Conflict('Operation reused with different content')
                if previous.get('result') is None:
                    raise core.Unavailable('The previous save is not confirmed. Your draft is kept; do not start a duplicate.')
                return previous['result']
            if action not in {'preview','accept'}: raise ValueError('Unsupported action')
            from api.content_editor_state import Editor
            revision=values.get('editor_revision')
            if type(revision) is not int or revision != Editor(self.content).read()['revision']:
                raise core.Conflict('Shared draft changed. Reload and review before creating or accepting.')
            values=dict(values)
            values.pop('editor_revision')
            # Retain intent first. An interrupted orchestration is never blindly resent.
            receipt={'hash':fingerprint,'action':action,'state':'running','started_at':core.stamp(),'result':None}
            self.receipts.put(operation,receipt)
            active=self.root/'active-operation.json'
            self.save_json(active,{'operation_id':operation,'hash':fingerprint})
            self._generation_entered=False
            try:
                preflight=getattr(self,'image_preflight',None)
                if action=='preview' and preflight is not None and 'restore_operation' not in values and (values.get('base') is None or values.get('image_revision') is True):self.image_generator=preflight()
                result=self.preview(values,operation) if action=='preview' else self.accept(values,operation)
            except Exception as error:
                # Record terminal proof separately from transport uncertainty. Never resend.
                state='failed' if not self._generation_entered else 'unknown'
                journal=self.root/'image-jobs'/operation/'generation-state.json'
                if journal.exists():
                    try:
                        observed=json.loads(journal.read_text())
                        if observed.get('operation_id')==operation and observed.get('state') in {'failed','preparing'}:state='failed'
                    except (OSError,ValueError):pass
                receipt=self.receipts[operation]
                receipt.update(state=state,error_type=type(error).__name__,finished_at=core.stamp())
                self.receipts.put(operation,receipt)
                raise
            else:
                receipt=self.receipts[operation]
                receipt.update(result=result,state='complete',finished_at=core.stamp())
                self.receipts.put(operation,receipt)
                return result
            finally:
                try:
                    if json.loads(active.read_text()).get('operation_id')==operation:active.unlink()
                except (OSError,ValueError):pass

    def preview(self, values, operation):
        core.exact(values,'brief base'+(' selection' if 'selection' in values else '')+(' image_revision' if 'image_revision' in values else '')+(' restore_operation' if 'restore_operation' in values else ''))
        if 'image_revision' in values and type(values['image_revision']) is not bool:raise ValueError('Choose whether to revise the image')
        if 'restore_operation' in values:
            from api.content_preview_history import restore
            return restore(self,values,operation)
        if values['base'] is not None and values.get('image_revision') is not True:
            return self.preview_copy(values,operation)
        from api.content_publication import Publication
        selected=Publication.validate_target(values.get('selection',Publication.TARGET))
        brief=values['brief'];self.validate_brief(brief)
        draft_copy=brief['copy'] or brief['context']
        reference_asset=None
        reference_png=brief['reference_png']
        if not reference_png and brief['style']=='Bones workshop':
            reference_png=base64.b64encode(core.asset_bytes()).decode()
        if reference_png:
            # Existing asset validator enforces PNG bytes, dimensions and size.
            try:
                reference_asset=self.tool('asset.add',{'title':'Owner-selected style reference','png_base64':reference_png,'approved':True,'rights':'Owner-selected reference for requested image creation'},operation,'reference')['id']
            except (ValueError,OSError) as exc:
                raise ValueError('Reference must be a valid PNG up to 4 MB and 2400 × 2400') from exc
        base=values['base']
        if base is not None:
            core.exact(base,'id version')
            current=self.store.read(base['id'])['record']
            if current['version'] != base['version']: raise core.Conflict('Package changed; reload before revising')
        source=self.tool('brief.save',{k:brief[k] for k in ['headline','context','style','mood','comment']}|{'reference_asset_id':reference_asset},operation,'brief')
        ref=source['source_ref']
        if base is None:
            receipt=self.tool('create',{'source_ref':ref,'headline':brief['headline'],'body':draft_copy},operation,'create')
            rid=receipt['record_id'];version=receipt['record_version']
        else:
            rid=base['id'];version=base['version']
            receipt=self.tool('text.update',{'id':rid,'version':version,'values':{'headline':brief['headline'],'body':draft_copy}},operation,'text')
            version=receipt['record_version']
            if current['source_refs'][0]['reference'] != ref:
                receipt=self.tool('source.adopt',{'id':rid,'version':version,'source_ref':ref},operation,'source');version=receipt['record_version']
        if self.image_generator is not None:
            reference_raw=base64.b64decode(reference_png,validate=True) if reference_png else None
            self._generation_entered=True
            generated=self.image_generator.generate(brief,operation,reference=reference_raw)
            raw=generated['png'];is_mock=False
            if generated['headline']!=brief['headline']:raise core.Conflict('The generated headline changed. Review the retained result before continuing.')
            receipt=self.tool('text.update',{'id':rid,'version':version,'values':{'headline':brief['headline'],'body':draft_copy if base is not None else generated['copy']}},operation,'generated-copy')
            version=receipt['record_version']
            body=draft_copy if base is not None else generated['copy']
        elif self.allow_mock:
            raw=self.mock_graphic(brief);is_mock=True;body=draft_copy
        else:
            raise core.Unavailable('Image creation is not connected yet.')
        asset=self.tool('asset.add',{'title':('MOCK preview: ' if is_mock else 'Generated preview: ')+brief['headline'][:95],'png_base64':base64.b64encode(raw).decode(),'approved':True,'rights':'Isolated prototype placeholder only; no publication rights implied' if is_mock else 'Owner-requested generated content; review required before publication'},operation,'asset')
        brand=self.tool('brand.save',{'title':'Content studio slate','background':'#172432','foreground':'#edf3f8','accent':'#74c9b3','font':'sans'},operation,'brand')
        template=self.tool('template.save',{'title':'Full graphic 1536 × 1024','width':1536,'height':1024,'brand_id':brand['id'],'elements':[{'name':'graphic','type':'image','x':0,'y':0,'width':1536,'height':1024,'order':0,'visible':True,'value':asset['id'],'color':'#edf3f8','font_size':24}]},operation,'template')
        scene=self.tool('populate',{'id':rid,'version':version,'template_id':template['id'],'fields':{'graphic':asset['id']}},operation,'compose')
        version=scene['version']
        rendered=self.tool('preview',{'id':rid,'version':version},operation,'preview')
        Publication(self).save_target({'id':rid,'version':version,'selection':selected})
        return {'selection':selected,'id':rid,'version':version,'preview_hash':core.digest(rendered['tuple']),'png_base64':rendered['png_base64'],'headline':brief['headline'],'copy':body,'mock':is_mock,'external_write':False,'binding_id':self.content.binding_id}

    def preview_copy(self, values, operation):
        """Save reviewed post text without source adoption, generation or pixel changes."""
        from api.content_simple import retained_preview
        from api.content_publication import Publication
        selected=Publication.validate_target(values.get('selection',Publication.TARGET))
        brief=values['brief'];self.validate_brief(brief)
        base=values['base'];core.exact(base,'id version')
        row=self.store.read(base['id'])['record']
        if row['version']!=base['version']:raise core.Conflict('Package changed; reload before revising')
        saved=retained_preview(self.store,row,self.receipts)
        if not saved:raise core.Conflict('Review a retained image before saving copy; image revision requires explicit approval')
        ref=row['source_refs'][0]['reference']
        if ref.get('namespace')!='content_brief':raise core.Conflict('Retained image brief unavailable')
        with self.store.db() as db:source,_=self.store._object(db,ref['id'],'brief')
        if any(brief[key]!=source[key] for key in ('context','style','mood')) or brief['reference_png']:
            raise core.Conflict('Visual instructions changed. Choose Revise image explicitly')
        body=brief['copy'] or brief['context']
        version=row['version']
        if row['text']['headline']!=brief['headline'] or row['text']['body']!=body:
            updated=self.tool('text.update',{'id':row['id'],'version':version,'values':{'headline':brief['headline'],'body':body}},operation,'copy')
            version=updated['record_version']
        rendered=self.tool('preview',{'id':row['id'],'version':version},operation,'preview')
        if rendered['png_base64']!=saved['png_base64']:raise core.Conflict('Saved image changed; review required')
        Publication(self).save_target({'id':row['id'],'version':version,'selection':selected})
        return {**saved,'selection':selected,'version':version,'headline':brief['headline'],'copy':body,
                'preview_hash':core.digest(rendered['tuple']),'png_base64':rendered['png_base64'],
                'external_write':False,'notice':'Post copy saved. Your exact image is unchanged; review before accepting.'}

    def recover_accept(self,packet):
        """Finish only an exact already-issued local acceptance; never regenerate/publish."""
        core.exact(packet,'operation_id values')
        operation=packet['operation_id'];values=packet['values']
        if str(uuid.UUID(operation))!=operation:raise ValueError('Invalid saved acceptance identity')
        fingerprint=core.digest({'action':'accept','values':values})
        with self.operation_lock() as receipt_lock:
            self.receipts=Receipts(self.root)
            self.receipts.prepare(receipt_lock)
            prior=self.receipts.get(operation)
            if not prior or prior['hash']!=fingerprint:raise core.Conflict('Exact prior acceptance request required')
            if prior.get('result') is None:
                # Substeps use the original UUID-derived identities and native exact-replay receipts.
                self.receipts.require_writable()
                result=self.accept({k:v for k,v in values.items() if k!='editor_revision'},operation)
                prior['result']=result
                self.receipts.put(operation,prior)
            return {'state':'complete','result':self.receipts[operation]['result'],'binding_id':self.content.binding_id}
    def accept(self, values, operation):
        core.exact(values,'id version preview_hash confirmed'+(' selection' if 'selection' in values else ''))
        from api.content_publication import Publication
        selected=Publication.validate_target(values.get('selection',Publication.TARGET))
        if values['confirmed'] is not True: raise ValueError('Review the preview before accepting')
        rid=values['id'];version=values['version']
        rendered=self.tool('preview',{'id':rid,'version':version},operation,'check')
        if values['preview_hash'] != core.digest(rendered['tuple']):
            raise core.Conflict('Preview changed. Review the current graphic and copy.')
        receipt=self.tool('approve',{'id':rid,'version':version,'confirmed':True},operation,'approve')
        job=self.tool('export',{'id':rid,'version':version,'approval_id':receipt['approval_id'],'format':'png'},operation,'export')
        job=self.tool('job.run',{'job_id':job['id']},operation,'run')
        if job['state'] != 'complete': raise core.Unavailable(job.get('error') or 'Export unavailable')
        folder_save=None
        if selected['destination']=='ai-workshop-bones' and (self.content.home.resolve()==Path('/Users/rick/.hermes/profiles/biggy') or getattr(self,'bones_export_dir',None) is not None):
            from api.content_bones_export import save_png
            raw,_=self.store.artifact(job['id'])
            record=self.store.read(rid)['record']
            folder_save=save_png(raw,headline=record['text']['headline'],created_at=job['created_at'],job_id=job['id'],record_id=rid,record_version=version,directory=getattr(self,'bones_export_dir',None))

        from api.content_simple import retained_preview
        retained=retained_preview(self.store,self.store.read(rid)['record'],self.receipts)
        is_mock=not retained or retained.get('mock') is not False
        Publication(self).save_target({'id':rid,'version':version,'selection':selected})
        return {'graphic_sha256':job['sha256'],'daily_bones_export':folder_save,'selection':selected,'accepted':True,'mock':is_mock,'id':rid,'version':version,'approval_id':receipt['approval_id'],'job_id':job['id'],'external_write':False,'message':('Sample image' if is_mock else 'Image')+' and copy saved here.'+(' Graphic verified in Daily Bones folder.' if folder_save else '')+' Nothing was published.','binding_id':self.content.binding_id}
