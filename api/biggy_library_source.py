"""Isolated Library metadata/queue plans. No transport or playback implementation.

The caller injects the existing authenticated server-side JSON reader. This module
has no network client, credentials, device adapter, listener or production state.
"""
import copy
import hashlib
import json
import math
import re
import secrets
import threading
import time
from urllib.parse import urlencode

MAX_TRACKS = 100
MAX_PLANS = 32
PLAN_TTL = 60
ID = re.compile(r'[A-Za-z0-9_-]{1,128}')
AUDIO = {'audio/mpeg','audio/flac','audio/x-flac','audio/wav','audio/x-wav','audio/ogg','audio/opus','audio/mp4','audio/aac'}


class SourceDenied(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def identifier(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise SourceDenied('Use an exact Library ID, never a URL or file path')
    return value


def actor_scope(actor):
    if not isinstance(actor,str) or not re.fullmatch(r'[a-f0-9]{64}',actor):
        raise SourceDenied('Existing authenticated server actor scope required')


def text(value):
    return ''.join(c for c in value if ord(c)>=32)[:300] if isinstance(value,str) else ''


def track(row):
    if not isinstance(row,dict) or row.get('isDir') or row.get('isVideo'):
        raise SourceDenied('Only Library audio tracks are supported')
    ident=identifier(row.get('id'))
    mime=row.get('contentType')
    duration=row.get('duration')
    if not isinstance(mime,str) or mime not in AUDIO or type(duration) not in (int,float) or not math.isfinite(duration) or not 0 < duration <= 86400:
        raise SourceDenied('Audio format and bounded positive duration metadata required')
    return {'track_id':ident,'title':text(row.get('title')),'artist':text(row.get('artist')),'album':text(row.get('album')),
            'album_id':identifier(row['albumId']) if row.get('albumId') else None,
            'declared_content_type':mime,'duration_seconds':duration,
            'disc':row.get('discNumber') if type(row.get('discNumber')) is int and row['discNumber']>0 else None,
            'track':row.get('track') if type(row.get('track')) is int and row['track']>0 else None}


class LibrarySourceResolver:
    def __init__(self,read_json,library_instance,clock=time.monotonic):
        if not callable(read_json):raise SourceDenied('Injected authenticated metadata reader required')
        self.instance=identifier(library_instance)
        self.read=read_json;self.clock=clock;self.plans={};self.lock=threading.RLock()

    def _get(self,method,params):
        if method not in {'getSong','getAlbum','getPlayQueue'}:
            raise SourceDenied('Read-only metadata method required')
        try:
            data=self.read(method,dict(params))
        except Exception:
            raise SourceDenied('Library metadata read failed; no queue action') from None
        if not isinstance(data,dict) or len(json.dumps(data).encode())>524288:
            raise SourceDenied('Bounded JSON metadata required')
        response=data.get('subsonic-response')
        if not isinstance(response,dict) or response.get('status')!='ok':
            raise SourceDenied('Library metadata unavailable or not authorized')
        return response

    def _resolve(self,selection):
        if not isinstance(selection,dict):raise SourceDenied('Explicit source selection required')
        kind=selection.get('kind');notes=[];queue_observation=None
        if kind=='tracks' and set(selection)=={'kind','ids'}:
            ids=selection['ids']
            if not isinstance(ids,list) or not 1 <= len(ids) <= MAX_TRACKS:
                raise SourceDenied('Choose one to 100 tracks explicitly')
            rows=[]
            for ident in ids:
                ident=identifier(ident);row=track(self._get('getSong',{'id':ident}).get('song'))
                if row['track_id']!=ident:raise SourceDenied('Library returned a different track')
                rows.append(row)
            basis='explicit-track-id-sequence'
        elif kind=='album' and set(selection)=={'kind','id'}:
            ident=identifier(selection['id']);album=self._get('getAlbum',{'id':ident}).get('album')
            if not isinstance(album,dict) or album.get('id')!=ident:raise SourceDenied('Album identity mismatch')
            raw=album.get('song')
            if not isinstance(raw,list) or not 1 <= len(raw) <= MAX_TRACKS:
                raise SourceDenied('Album is empty or exceeds 100 tracks; no partial queue')
            if 'songCount' in album and (type(album['songCount']) is not int or album['songCount']!=len(raw)):
                raise SourceDenied('Album response is partial or inconsistent')
            rows=[track(row) for row in raw]
            if any(row['album_id']!=ident for row in rows):raise SourceDenied('Track belongs to a different album')
            positions=[(row['disc'] or 1,row['track']) for row in rows]
            discs_complete=all(row['disc'] for row in rows) or all(row['disc'] is None for row in rows)
            if discs_complete and all(row['track'] for row in rows) and len(set(positions))==len(positions):
                rows.sort(key=lambda row:(row['disc'] or 1,row['track']));basis='explicit-disc-track-positions'
            else:
                basis='provider-album-sequence';notes.append('Incomplete/duplicate track positions: provider order retained, never guessed or deduplicated')
        elif kind=='saved_queue' and set(selection)=={'kind'}:
            queue=self._get('getPlayQueue',{}).get('playQueue')
            if not isinstance(queue,dict) or not isinstance(queue.get('entry'),list) or not 1 <= len(queue['entry']) <= MAX_TRACKS:
                raise SourceDenied('No bounded saved user queue; browser-local queue is not implied')
            rows=[track(row) for row in queue['entry']];basis='saved-provider-entry-sequence'
            current=queue.get('current');position=queue.get('position')
            queue_observation={'current_track_id':identifier(current) if current else None,
                               'provider_position':position if type(position) in (int,float) and math.isfinite(position) and position>=0 else None,
                               'position_units':'provider-native; no seek/resume implied','changed':text(queue.get('changed'))}
            if current and current not in [row['track_id'] for row in rows]:raise SourceDenied('Saved queue current track is not in its entries')
        else:
            raise SourceDenied('Only explicit tracks, album or saved_queue IDs are accepted')
        return {'tracks':rows,'order_basis':basis,'notes':notes,'saved_queue_observation':queue_observation}

    def resolve(self,actor,selection,mode):
        actor_scope(actor)
        if not isinstance(mode,str) or mode not in {'append','replace'}:raise SourceDenied('Choose append or replace explicitly')
        with self.lock:
            self.plans={key:value for key,value in self.plans.items() if self.clock()<value['expires']}
            if len(self.plans)>=MAX_PLANS:raise SourceDenied('Too many unexpired plans; wait or discard one')
            resolved=self._resolve(selection)
            plan_id=secrets.token_hex(16);entries=[]
            for index,row in enumerate(resolved['tracks']):
                path='/biggy-music/rest/stream.view?'+urlencode({'id':row['track_id'],'v':'1.16.1','c':'BiggyLibrary'})
                entries.append({**row,'index':index,'source_handle':secrets.token_hex(16),
                    'browser_ref':{'kind':'browser-session','library_instance':self.instance,'path':path,
                                   'requires_existing_authenticated_same_origin':True,'qualified_fetch':False},
                    'hardware_ref':{'kind':'hardware-pull','uri':None,'qualified':False,
                                    'reason':'Existing LAN proxy path requires exact renderer peer/access, HTTP Range, MIME/codec and device-fetch qualification'}})
            revision=digest({'library_instance':self.instance,'selection':selection,'mode':mode,'resolved':resolved})
            public={'schema':'biggy_library_source_plan_v1','plan_id':plan_id,'library_instance':self.instance,
                    'source_revision':revision,'queue_mode':mode,'entries':entries,'order_basis':resolved['order_basis'],
                    'notes':resolved['notes'],'saved_queue_observation':resolved['saved_queue_observation'],
                    'expires_in_seconds':PLAN_TTL,'actor_bound':True,'playback_started':False,'source_queue_written':False,
                    'destination_requirements':{'explicit_target_and_action':True,'expected_queue_revision':True,
                        'durable_operation_receipt':True,'all_entries_qualified_before_any_mutation':True,
                        'append':'preserve destination queue/current playback; append exact sequence, including deliberate repeats',
                        'replace':'replace only by explicit owner intent; no pre-clear or implicit start',
                        'single_track_uri_is_not_album_queue':True}}
            self.plans[plan_id]={'actor':actor,'expires':self.clock()+PLAN_TTL,'selection':copy.deepcopy(selection),
                                 'resolved':copy.deepcopy(resolved),'mode':mode,'public':copy.deepcopy(public)}
            return public

    def validate(self,actor,plan_id,library_instance,revalidate=True):
        actor_scope(actor)
        with self.lock:
            saved=self.plans.get(plan_id)
            if (not saved or saved['actor']!=actor or library_instance!=self.instance or self.clock()>=saved['expires']):
                raise SourceDenied('Source plan expired or belongs to another actor/library')
            if revalidate:
                fresh=self._resolve(saved['selection'])
                revision=digest({'library_instance':self.instance,'selection':saved['selection'],'mode':saved['mode'],'resolved':fresh})
                if revision!=saved['public']['source_revision'] or self.clock()>=saved['expires']:
                    raise SourceDenied('Library source/order changed or plan expired; select again')
            return copy.deepcopy(saved['public'])

    def handle(self,actor,plan_id,handle,library_instance):
        public=self.validate(actor,plan_id,library_instance,revalidate=False)
        entry=next((row for row in public['entries'] if row['source_handle']==handle),None)
        if not entry:raise SourceDenied('Source handle not found in this actor plan')
        return entry
