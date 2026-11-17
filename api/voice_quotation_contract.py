"""Candidate contract for source-qualified Voice quotations; not wired or deployed.

The caller must supply a trusted verifier that independently reopens current
source bytes, READY generation, and authoritative chunks. This module neither
calls a model nor treats a citation-shaped object as evidence on its own.
"""
from __future__ import annotations

import copy
import hashlib
import re
import threading
import time


class QuotationRefused(ValueError):
    pass


def _identity(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value) is not None



def query_from_owner(objective):
    """Remove only an explicit assistant-address prefix; retain the exact question."""
    if not isinstance(objective, str) or not objective.strip():
        raise QuotationRefused('quotation_question_invalid')
    query = objective.strip()
    query = re.sub(r'^\s*(?:hey\s+)?biggy\s*[,!:]\s*', '', query, count=1, flags=re.I)
    query = re.sub(r'^\s*(?:ask|have|tell)\s+(?:argus|jarvis)\s*(?::|,|\bto\b|(?=(?:what|which|how|where|when|whether)\b))\s*', '', query, count=1, flags=re.I).strip()
    if not query or len(query) > 1000:
        raise QuotationRefused('quotation_question_invalid')
    return query


def validate_response(raw, *, verify_citation):
    """Return exact verified quotations or refuse; never synthesize an answer.

    `verify_citation` is server-owned and must return the current authoritative
    chunk text for the exact citation, or fail. Match support byte-for-byte; a
    returned source name or a successful HTTP status alone is not sufficient.
    """
    if not callable(verify_citation) or not isinstance(raw, dict):
        raise QuotationRefused('quotation_verifier_unavailable')
    if (raw.get('answer_mode') != 'source_quotations' or 'model_used' not in raw
            or raw['model_used'] is not None):
        raise QuotationRefused('quotation_contract_unavailable')
    citations = raw.get('citations')
    answer = raw.get('answer_plain')
    if not isinstance(citations, list) or len(citations) > 3 or not isinstance(answer, str):
        raise QuotationRefused('quotation_evidence_unavailable')
    if not citations:
        abstention = 'I do not have sufficient grounded information from the requested source.'
        if answer != abstention or raw.get('links') != []:
            raise QuotationRefused('quotation_abstention_unverified')
        return {'answer_plain': abstention, 'citations': [], 'links': [],
                'answer_mode': 'source_quotations', 'model_used': None,
                'limitation': 'No qualified source quotation was returned.'}
    verified = []
    evidence = []
    seen = set()
    for source in citations:
        if not isinstance(source, dict):
            raise QuotationRefused('citation_invalid')
        ref = copy.deepcopy(source)
        support = ref.get('support')
        sid = (ref.get('source'), ref.get('source_hash'), ref.get('generation'), ref.get('chunk_id'))
        if (not all(isinstance(v, str) and v for v in sid) or sid in seen
                or ref.get('quotation_kind') != 'source_chunk'
                or not isinstance(support, str) or not support.strip() or len(support) > 8192):
            raise QuotationRefused('citation_invalid')
        seen.add(sid)
        try:
            actual = verify_citation(copy.deepcopy(ref))
        except Exception:
            raise QuotationRefused('citation_verification_failed') from None
        if not isinstance(actual, dict) or actual.get('text') != support:
            raise QuotationRefused('citation_source_changed')
        if (not isinstance(actual.get('native'), list) or not isinstance(actual.get('visual'), list)
                or not isinstance(actual.get('review_context'), str) or not isinstance(actual.get('unclassified'), str)
                or any(not isinstance(line, str) for line in actual['native'] + actual['visual'])):
            raise QuotationRefused('citation_classification_invalid')
        verified.append(ref)
        evidence.append({'native': list(actual['native']), 'visual': list(actual['visual']),
                         'review_context': actual['review_context'], 'unclassified': actual['unclassified']})
    if len(answer) > 24000 or answer != '\n\n'.join(x['support'] for x in verified):
        raise QuotationRefused('quotation_text_changed')
    return {'answer_plain': answer, 'citations': verified, 'evidence': evidence,
            'answer_mode': 'source_quotations', 'model_used': None,
            'limitation': 'Indexed extracts and image transcriptions require checking against the original document; no engineering answer was verified.'}


def schematic_page(question, citations, classified):
    """Choose a page only from one exact native figure caption matching the request."""
    if not re.search(r'\b(?:schematic|diagram|wiring)\b', question, re.I):
        return None
    scoped = question
    for citation in citations:
        source = str(citation.get('source') or '').replace('\\', '/').rsplit('/', 1)[-1]
        if source:
            scoped = re.sub(re.escape(source), ' ', scoped, flags=re.I)
    stop = set('biggy argus jarvis ask have tell according from the and for with what which how does are is in on of to show open pull find locate display schematic diagram wiring wire input inputs output outputs figure page please information provided represented connection connections'.split())
    topics = {token.lower() for token in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*', scoped, re.I)
              if token.lower() not in stop and (len(token) >= 3 or token.isdigit())}
    if not topics or len(topics) > 8:
        return None
    matches = {}
    for citation, evidence in zip(citations, classified, strict=True):
        page = citation.get('pdf_page')
        if type(page) is not int or page < 1:
            continue
        for line in evidence.get('native', []):
            if not isinstance(line, str) or not re.search(r'\bfigure\s+\d', line, re.I):
                continue
            if not re.search(r'\b(?:schematic|diagram|wiring)\b', line, re.I):
                continue
            words = {token.lower() for token in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*', line, re.I)}
            if topics <= words:
                key = (citation.get('source'), citation.get('source_hash'), citation.get('generation'), page)
                matches[key] = {'source': key[0], 'source_hash': key[1], 'generation': key[2], 'pdf_page': page}
    return next(iter(matches.values())) if len(matches) == 1 else None


def spoken_summary(result, question=None):
    if not isinstance(result, dict) or not isinstance(result.get('citations'), list):
        raise QuotationRefused('quotation_output_invalid')
    if not result['citations']:
        return result['answer_plain']
    if isinstance(question, str) and schematic_page(question, result['citations'], result.get('evidence', [])):
        return 'I found the schematic. Opening it now.'
    return 'I found the source.'


class QuotationAdapter:
    """One transport call per exact authorized turn, pending later commit."""

    def __init__(self, *, session_getter, authorize, transport, verify_citation,
                 wall_time=time.time):
        if not all(callable(fn) for fn in (session_getter, authorize, transport, verify_citation, wall_time)):
            raise QuotationRefused('quotation_dependencies_unavailable')
        self.get_session = session_getter
        self.authorize = authorize
        self.transport = transport
        self.verify_citation = verify_citation
        self.wall_time = wall_time
        self.pending = {}
        self.reserved = set()
        self.lock = threading.RLock()

    def __call__(self, call):
        if (not isinstance(call, dict) or call.get('schema') != 'biggy.voice-core-call.v1'
                or call.get('capability_id') != 'rag.qualified.quotation'
                or call.get('adapter_version') != 1):
            raise QuotationRefused('quotation_capability_invalid')
        inp = call.get('input')
        rid = call.get('correlation_id')
        if (not isinstance(inp, dict) or not _identity(rid) or not _identity(inp.get('session_id'))
                or call.get('idempotency_key') != rid or inp.get('correlation_id') != rid
                or inp.get('idempotency_key') != rid or not isinstance(inp.get('authority'), str)
                or not inp['authority'].startswith('owner_') or not isinstance(inp.get('objective'), str)
                or not inp['objective'].strip() or inp['objective'] != inp['objective'].strip()
                or hashlib.sha256(inp['objective'].encode()).hexdigest() != call.get('input_sha256')
                or type(call.get('deadline_ms')) is not int
                or int(self.wall_time() * 1000) >= call['deadline_ms']):
            raise QuotationRefused('quotation_identity_invalid')
        session = self.get_session(inp['session_id'])
        if session is None or getattr(session, 'profile', None) != 'biggy' or getattr(session, 'read_only', False):
            raise QuotationRefused('quotation_scope_invalid')
        self.authorize(session, call)
        key = (session.session_id, rid)
        # Fence before network I/O. An unknown transport result remains fenced.
        with self.lock:
            if key in self.reserved:
                raise QuotationRefused('quotation_already_dispatched')
            self.reserved.add(key)
        query = query_from_owner(inp['objective'])
        raw = self.transport(copy.deepcopy(call), query)
        result = validate_response(raw, verify_citation=self.verify_citation)
        result['original_input_sha256'] = call['input_sha256']
        result['normalized_query_sha256'] = hashlib.sha256(query.encode()).hexdigest()
        result['normalization'] = 'address-prefix-v1'
        result['scope'] = 'engineering-quotation-v1'
        self.authorize(session, call)
        if self.get_session(inp['session_id']) is not session or int(self.wall_time() * 1000) >= call['deadline_ms']:
            raise QuotationRefused('quotation_custody_changed')
        with self.lock:
            if key in self.pending:
                raise QuotationRefused('quotation_already_observed')
            self.pending[key] = {'call': copy.deepcopy(call), 'result': copy.deepcopy(result)}
        return {'state': 'observed_uncommitted', 'request_id': rid,
                'answer_plain': result['answer_plain'], 'citations': copy.deepcopy(result['citations']),
                'answer_mode': result['answer_mode'], 'model_used': None,
                'original_input_sha256': result['original_input_sha256'],
                'normalized_query_sha256': result['normalized_query_sha256'],
                'normalization': result['normalization'], 'scope': result['scope'],
                'final_answer': False, 'replay_allowed': False}

    def forget_verified_content(self, session, request_id):
        # Keep the small in-process one-use fence; discard source text after
        # the managed output reservation has been positively confirmed.
        with self.lock:
            self.pending.pop((session.session_id, request_id), None)

    def revalidate_for_commit(self, session, request_id, call):
        with self.lock:
            pending = copy.deepcopy(self.pending.get((session.session_id, request_id)))
        if not pending or pending['call'] != call or self.get_session(session.session_id) is not session:
            raise QuotationRefused('quotation_observation_changed')
        # The caller holds the session writer. It must perform the final
        # nonblocking owner/admission custody check after this source read;
        # reacquiring the writer here would violate the lock ordering.
        result = validate_response(pending['result'], verify_citation=self.verify_citation)
        result['original_input_sha256'] = call['input_sha256']
        result['normalized_query_sha256'] = hashlib.sha256(query_from_owner(call['input']['objective']).encode()).hexdigest()
        result['normalization'] = 'address-prefix-v1'
        result['scope'] = 'engineering-quotation-v1'
        if result != pending['result'] or int(self.wall_time() * 1000) >= call['deadline_ms']:
            raise QuotationRefused('quotation_source_changed')
        return result
