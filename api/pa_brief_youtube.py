"""Retained-grant preferred-channel public uploads reader; no source writes.

New reads require an owner-approved, account-bound private four-channel policy.
Only their first uploads page is checked; any further pages are an explicit
partial-coverage gap. Historical global receipt validation remains read-only.
"""
from __future__ import annotations
import asyncio, copy, hashlib, json, re, time
from collections import deque
from datetime import datetime,timezone

CONTRACT='brief-youtube-subscriptions-v1'
VIDEO=re.compile(r'^[A-Za-z0-9_-]{11}$')
CHANNEL=re.compile(r'^UC[A-Za-z0-9_-]{22}$')
MAX_REQUESTS=1000
MAX_CANDIDATES=20000
MAX_SUBSCRIPTION_PAGES=100
MAX_UPLOAD_PAGES=100
SECONDS=180


def _clock(value):
    if not isinstance(value,str):raise ValueError('youtube_publication_invalid')
    stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
    if stamp.tzinfo is None or stamp.utcoffset() is None:raise ValueError('youtube_publication_invalid')
    return stamp.astimezone(timezone.utc)


def valid_media(coverage,rows):
    """Exact typed receipt projection; no HTML/URLs or arbitrary policy values."""
    try:
        if not isinstance(coverage,dict) or coverage.get('contract')!=CONTRACT or type(coverage.get('complete')) is not bool or coverage.get('selection') not in ('newest_public_uploads_from_current_subscriptions','newest_public_uploads_from_preferred_subscriptions') or not isinstance(rows,list) or len(rows)>4:return False
        observed=_clock(coverage['observed_at'])
        if not CHANNEL.fullmatch(str(coverage.get('authenticated_channel_id',''))) or not re.fullmatch(r'[a-f0-9]{64}',str(coverage.get('account_binding',''))):return False
        for key in ('subscription_count','checked_channel_count','candidate_count','request_count'):
            if not isinstance(coverage.get(key),int) or isinstance(coverage[key],bool) or coverage[key]<0:return False
        if coverage['subscription_count']>5000 or coverage['checked_channel_count']>coverage['subscription_count'] or coverage['candidate_count']>MAX_CANDIDATES or coverage['request_count']>MAX_REQUESTS:return False
        if type(coverage.get('membership_complete')) is not bool or not isinstance(coverage.get('gaps'),list) or any(not isinstance(g,str) or not re.fullmatch(r'[a-z_]{1,80}',g) for g in coverage['gaps']):return False
        preferred=coverage['selection']=='newest_public_uploads_from_preferred_subscriptions'
        if preferred:
            ids=coverage.get('preferred_channel_ids');bias=coverage.get('bias_channel_ids')
            if (not isinstance(ids,list) or len(ids)!=4 or len(set(ids))!=4 or any(not isinstance(x,str) or not CHANNEL.fullmatch(x) for x in ids)
                or coverage.get('preferred_channel_count')!=4 or bias!=ids[:2] or coverage.get('selection_scope')!='preferred_channel_uploads'
                or coverage.get('selection_basis')!='owner_approved_historical_four' or coverage.get('scan_scope')!='first_upload_page_per_preferred_channel'
                or not re.fullmatch('[a-f0-9]{64}',str(coverage.get('preferences_hash',''))) or coverage['checked_channel_count']>4 or coverage['request_count']>32 or coverage['candidate_count']>200):return False
            if coverage['complete'] and (coverage['gaps'] or not coverage['membership_complete'] or coverage['checked_channel_count']!=4 or len(rows)!=4):return False
        else:
            if coverage.get('selection_scope') != ('all_current_subscription_uploads' if coverage['complete'] else 'newest_among_checked_uploads'):return False
            if coverage['complete'] and (coverage['gaps'] or not coverage['membership_complete'] or coverage['checked_channel_count']!=coverage['subscription_count']):return False
        seen=set();order=[]
        for row in rows:
            if set(row)!={'kind','source_id','text','video_id','channel_id','channel_title','title','published_at','public_status'} or row['kind']!='fact' or not VIDEO.fullmatch(row['video_id']) or not CHANNEL.fullmatch(row['channel_id']) or row['source_id']!='youtube:video:'+row['video_id'] or row['public_status']!='public' or row['video_id'] in seen:return False
            if any(not isinstance(row[k],str) or not 0<len(row[k])<=1000 for k in ('title','channel_title','text')) or _clock(row['published_at'])>observed:return False
            if row['text']!=row['channel_title']+': '+row['title']+'; published '+row['published_at']+'.':return False
            seen.add(row['video_id']);order.append((-_clock(row['published_at']).timestamp(),row['video_id']))
        expected=[row['video_id'] for row in sorted(rows,key=lambda r:(-_clock(r['published_at']).timestamp(),r['video_id']))]
        if preferred:
            positions=[ids.index(row['channel_id']) for row in rows if row['channel_id'] in ids]
            if len(positions)!=len(rows) or len(set(positions))!=len(positions):return False
            expected=[row['video_id'] for row in sorted(rows,key=lambda row:ids.index(row['channel_id']))]
        return coverage.get('ordered_video_ids')==expected
    except (KeyError,ValueError,TypeError,OverflowError):return False


def _preferences(config, binding, own_channel):
    import os, stat
    from pathlib import Path
    path=Path(config.state_root)/'daily-brief-youtube'/'preferences.json'
    if any(p.is_symlink() for p in (path,*path.parents)):raise ValueError('youtube_preferences_path')
    info=path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or not 0<info.st_size<=8192:raise ValueError('youtube_preferences_private')
    raw=path.read_bytes();value=json.loads(raw)
    if (not isinstance(value,dict) or set(value)!={'schema','profile','account_binding','authenticated_channel_id','channels','selection_basis','bias_channel_ids'}
        or value['schema']!='brief.youtube.preferences.v1' or value['profile']!=config.profile or config.profile!='biggy'
        or value['account_binding']!=binding['account_binding'] or value['authenticated_channel_id']!=own_channel
        or value['selection_basis']!='owner_approved_historical_four' or not isinstance(value['channels'],list) or len(value['channels'])!=4):raise ValueError('youtube_preferences_binding')
    ids=[];handles=[]
    for channel in value['channels']:
        if not isinstance(channel,dict) or set(channel)!={'channel_id','handle'} or not CHANNEL.fullmatch(str(channel['channel_id'])) or not re.fullmatch('@[A-Za-z0-9_.-]{1,100}',str(channel['handle'])):raise ValueError('youtube_preference_channel')
        ids.append(channel['channel_id']);handles.append(channel['handle'])
    if len(set(ids))!=4 or len(set(x.lower() for x in handles))!=4 or value['bias_channel_ids']!=ids[:2]:raise ValueError('youtube_preferences_order')
    return value,hashlib.sha256(raw).hexdigest()


def read_packet(config,*,service_factory=None,binding_verifier=None,monotonic=time.monotonic,now=lambda:datetime.now(timezone.utc)):
    # A missing/stale selection is unavailable, never permission to widen to all subscriptions.
    if service_factory is None:
        from .pa_brief_youtube_auth import reader_service,verify_reader_binding
        service_factory=reader_service;binding_verifier=verify_reader_binding
    service,own_channel,binding=service_factory(config)
    if not callable(binding_verifier) or not binding_verifier(config,binding) or not CHANNEL.fullmatch(str(own_channel)):raise ValueError('youtube_source_binding_changed')
    prefs,prefs_hash=_preferences(config,binding,own_channel);ids=[c['channel_id'] for c in prefs['channels']]
    requests=0;deadline=monotonic()+60;gaps=set();members={};membership_complete=False;checked=set();candidates={};result=[]
    def call(resource,**params):
        nonlocal requests
        if monotonic()>=deadline or requests>=32:raise TimeoutError('youtube_preferred_budget')
        requests+=1;packet=resource.list(**params).execute(num_retries=0)
        if not isinstance(packet,dict) or not isinstance(packet.get('items'),list) or len(packet['items'])>50:raise ValueError('youtube_packet_invalid')
        if monotonic()>=deadline:raise TimeoutError('youtube_preferred_budget')
        return packet
    token=None;tokens=set()
    try:
        for _ in range(MAX_SUBSCRIPTION_PAGES):
            packet=call(service.subscriptions(),part='snippet',mine=True,maxResults=50,**({'pageToken':token} if token else {}))
            for item in packet['items']:
                snippet=item.get('snippet',{});ident=snippet.get('resourceId',{}).get('channelId')
                if snippet.get('channelId')!=own_channel or not CHANNEL.fullmatch(str(ident)) or ident in members:gaps.add('subscription_identity_unqualified');continue
                members[ident]=True
            token=packet.get('nextPageToken')
            if not token:membership_complete=True;break
            if not isinstance(token,str) or len(token)>2048 or token in tokens:gaps.add('subscription_pagination_invalid');break
            tokens.add(token)
    except Exception:gaps.add('subscription_inventory_partial')
    if not membership_complete:gaps.add('subscription_inventory_partial')
    selected=[ident for ident in ids if ident in members]
    if len(selected)!=4:gaps.add('preferred_channel_not_subscribed')
    playlists={}
    if selected:
        try:
            packet=call(service.channels(),part='contentDetails',id=','.join(selected),maxResults=50)
            for item in packet['items']:
                ident=item.get('id');playlist=item.get('contentDetails',{}).get('relatedPlaylists',{}).get('uploads')
                if ident not in selected or ident in playlists or not re.fullmatch('[A-Za-z0-9_-]{1,100}',str(playlist)):gaps.add('preferred_uploads_identity_unqualified');continue
                playlists[ident]=playlist
            if len(playlists)!=len(selected):gaps.add('preferred_channel_unavailable')
        except Exception:gaps.add('preferred_uploads_inventory_failed')
    for ident in ids:
        if ident not in playlists:continue
        try:
            packet=call(service.playlistItems(),part='contentDetails',playlistId=playlists[ident],maxResults=50);checked.add(ident)
            if packet.get('nextPageToken'):gaps.add('preferred_uploads_pagination_partial')
            batch=[]
            for item in packet['items']:
                vid=item.get('contentDetails',{}).get('videoId')
                if not VIDEO.fullmatch(str(vid)) or vid in candidates:gaps.add('preferred_upload_identity_unqualified');continue
                candidates[vid]=ident;batch.append(vid)
            verified=[]
            if batch:
                public=call(service.videos(),part='snippet,status',id=','.join(batch),maxResults=50);seen=set()
                for item in public['items']:
                    vid=item.get('id');snippet=item.get('snippet',{});status=item.get('status',{})
                    if vid not in batch or vid in seen:gaps.add('preferred_video_identity_unqualified');continue
                    seen.add(vid)
                    if status.get('privacyStatus')!='public' or status.get('uploadStatus') not in ('processed','uploaded'):continue
                    if snippet.get('channelId')!=ident:gaps.add('preferred_video_channel_mismatch');continue
                    title=snippet.get('title');channel_title=snippet.get('channelTitle')
                    if any(not isinstance(v,str) or not 0<len(v)<=1000 for v in [title,channel_title]):gaps.add('preferred_video_title_unqualified');continue
                    published=_clock(snippet.get('publishedAt'))
                    if published>now():continue
                    stamp=published.isoformat();verified.append({'kind':'fact','source_id':'youtube:video:'+vid,'text':channel_title+': '+title+'; published '+stamp+'.','video_id':vid,'channel_id':ident,'channel_title':channel_title,'title':title,'published_at':stamp,'public_status':'public'})
                if seen!=set(batch):gaps.add('preferred_video_unavailable')
            if verified:result.append(min(verified,key=lambda row:(-_clock(row['published_at']).timestamp(),row['video_id'])))
            else:gaps.add('preferred_public_video_unavailable')
        except Exception:gaps.add('preferred_upload_read_failed')
    if len(checked)!=4:gaps.add('preferred_channels_unchecked')
    if not binding_verifier(config,binding) or _preferences(config,binding,own_channel)!=(prefs,prefs_hash):raise ValueError('youtube_preferences_changed')
    observed=now();coverage={'authenticated_channel_id':own_channel,'account_binding':binding['account_binding'],'contract':CONTRACT,'selection':'newest_public_uploads_from_preferred_subscriptions','selection_scope':'preferred_channel_uploads','selection_basis':'owner_approved_historical_four','scan_scope':'first_upload_page_per_preferred_channel','preferences_hash':prefs_hash,'preferred_channel_ids':ids,'preferred_channel_count':4,'bias_channel_ids':ids[:2],'complete':membership_complete and not gaps and len(result)==4,'membership_complete':membership_complete,'subscription_count':len(members),'checked_channel_count':len(checked),'candidate_count':len(candidates),'request_count':requests,'observed_at':observed.isoformat(),'ordered_video_ids':[r['video_id'] for r in result],'gaps':sorted(gaps)}
    if not valid_media(coverage,result):raise ValueError('youtube_projection_invalid')
    return {'state':'verified','observation_kind':'source','observed_at':observed,'revision':hashlib.sha256(json.dumps({'rows':result,'coverage':coverage},sort_keys=True).encode()).hexdigest(),'coverage':coverage,'rows':result}


def media_spec(config,request,verify_disposition,*,service_factory=None,binding_verifier=None):
    from .pa_daily_brief import SourceSpec
    from .core_brief_source import REQUEST_KEYS,SOURCE_CONTRACTS
    if not isinstance(request,dict) or set(request)!=REQUEST_KEYS or request.get('source_contracts')!=SOURCE_CONTRACTS or request.get('profile')!='biggy' or request.get('namespace')!='daily_brief' or request.get('operation')!='current_refresh' or request.get('timezone')!='America/Chicago' or request.get('refresh_id')!=request.get('request_id') or not callable(verify_disposition):raise ValueError('youtube_source_binding_invalid')
    admitted=copy.deepcopy(request);attempted=False
    async def reader():
        nonlocal attempted
        if attempted:raise ValueError('youtube_attempt_already_reserved')
        if verify_disposition(copy.deepcopy(admitted)) is not True:raise ValueError('youtube_retained_grant_required')
        attempted=True
        try:return await asyncio.to_thread(read_packet,config,service_factory=service_factory,binding_verifier=binding_verifier)
        except Exception:return {'state':'unavailable','reason':'source_refresh_unavailable'}
    return SourceSpec('media','owner_feeds',reader,900)
