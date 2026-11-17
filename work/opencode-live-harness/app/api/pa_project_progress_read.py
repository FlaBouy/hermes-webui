"""Existing saved projects + selected Planner link/status fields, SELECT-only.

No project migration, Planner constructor, history/private notes or percentages.
"""
from contextlib import closing
from datetime import datetime,timezone
import json
import sqlite3
from .pa_projects_passive_cache import read_projects_cache
from .pa_project_progress_projection import project_coverage
from .pa_passive_composition import cached_adapter

def read_progress(config):
    cache=read_projects_cache(config.state_root/'projects.json',state_root=config.state_root,profile_id=config.profile,qualified=True)
    if not cache.get('collection_success'):return cache
    path=config.state_root/'office-planner/tasks.sqlite'
    if not path.is_file() or any(p.is_symlink() for p in (path,*path.parents)) or path.stat().st_size>16*1024*1024:
        return dict(cache,complete=False,gaps=['planner_project_links_unavailable'])
    with path.open('rb') as f:header=f.read(20)
    if header[18:20]!=b'\x01\x01':return dict(cache,complete=False,gaps=['planner_wal_or_unknown_rejected'])
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            records=db.execute("SELECT id,json_extract(payload,'$.status'),json_extract(payload,'$.review_project_id'),json_extract(payload,'$.title') FROM tasks WHERE json_valid(payload) LIMIT 201").fetchall()
            db.rollback()
        if len(records)>200:return dict(cache,complete=False,gaps=['planner_project_row_limit'])
        projects=[{'profile':config.profile,'project_id':r['project_id'],'name':r['project_name']} for r in cache['rows']]
        tasks=[{'id':str(i),'status':s,'review_project_id':p,'title':t} for i,s,p,t in records]
        result=project_coverage(projects,tasks,profile=config.profile,observed_at=datetime.now(timezone.utc).isoformat(),qualified=True)
        result['complete']=False # saved registry != qualified project progress
        result['gaps']=sorted(set(result['gaps']+['project_progress_and_accepted_milestones_unqualified']))
        return result
    except (sqlite3.Error,ValueError,KeyError,TypeError):return dict(cache,complete=False,gaps=['planner_project_links_unavailable'])

def progress_adapter(config):
    return cached_adapter(config.profile,'projects_gui','projects-linked-task-evidence-v2',read_progress(config))
