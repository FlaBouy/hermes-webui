import base64,fcntl,json,os,uuid
from unittest.mock import Mock
import pytest
from api import biggy_music_artwork as art
if __package__:
 from .test_music_artwork import fixture,png
else:
 from test_music_artwork import fixture,png


def imported(fixture):
 manager,row,selection,calls=fixture
 job=manager.submit(str(uuid.uuid4()),[selection],background=False)
 return manager,row,job


def test_retained_job_exposes_safe_artwork_identity_without_source(fixture):
 manager,row,job=imported(fixture)
 manager.resolver=Mock(side_effect=AssertionError('No provider request to resume artwork'))
 result=manager.status(job['id']);record=result['items'][0]['saved_record']
 assert record['id']==row['id'] and record['provider']==row['provider']
 assert record['provider_item_id']==row['provider_item_id'] and record['album']==row['album']
 manager.resolver.assert_not_called()


def test_credit_retained_duplicate_and_no_overwrite(fixture):
 manager,row,job=imported(fixture)
 image={'mime':'image/png','data':base64.b64encode(png()).decode(),'credit':'Fixture creator — CC BY 3.0 — https://example.test/cover'}
 result=art.attach(job['id'],row['id'],image,manager)
 side=manager.music_root/result['cover_path'];side=side.with_name('biggy-artwork.json')
 before=side.read_bytes();assert json.loads(before)['credit']==image['credit']
 assert art.attach(job['id'],row['id'],image,manager)['state']=='duplicate'
 assert side.read_bytes()==before
 changed={**image,'data':base64.b64encode(png(90)).decode()}
 with pytest.raises(art.ArtworkFailure,match='not overwritten'):art.attach(job['id'],row['id'],changed,manager)
 assert side.read_bytes()==before


@pytest.mark.parametrize('credit',[123,'a'*1501,'bad\x00credit'])
def test_invalid_credit_never_reaches_decode_or_writer(credit):
 with pytest.raises(art.ArtworkFailure,match='credit'):art.decode_image({'mime':'image/png','data':base64.b64encode(png()).decode(),'credit':credit})


def test_busy_import_lock_is_bounded_no_artwork_write(fixture):
 manager,row,job=imported(fixture)
 fd=os.open(manager.state_root/'import.lock',os.O_RDWR)
 try:
  fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  with pytest.raises(art.ArtworkFailure,match='Another music operation'):art.attach(job['id'],row['id'],{'mime':'image/png','data':base64.b64encode(png()).decode()},manager)
 finally:os.close(fd)
 assert not list(manager.music_root.glob('Biggy Imports/*/cover.png'))


def test_recent_imports_and_native_album_ids_require_no_provider(fixture):
 manager,row,job=imported(fixture)
 manager.resolver=Mock(side_effect=AssertionError('No source request'))
 manager.visible=lambda path:True
 manager.details=lambda path:{'library_track_id':'song-fixture','library_album_id':'album-fixture'}
 latest=manager.recent()['jobs'];assert latest[0]['id']==job['id']
 status=manager.status(job['id']);assert status['items'][0]['library_album_id']=='album-fixture'
 manager.resolver.assert_not_called()


@pytest.mark.parametrize('host',['ia601308.us.archive.org','dn601308.us.archive.org','dn710303.ca.archive.org','dn123.eu.archive.org'])
def test_documented_provider_cdn_family_keeps_exact_asset_binding(host):
 from api import biggy_music_import as imp
 row={'provider':'ia','provider_item_id':'recording','filename':'track.ogg'}
 assert imp.validated_url(row,'https://'+host+'/0/items/recording/track.ogg')
 with pytest.raises(imp.ImportFailure):imp.validated_url(row,'https://'+host+'/0/items/other/track.ogg')


@pytest.mark.parametrize('host',['dn601308.us.archive.org.evil.test','dn601308.unknown.archive.org','dn.us.archive.org','login.archive.org','127.0.0.1'])
def test_cdn_lookalikes_and_unknown_hosts_refused(host):
 from api import biggy_music_import as imp
 with pytest.raises(imp.ImportFailure):imp.validated_url({'provider':'ia','provider_item_id':'recording','filename':'track.ogg'},'https://'+host+'/0/items/recording/track.ogg')


def test_corrupt_optional_artwork_metadata_keeps_base_import_status(fixture):
 manager,row,job=imported(fixture)
 target=manager.music_root/job['items'][0]['path']
 target.with_name('cover.png').write_bytes(b'fixture-only')
 target.with_name('biggy-artwork.json').write_text('{interrupted invalid JSON')
 status=manager.status(job['id'])
 assert status['state']=='complete' and status['items'][0]['state']=='imported'
 assert 'needs review' in status['items'][0]['artwork_notice']
 assert target.is_file()
