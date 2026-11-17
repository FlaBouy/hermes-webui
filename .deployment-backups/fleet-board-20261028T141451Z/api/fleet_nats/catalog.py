"""Finite source-inventoried roles. Configuration is never live qualification."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Role:
    role_id: str
    owner: str
    source: str
    transport: str
    recipient: str | None = None
    protected: bool = False


ROLES = {r.role_id: r for r in (
    Role('biggy', 'Biggy runtime', 'api/streaming.py', 'HTTP/SSE and native runtime', protected=True),
    Role('gpt_reasoning', 'Biggy GPT lane', 'api/biggy_gpt.py', 'backend HTTP / Codex app-server stdio', protected=True),
    Role('chief', 'Chief recovery integrator', 'api/chief_gui/http_gateway.py', 'existing authenticated observer/relay', protected=True),
    Role('chief_call', 'Chief native Call owner', 'api/chief_gui/native_call.py', 'existing native audio handoff', protected=True),
    Role('argus', 'ARGUS retrieval owner', 'api/argus_route.py', 'HTTP n8n PA Core / RAG'),
    Role('pa_core', 'PA Core workflow owner', 'api/argus_route.py', 'existing n8n webhook'),
    Role('smedley_review', 'Project review owner', 'api/project_review_turns.py', 'backend HTTP / native review worker'),
    Role('cursor', 'Fleet task owner', 'api/biggy_cursor_link.py', 'existing governed board and append-only inbox'),
    Role('workspace', 'Workspace chief_coordination_v1', 'api/shared_backend_http.py', 'backend HTTP authoritative Workspace'),
    Role('armory', 'Chief Coordinator Armory', 'api/coordinator_armory.py', 'authenticated backend HTTP observations'),
    Role('agent_operations', 'Agent Operations owner', 'api/agent_operations_http.py', 'backend HTTP read-only projection'),
    Role('rea_web', 'REA owner', 'api/biggy_rea_web_http.py', 'governed backend HTTP'),
    Role('rea_software', 'REA owner', 'api/biggy_rea_software_http.py', 'governed backend HTTP'),
    Role('rea_workspace', 'REA owner', 'api/biggy_rea_workspace_http.py', 'governed backend HTTP'),
    Role('office_planner', 'Office Planner owner', 'api/office_planner.py', 'backend HTTP authoritative records'),
    Role('content', 'Content owner', 'api/content_runtime.py', 'backend HTTP governed publication'),
    Role('media', 'Media owner', 'api/biggy_media.py', 'backend HTTP media actor'),
    Role('music', 'Music owner', 'api/biggy_music.py', 'backend HTTP music discovery/control'),
    Role('phone', 'Phone owner', 'api/biggy_phone.py', 'backend HTTP device bridge'),
    Role('daily_brief', 'Personal assistant owner', 'api/pa_daily_brief.py', 'backend HTTP saved brief/source readers'),
    Role('mail_calendar', 'Personal assistant owner', 'api/biggy_pa_tools.py', 'governed backend service tools'),
    Role('notes_records', 'Records owner', 'api/biggy_notes.py', 'backend HTTP records authority'),
    Role('memory', 'Chief memory owner', 'api/chief_memory_broker.py', 'backend read/promotion boundary'),
    Role('tool_armory', 'Original V8 tool owner', 'api/core_original_armory.py', 'existing native governed tool registry'),
    Role('vision', 'Workspace vision owner', 'api/biggy_workspace_embed.py', 'authenticated HTTP embed/capability'),
    Role('camera', 'Camera owner', 'api/td_camera_http.py', 'backend HTTP camera relay'),
    Role('presentation', 'Presentation owner', 'api/presentation_http.py', 'authenticated HTTP presentation surface'),
    Role('whiteboard', 'Whiteboard owner', 'static/biggy-brand.js', 'existing Whimsical iframe/bridge'),
    Role('electrical_tools', 'Engineering tool owner', 'static/biggy-brand.js', 'PhaseWorks/reference/photometrics existing tool surfaces'),
    Role('claude_provider', 'Existing model provider owner', 'api/routes.py', 'existing provider route; no dedicated NATS peer', protected=True),
    Role('realtime_voice', 'Biggy voice owner', 'api/biggy_realtime.py', 'backend WebSocket / native voice custody', protected=True),
    Role('fleet', 'Fleet status owner', 'api/biggy_fleet.py', 'backend HTTP finite status projection'),
    Role('SMEDLEY', 'FleetComms', 'api/biggy_fleet.py', 'fleet.task.SMEDLEY', 'SMEDLEY'),
    Role('HAL9000', 'FleetComms', 'api/biggy_fleet.py', 'fleet.task.HAL', 'HAL'),
    Role('THUNDERDOME', 'FleetComms', 'api/biggy_fleet.py', 'existing status report / desktop route'),
    Role('PROMETHEUS', 'FleetComms', 'api/biggy_fleet.py', 'existing status report / desktop route'),
    Role('PLATO', 'Workspace/service host', 'api/biggy_fleet.py', 'HTTP storage/service host'),
)}


def status_recipient(role_id):
    role = ROLES.get(role_id)
    if role is None or role.protected or role.recipient is None:
        raise PermissionError('role_has_no_qualified_fleet_status_mapping')
    return role.recipient
