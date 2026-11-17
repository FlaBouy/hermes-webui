"""Shared explicit ARGUS work intent for browser and physical pedal transports."""
from __future__ import annotations

import re

_ARTIS_ALIAS = re.compile(r"\bartis\b", re.I)
_AUGUST_DIRECTIVE = re.compile(
    r"\b((?:ask|have|tell|need|wake|get|getting|got)\s+)august\b",
    re.I,
)


def normalize_explicit_argus_aliases(text: str) -> str:
    """Map documented STT aliases to ARGUS for intent matching only (not stored transcript)."""
    normalized = _ARTIS_ALIAS.sub("ARGUS", str(text or ""))
    return _AUGUST_DIRECTIVE.sub(r"\1ARGUS", normalized)


_START = re.compile(
    r'^\s*(?:(?:hey\s+)?bigg(?:y|ie)\s*[,!:]?\s*)?(?:ask|have)\s+ARGUS\b',
    re.I,
)
_OWNER_ASK = re.compile(
    r'\b(?:can|could|will|would)\s+you\s+(?:please\s+)?(?:have|ask)\s+ARGUS\b',
    re.I,
)
_NATURAL = (
    re.compile(
        r'\bhave\s+ARGUS\s+(?:map|pull|get|find|show|track|route|look|wake|dispatch|check|run|send|open|prepare|build|create|plot|navigate|plan|fetch)\b',
        re.I,
    ),
    re.compile(r'\bask\s+ARGUS\s+to\b', re.I),
    re.compile(r'\bwake\s+ARGUS\b.*\b(?:map|route|track|pull|find|show|get)\b', re.I),
    re.compile(r'\b(?:see(?:ing)?|try(?:ing)?)\b.*\bwake\s+ARGUS\b.*\bhave\s+ARGUS\b', re.I),
)
_NEGATED = re.compile(
    r"\b(?:don'?t|do not|never|not)\s+(?:ask|have|wake|tell|get|dispatch)\s+.*\bARGUS\b",
    re.I,
)
_HYPOTHETICAL = re.compile(
    r'\b(?:could|would|might|maybe|perhaps)\s+have\s+ARGUS\b',
    re.I,
)
_QUOTED_ONLY = re.compile(r'^\s*["\'].*["\']\s*$')
def _without_quoted_fragments(candidate: str) -> str:
    return re.sub(r'"[^"]*"|\'[^\']*\'', "", candidate)


def _owner_imperative(candidate: str) -> bool:
    if _START.match(candidate) or _OWNER_ASK.search(candidate):
        return True
    plain = _without_quoted_fragments(candidate)
    if not any(pattern.search(plain) for pattern in _NATURAL):
        return False
    if _HYPOTHETICAL.search(plain) and not _OWNER_ASK.search(candidate):
        return False
    return True


def explicit_argus_work(text: str) -> bool:
    if not isinstance(text, str):
        return False
    candidate = text.strip()
    if not candidate or len(candidate) > 8000 or _QUOTED_ONLY.match(candidate):
        return False
    normalized = normalize_explicit_argus_aliases(candidate)
    if _NEGATED.search(normalized):
        return False
    if re.search(
        r"\bwe\s+(?:could|would|might)\s+have\s+ARGUS\b",
        _without_quoted_fragments(normalized),
        re.I,
    ):
        return False
    return _owner_imperative(normalized)
