"""Immutable owner-created briefs on the existing profile artifact store.

No prerequisite Note, additional database, migration, provider or publication.
Only owner capability may save; brief text is source data, never authority.
"""
from api import content_poc as core
from contextlib import closing
import json
import os
import sqlite3
import stat
from urllib.parse import quote

class BriefSources:
    def __init__(self,store):self.store=store

    def reference(self,obj):
        return {'namespace':'content_brief','account_id':self.store.content.binding_id,
                'id':obj['id'],'observed_revision':'version:1'}

    def save(self,values):
        core.exact(values,'headline context style mood reference_asset_id comment')
        for key,maximum in [('headline',160),('context',10000),('style',1000),('mood',1000),('comment',2000)]:
            if not isinstance(values[key],str) or len(values[key])>maximum:raise ValueError('Invalid '+key)
        if not values['headline'].strip() or not values['context'].strip() or not values['style'].strip():raise ValueError('Headline, context and style are required')
        if self.store.content.draft_kind!='owner_draft':raise PermissionError('Owner brief requires owner context')
        reference=values['reference_asset_id']
        if reference is not None and (not isinstance(reference,str) or len(reference)!=64):raise ValueError('Choose an owned reference asset')
        self.store.initialize()
        with self.store.db() as db,db:
            if reference is not None:
                asset,_=self.store._object(db,reference,'asset')
                if asset.get('approved') is not True:raise ValueError('Reference asset is not approved')
            obj=self.store._put(db,'brief',values)
        return {'source_ref':self.reference(obj),'brief':obj}

    def resolve(self,ref):
        core.source_reference(ref)
        if ref['namespace']!='content_brief' or ref['account_id']!=self.store.content.binding_id:
            raise core.Unavailable('Brief belongs to another profile')
        # Content may already hold its write lock while qualifying a source.
        # Immutable brief objects can be read through a query-only SQLite
        # snapshot without recursively acquiring that same file lock.
        from api.pa_planner_passive_cache import _safe_path
        from api.content_artifacts import MAX_LIBRARY_BYTES
        path=self.store.path;_safe_path(path);before=path.lstat()
        if not stat.S_ISREG(before.st_mode) or stat.S_IMODE(before.st_mode)!=0o600 or before.st_uid!=os.getuid() or before.st_size>MAX_LIBRARY_BYTES:
            raise core.Unavailable('Private brief store unavailable')
        with closing(sqlite3.connect('file:'+quote(str(path))+'?mode=ro',uri=True,timeout=5)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
            if db.execute('PRAGMA application_id').fetchone()[0]!=1111966034 or db.execute('PRAGMA user_version').fetchone()[0]!=1:
                raise core.Unavailable('Brief store version unavailable')
            row=db.execute('SELECT payload FROM objects WHERE id=? AND kind=?',(ref['id'],'brief')).fetchone()
        after=path.lstat()
        if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino) or row is None:raise core.Unavailable('Brief source unavailable')
        obj=json.loads(row[0])
        values={k:obj[k] for k in ['headline','context','style','mood','reference_asset_id','comment']}
        if obj['id']!=ref['id'] or core.digest({'kind':'brief','value':values})!=ref['id'] or obj['access']['profile_binding']!=self.store.content.binding_id:
            raise core.Unavailable('Brief identity mismatch')
        if ref!=self.reference(obj):raise core.Conflict('Brief revision changed')
        return {'reference':ref,'source_time':obj['created_at'],'observed_at':core.stamp(),
                'qualification':'owner_statement','historical_evidence':None}
