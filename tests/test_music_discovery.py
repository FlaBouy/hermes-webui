import importlib.util
from pathlib import Path
import pytest

PATH = Path(__file__).parents[1] / 'api/biggy_music_discovery.py'
spec = importlib.util.spec_from_file_location('music_discovery_candidate', PATH)
music = importlib.util.module_from_spec(spec)
spec.loader.exec_module(music)

def ia(licenseurl='https://creativecommons.org/licenses/by/4.0/', rights=''):
    return {'metadata': {'mediatype': 'audio', 'title': 'Fixture album', 'creator': 'Fixture artist', 'performer': 'Fixture artist',
                         'licenseurl': licenseurl, 'rights': rights},
            'files': [{'name': 'song.mp3', 'title': 'Fixture song', 'format': 'VBR MP3',
                       'size': '1200', 'sha1': 'a' * 40}]}

def test_item_license_and_provenance():
    row = music.normalize_ia('fixture', ia())[0]
    assert row['eligible'] and row['license'] == 'CC BY 4.0'
    assert row['provenance']['metadata_url'] == 'https://archive.org/metadata/fixture'
    assert row['download_enabled'] is False
    assert row['artist'] == 'Fixture artist' and row['album'] == 'Fixture album'

@pytest.mark.parametrize('licenseurl,rights', [('', ''), ('https://creativecommons.org/licenses/by-nc/4.0/', ''),
    ('https://creativecommons.org/licenses/by/4.0/', 'All rights reserved'),
    ('https://evil.test/licenses/by/4.0/', ''), ('https://creativecommons.org/publicdomain/mark/1.0/', 'Public domain composition')])
def test_fail_closed_rights(licenseurl, rights):
    assert not music.normalize_ia('fixture', ia(licenseurl, rights))[0]['eligible']

def test_pd_recording_evidence():
    row = music.normalize_ia('fixture', ia('https://creativecommons.org/publicdomain/mark/1.0/', 'This sound recording is in the public domain.'))[0]
    assert row['eligible']

@pytest.mark.parametrize('name', ['../song.mp3', '/song.mp3', 'x\\song.mp3', '%2e%2e/song.mp3', 'song.mp3\x00'])
def test_unsafe_file_paths(name):
    data = ia(); data['files'][0]['name'] = name
    assert music.normalize_ia('fixture', data) == []

def test_size_and_mime_gate():
    data = ia(); data['files'][0]['size'] = str(music.MAX_AUDIO_BYTES + 1)
    assert not music.normalize_ia('fixture', data)[0]['eligible']
    data['files'][0]['name'] = 'song.exe'
    assert music.normalize_ia('fixture', data) == []

def test_dedup():
    rows = music.normalize_ia('fixture', ia())
    assert len(music.deduplicate(rows + rows)) == 1

def test_commons_file_rights_and_html_are_text():
    data = {'title': 'File:Fixture.ogg', 'imageinfo': [{'mime': 'audio/ogg', 'size': 1000, 'sha1': 'b' * 40,
        'url': 'https://upload.wikimedia.org/wikipedia/commons/a/ab/Fixture.ogg',
        'extmetadata': {'Artist': {'value': '<b>Fixture artist</b>'}, 'LicenseUrl': {'value': 'https://creativecommons.org/licenses/by-sa/4.0/'},
                        'LicenseShortName': {'value': 'CC BY-SA 4.0'}, 'ObjectName': {'value': '<i>Fixture song</i>'}}}]}
    row = music.normalize_commons(data)
    assert row['eligible'] and row['artist'] == '' and row['creator_credit'] == 'Fixture artist' and row['album'] == ''
    data['imageinfo'][0]['url'] = 'http://127.0.0.1/music.ogg'
    assert not music.normalize_commons(data)['eligible']

def test_query_validation_and_disabled_provider():
    for args in [('jamendo', 'song', 'jazz', 0), ('ia', 'bad', 'jazz', 0), ('ia', 'song', '', 0), ('ia', 'song', 'jazz', -1)]:
        with pytest.raises(ValueError): music.validate_search(*args)

def test_cache_throttle_and_retry_after():
    now = [100.0]; calls = []
    def fetch(url):
        calls.append(url); return {'ok': True}
    waits = []
    def sleep(seconds):
        waits.append(seconds); now[0] += seconds
    client = music.MetadataClient(fetch=fetch, clock=lambda: now[0], sleeper=sleep)
    assert client.get('ia', 'https://archive.org/metadata/a') == {'ok': True}
    assert client.get('ia', 'https://archive.org/metadata/a') == {'ok': True}
    assert len(calls) == 1
    client.get('ia', 'https://archive.org/metadata/b')
    assert waits == [1]
    now[0] += 2
    client.get('ia', 'https://archive.org/metadata/c')
    assert len(calls) == 3
    assert music.retry_seconds('90') >= 90

def test_empty_pagination_and_id_resolution():
    def fetch(provider, url):
        if 'advancedsearch' in url: return {'response': {'numFound': 6, 'docs': [{'identifier': 'fixture'}]}}
        return ia()
    result = music.search('ia', 'song', 'piano', 0, fetch)
    assert result['next_page'] == 1 and len(result['results']) == 1
    assert 'title%3A%22piano%22' in result['query_url']
    empty = music.search('ia', 'song', 'piano', 0, lambda *args: {'response': {'docs': [], 'numFound': 0}})
    assert empty['results'] == [] and empty['next_page'] is None
    with pytest.raises(ValueError): music.resolve('ia', 'https://evil.test/file', fetch)

def test_fetch_rejects_arbitrary_urls_before_network():
    for url in ['http://archive.org/metadata/x', 'https://archive.org.evil.test/metadata/x',
                'https://archive.org:444/metadata/x', 'https://archive.org/other', 'https://commons.wikimedia.org/evil']:
        with pytest.raises(ValueError): music.fetch_json(url)

def test_sidecar_has_attribution_and_no_import():
    row = music.normalize_ia('fixture', ia())[0]
    manifest = music.attribution_manifest(row)
    assert manifest['attribution']['creator'] == 'Fixture artist'
    assert manifest['imported'] is False and manifest['owner_review_required'] is True

def test_429_cooldown_prevents_retry():
    from urllib.error import HTTPError
    from email.message import Message
    headers = Message(); headers['Retry-After'] = '120'
    calls = []
    def fetch(url):
        calls.append(url)
        raise HTTPError(url, 429, 'busy', headers, None)
    client = music.MetadataClient(fetch=fetch, clock=lambda: 100)
    for _ in range(2):
        with pytest.raises(music.ProviderBusy) as error:
            client.get('ia', 'https://archive.org/metadata/a')
        assert error.value.seconds >= 120
    assert len(calls) == 1

def test_http_unknown_parameters_and_mutations():
    from urllib.parse import urlsplit
    respond = lambda handler, payload, status=200: (status, payload)
    for query in ['provider=ia&field=song&q=test&url=https://evil.test/', 'provider=ia&provider=commons&q=x', 'provider=ia&field=song&q=x&page=no']:
        assert music.handle_http(None, urlsplit('/biggy-music/discovery/search?' + query), 'GET', respond)[0] == 400
    for method in ['POST', 'PUT', 'DELETE', 'PATCH']:
        assert music.handle_http(None, urlsplit('/biggy-music/discovery/import'), method, respond)[0] == 405

def test_proxy_origin_guard_and_existing_frame(monkeypatch):
    import sys
    import types
    import io
    from urllib.parse import urlsplit
    spec = importlib.util.spec_from_file_location('candidate_bridge', PATH.with_name('biggy_music.py'))
    bridge = importlib.util.module_from_spec(spec); spec.loader.exec_module(bridge)
    fake_routes = types.ModuleType('api.routes')
    fake_routes.j = lambda h, payload, status=200: (status, payload)
    monkeypatch.setitem(sys.modules, 'api.routes', fake_routes)
    monkeypatch.setitem(sys.modules, 'api.biggy_music_discovery', music)
    handler = types.SimpleNamespace(headers={'Host': 'localhost', 'Origin': 'https://evil.test', 'Sec-Fetch-Site': 'cross-site'}, rfile=io.BytesIO())
    assert bridge.handle_http(handler, urlsplit('/biggy-music/discovery/search?q=test'), 'GET')[0] == 403
    handler.headers = {'Host': 'localhost', 'Origin': 'http://localhost'}
    assert bridge.handle_http(handler, urlsplit('/biggy-music/discovery/import'), 'POST')[0] == 405
    assert bridge.PREFIX == '/biggy-music/' and bridge.BASE == 'http://127.0.0.1:4533'
