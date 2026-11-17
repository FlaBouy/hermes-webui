import base64
import hashlib
import json
import sqlite3
import struct
import uuid
import zlib

import pytest
from api import biggy_music_artwork as art
from api import biggy_music_discovery as discovery
if __package__:
    from .test_selected_imports import fixture as fixture_base, index_import_fixture
else:
    from test_selected_imports import fixture as fixture_base, index_import_fixture


fixture = fixture_base


def png(color=40):
    def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',8,8,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\x00'+bytes([color,100,180])*8)*8))+chunk(b'IEND',b'')


def image(color=40):return {'mime':'image/png','data':base64.b64encode(png(color)).decode()}


def imported(fixture):
    manager,row,selection,calls=fixture
    job=manager.submit(str(uuid.uuid4()),[selection],background=False)
    return manager,row,job


def test_explicit_image_attach_idempotent_native_album_cover(fixture,tmp_path):
    manager,row,job=imported(fixture)
    result=art.attach(job['id'],row['id'],image(),manager)
    assert result['state']=='attached' and not result['scan_requested']
    assert 'automatic scan request was unavailable' in result['note']
    cover=manager.music_root/result['cover_path'];before=cover.read_bytes()
    side=json.loads(cover.with_name('biggy-artwork.json').read_text())
    assert side['track_id']==row['id'] and side['source']=='owner-selected image'
    assert side['stored_sha256']==hashlib.sha256(before).hexdigest()
    assert art.attach(job['id'],row['id'],image(),manager)['state']=='duplicate'
    assert cover.read_bytes()==before
    database=index_import_fixture(manager,tmp_path)
    with sqlite3.connect(database) as c:
        tracks=c.execute('SELECT album_id,has_cover_art FROM media_file').fetchall()
        albums=c.execute('SELECT id,name FROM album').fetchall()
        folders=c.execute('SELECT id,image_files FROM folder').fetchall()
        album_folders=c.execute('SELECT folder_ids FROM album').fetchone()[0]
    assert len(albums)==1 and tracks[0][0]==albums[0][0]
    cover_folder=next(folder for folder,images in folders if 'cover.png' in json.loads(images))
    assert cover_folder in album_folders, 'Native album is not associated with its cover folder'


def test_different_existing_artwork_never_overwritten(fixture):
    manager,row,job=imported(fixture)
    first=art.attach(job['id'],row['id'],image(),manager)
    p=manager.music_root/first['cover_path'];before=p.read_bytes()
    with pytest.raises(art.ArtworkFailure,match='not overwritten'):art.attach(job['id'],row['id'],image(90),manager)
    assert p.read_bytes()==before


def test_existing_unrelated_image_and_wrong_track_are_refused(fixture):
    manager,row,job=imported(fixture)
    folder=(manager.music_root/job['items'][0]['path']).parent
    (folder/'folder.jpg').write_bytes(b'existing owner artwork')
    with pytest.raises(art.ArtworkFailure,match='not overwritten'):art.attach(job['id'],row['id'],image(),manager)
    assert (folder/'folder.jpg').read_bytes()==b'existing owner artwork'
    with pytest.raises(art.ArtworkFailure):art.attach(job['id'],'unrelated',image(),manager)


def test_symlink_artwork_is_refused(fixture,tmp_path):
    manager,row,job=imported(fixture)
    other=tmp_path/'unrelated';other.write_bytes(b'unchanged')
    (manager.music_root/job['items'][0]['path']).with_name('cover.png').symlink_to(other)
    with pytest.raises(art.ArtworkFailure):art.attach(job['id'],row['id'],image(),manager)
    assert other.read_bytes()==b'unchanged'


def test_interrupted_artwork_commit_retry_only_exact_image(fixture):
    manager,row,job=imported(fixture)
    result=art.attach(job['id'],row['id'],image(),manager)
    p=manager.music_root/result['cover_path'];p.unlink()
    assert art.attach(job['id'],row['id'],image(),manager)['state']=='attached'
    p.unlink()
    with pytest.raises(art.ArtworkFailure,match='attribution differs'):art.attach(job['id'],row['id'],image(90),manager)


@pytest.mark.parametrize('data',[{'mime':'image/svg+xml','data':'PHN2Zz4='},{'mime':'image/png','data':'not base64'},
    {'mime':'image/jpeg','data':base64.b64encode(png()).decode()},{'mime':'image/png','data':base64.b64encode(b'<html>').decode()},
    {'mime':'image/png','data':'a'*(art.MAX_IMAGE*2)},{'mime':'image/png','data':'','url':'https://evil.test/a.png'}])
def test_invalid_formats_sizes_and_urls_are_rejected(data):
    with pytest.raises(art.ArtworkFailure):art.decode_image(data)


def test_changed_saved_album_binding_refused(fixture):
    manager,row,job=imported(fixture)
    side=(manager.music_root/job['items'][0]['path']).with_name('attribution.json')
    data=json.loads(side.read_text());data['file_id']='some-other-recording';side.write_text(json.dumps(data))
    with pytest.raises(art.ArtworkFailure,match='saved album differs'):art.attach(job['id'],row['id'],image(),manager)


def policy_item(source='AUD audience microphones'):
    return {'metadata':{'creator':'Jack Johnson','mediatype':'audio','collection':['JackJohnson','etree'],'source':source},
            'files':[{'name':'fixture.mp3','format':'VBR MP3','size':'1000','sha1':'a'*40}]}


def policy_evidence():
    return [{'identifier':'JackJohnson','rights_sha256':'8121a84b72efb2321de41858bb49698cdbeb7a61a29af7f35fcb854d564a8c48','parent_collections':['etree']}]


def test_audited_artist_download_policy_does_not_require_cc():
    data=policy_item();rows=discovery.normalize_ia('fixture',data)
    assert not rows[0]['eligible']
    discovery.apply_artist_download_policy(rows,data['metadata'],policy_evidence())
    assert rows[0]['eligible'] and rows[0]['license']=='Artist-authorized personal download'
    assert rows[0]['provenance']['download_permission']['scope']=='live audience recording; personal noncommercial download only'


@pytest.mark.parametrize('change',['board','matrix','missing-source','wrong-artist','wrong-policy','missing-collection','item-restriction'])
def test_artist_policy_scope_and_changes_fail_closed(change):
    data=policy_item();evidence=policy_evidence()
    if change=='board':data['metadata']['source']='AUD + SBD soundboard'
    if change=='matrix':data['metadata']['source']='audience matrix'
    if change=='missing-source':data['metadata']['source']=''
    if change=='wrong-artist':data['metadata']['creator']='Counting Crows'
    if change=='wrong-policy':evidence[0]['rights_sha256']='0'*64
    if change=='missing-collection':data['metadata']['collection']=['audio_music']
    if change=='item-restriction':data['metadata']['rights']='Do not download this recording'
    rows=discovery.normalize_ia('fixture',data);discovery.apply_artist_download_policy(rows,data['metadata'],evidence)
    assert not rows[0]['eligible']


def test_artwork_http_explicit_action_and_existing_origin_guard(fixture,monkeypatch):
    import io,types,sys
    from urllib.parse import urlsplit
    from api import biggy_music as proxy
    manager,row,job=imported(fixture)
    monkeypatch.setattr(art.music,'MANAGER',manager)
    routes=types.ModuleType('api.routes');routes.j=lambda handler,data,status=200:(status,data)
    monkeypatch.setitem(sys.modules,'api.routes',routes)
    payload=json.dumps({'action':'attach_album_artwork','job_id':job['id'],'track_id':row['id'],'image':image()}).encode()
    def handler(origin='http://localhost'):
        return types.SimpleNamespace(headers={'Host':'localhost','Origin':origin,'Content-Type':'application/json','Content-Length':str(len(payload))},rfile=io.BytesIO(payload))
    path=urlsplit('/biggy-music/discovery/artwork')
    assert proxy.handle_http(handler('https://evil.test'),path,'POST')[0]==403
    assert proxy.handle_http(handler(),path,'GET')[0]==405
    status,result=proxy.handle_http(handler(),path,'POST')
    assert status==200 and result['state']=='attached'


def test_invalid_job_and_oversized_artwork_request_never_attaches(monkeypatch):
    import io,types
    from urllib.parse import urlsplit
    monkeypatch.setattr(art,'attach',lambda *args:pytest.fail('Invalid request called artwork writer'))
    path=urlsplit('/biggy-music/discovery/artwork');respond=lambda h,d,status=200:(status,d)
    for value in [None,42,'../../other','not-a-job']:
        body=json.dumps({'action':'attach_album_artwork','job_id':value,'track_id':'fixture','image':image()}).encode()
        h=types.SimpleNamespace(headers={'Origin':'http://localhost','Content-Type':'application/json','Content-Length':str(len(body))},rfile=io.BytesIO(body))
        assert art.handle_http(h,path,'POST',respond)[0]==400
    h=types.SimpleNamespace(headers={'Origin':'http://localhost','Content-Type':'application/json','Content-Length':str(art.MAX_REQUEST+1)},rfile=io.BytesIO())
    assert art.handle_http(h,path,'POST',respond)[0]==400


def test_pixel_bomb_is_rejected_before_image_write(tmp_path):
    def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
    data=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',50000,50000,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\x00'*4))+chunk(b'IEND',b'')
    with pytest.raises(art.ArtworkFailure):art.normalized_image(data,'image/png',tmp_path)
    assert not (tmp_path/'cover.png').exists()


def test_etree_artist_recordings_use_verified_audio_format_and_policy():
    data=policy_item();data['metadata']['mediatype']='etree'
    rows=discovery.normalize_ia('fixture',data)
    assert len(rows)==1 and not rows[0]['eligible']
    discovery.apply_artist_download_policy(rows,data['metadata'],policy_evidence())
    assert rows[0]['eligible']
    data['files'][0].pop('format')
    rows=discovery.normalize_ia('fixture',data);discovery.apply_artist_download_policy(rows,data['metadata'],policy_evidence())
    assert not rows[0]['eligible']
