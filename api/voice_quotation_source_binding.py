"""Candidate binding to the exact source configuration used by the RAG API.

The running sidecar's identity, loaded code, registry environment and matching
library root still need independent preflight verification before deployment.
"""
from __future__ import annotations

import ast
from pathlib import Path


class BindingRefused(ValueError):
    pass


def literal_assignment(path, name):
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError, UnicodeError):
        raise BindingRefused('rag_configuration_unavailable') from None
    values = []
    for row in tree.body:
        if isinstance(row, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in row.targets):
            if not isinstance(row.value, ast.Constant) or not isinstance(row.value.value, str):
                raise BindingRefused('rag_configuration_nonliteral')
            values.append(row.value.value)
    if len(values) != 1 or not values[0].strip():
        raise BindingRefused('rag_configuration_ambiguous')
    return values[0]


def make_installed_verifier(*, make_verifier):
    if not callable(make_verifier):
        raise BindingRefused('rag_verifier_unavailable')
    from api import argus_review_contract  # noqa: F401: establishes deployed runtime path
    from api.rag_document_location import _verified_reader
    import review_readiness
    root = Path(__file__).resolve().parents[1] / 'runtime' / 'argus-rag'
    if Path(review_readiness.__file__).resolve() != (root / 'review_readiness.py').resolve():
        raise BindingRefused('rag_readiness_module_changed')
    digest, payload_matches, page_chunks = review_readiness.digest, review_readiness.payload_matches, review_readiness.page_chunks
    collection = literal_assignment(root / 'rag_config.py', 'COLLECTION')
    library = Path(literal_assignment(root / 'jarvis_rag_poc.py', 'LIB_ROOT'))
    if not library.is_absolute() or not library.is_dir():
        raise BindingRefused('rag_library_unavailable')
    reader = _verified_reader()
    if Path(reader.__file__).resolve() != Path('/Users/rick/bin/verified_library_reader.py').resolve():
        raise BindingRefused('rag_reader_module_changed')
    return make_verifier(verify_match_against_ready=reader.verify_match_against_ready,
                         load_ready_binding=reader.load_ready_binding,
                         collection=collection, library_root=library,
                         digest_fn=digest, payload_matches_fn=payload_matches,
                         page_chunks_fn=page_chunks,
                         ordered_spans_fn=review_readiness._v2_ordered_spans,
                         review_context_fn=review_readiness._source_review_context)
