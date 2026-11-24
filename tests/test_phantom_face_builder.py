"""Phantom face builder (Rick 2026-11-24): designs are cleaned, generate valid Watch Face Format, and never touch
hand-written faces. The generator lives in the Phantom project; these tests are skipped where it is not present."""
import base64
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from api import phantom_face_builder as builder

pytestmark = pytest.mark.skipif(not (builder.FACES / 'face_design.py').exists(), reason='Phantom watchfaces project not on this machine')


@pytest.fixture()
def library(tmp_path, monkeypatch):
    """A throwaway face library that still uses the real generator and renderer."""
    real = builder.FACES
    for name in ('face_design.py', 'face_helpers.py', 'render_preview.py', 'face_import.py'):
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


def _png(color=(255, 130, 0, 255), size=(600, 300)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGBA', size, color).save(buf, 'PNG')
    return buf.getvalue()


def test_show_hide_rules_wrap_the_part_and_drive_the_preview(library):
    fd = _fd()
    design = fd.clean({'name': 'R', 'layers': [
        {'type': 'ring', 'r': 200, 'fill': '#ff0000', 'rule': 'battery_below', 'rule_n': 20},
        {'type': 'text', 'text': 'NIGHT', 'rule': 'hours', 'rule_from': 19, 'rule_to': 7},
        {'type': 'hands', 'rule': 'battery_below'}, {'type': 'ring', 'rule': 'rm -rf'}]})
    assert [l['rule'] for l in design['layers']] == ['battery_below', 'hours', 'always', 'always']
    fd.generate(design, library / 'faces' / 'r', preview=False)
    xml = (library / 'faces' / 'r' / 'res/raw/watchface.xml').read_text()
    assert '<![CDATA[[BATTERY_PERCENT] < 20]]>' in xml and '<![CDATA[[HOUR_0_23] >= 19 || [HOUR_0_23] < 7]]>' in xml
    assert xml.count('<Compare expression="show">') == 2
    ET.fromstring(xml)
    low = builder.preview(design, at=[12, 0, 0], battery=10)
    high = builder.preview(design, at=[12, 0, 0], battery=90)
    night = builder.preview(design, at=[23, 0, 0], battery=90)
    assert low != high and night != high          # the red disc shows only below 20 %, NIGHT only overnight


def test_wearer_styles_need_two_styles_and_a_part_that_follows(library):
    fd = _fd()
    styles = [{'name': 'Green', 'color': '#4ecca3'}, {'name': "Rick's <Amber>", 'color': '#ffb347'}]
    plain = fd.clean({'name': 'S', 'styles': styles, 'layers': [{'type': 'ring'}]})
    fd.generate(plain, library / 'faces' / 's0', preview=False)
    assert 'UserConfigurations' not in (library / 'faces' / 's0' / 'res/raw/watchface.xml').read_text()
    design = fd.clean({'name': 'S', 'styles': styles, 'layers': [{'type': 'ring', 'themed': True, 'r': 150, 'thickness': 30}, {'type': 'hands', 'themed': True}]})
    assert design['layers'][1]['themed'] is False                      # hands carry no style colour
    fd.generate(design, library / 'faces' / 's', preview=False)
    xml = (library / 'faces' / 's' / 'res/raw/watchface.xml').read_text()
    assert '<ColorOption id="1" displayName="style_1" colors="#ffffb347" />' in xml
    assert '<Stroke color="[CONFIGURATION.accent.0]" thickness="30" />' in xml
    strings = (library / 'faces' / 's' / 'res/values/strings.xml').read_text()
    assert 'name="accent_label"' in strings and "Rick\\'s &lt;Amber&gt;" in strings
    ET.fromstring(strings)
    assert builder.preview(design, style=0) != builder.preview(design, style=1)


def test_picture_is_re_encoded_stored_once_and_copied_into_the_face(library):
    first = builder.image(_png())
    assert first['ok'] and (first['w'], first['h']) == (450, 225)      # shrunk to fit the face
    assert builder.image(_png())['id'] == first['id']
    assert len(list((library / 'images').iterdir())) == 1
    assert not builder.image(b'<svg onload=alert(1)>')['ok'] and not builder.image(b'')['ok']
    made = builder.save({'name': 'Pic', 'layers': [{'type': 'image', 'image': first['id'], 'w': 900, 'h': 450},
                                                   {'type': 'image', 'image': '../../../etc/passwd'},
                                                   {'type': 'image', 'image': 'f' * 16}]}, new=True)
    assert made['ok'] and [l['image'] for l in made['design']['layers']] == [first['id'], '', '']
    face = library / 'faces' / 'pic'
    assert (face / 'res/drawable-nodpi' / ('img_%s.png' % first['id'])).exists()
    xml = (face / 'res/raw/watchface.xml').read_text()
    assert xml.count('<PartImage') == 1 and '<Image resource="img_%s" />' % first['id'] in xml


def _source_zip(xml, extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('MyFace/AndroidManifest.xml', '<manifest package="com.someone.else"/>')
        z.writestr('MyFace/res/raw/watchface.xml', xml)
        z.writestr('MyFace/res/drawable/bg.png', _png(size=(40, 40)))
        z.writestr('MyFace/res/drawable/Bad Name!.png', _png(size=(4, 4)))
        z.writestr('MyFace/res/values/strings.xml', '<resources><string name="color_label">Colour</string></resources>')
        z.writestr('MyFace/classes.dex', b'not wanted')
        z.writestr('../../escape.txt', b'no')
        for name, body in extra:
            z.writestr(name, body)
    return buf.getvalue()


FACE_XML = ('<WatchFace width="450" height="450"><Metadata key="CLOCK_TYPE" value="DIGITAL" />'
            '<Scene backgroundColor="#ff000000"><PartImage x="0" y="0" width="40" height="40"><Image resource="bg" /></PartImage></Scene></WatchFace>')


def test_import_reads_only_face_format_parts(library):
    fi = builder._mod('face_import')
    xml, resources, strings = fi.read_archive(_source_zip(FACE_XML))
    assert sorted(resources) == [('drawable', 'bg', 'png')] and strings == {'color_label': 'Colour'}
    face = library / 'faces' / 'imp'
    fi.write_face(face, 'My Face', 'local.biggy.phantom.watchfacepush.imp', xml, resources, strings)
    assert sorted(p.relative_to(face).as_posix() for p in face.rglob('*') if p.is_file()) == [
        'AndroidManifest.xml', 'imported.json', 'res/drawable-nodpi/bg.png', 'res/raw/watchface.xml',
        'res/values/strings.xml', 'res/xml/watch_face_info.xml']
    manifest = (face / 'AndroidManifest.xml').read_text()
    assert 'local.biggy.phantom.watchfacepush.imp' in manifest and 'com.someone.else' not in manifest
    assert not (library / 'escape.txt').exists() and not (library.parent / 'escape.txt').exists()
    for bad, why in ((b'not a zip', 'not an .apk'), (_source_zip('<!DOCTYPE x [<!ENTITY a "b">]>' + FACE_XML), 'not allowed'),
                     (_source_zip('<NotAFace/>'), 'not a Watch Face Format'), (_source_zip('\x03\x00binary'), 'compiled or damaged')):
        with pytest.raises(fi.ImportRefused, match=why):
            fi.read_archive(bad)
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, 'w') as z:
        z.writestr('readme.txt', 'x')
    with pytest.raises(fi.ImportRefused, match='No watch face'):
        fi.read_archive(empty.getvalue())


def test_rpc_uploads_reject_bad_base64(library):
    assert builder.rpc({'op': 'design_image', 'data_b64': '!!!'})['ok'] is False
    good = builder.rpc({'op': 'design_image', 'data_b64': base64.b64encode(_png()).decode()})
    assert good['ok'] and len(good['id']) == 16


def test_preview_is_a_png_and_respects_always_on(library):
    design = {'name': 'P', 'layers': [{'type': 'ring', 'r': 200, 'aod': False, 'fill': '#ffffff'}, {'type': 'hands'}]}
    normal = builder.preview(design, at=[10, 8, 32], battery=50)
    ambient = builder.preview(design, at=[10, 8, 32], battery=50, ambient=True)
    assert normal[:4] == b'\x89PNG' and ambient[:4] == b'\x89PNG' and normal != ambient
    assert builder.preview(design, at='bad', battery='bad')[:4] == b'\x89PNG'      # bad preview settings fall back to now
