"""Staged ARGUS-only adapter for existing first-party schedule reads."""
import json
from datetime import datetime,timezone
from urllib.request import Request,ProxyHandler,build_opener
from api.football_schedule_qualification import read_qualified_schedule

WORKSPACE_PATH='/biggy-workspace/api/v1/calendar-layers/auburn-football/games'
def existing_workspace_read():
    # Existing local authenticated embed route; no credential/header extraction,
    # new trusted identity, direct DB read, sync call or provider write.
    request=Request('http://127.0.0.1:8790'+WORKSPACE_PATH,headers={'Accept':'application/json'})
    with build_opener(ProxyHandler({})).open(request,timeout=2.5) as response:
        packet=json.loads(response.read())
    if not isinstance(packet,dict):raise ValueError('Workspace schedule read invalid')
    return packet

def qualified_football_feed():
    from api.biggy_pa_sources import football_feed,_cached
    # Existing schedule cache policy; never cache trip/map/calendar results.
    return _cached('hal:football:workspace-qualified',lambda:read_qualified_schedule(
        football_feed,existing_workspace_read,now=datetime.now(timezone.utc).isoformat()))
