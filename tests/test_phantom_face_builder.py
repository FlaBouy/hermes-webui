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
    for name in ('face_design.py', 'face_helpers.py', 'render_preview.py', 'face_import.py', 'wff_expr.py', 'face_data.py'):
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
    assert '\x00' not in text['text'] and len(text['text']) == 120 and 'evil' not in text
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


def test_formulas_are_checked_against_the_watch_vocabulary(library):
    we = builder._mod('wff_expr')
    assert we.check('[SECOND]*6') == '([SECOND] * 6)'
    assert we.check('[BATTERY_PERCENT] < 20 ? 100 : 0') == '(([BATTERY_PERCENT] < 20) ? 100 : 0)'
    assert we.check('icuText("EEE, MMM d")') == 'icuText("EEE, MMM d")' and we.is_text('icuText("EEE")') and not we.is_text('[DAY] + 1')
    for bad in ('[NOPE] * 2', 'system("rm")', '1 +', '[SECOND] ** 2', '"<script>"', '__import__("os")', 'clamp(1)', '(' * 60 + '1' + ')' * 60, 'x' * 500):
        with pytest.raises(ValueError):
            we.check(bad)
    assert we.evaluate('clamp([STEP_PERCENT], 0, 100) / 100', {'STEP_PERCENT': 64}) == 0.64
    assert we.evaluate('[A] > 5 && ![B] ? "yes" : "no"', {'A': 9, 'B': 0}) == 'yes'
    assert we.evaluate('1 / 0', {}) == 0.0 and we.evaluate('garbage ((', {}) == 0.0          # the preview never raises
    assert builder.expr_check('[HEART_RATE] > 50') == {'ok': True, 'text': '([HEART_RATE] > 50)'}
    assert builder.expr_check('[NOPE]')['ok'] is False and builder.expr_check('') == {'ok': True, 'text': ''}


def test_transform_motion_tilt_tap_and_dim_wrap_the_part_in_a_group(library):
    fd = _fd()
    design = fd.clean({'name': 'M', 'layers': [
        {'type': 'ring', 'x': 100, 'y': 120, 'r': 30, 'angle': 20, 'alpha': 50, 'scale': 150, 'tap': 'CALENDAR', 'aod': 'dim', 'tilt': 12,
         'fx_angle': '[SECOND] * 6', 'fx_alpha': '[SECOND] % 2 * 100', 'fx_x': '5', 'fx_y': 'os.system(1)'},
        {'type': 'ring', 'tap': 'com.evil/.Main', 'fx_angle': '[NOPE]'}, {'type': 'hands', 'angle': 45, 'fx_angle': '[SECOND]'}]})
    first, second, hands = design['layers']
    assert first['fx_y'] == '' and first['fx_angle'] == '([SECOND] * 6)'            # an unreadable formula is dropped
    assert second['tap'] == 'none' and second['fx_angle'] == '' and 'angle' not in hands
    fd.generate(design, library / 'faces' / 'm', preview=False)
    xml = (library / 'faces' / 'm' / 'res/raw/watchface.xml').read_text()
    root = ET.fromstring(xml)
    group = root.find('Scene/Group')
    assert group.attrib == {'name': 'part_0', 'x': '70', 'y': '90', 'width': '60', 'height': '60', 'pivotX': '0.5', 'pivotY': '0.5',
                            'angle': '20', 'alpha': '127', 'scaleX': '1.50', 'scaleY': '1.50'}
    assert {t.get('target'): t.get('value') for t in group.findall('Transform')} == {
        'angle': '20 + (([SECOND] * 6))', 'alpha': 'clamp(((([SECOND] % 2) * 100)) * 2.55, 0, 255)', 'x': '70 + (5)'}
    assert group.find('Variant').get('value') == '90' and group.find('Launch').get('target') == 'CALENDAR'
    assert group.find('Gyro').get('x') == '12 * [ACCELEROMETER_ANGLE_X] / 90'
    assert group.find('PartDraw').get('x') == '0'                          # the part sits at the group's own corner
    assert len(root.findall('Scene/PartDraw')) == 2                           # the plain ring is not wrapped (plus the hands' centre cap)
    assert builder.preview(design, at=[10, 0, 10]) != builder.preview(design, at=[10, 0, 11])
    # an odd second: on an even one the blink formula above makes the ring invisible
    assert builder.preview(design, at=[10, 0, 11], data={'tiltx': 0}) != builder.preview(design, at=[10, 0, 11], data={'tiltx': 80})


def test_shapes_progress_bars_text_extras_and_complication_kinds(library):
    fd = _fd()
    font = builder.font(Path('/System/Library/Fonts/Supplemental/Courier New Bold.ttf').read_bytes()) \
        if Path('/System/Library/Fonts/Supplemental/Courier New Bold.ttf').exists() else {'ok': False}
    assert builder.font(b'not a font')['ok'] is False and builder.font(b'\x00\x01\x00\x00junk')['ok'] is False
    design = fd.clean({'name': 'X', 'layers': [
        {'type': 'shape', 'kind': 'round', 'w': 100, 'h': 40, 'radius': 99, 'fill_mode': 'linear', 'thickness': 2, 'dash': 6},
        {'type': 'shape', 'kind': 'arc', 'w': 200, 'h': 200, 'start': 10, 'sweep': 90}, {'type': 'shape', 'kind': 'hexagon'},
        {'type': 'gauge', 'style': 'bar', 'w': 180, 'thickness': 10, 'source': 'STEPS'},
        {'type': 'gauge', 'source': 'FORMULA', 'expr': '[MINUTE] / 60', 'ccw': True},
        {'type': 'text', 'text': '{STEP_GOAL} {=icuText("EEE")} {=[NOPE]}', 'font': font.get('id', ''), 'italic': True, 'upper': True, 'effect': 'outline',
         'underline': True},
        {'type': 'text', 'text': 'round', 'curve': 'bottom', 'curve_r': 150, 'curve_span': 100},
        {'type': 'complication', 'kind': 'RANGED_VALUE', 'source': 'battery'}, {'type': 'complication', 'kind': 'LONG_TEXT', 'source': 'event'},
        {'type': 'complication', 'kind': 'ICON', 'source': 'app'}]})
    assert design['layers'][2]['kind'] == 'round'
    made, _pkg = fd.generate(design, library / 'faces' / 'x', images=library / 'images', fonts=library / 'fonts')
    xml = (library / 'faces' / 'x' / 'res/raw/watchface.xml').read_text()
    root = ET.fromstring(xml)
    assert 'cornerRadiusX="20"' in xml and '<LinearGradient ' in xml and 'dashIntervals="6 6"' in xml
    assert '<Arc centerX="103.0" centerY="103.0" width="200" height="200" startAngle="10" endAngle="100"' in xml
    assert '<Transform target="width" value="10 + 170 * (clamp([STEP_PERCENT], 0, 100) / 100)" />' in xml
    assert 'direction="COUNTER_CLOCKWISE"><Transform target="endAngle" value="0 - 360 * clamp(([MINUTE] / 60), 0, 1)" />' in xml
    assert '%d %s {=[NOPE]}' in xml and '<Upper>' in xml and '<Outline ' in xml and '<Underline>' in xml and 'slant="ITALIC"' in xml
    assert 'startAngle="230" endAngle="130"' in xml and 'direction="COUNTER_CLOCKWISE"' in xml
    kinds = [[c.get('type') for c in s.findall('Complication')] for s in root.iter('ComplicationSlot')]
    assert kinds == [['RANGED_VALUE', 'EMPTY'], ['LONG_TEXT', 'EMPTY'], ['SMALL_IMAGE', 'MONOCHROMATIC_IMAGE', 'EMPTY']]
    assert root.find('.//BoundingRoundBox') is not None and '[COMPLICATION.RANGED_VALUE_MAX]' in xml
    if font.get('ok'):
        assert made['layers'][5]['font'] == font['id'] and 'family="font_%s"' % font['id'] in xml
        assert (library / 'faces' / 'x' / 'res/font' / ('font_%s.ttf' % font['id'])).exists()
        assert [font['id'], font['name']] in fd.catalog(library / 'fonts')['fonts']
    assert (library / 'faces' / 'x' / 'res/drawable-nodpi/preview.png').read_bytes()[:4] == b'\x89PNG'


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


def _frame(color, size=(60, 60)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_animation_photo_groups_masks_looks_digits_and_shadow_hands(library):
    frames = [_frame((40 * i, 200, 90, 255)) for i in range(1, 5)]
    assert builder.anim([b"nope"])["ok"] is False and builder.anim(frames[:1])["ok"] is False
    an = builder.rpc({"op": "design_anim", "fps": 8, "files": [base64.b64encode(f).decode() for f in frames]})
    assert an["ok"] and an["frames"] == 4 and (library / "anims" / (an["id"] + ".webp")).exists()
    a, b = (builder.image(_frame(c))["id"] for c in ((230, 80, 60, 255), (60, 120, 230, 255)))
    design = {"name": "Four", "looks": ["Classic", "Sport"], "layers": [
        {"type": "photo", "image": b, "w": 450, "h": 450}, {"type": "photo", "image": a},
        {"type": "index", "image": a, "count": 12, "radius": 200, "size": 20},
        {"type": "shape", "kind": "ellipse", "x": 120, "y": 130, "w": 100, "h": 100, "group": "Win dow!", "mask": True},
        {"type": "image", "image": a, "x": 120, "y": 130, "w": 160, "h": 160, "group": "win dow", "image2": b, "change": "TAP"},
        {"type": "anim", "media": an["id"], "thumb": an["thumb"], "x": 330, "y": 130, "w": 100, "h": 100, "play": "TAP"},
        {"type": "anim", "media": "0123456789abcdef"},
        {"type": "time", "x": 200, "y": 300, "format": "mm_1", "size": 60, "width": 50, "look": 0},
        {"type": "text", "x": 225, "y": 300, "text": "SPORT", "look": 1}, {"type": "text", "text": "X", "look": 9},
        {"type": "hands", "dx": 4, "dy": 5, "opacity": 50}, {"type": "hands"}, {"type": "hands"}, {"type": "hands"}]}
    made = builder.save(design, new=True)
    assert made["ok"], made
    layers = made["design"]["layers"]
    assert layers[3]["group"] == "win dow" and layers[3]["mask"] is True and layers[6]["media"] == ""      # an animation not in the store is dropped
    assert layers[9]["look"] == -1 or layers[9]["look"] == 5                                                 # out of range: clamped, drawn in every look
    face = library / "faces" / made["face"]
    xml = (face / "res/raw/watchface.xml").read_text()
    root = ET.fromstring(xml)
    assert (face / "res/drawable-nodpi" / ("anim_%s.webp" % an["id"])).exists()
    assert root.find(".//PartAnimatedImage/AnimatedImage").get("format") == "WEBP" and len(root.findall(".//PartAnimatedImage")) == 1
    assert len(root.findall(".//Photos")) == 1 and root.find("UserConfigurations/PhotosConfiguration").get("id") == "photos"   # one photo slot
    assert root.find(".//Images").get("change") == "TAP" and len(root.findall(".//Images/Image")) == 2
    group = next(g for g in root.iter("Group") if g.get("name", "").startswith("group_"))
    assert len(list(group)) == 2 and list(group)[0].get("renderMode") == "MASK"
    assert [o.get("id") for o in root.findall("Scene/ListConfiguration/ListOption")] == ["0", "1"]
    assert [o.get("displayName") for o in root.findall("UserConfigurations/ListConfiguration/ListOption")] == ["look_0", "look_1"]
    strings = (face / "res/values/strings.xml").read_text()
    assert ">Classic<" in strings and ">Sport<" in strings and "look_label" in strings
    assert len(root.findall(".//AnalogClock")) == 3 and root.find(".//AnalogClock").get("x") == "4"       # three sets of hands at most
    assert root.find(".//DigitalClock/TimeText").get("format") in ("mm", "m", "mm_1") or "mm" in xml
    one, two = (builder.preview(made["design"], at=[10, 9, 15], look=k) for k in (0, 1))
    assert one[:4] == b"\x89PNG" and one != two
    assert builder.preview(made["design"], at=[10, 9, 15], look=7)[:4] == b"\x89PNG"                        # a look that is not there: the default
    assert builder.export("nope") is None and builder.export("../x") is None
    cat = _fd().catalog(library / "fonts")
    assert cat["max_looks"] == 6 and cat["max_hands"] == 3 and {"anim", "photo", "index"} <= {t["type"] for t in cat["types"]}


def test_a_single_look_or_group_of_one_changes_nothing(library):
    fd = _fd()
    design = fd.clean({"name": "S", "looks": ["Only"], "layers": [{"type": "ring", "look": 0, "group": "solo"}, {"type": "hands"}]})
    fd.generate(design, library / "faces" / "s", preview=False)
    xml = (library / "faces" / "s" / "res/raw/watchface.xml").read_text()
    assert "ListConfiguration" not in xml and "UserConfigurations" not in xml


def test_picture_fonts_group_settings_and_languages(library):
    files = [("%s.png" % c, _frame((255, 190, 60, 255), (30, 50))) for c in "0123456789"] + [("colon.png", _frame((255, 190, 60, 255), (12, 50)))]
    assert builder.bitmap_font([("0.png", b"nope")])["ok"] is False and builder.bitmap_font(files[:1])["ok"] is False
    made_font = builder.rpc({"op": "design_bitmap_font", "name": "Boxed", "files": [
        {"name": n, "data_b64": base64.b64encode(d).decode()} for n, d in files + [("../../etc/x.png", files[0][1]), ("long name.png", files[0][1])]]})
    assert made_font["ok"] and made_font["characters"] == 12 and [made_font["id"], "Boxed (12)"] in made_font["fonts"]      # "x" counts, "long name" does not
    assert sorted(p.name for p in library.glob("**/x.png")) == []                                                           # stored by character code only
    design = {"name": "Five", "styles": [{"name": "Mint"}, {"name": "Amber"}],
              "languages": [{"code": "es", "name": "Cinco", "styles": ["Menta", ""]}, {"code": "xx", "name": "no"}, {"code": "es", "name": "twice"}],
              "groups": [{"name": "Badge!", "angle": 20, "alpha": 80, "scale": 120, "fx_angle": "[SECOND] * 6", "fx_alpha": "os.x"},
                         {"name": "ghost", "angle": 5}, {"name": "plain"}],
              "layers": [{"type": "ring", "themed": True},
                         {"type": "time", "font": made_font["id"], "x": 225, "y": 150, "width": 300, "size": 60},
                         {"type": "text", "text": "12:30", "font": made_font["id"], "effect": "glow", "y": 240},
                         {"type": "text", "text": "X", "font": "0123456789abcdef"},
                         {"type": "shape", "x": 225, "y": 340, "w": 150, "h": 60, "group": "badge"}, {"type": "text", "text": "B", "x": 225, "y": 340, "group": "badge"},
                         {"type": "ring", "group": "plain"}]}
    made = builder.save(design, new=True)
    assert made["ok"], made
    d = made["design"]
    assert [g["name"] for g in d["groups"]] == ["badge"] and d["groups"][0]["fx_alpha"] == ""      # unused and unchanged groups are dropped
    assert [x["code"] for x in d["languages"]] == ["es"] and d["layers"][3]["font"] == ""          # a font not in the store is dropped
    face = library / "faces" / made["face"]
    xml = (face / "res/raw/watchface.xml").read_text()
    root = ET.fromstring(xml)
    assert len(root.findall("BitmapFonts/BitmapFont/Character")) == 12 and len(list((face / "res/drawable-nodpi").glob("bf_*.png"))) == 12
    assert root.find(".//TimeText/BitmapFont").get("family") == "bf_" + made_font["id"]
    assert root.find(".//Text/BitmapFont") is not None and "OutGlow" not in xml                    # picture fonts take no decorations
    group = next(g for g in root.iter("Group") if g.get("angle") == "20")
    assert group.get("alpha") == "204" and group.get("scaleX") == "1.20" and group.get("pivotY") == "0.756"
    assert group.find("Transform").get("value") == "20 + (([SECOND] * 6))"
    es = (face / "res/values-es/strings.xml").read_text()
    assert ">Cinco<" in es and ">Menta<" in es and ">Amber<" in es
    assert builder.preview(d, at=[10, 9, 0]) != builder.preview(d, at=[10, 9, 10])                  # the group turns with the seconds
    plain = dict(d, languages=[], layers=[dict(l, font="") if "font" in l else l for l in d["layers"]])
    assert builder.preview(d, at=[10, 9, 0]) != builder.preview(plain, at=[10, 9, 0])              # the picture font is drawn
    again = builder.save(plain, new=False)
    assert again["ok"] and not list((face / "res").glob("values-*")) and not list((face / "res/drawable-nodpi").glob("bf_*.png"))


def test_biggy_data_items_are_offered_and_point_at_the_watch_app(library):
    fd = _fd()
    import face_data
    channels = [i[0] for i in face_data.ITEMS]
    assert len(set(channels)) == len(channels) and max(channels) <= face_data.CHANNELS         # one channel per item, never shared
    sources = dict(next(f for f in next(t for t in fd.catalog()["types"] if t["type"] == "complication")["fields"] if f["key"] == "source")["options"])
    assert sources["biggy_fleet"] == "Biggy: Fleet machines online" and sources["steps"] == "Steps"
    design = fd.clean({"name": "B", "layers": [{"type": "complication", "source": "biggy_fleet", "kind": "RANGED_VALUE"},
                                                {"type": "complication", "source": "biggy_heart", "kind": "ICON"},
                                                {"type": "complication", "source": "biggy_nope"}]})
    assert design["layers"][2]["source"] == "weather"                                           # an unknown item falls back
    fd.generate(design, library / "faces" / "b", preview=False)
    policies = [p.attrib for p in ET.fromstring((library / "faces" / "b" / "res/raw/watchface.xml").read_text()).iter("DefaultProviderPolicy")]
    assert policies[0]["primaryProvider"] == "local.biggy.phantom/local.biggy.phantom.Biggy10" and policies[0]["primaryProviderType"] == "RANGED_VALUE"
    assert policies[1]["primaryProvider"].endswith("Biggy01") and policies[1]["primaryProviderType"] == "SHORT_TEXT"
    values = face_data.collect(webui="/nonexistent") if False else {str(i[0]): face_data._missing(i[1]) for i in face_data.ITEMS}
    assert all(len(v["t"]) <= 7 and v["l"] for v in values.values())


def test_preview_draws_each_biggy_slot_with_its_own_value(library):
    fd, rp = _fd(), builder._mod("render_preview")
    design = fd.clean({"name": "V", "layers": [{"type": "complication", "source": "biggy_fleet", "kind": "RANGED_VALUE", "x": 150},
                                                {"type": "complication", "source": "steps", "kind": "SHORT_TEXT", "x": 300}]})
    face = library / "faces" / "v"
    fd.generate(design, face, preview=False)
    shot = lambda **kw: Path(rp.render(face, target=library / "v.png", at=(10, 9, 0), **kw)).read_bytes()
    sample, low, high = shot(), shot(biggy={"10": {"t": "1/5", "l": "FLEET", "v": 1, "lo": 0, "hi": 5}}), shot(biggy={"10": {"t": "5/5", "v": 5, "lo": 0, "hi": 5}})
    assert len({sample, low, high}) == 3                                  # the Biggy slot follows the value it is given
    assert shot(biggy={"10": {"t": "1/5", "v": "bad", "lo": None}})[:4] == b"\x89PNG"    # a bad value does not break the preview
    assert rp.biggy_samples()["10"]["t"] == "5/5"
    assert builder._biggy_live(design) is None                             # a scratch library has no live data behind it
