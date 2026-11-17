"""Retired watch pipelines (owner direction 2026-11-17: "get rid of the old pipeline").

Two older watch paths used to answer here:
  /api/phone-watch/ptt/...   the 2026-11-01 Watch PTT pipe (api/phone_watch_ptt)
  /api/biggy/voicegate/...   the v0.6 voice gate view (api/biggy_voicegate_view)

VoiceModule (/api/voicemodule/...) is the only watch path now. These routes stay
only to answer "retired" so nothing can drive the old pipes from outside:

  * GET /api/phone-watch/ptt/presentation answers 200 with no turn. Pages that
    were loaded before the cutover still poll it; "no turn" keeps them quiet and
    stops the old watch panel from ever opening.
  * Everything else answers 410 Gone.

The handlers do no I/O beyond the reply and never import the old packages.
"""
from __future__ import annotations

import json

RETIRED_MESSAGE = 'This watch pipeline is retired. VoiceModule handles the watch now.'
PREFIXES = ('/api/phone-watch/ptt/', '/api/biggy/voicegate/')
_QUIET_GET = '/api/phone-watch/ptt/presentation'


def reply_for(path: str, method: str):
    """Return (status, body) for a retired route. Pure: unit-tested directly."""
    if method == 'GET' and path == _QUIET_GET:
        return 200, {'turn': None, 'retired': True}
    return 410, {'error': RETIRED_MESSAGE, 'retired': True}


def handle(handler, parsed, method: str):
    status, body = reply_for(parsed.path, method)
    data = json.dumps(body).encode('utf-8')
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(data)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(data)
    return True
