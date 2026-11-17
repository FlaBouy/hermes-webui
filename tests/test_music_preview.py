import copy
import io
from urllib.parse import urlsplit

import pytest
from api import biggy_music_discovery as discovery
from api import biggy_music_preview as preview


def ia(**updates):
    data = {'metadata': {'mediatype':'audio','creator':'Artist credit','title':'Fixture Album','collection':['fixture-collection']},
            'files':[{'name':'01 Fixture.mp3','format':'VBR MP3','length':'242.73','bitrate':'128','size':'16044','sha1':'a'*40,'title':'Fixture Track'}]}
    data.update(updates)
    return data


def test_useful_source_metadata_and_official_preview_without_download_permission():
    row = discovery.normalize_ia('fixture', ia())[0]
    assert row['creator_credit'] == 'Artist credit' and row['artist'] == ''
    assert row['duration_seconds'] == 242.73 and row['source_format'] == 'VBR MP3'
    assert row['quality'] == 'bitrate: 128'
    assert row['preview']['available'] and not row['eligible']
    document = preview.player_document(row).decode()
    assert 'https://archive.org/embed/fixture/01%20Fixture.mp3' in document
    assert 'autoplay=' not in document and '<audio' not in document
    assert 'autoplay \'none\'' in document
    assert 'Listening does not grant download permission.' in document


@pytest.mark.parametrize('value,expected', [('242.73',242.73),('04:02.73',242.73),('1:04:02',3842),('',None),('nan',None),('-4',None),('999999',None),('3 seconds',None),('1:99',None)])
def test_only_source_stated_duration_is_normalized(value,expected):
    assert discovery.duration_seconds(value) == expected


@pytest.mark.parametrize('mutation', ['private','dark','restricted','wrongformat'])
def test_restricted_or_unverified_audio_has_no_player(mutation):
    data=ia()
    if mutation=='private':data['files'][0]['private']=True
    if mutation=='dark':data['is_dark']=True
    if mutation=='restricted':data['metadata']['access-restricted-item']='true'
    if mutation=='wrongformat':data['files'][0].pop('format')
    row=discovery.normalize_ia('fixture',data)[0]
    assert not row['preview']['available']
    with pytest.raises(ValueError):preview.player_document(row)


def test_collection_permission_is_investigated_but_does_not_authorize_item():
    item=ia()
    collection={'metadata':{'mediatype':'collection','title':'Fixture community collection','description':'Uploaded by community','rights':'No general license','licenseurl':'https://creativecommons.org/licenses/by/4.0/'}}
    calls=[]
    def get(provider,url):
        calls.append(url);return collection if url.endswith('/fixture-collection') else item
    rows=discovery.resolve('ia','fixture',get)
    assert len(calls)==2 and not rows[0]['eligible']
    assert rows[0]['provenance']['collection_evidence'][0]['title']=='Fixture community collection'
    assert 'not established' in rows[0]['permission_summary']


def test_collection_outage_does_not_hide_item_or_allow_import():
    def get(provider,url):
        if url.endswith('/fixture-collection'):raise OSError('Fixture unavailable')
        return ia()
    row=discovery.resolve('ia','fixture',get)[0]
    assert row['preview']['available'] and not row['eligible']
    assert row['provenance']['collection_evidence'][0]['unavailable']


class Handler:
    def __init__(self):self.headers={};self.sent={};self.wfile=io.BytesIO()
    def send_response(self,status):self.status=status
    def send_header(self,key,value):self.sent[key]=value
    def end_headers(self):pass


def respond(handler,data,status=200):return status,data


def test_player_route_renders_only_validated_recording_with_scoped_csp():
    row=discovery.normalize_ia('fixture',ia())[0];handler=Handler();calls=[]
    def resolve(provider,identifier):calls.append((provider,identifier));return [row]
    path=urlsplit('/biggy-music/discovery/player?provider=ia&id=fixture&track=ia:fixture:01%20Fixture.mp3')
    assert preview.handle_http(handler,path,'GET',respond,resolve) is True
    assert handler.status==200 and calls==[('ia','fixture')]
    assert handler.sent['X-Frame-Options']=='SAMEORIGIN'
    assert "frame-src https://archive.org;" in handler.sent['Content-Security-Policy']
    assert "frame-ancestors 'self'" in handler.sent['Content-Security-Policy']
    assert 'https://evil' not in handler.wfile.getvalue().decode()
    assert handler.sent['Cache-Control']=='no-store' and handler._skip_default_csp_report_only_once


@pytest.mark.parametrize('query', ['provider=ia&id=fixture&track=wrong',
    'provider=ia&id=../private&track=x','provider=ia&id=fixture&track=x&url=https://evil.test/',
    'provider=ia&id=fixture&id=second&track=x','provider=unknown&id=fixture&track=x'])
def test_player_route_rejects_forged_ids_and_urls(query):
    row=discovery.normalize_ia('fixture',ia())[0]
    handler=Handler()
    assert preview.handle_http(handler,urlsplit('/biggy-music/discovery/player?'+query),'GET',respond,lambda *args:[row]) is True
    assert handler.status==400 and b'data-player-error=' in handler.wfile.getvalue()


def test_player_route_has_no_post_action():
    assert preview.handle_http(Handler(),urlsplit('/biggy-music/discovery/player'),'POST',respond)[0]==405


def test_commons_only_qualified_source_and_no_preload_or_autoplay():
    row={'provider':'commons','provider_item_id':'File:Fixture.wav','title':'Fixture', 'eligible':True,
         'preview':{'available':True,'kind':'commons_licensed'},
         'provenance':{'canonical_media_url':'https://upload.wikimedia.org/wikipedia/commons/a/ab/Fixture.wav'}}
    doc=preview.player_document(row).decode()
    assert '<audio controls preload="none"' in doc and 'autoplay=' not in doc
    for mutate in ['license','url']:
        bad=copy.deepcopy(row)
        if mutate=='license':bad['eligible']=False
        else:bad['provenance']['canonical_media_url']='https://127.0.0.1/private'
        with pytest.raises(ValueError):preview.player_document(bad)


def test_source_titles_are_escaped_not_executable():
    row=discovery.normalize_ia('fixture',ia())[0]
    row['title']='<img src=x onerror=alert(1)>'
    doc=preview.player_document(row).decode()
    assert '<img' not in doc and '&lt;img' in doc


def test_player_dispatch_preserves_existing_origin_guard(monkeypatch):
    import sys
    import types
    from api import biggy_music as proxy
    routes=types.ModuleType('api.routes');routes.j=respond
    monkeypatch.setitem(sys.modules,'api.routes',routes)
    row=discovery.normalize_ia('fixture',ia())[0]
    monkeypatch.setattr(discovery,'resolve',lambda *args:[row])
    path=urlsplit('/biggy-music/discovery/player?provider=ia&id=fixture&track=ia:fixture:01%20Fixture.mp3')
    handler=Handler();handler.headers={'Host':'localhost','Origin':'http://localhost'}
    assert proxy.handle_http(handler,path,'GET') is True and handler.status==200
    handler=Handler();handler.headers={'Host':'localhost','Origin':'https://evil.test'}
    assert proxy.handle_http(handler,path,'GET')[0]==403


def test_source_outage_and_retry_are_readable_in_scoped_player_frame():
    def busy(*args):raise discovery.ProviderBusy(60)
    handler=Handler()
    path=urlsplit('/biggy-music/discovery/player?provider=ia&id=fixture&track=x')
    assert preview.handle_http(handler,path,'GET',respond,busy) is True
    assert handler.status==429 and int(handler.sent['Retry-After'])>=60
    assert handler.sent['X-Frame-Options']=='SAMEORIGIN'
    assert b'data-player-error=' in handler.wfile.getvalue() and b'<iframe' not in handler.wfile.getvalue()
