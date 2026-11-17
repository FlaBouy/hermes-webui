"""STAGED nested Form XObject image recovery (offline lane; not production Argus merge)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from pypdf.generic import ContentStream


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compose(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    return (
        a[0] * b[0] + a[2] * b[1],
        a[1] * b[0] + a[3] * b[1],
        a[0] * b[2] + a[2] * b[3],
        a[1] * b[2] + a[3] * b[3],
        a[0] * b[4] + a[2] * b[5] + a[4],
        a[1] * b[4] + a[3] * b[5] + a[5],
    )


@dataclass
class ResourceLimits:
    max_form_depth: int = 32
    max_form_invocations: int = 512
    max_stream_operations: int = 100_000
    max_image_draws: int = 256


@dataclass
class WalkState:
    limits: ResourceLimits
    form_depth: int = 0
    form_invocations: int = 0
    stream_operations: int = 0
    form_chain: tuple[str, ...] = ()
    page_image_do_ordinal: int = 0


def _form_matrix(form_obj) -> tuple[float, ...]:
    m = form_obj.get("/Matrix")
    if m is None:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return tuple(float(v) for v in m)


def _form_bbox(form_obj) -> tuple[float, float, float, float] | None:
    bb = form_obj.get("/BBox")
    if bb is None:
        return None
    return tuple(float(v) for v in bb)


def _xobject_resources(resources: dict) -> dict:
    if not resources:
        return {}
    if "/XObject" in resources:
        return resources.get("/XObject", {}) or {}
    return resources


def _walk_stream(
    pdf,
    stream_obj,
    resources: dict,
    matrix: tuple[float, ...],
    stack: list[tuple[float, ...]],
    out: list[dict],
    path: str,
    state: WalkState,
    include_xobject_refs: bool = False,
) -> str | None:
    xres = _xobject_resources(resources)
    try:
        for args, op in ContentStream(stream_obj, pdf).operations:
            state.stream_operations += 1
            if state.stream_operations > state.limits.max_stream_operations:
                return f"max_stream_operations:{path}"
            if op == b"q":
                stack.append(matrix)
            elif op == b"Q":
                if not stack:
                    return f"unbalanced_stack:{path}"
                matrix = stack.pop()
            elif op == b"cm":
                matrix = compose(matrix, tuple(float(v) for v in args))
            elif op == b"Do":
                name = args[0]
                rname = str(name)
                if name not in xres:
                    return f"missing_xobject:{path}:{name}"
                obj = xres[name].get_object()
                subtype = obj.get("/Subtype")
                if subtype == "/Image":
                    if len(out) >= state.limits.max_image_draws:
                        return f"max_image_draws:{path}"
                    data = obj.get_data()
                    state.page_image_do_ordinal += 1
                    out.append(
                        {
                            "form_path": path,
                            "resource": rname,
                            "page_image_do_ordinal": state.page_image_do_ordinal,
                            "matrix": [round(v, 6) for v in matrix],
                            "width": int(obj.get("/Width", 0)),
                            "height": int(obj.get("/Height", 0)),
                            "source_stream_sha256": sha256_bytes(data),
                            "filter": str(obj.get("/Filter", "")),
                            "bits_per_component": int(obj.get("/BitsPerComponent", 0)),
                            "color_space": str(obj.get("/ColorSpace", "")),
                            "image_mask": bool(obj.get("/ImageMask")),
                            "draw_kind": "xobject",
                            "inline_ordinal": None,
                        }
                    )
                    if include_xobject_refs:
                        out[-1]["_xobject_ref"] = obj
                elif subtype == "/Form":
                    state.form_invocations += 1
                    if state.form_invocations > state.limits.max_form_invocations:
                        return f"max_form_invocations:{path}"
                    if state.form_depth + 1 > state.limits.max_form_depth:
                        return f"max_form_depth:{path}:{rname}"
                    if rname in state.form_chain:
                        return f"form_cycle:{path}:{rname}"
                    fm = _form_matrix(obj)
                    bbox = _form_bbox(obj)
                    nested_matrix = compose(matrix, fm)
                    nested_resources = obj.get("/Resources") or resources
                    nested_state = WalkState(
                        limits=state.limits,
                        form_depth=state.form_depth + 1,
                        form_invocations=state.form_invocations,
                        stream_operations=state.stream_operations,
                        form_chain=state.form_chain + (rname,),
                        page_image_do_ordinal=state.page_image_do_ordinal,
                    )
                    err = _walk_stream(
                        pdf,
                        obj,
                        nested_resources,
                        nested_matrix,
                        stack,
                        out,
                        f"{path}>{rname}",
                        nested_state,
                        include_xobject_refs,
                    )
                    state.page_image_do_ordinal = nested_state.page_image_do_ordinal
                    state.stream_operations = nested_state.stream_operations
                    if err:
                        return err
                else:
                    return f"unsupported_do_subtype:{path}:{subtype}"
        return None
    except Exception as exc:
        return f"stream_error:{path}:{exc}"


def enumerate_staged_form_nested_draws(
    page,
    limits: ResourceLimits | None = None,
    include_xobject_refs: bool = False,
) -> tuple[list[dict], str | None, dict]:
    """Enumerate Image paints with page-space CTM, Do order, and get_data() pins."""
    limits = limits or ResourceLimits()
    pdf = page.pdf
    resources = page.get("/Resources") or {}
    matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack: list[tuple[float, ...]] = []
    out: list[dict] = []
    state = WalkState(limits=limits)
    err = _walk_stream(pdf, page.get_contents(), resources, matrix, stack, out, "page", state, include_xobject_refs)
    if stack:
        return out, "unbalanced_stack_at_end", _walk_meta(state, limits)
    return out, err, _walk_meta(state, limits)


def _walk_meta(state: WalkState, limits: ResourceLimits) -> dict:
    return {
        "form_depth_reached": state.form_depth,
        "form_invocations": state.form_invocations,
        "stream_operations": state.stream_operations,
        "image_draw_count": state.page_image_do_ordinal,
        "limits": {
            "max_form_depth": limits.max_form_depth,
            "max_form_invocations": limits.max_form_invocations,
            "max_stream_operations": limits.max_stream_operations,
            "max_image_draws": limits.max_image_draws,
        },
    }


def match_draws_to_embedded_assets(draws: list[dict], embedded_shas: list[str]) -> list[dict]:
    by_sha: dict[str, list[dict]] = {}
    for d in draws:
        by_sha.setdefault(d["source_stream_sha256"], []).append(d)
    paired = []
    for sha in embedded_shas:
        candidates = by_sha.get(sha, [])
        if len(candidates) == 1:
            row = dict(candidates[0])
            row["match_method"] = "source_stream_sha256"
            paired.append(row)
        elif len(candidates) > 1:
            row = dict(candidates[0])
            row["match_method"] = "source_stream_sha256_ambiguous_first"
            paired.append(row)
        else:
            paired.append({"source_stream_sha256": sha, "match_method": "missing_draw"})
    return paired
