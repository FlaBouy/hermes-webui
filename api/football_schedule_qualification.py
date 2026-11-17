"""Pure qualification of existing HAL and Workspace football read results.

No fetch, sync, calendar writes, credentials, model calls or owner annotations.
Both views derive from the same HAL collector; agreement is not independent proof.
"""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import re
from zoneinfo import ZoneInfo

ZONE=ZoneInfo('America/Chicago')
FIELDS=('day','kickoff','ha','venue','city','status')
HISTORY_FIELDS=('kickoff_utc','kickoff_status','game_date','broadcast','venue','city','home_away','schedule_status')
def differences(a,b):
    # HAL's next-summary can omit fields that its full schedule supplies. Missing
    # data is not contrary evidence. Explicit TBD remains contrary to a kickoff.
    return [f for f in FIELDS if a.get(f)!=b.get(f) and
        ((f=='kickoff' and a.get('kickoff_known') and b.get('kickoff_known')) or
         (f!='kickoff' and a.get(f) not in (None,'') and b.get(f) not in (None,'')))]
def clock(value):
    t=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if t.tzinfo is None:raise ValueError('unqualified timestamp')
    return t.astimezone(timezone.utc)
def norm(value):return re.sub(r'[^a-z0-9]+',' ',str(value or '').lower()).strip()
def status(value):
    s=str(value or '').upper().removeprefix('STATUS_')
    return {'CANCELLED':'CANCELED'}.get(s,s)
def hal_row(g):
    kickoff=clock(g['date']) if g.get('time_valid') is True else None
    day=kickoff.astimezone(ZONE).date().isoformat() if kickoff else str(g['date'])[:10]
    datetime.strptime(day,'%Y-%m-%d')
    return {'opponent':norm(g.get('opp')),'day':day,'kickoff':kickoff.isoformat() if kickoff else None,'kickoff_known':type(g.get('time_valid'))is bool,
        'ha':'neutral' if g.get('neutral') is True else {'vs':'home','@':'away'}.get(g.get('ha')),
        'venue':norm(g.get('venue')),'city':norm(g.get('city')),'status':status(g.get('status'))}
def workspace_row(g):
    k=g.get('kickoff') or {};t=clock(k['utc']) if k.get('status')=='scheduled' and k.get('utc') else None
    day=str(g['date']);datetime.strptime(day,'%Y-%m-%d')
    if t and t.astimezone(ZONE).date().isoformat()!=day:raise ValueError('workspace date/kickoff disagreement')
    return {'opponent':norm(g.get('opponent')),'day':day,'kickoff':t.isoformat() if t else None,'kickoff_known':k.get('status')in ('scheduled','tbd'),
        'ha':g.get('home_away'),'venue':norm(g.get('venue')),'city':norm(g.get('city')),
        'status':status(g.get('schedule_status'))}

def qualify(feed,workspace,*,now,max_age=timedelta(hours=48)):
    """Return a copied feed with per-game qualification, retaining all original facts.

    Collector clocks qualify snapshot freshness only, never an upstream schedule
    observation/change time. Workspace revision/history is provenance, not a vote.
    A disagreement/malformed matching row requires existing external event lookup.
    """
    now=clock(now);out=deepcopy(feed)
    rows=out.get('games') if isinstance(out.get('games'),list) else []
    source_ok=feed.get('schema')=='biggy.pa.football.v1' and feed.get('state')=='ready' and feed.get('team')=='Auburn'
    def fresh(value):
        try:return -timedelta(minutes=6)<=now-clock(value)<=max_age
        except (ValueError,TypeError):return False
    source_ok=source_ok and fresh(feed.get('updated'))
    ws_ok=isinstance(workspace,dict) and workspace.get('layer')=='auburn-football' and isinstance(workspace.get('games'),list)
    ws=workspace['games'] if ws_ok else []
    if len(rows)>100 or len(ws)>100:raise ValueError('unexpected schedule size')
    normalized=[]
    for g in rows:
        try:normalized.append(hal_row(g))
        except (ValueError,KeyError,TypeError):normalized.append(None)
    for g,h in zip(rows,normalized):
        q={'state':'unqualified','eligible':False,'reasons':[],'source':'hal_football_status',
           'collector_updated':feed.get('updated'),'underlying_schedule_observed_at':None,
           'independent_sources':False,'workspace_game_id':None,'workspace_revision':None,
           'workspace_source_updated':None,'workspace_history':[],
           'freshness_scope':'collector_snapshot_only','fallback':'existing_external_event_lookup'}
        if not source_ok:q['reasons'].append('hal_snapshot_unavailable_stale_or_invalid')
        if h is None:q['reasons'].append('hal_game_invalid')
        elif not h['opponent'] or not h['venue'] or not h['city'] or h['ha'] not in ('home','away','neutral'):
            q['reasons'].append('hal_game_details_missing')
        if h:
            duplicates=[r for r in normalized if r and r['opponent']==h['opponent'] and r['day']==h['day']]
            if any(differences(r,h) for r in duplicates):q['reasons'].append('hal_duplicate_conflict')
            candidates=[w for w in ws if norm(w.get('opponent'))==h['opponent'] and str(w.get('season'))==h['day'][:4]]
            event_id=str(g.get('id') or '')
            if event_id:
                exact=[w for w in candidates if str((w.get('source')or{}).get('event_id') or '')==event_id]
                if exact:candidates=exact
            if len(candidates)>1:
                exact=[w for w in candidates if w.get('date')==h['day']]
                candidates=exact if len(exact)==1 else candidates
            if len(candidates)>1:q['reasons'].append('workspace_game_identity_ambiguous')
            elif candidates:
                w=candidates[0];s=w.get('source')or{}
                q.update(workspace_game_id=w.get('id'),workspace_revision=w.get('revision'),workspace_source_updated=s.get('updated'))
                # Keep schedule changes without copying annotations or private notes.
                q['workspace_history']=[{'at':x.get('at'),'source_updated':x.get('source_updated'),
                    'previous':{k:v for k,v in (x.get('previous')or{}).items() if k in HISTORY_FIELDS}}
                    for x in (w.get('history')or[]) if isinstance(x,dict)]
                if w.get('layer')!='auburn-football' or s.get('feed')!='hal_football_status':q['reasons'].append('workspace_source_identity_invalid')
                if not fresh(s.get('updated')):q['reasons'].append('workspace_snapshot_stale_or_invalid')
                if type(w.get('revision'))is not int or w['revision']<1:q['reasons'].append('workspace_revision_invalid')
                try:
                    r=workspace_row(w)
                    changed=differences(h,r)
                    if changed:q['reasons'].append('first_party_schedule_conflict');q['conflicting_fields']=changed
                except (ValueError,KeyError,TypeError):q['reasons'].append('workspace_game_invalid')
            else:q['workspace_gap']='game_missing' if ws_ok else 'read_unavailable'
        q['eligible']=not q['reasons']
        if q['eligible']:q.update(state='qualified_snapshot',fallback=None)
        g['first_party_schedule']=q
    out['schedule_qualification']={'schema':'argus.first_party_football.v1','same_upstream_collector':True,
        'workspace_read_available':ws_ok,'qualified_at':now.isoformat(),
        'underlying_schedule_observation_qualified':False,'game_count':len(rows)}
    return out

def read_qualified_schedule(hal_read,workspace_read,*,now):
    """Adapter seam: callers supply their existing authorized read functions.

    Does not create identity/authentication or invent Workspace connectivity.
    A failed Workspace read leaves that gap explicit; fresh complete HAL facts
    remain usable. A failed HAL read cannot be silently replaced by an old copy.
    """
    feed=hal_read()
    try:workspace=workspace_read()
    except Exception:workspace=None
    return qualify(feed,workspace,now=now)
