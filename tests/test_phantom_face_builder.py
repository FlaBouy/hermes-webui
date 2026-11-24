"""Phantom face builder (Rick 2026-11-24): designs are cleaned, generate valid Watch Face Format, and never touch
hand-written faces. The generator lives in the Phantom project; these tests are skipped where it is not present."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from api import phantom_face_builder as builder

pytestmark = pytest.mark.skipif(not (builder.FACES / 'face_design.py').exists(), reason='Phantom watchfaces project not on this machine')


@pytest.fixture()
def library(tmp_path, monkeypatch):
    """A throwaway face library that still uses the real generator and renderer."""
    real = builder.FACES
    for name in ('face_design.py', 'face_helpers.py', 'render_preview.py'):
        (tmp_path / name).write_bytes((real / name).read_bytes())
    (tmp_path / 'faces').mkdir()
    monkeypatch.setattr(builder, 'FACES', tmp_path)
    monkeypatch.setattr(builder, '_mods', {})
    return tmp_path


def _fd():
    return builder._mod('face_design')


def test_presets_generate_well_formed_faces(library):
    for kind in ('analog', 'digital', 'blank'):
        design = _fd().preset(kind)
        clean, package = _fd().generate(design, library / 'faces' / ('p-' + kind))
        face = library / 'faces' / ('p-' + kind)
        root = ET.parse(face / 'res/raw/watchface.xml').getroot()
        assert root.tag == 'WatchFace' and root.get('width') == '450'
        assert package.startswith('local.biggy.phantom.watchfacepush.')
        assert package in (face / 'AndroidManifest.xml').read_text()
        assert (face / 'res/drawable-nodpi/preview.png').read_bytes()[:4] == b'\x89PNG'
        assert json.loads((face / 'design.json').read_text()) == clean


def test_clean_keeps_only_known_fields_in_range():
    fd = _fd()
    design = fd.clean({'name': 'x' * 90, 'id': '../../etc', 'background': 'red', 'layers': [
        {'type': 'text', 'x': 99999, 'y': 'nope', 'size': -4, 'color': '#12', 'text': 'a\x00b' + 'z' * 200, 'evil': '<x/>'},
        {'type': 'launch-anything'}, 'junk', {'type': 'button', 'target': 'com.bad/.Thing'}]})
    assert len(design['name']) == 30 and fd.ID.match(design['id']) and design['background'] == '#000000'
    text, button = design['layers']
    assert text['x'] == 450 and text['y'] == 225 and text['size'] == 8 and text['color'] == '#ffffff'
    assert '\x00' not in text['text'] and len(text['text']) == 60 and 'evil' not in text
    assert button['target'] == 'talk'            # a button can only open the targets the builder knows


def test_text_tags_become_template_parameters_and_markup_is_escaped(library):
    fd = _fd()
    design = fd.clean({'name': 'T', 'layers': [{'type': 'text', 'text': '50% {DAY_OF_WEEK_S} <b> {BATTERY_PERCENT} {NOT_A_TAG}'}]})
    fd.generate(design, library / 'faces' / 't', preview=False)
    xml = (library / 'faces' / 't' / 'res/raw/watchface.xml').read_text()
    assert '50%% %s &lt;b&gt; %d {NOT_A_TAG}' in xml
    assert xml.count('<Parameter expression="[DAY_OF_WEEK_S]" />') == 1 and '[BATTERY_PERCENT]' in xml
    ET.fromstring(xml)


def test_always_on_switch_and_hidden_layers(library):
    fd = _fd()
    design = fd.clean({'name': 'A', 'layers': [{'type': 'ring', 'aod': False}, {'type': 'ring', 'hidden': True, 'r': 77},
                                               {'type': 'gauge', 'source': 'SECOND'}]})
    fd.generate(design, library / 'faces' / 'a', preview=False)
    xml = (library / 'faces' / 'a' / 'res/raw/watchface.xml').read_text()
    assert xml.count('<Variant mode="AMBIENT" target="alpha" value="0" />') == 1
    assert 'width="154"' not in xml                                  # the hidden ring is not in the face
    assert '<Transform target="endAngle" value="0 + 360 * [SECOND] / 60" />' in xml


def test_save_new_then_edit_and_listing_name(library):
    made = builder.save({'name': 'My Face', 'layers': [{'type': 'hands'}]}, new=True)
    assert made['ok'] and made['face'] == 'my-face'
    again = builder.save({'name': 'My Face', 'layers': []}, new=True)
    assert again['face'] == 'my-face-2'                                # a second face of the same name does not overwrite
    design = made['design']
    design['name'] = 'Renamed'
    design['layers'].append({'type': 'text', 'text': 'HI'})
    edited = builder.save(design, new=False)
    assert edited['ok'] and edited['face'] == 'my-face' and len(edited['design']['layers']) == 2
    got = builder.get('my-face')
    assert got['ok'] and got['design']['name'] == 'Renamed' and not got['new'] and got['catalog']['types']
    assert not [p for p in (library / 'faces').iterdir() if p.name.startswith('_new-')]


def test_hand_written_faces_are_left_alone(library):
    hand = library / 'faces' / 'biggy-utility'
    hand.mkdir()
    (hand / 'AndroidManifest.xml').write_text('<manifest/>')
    assert builder.get('biggy-utility') == {'ok': False, 'error': 'That face was not made in the builder.'}
    result = builder.save({'id': 'biggy-utility', 'name': 'Biggy Utility', 'layers': []}, new=False)
    assert not result['ok'] and (hand / 'AndroidManifest.xml').read_text() == '<manifest/>'
    assert builder.save('nonsense', new=True) == {'ok': False, 'error': 'That is not a face design.'}


def test_preview_is_a_png_and_respects_always_on(library):
    design = {'name': 'P', 'layers': [{'type': 'ring', 'r': 200, 'aod': False, 'fill': '#ffffff'}, {'type': 'hands'}]}
    normal = builder.preview(design, at=[10, 8, 32], battery=50)
    ambient = builder.preview(design, at=[10, 8, 32], battery=50, ambient=True)
    assert normal[:4] == b'\x89PNG' and ambient[:4] == b'\x89PNG' and normal != ambient
    assert builder.preview(design, at='bad', battery='bad')[:4] == b'\x89PNG'      # bad preview settings fall back to now
