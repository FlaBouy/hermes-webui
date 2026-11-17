import copy
import hashlib
import io
import json
import sqlite3
import subprocess
import uuid
import wave

import pytest
from api import biggy_music_import as imp
from api import biggy_music_discovery as discovery


def wav():
    output = io.BytesIO()
    with wave.open(output, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b'\x00\x00' * 8000)
    return output.getvalue()


@pytest.fixture
def fixture(tmp_path):
    audio = wav()
    page = {'title': 'File:Fixture.wav', 'imageinfo': [{'url': 'https://upload.wikimedia.org/wikipedia/commons/a/ab/Fixture.wav',
        'mime': 'audio/wav', 'mediatype': 'AUDIO', 'size': len(audio), 'sha1': hashlib.sha1(audio).hexdigest(),
        'extmetadata': {'ObjectName': {'value': 'Selected Fixture Song'}, 'Credit': {'value': '(Piano Performance by Fixture Player)'},
            'Artist': {'value': 'Fixture Composer'}, 'LicenseUrl': {'value': 'https://creativecommons.org/licenses/by-sa/4.0/'}}}]}
    row = discovery.normalize_commons(page)
    selection = {k: row[k] for k in ['provider', 'provider_item_id', 'id']}
    selection['review_fingerprint'] = imp.fingerprint(row)
    calls = []
    def download(row, path, progress):
        calls.append(row['id']); path.write_bytes(audio); progress(len(audio), len(audio))
        return {'fixture': True, 'bytes': len(audio)}
    manager = imp.Importer(tmp_path / 'music', tmp_path / 'state', resolver=lambda *args: [copy.deepcopy(row)], downloader=download,
                           visible=lambda path: False, scanner=lambda: False)
    return manager, row, selection, calls


def test_selected_import_tags_sidecar_no_overwrite_and_duplicate_retry(fixture):
    manager, row, selection, calls = fixture
    result = manager.import_one(selection)
    assert result['state'] == 'imported' and not result['library_visible']
    audio = manager.music_root / result['path']
    assert audio.exists()
    manifest = json.loads(audio.with_name('attribution.json').read_text())
    assert manifest['imported'] and manifest['source_sha1'] == row['sha1']
    assert manifest['attribution']['performer'] == 'Fixture Player'
    tags = json.loads(subprocess.check_output([imp.FFPROBE, '-v', 'error', '-show_entries', 'format_tags', '-of', 'json', str(audio)]))['format']['tags']
    assert tags['title'] == row['title'] and tags['artist'] == 'Fixture Player'
    assert row['license_url'] in tags['copyright']
    before = audio.read_bytes()
    duplicate = manager.import_one(selection)
    assert duplicate['state'] == 'duplicate' and len(calls) == 1 and audio.read_bytes() == before


def test_rights_rechecked_before_any_download(fixture):
    manager, row, selection, calls = fixture
    row['eligible'] = False
    with pytest.raises(imp.ImportFailure, match='rights changed'):
        manager.import_one(selection)
    assert not calls and not manager.music_root.exists()


def test_changed_review_fingerprint_never_downloads(fixture):
    manager, row, selection, calls = fixture
    row['title'] = 'Changed'
    with pytest.raises(imp.ImportFailure): manager.import_one(selection)
    assert not calls


def test_checksum_mismatch_cleans_staging_and_no_music(fixture):
    manager, row, selection, calls = fixture
    def corrupt(row, path, progress):
        path.write_bytes(b'not audio'); return {}
    manager.downloader = corrupt
    with pytest.raises(imp.ImportFailure): manager.import_one(selection)
    assert list(manager.music_root.rglob('track.*')) == []
    assert list(manager.state_root.glob('selected-*')) == []


def test_symlink_root_refused(fixture, tmp_path):
    manager, row, selection, calls = fixture
    outside = tmp_path / 'outside'; outside.mkdir()
    manager.music_root.symlink_to(outside, target_is_directory=True)
    with pytest.raises(imp.ImportFailure, match='Symlink'): manager.import_one(selection)
    assert list(outside.iterdir()) == [] and not calls


def test_partial_failure_retry_only_failed_and_job_idempotency(fixture):
    manager, row, selection, calls = fixture
    output = io.BytesIO()
    with wave.open(output, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\x01\x00' * 8000)
    second_audio = output.getvalue()
    second = copy.deepcopy(row); second.update(id='commons:File:Second.wav', provider_item_id='File:Second.wav', filename='Second.wav', sha1=hashlib.sha1(second_audio).hexdigest(), size_bytes=len(second_audio))
    second['provenance']['canonical_media_url'] = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/Second.wav'
    sel2 = {k: second[k] for k in ['provider', 'provider_item_id', 'id']}; sel2['review_fingerprint'] = imp.fingerprint(second)
    manager.resolver = lambda provider, identifier: [copy.deepcopy(row if identifier == row['provider_item_id'] else second)]
    failed = [False]
    def download(item, path, progress):
        calls.append(item['id'])
        if item['id'] == second['id'] and not failed[0]:
            failed[0] = True; raise imp.ImportFailure('Fixture temporary source failure')
        data = second_audio if item['id'] == second['id'] else wav()
        path.write_bytes(data); progress(len(data), len(data)); return {'fixture': True}
    manager.downloader = download
    request = str(uuid.uuid4())
    job = manager.submit(request, [selection, sel2], background=False)
    assert job['state'] == 'partial' and [i['state'] for i in job['items']] == ['imported', 'failed']
    assert manager.submit(request, [selection, sel2], background=False)['state'] == 'partial'
    done = manager.submit(request, [selection, sel2], retry=True, background=False)
    assert done['state'] == 'complete' and calls.count(row['id']) == 1 and calls.count(second['id']) == 2
    assert len(list(manager.music_root.rglob('track.wav'))) == 2


@pytest.mark.parametrize('url', ['http://upload.wikimedia.org/wikipedia/commons/a/ab/Fixture.wav',
    'https://127.0.0.1/wikipedia/commons/a/ab/Fixture.wav', 'https://upload.wikimedia.org.evil.test/wikipedia/commons/a/ab/Fixture.wav',
    'https://upload.wikimedia.org/wikipedia/commons/a/ab/Fixture.wav?redirect=http://127.0.0.1'])
def test_media_redirect_ssrf_rejected(fixture, url):
    _, row, _, _ = fixture
    with pytest.raises(imp.ImportFailure): imp.validated_url(row, url)


def test_private_dns_refused(monkeypatch):
    monkeypatch.setattr(imp.socket, 'getaddrinfo', lambda *args, **kwargs: [(2, 1, 6, '', ('127.0.0.1', 443))])
    with pytest.raises(imp.ImportFailure): imp.public_addresses('upload.wikimedia.org')


def test_download_stream_verifies_mime_size_checksum_and_redirect(fixture, monkeypatch, tmp_path):
    _, row, _, _ = fixture
    payload = wav(); mode = ['ok']; connections = []
    class Response:
        status = 200
        def __init__(self): self.body = io.BytesIO(payload)
        def getheader(self, key):
            return {'Content-Type': 'text/html' if mode[0] == 'html' else 'audio/wav', 'Content-Length': str(len(payload)),
                    'Location': 'https://127.0.0.1/private', 'Retry-After': '120'}.get(key)
        def read(self, size): return self.body.read(size)
    class Connection:
        def __init__(self, host, ip): connections.append((host, ip))
        def request(self, *args, **kwargs): pass
        def getresponse(self):
            r = Response(); r.status = {'redirect': 302, 'busy': 429}.get(mode[0], 200); return r
        def close(self): pass
    monkeypatch.setattr(imp, 'public_addresses', lambda host: ['8.8.8.8'])
    monkeypatch.setattr(imp, 'PinnedHTTPS', Connection)
    receipt = imp.download(row, tmp_path / 'valid.wav', lambda *args: None)
    assert receipt['source_sha1'] == row['sha1'] and connections == [('upload.wikimedia.org', '8.8.8.8')]
    mode[0] = 'html'
    with pytest.raises(imp.ImportFailure, match='MIME'): imp.download(row, tmp_path / 'html.wav', lambda *args: None)
    mode[0] = 'redirect'
    with pytest.raises(imp.ImportFailure): imp.download(row, tmp_path / 'redirect.wav', lambda *args: None)
    mode[0] = 'busy'; imp.COOLDOWNS.clear()
    with pytest.raises(imp.SourceBusy): imp.download(row, tmp_path / 'busy.wav', lambda *args: None)
    before = len(connections)
    with pytest.raises(imp.SourceBusy): imp.download(row, tmp_path / 'busy2.wav', lambda *args: None)
    assert len(connections) == before
    imp.COOLDOWNS.clear()


def test_corrupt_existing_import_is_not_overwritten(fixture):
    manager, _, selection, calls = fixture
    result = manager.import_one(selection); audio = manager.music_root / result['path']; audio.write_bytes(b'changed')
    with pytest.raises(imp.ImportFailure, match='integrity'): manager.import_one(selection)
    assert audio.read_bytes() == b'changed' and len(calls) == 1


def test_different_source_id_identical_content_is_deduplicated_by_sha256(fixture):
    manager, row, selection, calls = fixture
    first = manager.import_one(selection)
    row.update(id='commons:File:Alternate.wav', provider_item_id='File:Alternate.wav', filename='Alternate.wav')
    row['provenance']['canonical_media_url'] = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/Alternate.wav'
    other = {k: row[k] for k in ['provider', 'provider_item_id', 'id']}; other['review_fingerprint'] = imp.fingerprint(row)
    second = manager.import_one(other)
    assert second['state'] == 'duplicate' and second['path'] == first['path'] and len(calls) == 2
    assert len(list(manager.music_root.rglob('track.wav'))) == 1


def test_interrupted_job_requires_explicit_retry(fixture):
    manager, _, selection, calls = fixture
    request = str(uuid.uuid4()); manager.dirs()
    imp.save_json(manager.state_root / 'jobs' / (request + '.json'), {'id': request, 'selections': [selection], 'state': 'running', 'items': [{'id': selection['id'], 'state': 'downloading'}]})
    assert manager.status(request)['state'] == 'interrupted' and not calls
    job = manager.submit(request, [selection], retry=True, background=False)
    assert job['state'] == 'complete' and len(calls) == 1


def test_get_never_starts_import_and_payload_is_ids_only(fixture):
    from types import SimpleNamespace
    from urllib.parse import urlsplit
    manager, _, selection, calls = fixture
    handler = SimpleNamespace(headers={}, rfile=io.BytesIO())
    respond = lambda h, data, status=200: (status, data)
    assert imp.handle_http(handler, urlsplit('/biggy-music/discovery/imports'), 'GET', respond)[0] == 405
    selection['url'] = 'https://evil.test/file'
    with pytest.raises(imp.ImportFailure): manager.submit(str(uuid.uuid4()), [selection], background=False)
    assert not calls


def test_existing_proxy_to_async_selected_job_and_status(fixture, monkeypatch):
    import types
    import sys
    import time
    from urllib.parse import urlsplit
    from api import biggy_music as proxy
    manager, _, selection, calls = fixture
    monkeypatch.setattr(imp, 'MANAGER', manager)
    routes = types.ModuleType('api.routes'); routes.j = lambda h, data, status=200: (status, data)
    monkeypatch.setitem(sys.modules, 'api.routes', routes)
    request_id = str(uuid.uuid4())
    payload = json.dumps({'action': 'import_selected', 'request_id': request_id, 'selections': [selection]}).encode()
    def handler():
        return types.SimpleNamespace(headers={'Host': 'localhost', 'Origin': 'http://localhost', 'Content-Type': 'application/json', 'Content-Length': str(len(payload))}, rfile=io.BytesIO(payload))
    status, job = proxy.handle_http(handler(), urlsplit('/biggy-music/discovery/imports'), 'POST')
    assert status == 202 and job['id'] == request_id
    for _ in range(100):
        status, job = proxy.handle_http(handler(), urlsplit('/biggy-music/discovery/imports/' + request_id), 'GET')
        if job['state'] != 'running': break
        time.sleep(0.05)
    assert status == 200 and job['state'] == 'complete' and job['items'][0]['state'] == 'imported'
    assert proxy.handle_http(handler(), urlsplit('/biggy-music/discovery/imports'), 'POST')[0] == 202
    assert len(calls) == 1


def index_import_fixture(manager, tmp_path):
    config = tmp_path / 'fixture.toml'; data = tmp_path / 'db'
    config.write_text('MusicFolder = ' + json.dumps(str(manager.music_root)) + '\nDataFolder = ' + json.dumps(str(data)) + '\nFFmpegPath = ' + json.dumps(imp.FFMPEG) + '\nLogLevel = "error"\n')
    import os
    env = {k: v for k, v in os.environ.items() if not k.startswith('ND_')}
    # The scan CLI expects migrated schema. Initialize an isolated loopback-only
    # fixture process, never the production service or its database/accounts.
    import socket
    import time
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    with config.open('a') as handle:
        handle.write('\nEnableExternalServices = false\n')
    with (tmp_path / 'fixture-server.log').open('wb') as log:
        server = subprocess.Popen(['/opt/homebrew/bin/navidrome', '--configfile', str(config), '--address', '127.0.0.1', '--port', str(port)], env=env, stdout=log, stderr=log)
        try:
            database = data / 'navidrome.db'
            for _ in range(50):
                if database.exists():
                    with sqlite3.connect(database) as connection:
                        if connection.execute("SELECT count(*) FROM sqlite_master WHERE name='user_library'").fetchone()[0] and connection.execute('SELECT count(*) FROM library').fetchone()[0] > 0: break
                time.sleep(0.1)
            scan = subprocess.run(['/opt/homebrew/bin/navidrome', '--configfile', str(config), 'scan'], env=env, capture_output=True, timeout=30)
            (tmp_path / 'scan-stdout.log').write_bytes(scan.stdout)
            (tmp_path / 'scan-stderr.log').write_bytes(scan.stderr)
            assert scan.returncode == 0
        finally:
            server.terminate(); server.wait(timeout=10)
    database = data / 'navidrome.db'
    assert database.exists()
    return database


def test_actual_navidrome_indexes_synthetic_import(fixture, tmp_path):
    manager, row, selection, calls = fixture
    result = manager.import_one(selection)
    database = index_import_fixture(manager, tmp_path)
    with sqlite3.connect(database) as connection:
        rows = connection.execute('SELECT title,artist,album,path FROM media_file').fetchall()
    assert len(rows) == 1 and rows[0][0] == row['title'] and rows[0][1] == 'Fixture Player'
    assert imp.library_visibility(result['path'], database)


def test_album_identity_is_part_of_review_fingerprint(fixture):
    _, row, selection, _ = fixture
    row['album'] = 'Changed album'
    assert imp.fingerprint(row) != selection['review_fingerprint']


def test_explicit_album_artist_and_missing_artwork_sidecar(fixture):
    manager, row, selection, _ = fixture
    row.update(album='Fixture Shared Album', album_artist='Fixture Ensemble')
    selection['review_fingerprint'] = imp.fingerprint(row)
    result = manager.import_one(selection)
    manifest = json.loads((manager.music_root / result['path']).with_name('attribution.json').read_text())
    assert manifest['tags']['album_artist'] == 'Fixture Ensemble'
    assert manifest['tags']['artwork']['status'] == 'unqualified'
    assert manifest['tags']['artwork']['display'] == 'Navidrome native placeholder'
    assert not list(manager.music_root.rglob('*.jpg')) and not list(manager.music_root.rglob('*.png'))


def test_singles_do_not_merge_into_a_provider_wide_album(fixture):
    manager, row, selection, _ = fixture
    first = manager.import_one(selection)
    manifest = json.loads((manager.music_root / first['path']).with_name('attribution.json').read_text())
    assert row['title'] in manifest['tags']['album'] and row['provider_item_id'] in manifest['tags']['album']


def test_native_navidrome_album_grouping_and_missing_art_fallback(fixture, tmp_path):
    manager, row, selection, calls = fixture
    row.update(album='Fixture Shared Album', album_artist='Fixture Ensemble', artist='Fixture Player One')
    selection['review_fingerprint'] = imp.fingerprint(row)
    manager.import_one(selection)
    audio = bytearray(wav()); audio[-1] = 1
    second = copy.deepcopy(row)
    second.update(id='commons:File:AlbumTwo.wav', provider_item_id='File:AlbumTwo.wav', filename='AlbumTwo.wav', title='Second Album Track', artist='Fixture Player Two', sha1=hashlib.sha1(audio).hexdigest())
    second['provenance']['canonical_media_url'] = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/AlbumTwo.wav'
    manager.resolver = lambda *args: [copy.deepcopy(second)]
    def download(item, path, progress):
        path.write_bytes(audio); progress(len(audio),len(audio)); return {'fixture': True}
    manager.downloader = download
    other = {k: second[k] for k in ['provider','provider_item_id','id']}
    other['review_fingerprint'] = imp.fingerprint(second)
    manager.import_one(other)
    database = index_import_fixture(manager, tmp_path)
    with sqlite3.connect(database) as connection:
        tracks = connection.execute('SELECT album_id,album,album_artist,has_cover_art FROM media_file').fetchall()
        albums = connection.execute('SELECT id,name,album_artist,song_count,embed_art_path FROM album').fetchall()
    assert len(tracks) == 2 and len({r[0] for r in tracks}) == 1
    assert len(albums) == 1 and albums[0][1:4] == ('Fixture Shared Album','Fixture Ensemble',2)
    assert not albums[0][4] and all(not r[3] for r in tracks)


def test_wav_album_tags_preserve_decoded_pcm(fixture):
    manager, row, selection, _ = fixture
    row.update(album='Unicode Album — α',album_artist='Ensemble α')
    selection['review_fingerprint'] = imp.fingerprint(row)
    result = manager.import_one(selection)
    with wave.open(io.BytesIO(wav()), 'rb') as source:
        original = source.readframes(source.getnframes())
    with wave.open(str(manager.music_root / result['path']), 'rb') as tagged:
        assert tagged.readframes(tagged.getnframes()) == original


def test_ia_explicit_album_artist_is_retained_without_guessing_creator_role():
    data = {'metadata': {'mediatype':'audio','title':'Fixture Concert','creator':'Composer credit','albumartist':'Explicit Ensemble','licenseurl':'https://creativecommons.org/licenses/by/4.0/'},
            'files':[{'name':'track.wav','format':'WAVE','size':'16044','sha1':'a'*40}]}
    row = discovery.normalize_ia('album-fixture',data)[0]
    assert row['album_artist'] == 'Explicit Ensemble' and row['artist'] == ''
    assert row['provenance']['album_artist_evidence'] == 'Explicit Ensemble'
    data['metadata'].pop('albumartist')
    assert discovery.normalize_ia('album-fixture',data)[0]['album_artist'] == ''
