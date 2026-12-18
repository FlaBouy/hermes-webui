import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import vulcan_slicer as vs


def test_parse_gcode(tmp_path):
    g = tmp_path / 'a.gcode'
    g.write_text('M83\n;LAYER_CHANGE\nG1 Z0.2\nG1 X10 Y10\nG1 X50 Y10 E1.2\n;LAYER_CHANGE\nG1 Z0.4\nG1 X50 Y40 E0.8\nG1 X200 Y200\n'
                 '; filament used [mm] = 123.40\n; filament used [g] = 1.50\n; estimated printing time (normal mode) = 1h 2m 3s\n; layer_height = 0.2\n')
    r = vs.parse_gcode(g)
    assert r['time_s'] == 3723 and r['filament_mm'] == 123.4 and r['layers'] == 2
    assert r['extent_mm'] == {'min': [10, 10, 0.2], 'max': [50, 40, 0.4]} and r['inside_bed']   # travel to 200,200 is not printing


def test_name():
    assert vs.gcode_name('Arduino Breadbox / v2', 3, 1) == 'Arduino_Breadbox_v2_D3_S1.gcode'


@pytest.mark.skipif(not vs.available(), reason='slicer not installed')
def test_profiles_present():
    for f in ['printer.ini', 'quality-0.12.ini', 'quality-0.16.ini', 'quality-0.20.ini', 'quality-0.28.ini', 'PLA.ini', 'PETG.ini']:
        assert (vs.PROFILES / f).is_file()
    assert 'bed_shape = 0x0,220x0,220x220,0x220' in (vs.PROFILES / 'printer.ini').read_text()
