"""Test stand-in for /Users/rick/jarvis-pedal/audio_playback.py.

The speaker sink is replaced in every test; reaching these means a test
escaped its sink and would have touched real audio hardware.
"""


def _refuse(*_args, **_kwargs):
    raise RuntimeError("TEST_AUDIO_HARDWARE_REFUSED")


decode_audio_file = _refuse
play_file_to_verified_system_output = _refuse
play_pcm_to_device = _refuse
