import os, json
import sys, pathlib
sys.path.append(str(pathlib.Path(__file__).parent))
from provider_selector import get_provider

def test_default():
    if 'VOICESTUDIO_PROVIDER' in os.environ:
        del os.environ['VOICESTUDIO_PROVIDER']
    assert get_provider()=='elevenlabs'

def test_env_override():
    os.environ['VOICESTUDIO_PROVIDER']='anotherprovider'
    assert get_provider()=='anotherprovider'
    del os.environ['VOICESTUDIO_PROVIDER']

def test_config_file(tmp_path):
    cfg=tmp_path/'config.json'
    cfg.write_text(json.dumps({'provider':'configprov'}))
    # temporarily change cwd
    import pathlib, sys
    cwd=pathlib.Path.cwd()
    os.chdir(tmp_path)
    try:
        assert get_provider()=='configprov'
    finally:
        os.chdir(cwd)

def test_unknown():
    os.environ['VOICESTUDIO_PROVIDER']='unknown'
    try:
        get_provider()
        assert False, 'expected ValueError'
    except ValueError:
        pass
    del os.environ['VOICESTUDIO_PROVIDER']
