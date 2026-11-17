"""Bounded XObject resolution for staged nested Form recovery (offline)."""
from __future__ import annotations

from staged_nested_form_recovery import ResourceLimits, enumerate_staged_form_nested_draws


def resolve_xobject_for_draw(page, draw: dict, limits: ResourceLimits | None = None):
    """Return pypdf Image XObject for one profile draw (ordinal + matrix + stream + resource)."""
    draws, err, _ = enumerate_staged_form_nested_draws(page, limits=limits, include_xobject_refs=True)
    if err:
        raise ValueError(f"Nested form walk failed: {err}")
    target_ord = int(draw["page_image_do_ordinal"])
    target_sha = draw["source_stream_sha256"]
    target_matrix = tuple(draw["matrix"])
    target_resource = str(draw.get("resource", ""))
    matches = []
    for d in draws:
        if int(d["page_image_do_ordinal"]) != target_ord:
            continue
        if d["source_stream_sha256"] != target_sha:
            continue
        if tuple(d["matrix"]) != target_matrix:
            continue
        if str(d.get("resource", "")) != target_resource:
            continue
        matches.append(d)
    if len(matches) != 1:
        raise ValueError("Source image draw/profile mismatch")
    obj = matches[0].get("_xobject_ref")
    if obj is None:
        raise ValueError("Profile stream bytes not found in PDF")
    return obj
