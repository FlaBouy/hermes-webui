"""A named specialist owns one correlated, visible document retrieval."""
import re
import time
import uuid


def requested_specialist(text):
    # An explicit handoff outranks a courtesy mention of the preceding speaker.
    matches = list(re.finditer(r'\b(?:ask(?:ed|ing)?|hav(?:e|ing)|tell|get(?:ting)?|need)\s+(?:an?\s+)?(argus|smedley)\b', str(text), re.I))
    if matches:
        return matches[-1].group(1).lower()
    match = re.match(r'^\s*(?:hey\s+)?(argus|smedley)\b', str(text), re.I)
    return match.group(1).lower() if match else None


def retrieve_turn(session, prompt, specialist, origin, *, retrieve, extract, on_start=None):
    """Persist progress before work and update that same row through completion."""
    corr = uuid.uuid4().hex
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
    current = next((m for m in reversed(session.messages) if m.get('role') == 'user'), None) is user
    if current:
        session.active_document = row['active_document']
    session.save()
    return {**row, 'reply': reply, 'answer': reply, 'session_id': session.session_id,
            'stream_id': None, 'correlation_id': corr, 'current_turn': current}
