"""Punctuation-only spoken PDF resolution against exact current catalog names.

The retained transcript is never edited. This produces a separate navigation
query only; current READY/hash/page authority is still checked downstream.
"""
import re
from pathlib import PurePosixPath
from api.rag_document_location import location_query,is_location_request,_NAV,_INTERPRET,_source_names
class SpokenLocationRefused(ValueError):pass

def looks_like_location(text):
    query=location_query(text)
    return bool(isinstance(query,str) and len(query)<=1000 and _NAV.search(query) and not _INTERPRET.search(query) and re.search(r'(?:\.pdf\b|\bpdf\b)',query,re.I))

def navigation_query(text,*,names=None):
    query=re.sub(r'(\.pdf)\.(?=\s*$)',r'\1',location_query(text),flags=re.I)
    if not looks_like_location(text):raise SpokenLocationRefused('Not a bounded file navigation request.')
    if is_location_request({'query':query}):return query
    if re.search(r'(?:^|[/\\\s])\.\.[/\\]|file://|[A-Za-z]:[/\\]',query):raise SpokenLocationRefused('Unsafe source spelling.')
    names=_source_names('jarvis_kb') if names is None else names
    matches=[]
    for source in names:
        if not isinstance(source,str) or not source.lower().endswith('.pdf'):continue
        base=PurePosixPath(source).name
        # Prefer exact full canonical path. Basename alone cannot choose project.
        for name in dict.fromkeys((source,base)):
            stem=name[:-4]
            pattern=r'(?<![\w./\\-])'+re.escape(stem)+r'(?:\s+dot)?\s+pdf\b'
            for found in re.finditer(pattern,query,re.I):matches.append((source,name,found.span()))
    identities={source for source,_,_ in matches}
    if len(identities)!=1:raise SpokenLocationRefused('Spoken filename is missing or ambiguous in the current catalog.')
    source=next(iter(identities))
    full=[m for m in matches if m[1]==source]
    chosen=full or matches
    if source.startswith('Projects/') and not full:raise SpokenLocationRefused('Project navigation requires its exact canonical project path.')
    spans={m[2] for m in chosen}
    if len(spans)!=1:raise SpokenLocationRefused('More than one spoken filename occurrence.')
    a,b=next(iter(spans));normalized=query[:a]+chosen[0][1]+query[b:]
    normalized=re.sub(r'(\.pdf)\.(?=\s*$)',r'\1',normalized,flags=re.I)
    if not is_location_request({'query':normalized}):raise SpokenLocationRefused('Spoken file request remains unqualified.')
    return normalized
