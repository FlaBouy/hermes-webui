"""A named specialist owns one correlated, visible document retrieval."""
import re
import time
import uuid


def is_antigravity_task(text):
    """Explicit worker handoffs retain their recipient, even with document names."""
    return bool(re.search(
        r"\b(?:through|via|ask|task|tell|use|using)\s+antigravity\b|"
        r"\b(?:send|hand|assign|delegate)\b[^.!?\n]{0,100}\bto\s+antigravity\b",
        str(text or ""), re.I,
    ))


def requested_specialist(text):
    # One owner resolver is shared by document routing and conversational gating.
    value = str(text or "")
    matches = list(re.finditer(
        r"\b(?:ask(?:ed|ing)?|hav(?:e|ing)|tell|get(?:ting)?|need|let)\s+(?:an?\s+)?(argus|smedley)\b"
        r"|\b(argus|smedley)\s*[,;:]?\s+(?:(?:can|could|would|will)\s+you\s+|please\s+)?"
        r"(?:pull|find|retrieve|fetch|open|show|look\s+up|search|check)\b",
        value, re.I))
    if matches:
        return next(group.lower() for group in matches[-1].groups() if group)
    match = re.match(r'^\s*(?:hey\s+)?(argus|smedley)\b', value, re.I)
    return match.group(1).lower() if match else None


def document_specialist(text):
    """The same decision owns the document handler and excludes model-only chat."""
    from api.smedley_document_route import is_document_request
    if not is_document_request(text, allow_ask_jarvis=True):
        return None
    specialist = requested_specialist(text)
    if specialist:
        return specialist
    # Document intent is already established. Recover the named recipient from
    # this utterance rather than requiring a second, narrower command grammar.
    names = re.findall(r"\b(argus|smedley)\b", str(text), re.I)
    return names[-1].lower() if names else "smedley"


def retrieve_turn(session, prompt, specialist, origin, *, retrieve, extract, on_start=None):
    """Persist progress before work and update that same row through completion."""
    corr = uuid.uuid4().hex
    generation = getattr(session, '_home_generation', 0)
    started = time.monotonic()
    stamp = time.time()
    user = {'role': 'user', 'content': prompt, 'timestamp': stamp, '_correlation_id': corr}
    row = {'role': 'assistant', 'content': f'{specialist.title()} is retrieving the document…',
           'timestamp': stamp + .001, '_correlation_id': corr,
           'assistant_identity': specialist, 'document_route': True,
           'document_progress': 'retrieving', '_live': True}
    session.messages.extend([user, row])
    session.active_document = None
    session.save()
    if on_start is not None:
        on_start(corr)
    try:
        result = retrieve(prompt, public_origin=origin, allow_ask_jarvis=True)
        if not isinstance(result, dict) or not result.get('handled'):
            raise RuntimeError('Document retrieval did not return a result')
        active = result.get('active_document')
        if isinstance(active, dict) and active.get('source'):
            row.update(active_document=active, retrieval_receipt=result.get('retrieval_receipt'),
                       document_progress='extracting', content=f'{specialist.title()} found the document; preparing the requested page…')
            session.save()
            if re.search(r'\b(?:wiring|schematic|pinout|connection\s+diagram)\b', prompt, re.I):
                extracted = extract('extract the wiring schematic', active, public_origin=origin)
                if isinstance(extracted, dict) and extracted.get('handled'):
                    result = {**result, **extracted}
        reply = str(result.get('reply') or '').strip()
        if not reply:
            raise RuntimeError('Document retrieval returned no explanation')
    except Exception as error:
        result = {'error': type(error).__name__}
        reply = 'Document retrieval failed. No schematic was presented; please retry.'
    active = result.get('active_document')
    row.update(content=reply, _live=False,
               document_model='deterministic' if isinstance(active, dict) and active.get('match_kind') == 'authoritative_seed' else result.get('model'),
               document_progress='failed' if result.get('error') else 'ready',
               active_document=active if isinstance(active, dict) else None,
               retrieval_receipt=result.get('retrieval_receipt'), error=result.get('error'),
               spoken_reply=result.get('spoken_reply') or reply,
               retrieval_ms=round((time.monotonic()-started)*1000))
    # A late result can finish its historical row, never replace a newer turn's binding.
    current = (getattr(session, '_home_generation', 0) == generation
               and next((m for m in reversed(session.messages) if m.get('role') == 'user'), None) is user)
    if current:
        session.active_document = row['active_document']
    session.save()
    return {**row, 'reply': reply, 'answer': reply, 'session_id': session.session_id,
            'stream_id': None, 'correlation_id': corr, 'current_turn': current,
            'home_generation': generation}
