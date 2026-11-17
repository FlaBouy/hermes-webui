"""Owner identity for PA and ARGUS evidence, independent of speech selection."""

PA_TOOLS = frozenset({
    "calendar_read", "mail_read", "weather_read", "maps_read", "web_research_read",
    "clock_read", "calendar", "gmail_read", "weather", "maps", "lodging_poi", "research", "clock",
})
RAG_TOOLS = frozenset({"rag_read", "rag_core"})


def result_ownership(tools):
    """Keep per-lane attribution even when existing Core combines the evidence."""
    selected = set(tool for tool in (tools or ()) if isinstance(tool, str))
    owners = {}
    if selected & PA_TOOLS:
        owners["pa"] = "biggy"
    if selected & RAG_TOOLS:
        owners["rag"] = "argus"
    if not owners:
        return {}
    return {
        "assistant_identity": owners.get("pa") or owners["rag"],
        "capability_owners": owners,
    }


DOCUMENT_PA_SEPARATION = (
    "Please send the named Library document request and the personal-assistant request separately. "
    "Neither request was submitted."
)


def mixed_exact_document(objective):
    """Recognize separately stated requests with the existing Library matcher."""
    import re
    from api.smedley_document_route import is_document_request
    parts = re.split(r"[;\n]|(?<=[.!?])\s+|\b(?:and then|and also|then|also|and)\s+"
                     r"(?=(?:please\s+)?(?:ask|check|read|show|open|find|pull|get|look up|map|route|plan|tell|search|send|schedule)\b)",
                     str(objective or ""), flags=re.I)
    if len(parts) < 2:
        return False
    exact = [is_document_request(part, allow_ask_jarvis=True) for part in parts]
    pa = re.compile(r"\b(?:my (?:schedule|agenda|email|mail|calendar|inbox)|calendar|"
                    r"weather|forecast|drive|driving route|directions|travel|trip|"
                    r"hotel|lodging|email|public (?:web |source )?research)\b", re.I)
    return any(exact) and any(not document and pa.search(part) for part, document in zip(parts, exact))
