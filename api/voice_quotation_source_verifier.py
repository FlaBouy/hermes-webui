"""Candidate binding to the existing strict READY-only source reader.

This module is staged only. The owner must inject the current production
collection/root and the same digest, payload, and chunking functions used by the
RAG service. No settings or network clients are initialized here.
"""
from __future__ import annotations

import copy
from pathlib import Path


class SourceVerificationRefused(ValueError):
    pass


def _classify(text, binding, citation, ordered_spans_fn, review_context_fn):
    pages = binding.manifest.get('pages')
    page_number = citation.get('pdf_page')
    if not isinstance(pages, list) or type(page_number) is not int:
        raise SourceVerificationRefused('source_page_unavailable')
    matches = [p for p in pages if isinstance(p, dict) and p.get('pdf_page') == page_number]
    if len(matches) != 1:
        raise SourceVerificationRefused('source_page_ambiguous')
    page = matches[0]
    spans = ordered_spans_fn(page)
    context = review_context_fn(page)
    if not isinstance(context, str) or not text.startswith(context):
        raise SourceVerificationRefused('source_review_context_changed')
    normalize = lambda value: ' '.join(value.split())
    labels = {}
    for span in spans:
        item = page['items'][span['source_item_index']]
        key = normalize(span['line'])
        label = item.get('label')
        if not key or label not in {'native_text_block', 'codex_visual_asset_transcription'}:
            raise SourceVerificationRefused('source_item_unqualified')
        if key in labels and labels[key] != label:
            raise SourceVerificationRefused('source_item_label_ambiguous')
        labels[key] = label
    native, visual = [], []
    for line in text[len(context):].splitlines():
        key = normalize(line)
        if not key:
            continue
        label = labels.get(key)
        if label == 'native_text_block':
            native.append(line)
        elif label == 'codex_visual_asset_transcription':
            visual.append(line.removeprefix('Embedded source image: ').strip())
        else:
            raise SourceVerificationRefused('source_chunk_line_unassociated')
    if not native and not visual:
        raise SourceVerificationRefused('source_chunk_empty')
    return {'text': text, 'native': native, 'visual': visual,
            'review_context': context.rstrip('\n'), 'unclassified': ''}


def make_verifier(*, verify_match_against_ready, load_ready_binding, collection, library_root,
                  digest_fn, payload_matches_fn, page_chunks_fn, ordered_spans_fn, review_context_fn):
    if (not callable(verify_match_against_ready) or not isinstance(collection, str)
            or not collection.strip() or not isinstance(library_root, (str, Path))
            or not all(callable(v) for v in (load_ready_binding, digest_fn, payload_matches_fn,
                                             page_chunks_fn, ordered_spans_fn, review_context_fn))):
        raise SourceVerificationRefused('source_verifier_configuration_invalid')
    root = Path(library_root)

    def verify(citation):
        if not isinstance(citation, dict) or not isinstance(citation.get('support'), str):
            raise SourceVerificationRefused('citation_invalid')
        match = copy.deepcopy(citation)
        # The RAG formatter carries exact authoritative text under `support`;
        # the existing READY reader expects it under `support_text`.
        match['support_text'] = citation['support']
        # The formatter omits source_version; the READY reader independently
        # compares this value and source_hash to the active source binding.
        if 'source_version' not in match:
            match['source_version'] = match.get('source_hash')
        try:
            chunk = verify_match_against_ready(
                match, collection=collection, lib_root=root, digest_fn=digest_fn,
                payload_matches_fn=payload_matches_fn, page_chunks_fn=page_chunks_fn)
        except Exception:
            raise SourceVerificationRefused('source_verification_failed') from None
        text = getattr(chunk, 'text', None)
        if not isinstance(text, str):
            raise SourceVerificationRefused('source_chunk_unavailable')
        # Legacy chunks carry page-wide items, not item references. Only use
        # them if the complete page independently admits an exact ordered
        # line-to-item association. Ambiguity fails closed.
        binding = load_ready_binding(collection, citation['source'])
        if (binding is None or binding.source_hash != citation['source_hash']
                or binding.active_generation != citation['generation']):
            raise SourceVerificationRefused('source_binding_changed')
        try:
            return _classify(text, binding, citation, ordered_spans_fn, review_context_fn)
        except Exception:
            # The exact chunk and source version are already independently
            # verified. Preserve mixed or unsupported provenance honestly;
            # never present any of it as original text or speak it as such.
            return {'text': text, 'native': [], 'visual': [],
                    'review_context': '', 'unclassified': text}

    return verify
