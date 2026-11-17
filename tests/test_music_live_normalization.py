"""Regression rows retained from actual Commons JSON, no media bytes."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('music_live_regression', ROOT / 'api/biggy_music_discovery.py')
music = importlib.util.module_from_spec(spec)
spec.loader.exec_module(music)
FIXTURE = json.loads((Path(__file__).parent / 'fixtures/music_commons_live_20261023.json').read_text())


def page(index=0):
    return copy.deepcopy(FIXTURE['pages'][index])


def test_live_recording_metadata_positive_and_credit():
    row = music.normalize_commons(page())
    assert row['eligible'] and row['license'] == 'CC BY-SA 4.0'
    assert row['artist'] == 'eldüendesüarez'
    assert row['creator_credit'] == 'Bach, JS'
    assert row['provenance']['performer_evidence'] == '(Piano Performance by eldüendesüarez)'
    assert '?' not in row['provenance']['canonical_media_url']
    assert 'utm_source=' in row['provenance']['media_url_evidence']
    assert row['download_enabled'] is False


def test_live_application_ogg_audio_alias():
    row = music.normalize_commons(page(1))
    assert row['eligible'] and row['mime'] == 'audio/ogg'
    assert row['provenance']['provider_mime'] == 'application/ogg'
    assert row['provenance']['provider_mediatype'] == 'AUDIO'
    assert row['artist'] == ''  # Own work plus Artist doesn't prove a performer role.
    assert row['creator_credit'] == 'Jason M. C., Han'


def test_live_cc0_deed_preserves_credit_and_evidence():
    row = music.normalize_commons(page(2))
    assert row['eligible'] and row['license'] == 'CC0 1.0'
    assert row['license_url'] == 'https://creativecommons.org/publicdomain/zero/1.0/'
    assert row['provenance']['license_evidence'].endswith('/deed.en')
    assert row['artist'] == '' and row['creator_credit'] == 'Mikeluisi'
    manifest = music.attribution_manifest(row)
    assert manifest['attribution']['creator_credit'] == 'Mikeluisi'
    assert manifest['attribution']['performer'] == 'Unknown'


@pytest.mark.parametrize('mime,mediatype', [('application/ogg', None), ('application/ogg', 'VIDEO'), ('video/ogg', 'AUDIO'), ('application/octet-stream', 'AUDIO'), ('text/html', 'AUDIO')])
def test_filename_never_establishes_audio(mime, mediatype):
    data = page(1); data['imageinfo'][0].update(mime=mime, mediatype=mediatype)
    assert not music.normalize_commons(data)['eligible']


@pytest.mark.parametrize('suffix', ['&url=http://127.0.0.1/', '&utm_content=original', '&utm_unknown=1', '#fragment'])
def test_unknown_or_duplicated_media_query_rejected(suffix):
    data = page(); data['imageinfo'][0]['url'] += suffix
    assert not music.normalize_commons(data)['eligible']


@pytest.mark.parametrize('url', ['https://upload.wikimedia.org.evil.test/wikipedia/commons/a/ab/test.ogg',
    'https://127.0.0.1/wikipedia/commons/a/ab/test.ogg', 'http://upload.wikimedia.org/wikipedia/commons/a/ab/test.ogg',
    'https://upload.wikimedia.org:444/wikipedia/commons/a/ab/test.ogg', 'https://upload.wikimedia.org/wikipedia/commons/a/ab/../test.ogg'])
def test_untrusted_media_host_or_path_rejected(url):
    data = page(); data['imageinfo'][0]['url'] = url
    assert not music.normalize_commons(data)['eligible']


@pytest.mark.parametrize('url', ['https://creativecommons.org/publicdomain/zero/1.0/deed.en',
    'http://creativecommons.org/publicdomain/zero/1.0/', 'https://creativecommons.org/publicdomain/zero/1.0'])
def test_documented_cc0_url_forms(url):
    assert music.license_evidence(url, '')[1]


@pytest.mark.parametrize('url', ['https://creativecommons.org.evil.test/publicdomain/zero/1.0/deed.en',
    'https://creativecommons.org/publicdomain/zero/1.0/deed.en/extra', 'https://creativecommons.org/publicdomain/zero/1.0/deed.en?license=by',
    'https://creativecommons.org/licenses/by-nc/4.0/deed.en', 'https://creativecommons.org/licenses/by-nd/4.0/deed.en'])
def test_unknown_license_forms_still_rejected(url):
    assert not music.license_evidence(url, '')[1]


def test_ia_filename_without_format_or_mime_not_eligible():
    data = {'metadata': {'mediatype': 'audio', 'licenseurl': 'https://creativecommons.org/licenses/by/4.0/'},
            'files': [{'name': 'fake.mp3', 'size': '1000', 'sha1': 'a' * 40}]}
    assert not music.normalize_ia('fixture', data)[0]['eligible']


def test_conflicting_short_license_and_unknown_restrictions_rejected():
    for field, value in [('LicenseShortName', 'CC BY-NC 4.0'), ('Restrictions', 'Unresolved additional restriction')]:
        data = page(); data['imageinfo'][0]['extmetadata'][field] = {'value': value}
        assert not music.normalize_commons(data)['eligible']


def test_mime_filename_disagreement_rejected():
    data = page(1); data['imageinfo'][0]['mime'] = 'audio/wav'
    assert not music.normalize_commons(data)['eligible']


def test_documented_cc_by_sa_deed():
    assert music.license_evidence('https://creativecommons.org/licenses/by-sa/4.0/deed.en', '')[:2] == ('CC BY-SA 4.0', True)


def test_redirect_policy_unchanged():
    with pytest.raises(ValueError, match='redirect refused'):
        music.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://127.0.0.1/private')
