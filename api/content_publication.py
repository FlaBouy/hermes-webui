"""Destination-neutral publication boundary on the existing artifact job store.

No real external adapter is configured by this candidate. A live adapter must
be separately qualified; native scheduling avoids a competing scheduler.
"""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from api import content_poc as core


def owner_reported_publications(root):
    """Read local owner statements separately from immutable provider attempts."""
    import json,os,stat
    from pathlib import Path
    path=Path(root)/'owner-reported-publications.json'
    if not path.exists():return []
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid!=os.getuid() or info.st_size>65536:
        raise core.Unavailable('Owner-reported publication history needs review; nothing was started')
    reports=json.loads(path.read_text()).get('reports')
    if not isinstance(reports,list):raise core.Unavailable('Owner-reported publication history needs review')
    for row in reports:
        if (not isinstance(row,dict) or row.get('state')!='owner_reported' or row.get('external_verified') is not False
                or not all(isinstance(row.get(k),str) and row[k] for k in ('record_id','accepted_job_id','graphic_sha256','source_reference'))
                or not isinstance(row.get('record_version'),int)):
            raise core.Unavailable('Owner-reported publication history needs review')
    return reports

def owner_reported_plan(root,plan):
    selection=plan['selection']
    return next((r for r in owner_reported_publications(root)
                 if r['record_id']==plan['record_id'] and r['record_version']==plan['record_version']
                 and r['graphic_sha256']==plan['graphic_sha256']
                 and all(r.get(k)==selection.get(k) for k in ('account_id','group_url','category_id'))),None)

def explicit_upload_block(response):
    """Blocked means stopped before Post in the browser protocol, never a timeout.

    Older responses predate post_clicked; retain their explicit blocked observation
    only when the attachment and all publication fields are empty. Contradictory
    or incomplete outcomes remain unknown. This is not remote draft verification.
    """
    return (isinstance(response,dict) and response.get('state')=='blocked'
            and response.get('graphic_verified') is False
            and response.get('post_clicked',False) is False
            and all(response.get(k)=='' for k in ('headline','copy','post_url')))

class Publication:
    DESTINATIONS = {'ai-workshop-bones':'AI Workshop · Bones blog', 'facebook':'Facebook', 'linkedin':'LinkedIn'}

    TARGET = {'destination':'ai-workshop-bones','account_id':'rick-messer-2585','group_url':'https://www.skool.com/aiworkshop','category_id':'764297d31a00409c81f15e313739124d'}

    @classmethod
    def catalog(cls):
        return [{'id':identity,'label':label,'available':False,'schedule':False,
                 'accounts':[{'id':cls.TARGET['account_id'],'label':'Rick Messer','verified':False,'inspected':True,'machine':'ThunderDome'}] if identity=='ai-workshop-bones' else [],
                 'groups':[{'url':cls.TARGET['group_url'],'label':'AI Workshop'}] if identity=='ai-workshop-bones' else [],
                 'categories':[{'id':cls.TARGET['category_id'],'label':'Local AI/Setup 🤖'}] if identity=='ai-workshop-bones' else [],
                 'owner_approval_required':True,'owner_password_login_required':True,
                 'reason':'Posting from Content is not connected yet.' if identity=='ai-workshop-bones' else 'Not connected yet.'}
                for identity,label in cls.DESTINATIONS.items()]

    @classmethod
    def validate_target(cls,selection):
        core.exact(selection,'destination account_id group_url category_id')
        if selection!=cls.TARGET:raise ValueError('Choose the inspected AI Workshop account and Local AI/Setup category')
        return dict(selection)

    def target(self,record_id,version):
        matches=[r for r in self.store.library()['objects'] if r['kind']=='publication_selection' and r.get('record_id')==record_id and r.get('record_version')==version]
        return dict(matches[-1]['selection']) if matches else dict(self.TARGET)

    def save_target(self,values):
        core.exact(values,'id version selection')
        selection=self.validate_target(values['selection'])
        row=self.store.read(values['id'])['record']
        if row['version']!=values['version']:raise core.Conflict('Content changed; select the destination for its current preview')
        # Immutable metadata is tied to this exact content revision. It does
        # not rewrite text, graphics, Content approvals or export jobs.
        self.store.initialize()
        value={'record_id':row['id'],'record_version':row['version'],
               'content_hash':core.digest({k:v for k,v in row.items() if k!='source_status'}),'selection':selection,
               'inspection_basis':'Owner-confirmed TD browser inspection; not a production posting connection'}
        with self.store.db() as db,db:obj=self.store._put(db,'publication_selection',value)
        return {'selection':selection,'selection_id':obj['id'],'id':row['id'],'version':row['version'],'external_write':False,'binding_id':self.workflow.content.binding_id}

    def __init__(self, workflow, adapters=None, owner_gate=None):
        self.owner_gate=owner_gate
        self.workflow=workflow
        self.store=workflow.store
        # Never derive provider authority or account routing from browser values.
        self.adapters=dict(adapters or {})

    def capabilities(self):
        result=[]
        for identity,label in self.DESTINATIONS.items():
            adapter=self.adapters.get(identity)
            if adapter is None:
                result.append({'id':identity,'label':label,'available':False,'accounts':[],
                               'schedule':False,'reason':'AI Workshop posting is not connected yet.' if identity=='ai-workshop-bones' else 'Not connected yet.'})
            else:
                capability=adapter.capabilities()
                result.append({'id':identity,'label':label,**capability})
        return {'destinations':result,'external_publication_enabled':bool(self.adapters)}

    def review(self, values):
        core.exact(values,'job_id destination account_id timing when timezone'+(' group_url category_id' if 'group_url' in values or 'category_id' in values else ''))
        if values['destination'] not in self.DESTINATIONS:raise ValueError('Unknown destination')
        if values['timing'] not in {'now','schedule'}:raise ValueError('Choose Post now or Schedule')
        if values['timezone']!='America/Chicago':raise ValueError('Use the reviewed Chicago time zone')
        if values['timing']=='now' and values['when'] is not None:raise ValueError('Post now must not contain a schedule')
        selection=dict(values)
        if 'group_url' in selection:self.validate_target({k:selection[k] for k in self.TARGET})
        if values['timing']=='schedule':
            try:when=datetime.fromisoformat(values['when'])
            except (TypeError,ValueError):raise ValueError('Choose a valid future time')
            if when.tzinfo is None:
                zone=ZoneInfo('America/Chicago')
                if when.replace(tzinfo=zone,fold=0).utcoffset()!=when.replace(tzinfo=zone,fold=1).utcoffset():
                    raise ValueError('This clock time changes with daylight saving. Choose another time.')
                when=when.replace(tzinfo=zone)
                if when.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)!=datetime.fromisoformat(values['when']):
                    raise ValueError('This clock time does not exist. Choose another time.')
            if when<=datetime.now(timezone.utc):raise ValueError('Choose a future time')
            selection['when']=when.astimezone(timezone.utc).isoformat()
        job=self.store.job(values['job_id'])
        if job.get('kind')=='publication' or job.get('state')!='complete' or job.get('request',{}).get('format')!='png':
            raise core.Conflict('Accept the current graphic and copy before publishing')
        request=job['request'];row=self.store.read(request['id'])['record']
        if row['version']!=request['version']:raise core.Conflict('The post changed. Review and accept it again.')
        with self.workflow.content._lock():
            db=self.workflow.content._read()
            try:self.workflow.content._approved(db,row,'local-export',request['approval_id'])
            finally:db.close()
        self.store.artifact(values['job_id'])  # validates retained bytes/hash
        plan={'selection':selection,'record_id':row['id'],'record_version':row['version'],
              'graphic_sha256':job['sha256'],'headline':row['text']['headline'],'copy':row['text']['body']}
        return {'plan':plan,'review_hash':core.digest(plan)}

    def publish(self, packet):
        core.exact(packet,'operation_id values review_hash confirmed')
        operation=packet['operation_id']
        import uuid
        if str(uuid.UUID(operation))!=operation:raise ValueError('Invalid operation')
        if packet['confirmed'] is not True:raise ValueError('Review this destination and post before publishing')
        reviewed=self.review(packet['values'])
        if reviewed['review_hash']!=packet['review_hash']:raise core.Conflict('Post or destination changed; review again')
        selection=reviewed['plan']['selection'];adapter=self.adapters.get(selection['destination'])
        # Unconfigured publication has NO external action, intent or fake queue.
        if adapter is None:raise core.Unavailable('AI Workshop posting is not connected yet.' if selection['destination']=='ai-workshop-bones' else 'This destination is not connected yet.')
        # Per-post owner approval and personal provider-password login must
        # be verified by a separately qualified, trusted ceremony. Existing
        # cookies, inspection, UI flags and confirmed=True are insufficient.
        if self.owner_gate is None or not self.owner_gate.verified_for(operation,reviewed['review_hash'],self.workflow.content.binding_id):
            raise core.Unavailable('Each publication needs your approval and you signing in yourself first.')
        capability=adapter.capabilities()
        accounts={a['id']:a for a in capability.get('accounts',[]) if a.get('verified') is True}
        if not capability.get('available') or selection['account_id'] not in accounts:raise core.Unavailable('Verify the selected publishing account first.')
        if selection['timing']=='schedule' and not capability.get('schedule'):raise core.Unavailable('Scheduling is not available for this destination.')
        digest=core.digest(packet)
        with self.workflow.operation_lock():
            with self.store.db() as db:
                prior=db.execute('SELECT payload FROM jobs WHERE id=?',(operation,)).fetchone()
            if prior:
                prior=__import__('json').loads(prior[0])
                if prior.get('publication_hash')!=digest:raise core.Conflict('Operation already belongs to another post')
                # Includes unknown and intent states: never blindly resubmit.
                return prior
            retained={'id':operation,'kind':'publication','state':'intent','publication_hash':digest,
                      'plan':reviewed['plan'],'created_at':core.stamp(),'external_write':False}
            with self.store.db() as db,db:db.execute('INSERT INTO jobs VALUES(?,?,NULL)',(operation,core.canonical(retained).decode()))
            try:
                raw,_=self.store.artifact(selection['job_id'])
                # Adapter owns actual transport; exact operation is its idempotency key.
                response=adapter.submit(reviewed['plan'],raw,idempotency_key=operation)
                if explicit_upload_block(response):
                    retained.update(state='blocked',external_write=False,result=response,
                                    error=str(response.get('reason') or 'Upload failed. Publish manually; this attempt will not retry.')[:500])
                    retained['finished_at']=core.stamp()
                    with self.store.db() as db,db:db.execute('UPDATE jobs SET payload=? WHERE id=?',(core.canonical(retained).decode(),operation))
                    return retained
                verified=adapter.verify(response,reviewed['plan'])
                if not verified.get('verified') or verified.get('account_id')!=selection['account_id']:
                    raise RuntimeError('Destination did not confirm this exact account/post')
                expected='scheduled' if selection['timing']=='schedule' else 'published'
                if verified.get('state')!=expected:raise RuntimeError('Destination returned an unconfirmed outcome')
                if expected=='published':
                    url=urlsplit(verified.get('post_url',''))
                    if url.scheme!='https' or not url.hostname or url.username or url.password:raise RuntimeError('Final post link is unverified')
                elif not verified.get('schedule_id') or verified.get('scheduled_for')!=selection['when']:
                    raise RuntimeError('Destination schedule is unverified')
                retained.update(state=expected,external_write=True,result=verified)
            except Exception:
                retained.update(state='unknown',external_write=None,error='Could not confirm publication. Do not retry until the destination is checked.')
            retained['finished_at']=core.stamp()
            with self.store.db() as db,db:db.execute('UPDATE jobs SET payload=? WHERE id=?',(core.canonical(retained).decode(),operation))
            return retained
