"""Test stand-in for /Users/rick/jarvis-pedal/ptt_audio_route.py (child side)."""

PTT_AUDIO_ROUTE_URL = "http://127.0.0.1:9/test-route-refused"
VALID_ROUTES = ("room", "headset")


def resolve_route(*_args, **_kwargs):
    raise RuntimeError("TEST_AUDIO_ROUTE_REFUSED")
