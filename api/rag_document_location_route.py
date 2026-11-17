"""Normal composer → existing Argus transport for exact file/page navigation.

Uses the existing request fence; never dispatches a model or queues speech.
"""
from __future__ import annotations

import re
import time
from pathlib import PurePosixPath
from urllib.parse import urlencode

from api.rag_document_location import ABSTAIN, is_location_request, location_query, _safe_source, markdown_text, locate_document


def location_target(prompt, body, *, allow_local_voice=False):
    if (not isinstance(body, dict) or not isinstance(prompt, str) or len(prompt) > 1000
            or any(body.get(key) for key in ('attachments', 'workspace_discussion', 'original_directory_recovery',
                                            'voice_transport', 'ptt_owned_tts'))
            or (body.get('biggy_local_voice') and not allow_local_voice)
            or any(key in body for key in ('workspace_discussion', 'original_directory_recovery', 'project', 'source', 'rea_request'))):
        return None
    from api.rag_document_discovery import discovery_intent
    if discovery_intent(prompt):return prompt
    from api.spoken_document_location import looks_like_location,navigation_query,SpokenLocationRefused
    if not looks_like_location(prompt):return None
    try:return navigation_query(prompt)
    except SpokenLocationRefused:return location_query(prompt)


def validated_location_reply(payload, prompt):
    if not isinstance(payload, dict) or payload.get('answer_mode') != 'document_location' or payload.get('model_used', 'missing') is not None:
        raise ValueError('unqualified_location_response')
    citations = payload.get('citations') or []
    if not isinstance(citations, list) or len(citations) > 5:
        raise ValueError('invalid_location_citations')
    if not citations:
        if payload.get('links') or payload.get('status') == 'LOCATED':
            raise ValueError('unsupported_location_claim')
        return ABSTAIN, []
    if payload.get('status') != 'LOCATED':
        raise ValueError('unqualified_location_status')
    names, links = set(), []
    requested = location_query(prompt)
    numbers = re.findall(r'\b(?:physical\s+|pdf\s+)?page\s+(\d+)\b', requested, re.I)
    figure = re.search(r'\bfig(?:ure)?\.?\s*(\d+(?:[-.]\d+)+)\b', requested, re.I)
    for cite in citations:
        source = _safe_source(cite.get('source'))
        if source.startswith('Projects/') and (source.casefold() not in requested.casefold()
                or not isinstance(cite.get('project'), str) or not cite['project']):
            raise ValueError('project_requires_exact_canonical_scope')
        base = PurePosixPath(source).name
        if not re.search(r'(?<![\w.-])'+re.escape(base)+r'(?![\w.-])', requested, re.I):
            raise ValueError('wrong_named_source')
        remainder = re.sub(re.escape(source), '', requested, flags=re.I)
        remainder = re.sub(re.escape(base), '', remainder, flags=re.I)
        if re.search(r'\.pdf\b', remainder, re.I):
            raise ValueError('ambiguous_named_source')
        names.add(source)
        page = cite.get('pdf_page')
        if (type(page) is not int or page < 1 or cite.get('physical_page') != page
                or cite.get('quality_state') != 'verified' or cite.get('citation_only') is not True
                or not re.fullmatch('[a-f0-9]{64}', str(cite.get('source_hash') or ''))
                or not re.fullmatch('[a-f0-9]{32}', str(cite.get('generation') or ''))
                or not str(cite.get('support') or '').strip()):
            raise ValueError('incomplete_location_provenance')
        if numbers and not re.search(r'\bprinted\s+page\b', requested, re.I) and any(int(n) != page for n in numbers):
            raise ValueError('wrong_physical_page')
        if figure and not re.match(r'Figure\s+'+re.escape(figure[1])+r'\s*:', cite['support'], re.I):
            raise ValueError('wrong_figure')
        url = '/api/biggy/rag-file?'+urlencode({'path': source})+'#page='+str(page)
        title = markdown_text(base)
        links.append('['+title+' — PDF page '+str(page)+']('+url+')')
    if len(names) != 1:
        raise ValueError('ambiguous_source')
    # Reconstruct authority independently at the Biggy delivery boundary.
    # The upstream hash/generation/caption cannot qualify themselves by shape.
    from api.argus_world import resolve_rag_library_root
    root = resolve_rag_library_root()
    if root is None:
        raise ValueError('library_root_unavailable')
    authoritative = locate_document({'query': requested}, collection='jarvis_kb', lib_root=root)
    keys = ('source', 'source_hash', 'generation', 'quality_state', 'pdf_page',
            'physical_page', 'printed_page', 'support', 'project', 'citation_only')
    expected = [{key: cite.get(key) for key in keys} for cite in authoritative.get('citations') or []]
    actual = [{key: cite.get(key) for key in keys} for cite in citations]
    if authoritative.get('status') != 'LOCATED' or actual != expected:
        raise ValueError('current_location_authority_mismatch')
    return 'Located in the original document:\n'+'\n'.join(markdown_text(c['support'])+' — PDF page '+str(c['pdf_page']) for c in citations)+'\n\n'+'\n'.join(links), citations


def handle_argus_location(handler, session, body, prompt, *, send, bad, session_lock, reader=None,allow_local_voice=False):
    target = location_target(prompt, body,allow_local_voice=allow_local_voice)
    if target is None or getattr(session, 'profile', None) != 'biggy' or (getattr(session, 'agent_runtime', None) != 'opencode' and not allow_local_voice):
        return False
    def reject(message, status):
        bad(handler, message, status)
        return True
    if body.get('message') != prompt:
        return reject('Original owner message does not match document navigation',409)
    # This typed navigation turn is silent. Reject partial/invalid explicit flags.
    if ('text_only' in body and type(body['text_only']) is not bool
            or 'suppress_speech' in body and type(body['suppress_speech']) is not bool
            or 'speak' in body and type(body['speak']) is not bool):
        return reject('Speech flags must be booleans', 400)
    if (body.get('text_only') is True or body.get('suppress_speech') is True) and not (
            body.get('text_only') is True and body.get('suppress_speech') is True and body.get('speak') is False):
        return reject('Text-only request is missing its speech suppression contract', 400)
    from api.opencode_start_gate import identity, session_fence, store
    sid, rid, digest = identity(body)
    if sid != session.session_id:
        return reject('Document navigation session does not match', 409)
    admission = 'argus-location-' + str(rid)
    with session_lock(sid), session_fence('biggy', sid):
        fence = store('biggy')
        row = fence.observe('biggy', rid)
        if not row or row['session_id'] != sid or row['payload_digest'] != digest:
            return reject('Document navigation reservation does not match', 409)
        if row['state'] != 'prepared':
            return reject('Document navigation was already consumed; inspect saved history', 409)
        if getattr(session, 'active_stream_id', None) or getattr(session, 'pending_user_message', None) or getattr(session, 'is_streaming', False):
            return reject('Finish the active response before opening a document', 409)
        fence.start_guarded('biggy', sid, rid, digest, admission)
        from api.argus_route import try_argus, mint_correlation_id
        correlation = mint_correlation_id()
        receipt = {'request_id': rid, 'correlation_id': correlation, 'target': target,
                   'backend': 'argus_document_location', 'model_used': None,'citations':[]}
        try:
            from api.rag_document_discovery import discovery_intent,resolve_discovery,revalidate_discovery,_check_deadline
            discovery_deadline=time.monotonic()+8
            discovery=resolve_discovery(prompt,deadline=discovery_deadline) if discovery_intent(prompt) else None
            if discovery:
                target=discovery['query'];receipt['target']=target;receipt['discovery']=discovery
            if is_location_request({'query':target}):
                result = (reader or try_argus)('Ask Argus: '+target, correlation_id=correlation)
            else:
                result={'ok':True,'answer_mode':'document_location','model_used':None,'status':'NEEDS_REVIEW','citations':[]}
            if not isinstance(result, dict) or not result.get('ok') or result.get('answer_mode') != 'document_location':
                raise ValueError('argus_location_not_verified')
            reply, citations = validated_location_reply(result, target)
            if discovery:
                revalidate_discovery(prompt,discovery,deadline=discovery_deadline)
                _check_deadline(discovery_deadline)
            receipt.update(transport=result.get('transport'), citations=citations, receipt=result.get('receipt'))
        except Exception as exc:
            reply, citations = ABSTAIN, []
            receipt['fail_closed_reason'] = str(exc) if type(exc).__name__=='DiscoveryRefused' else type(exc).__name__
        reply = '**A.R.G.U.S.:** '+reply
        stamp = time.time()
        assistant = {'role':'assistant', 'content':reply, 'timestamp':stamp+.001, 'request_id':rid,
                     'assistant_identity':'argus', 'argus_response':True, 'document_route':True,
                     'voice_personality':'argus' if citations and receipt.get('transport')=='argus_rag' and not receipt.get('fail_closed_reason') else 'biggy',
                     'delivery_state':'completed','voice_timing':{'request_id':rid,'lane':'argus_document_location'},
                     'answer_mode':'document_location', 'model_used':None, 'backend':'argus_document_location',
                     'citations':citations, 'rag_evidence':{'citations':citations}, 'retrieval_receipt':receipt,
                     'suppress_speech':True, 'tts_server_handled':True, 'spoken_text':'', 'spoken_reply':'',
                     '_correlation_id':correlation}
        session.messages.extend([{'role':'user','content':prompt,'timestamp':stamp,'request_id':rid},assistant])
        if not str(getattr(session,'title','') or '').strip() or session.title in {'Untitled','New chat','New Chat'}:
            session.title = prompt[:64]
        try:
            session.save()
        except Exception:
            return reject('Document result delivery is uncertain; inspect saved history', 503)
        fence.settle('biggy', rid, admission, verified=True)
        send(handler, {'session_id':sid, 'request_id':rid, 'stream_id':None, 'document_route':True,
                       'answer_mode':'document_location', 'model_used':None, 'backend':'argus_document_location',
                       'reply':reply, 'citations':citations, 'retrieval_receipt':receipt,
                       'delivery_state':'completed','timing':{'request_id':rid,'lane':'argus_document_location'},
                       'suppress_speech':True, 'tts_server_handled':True, 'title':session.title,
                       'session':session.compact() | {'messages':session.messages}})
        return True
