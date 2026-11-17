"""In-process MCP-shaped evaluation facade; no server or registration."""
from .core import Denied

TOOLS = (
    {"name": "armory_registry", "description": "Read configured fleet routes; not live qualification.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}},
    {"name": "armory_supervise", "description": "Read exported worker observations and uncertainty.",
     "inputSchema": {"type": "object", "properties": {"now": {"type": "string", "format": "date-time"}},
                     "required": ["now"], "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}},
)


def call(armory, name, arguments):
    """Grants are injected into Armory by trusted host, not accepted here."""
    try:
        if name == "armory_registry" and arguments == {}:
            value = armory.fleet()
        elif name == "armory_supervise" and set(arguments) == {"now"}:
            value = armory.supervise(arguments["now"])
        else:
            raise Denied("Tool or arguments not exposed")
        return {"isError": False, "structuredContent": value}
    except (Denied, ValueError, KeyError, TypeError):
        return {"isError": True, "content": [{"type": "text", "text": "Unavailable or invalid request"}]}
