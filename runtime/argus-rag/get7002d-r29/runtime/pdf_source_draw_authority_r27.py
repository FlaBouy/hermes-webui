"""PDF image-draw authority with exact clip-command fingerprints (q/Q clip restore, path operands)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ContentStream

from staged_nested_form_recovery import compose, sha256_bytes

_PATH_OPS = frozenset({b"m", b"l", b"c", b"v", b"y", b"h", b"re"})
_CLIP_OPS = frozenset({b"W", b"W*"})


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_source_hash(pdf_path: str, expected: str) -> None:
    if sha256_file(pdf_path) != expected:
        raise ValueError("source_hash_mismatch")


def _draw_extent_pt_from_ctm(ctm: tuple[float, ...]) -> tuple[float, float]:
    return (abs(float(ctm[0])), abs(float(ctm[3])))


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


def _serialize_op(op: bytes, args) -> dict:
    return {"op": op.decode("latin-1"), "args": [float(v) for v in args] if args else []}


def clip_fingerprint_from_state(
    *,
    applied_clips: list[dict],
    form_bboxes: list[tuple[float, float, float, float]],
    ctm: tuple[float, ...],
) -> dict[str, Any]:
    payload = {
        "applied_clips": applied_clips,
        "form_bboxes_along_path": [list(b) for b in form_bboxes],
        "ctm_at_draw": [round(float(v), 6) for v in ctm],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return {
        "explicit_clip_in_path": bool(applied_clips),
        "applied_clips": applied_clips,
        "form_bboxes_along_path": payload["form_bboxes_along_path"],
        "clip_fingerprint_sha256": hashlib.sha256(canonical).hexdigest(),
    }


@dataclass
class _GraphicsState:
    matrix: tuple[float, ...]
    form_bboxes: list[tuple[float, float, float, float]]
    path_ops: list[dict] = field(default_factory=list)
    applied_clips: list[dict] = field(default_factory=list)


def _push_gs(stack: list[_GraphicsState], gs: _GraphicsState) -> None:
    stack.append(
        _GraphicsState(
            matrix=gs.matrix,
            form_bboxes=list(gs.form_bboxes),
            path_ops=list(gs.path_ops),
            applied_clips=list(gs.applied_clips),
        )
    )


def _walk(
    pdf_reader,
    stream_obj,
    resources: dict,
    gs: _GraphicsState,
    gs_stack: list[_GraphicsState],
    out: list[dict],
    path: str,
    page_num: int,
    page_rotation: int,
    state,
) -> str | None:
    xres = (resources or {}).get("/XObject") or {}
    for args, op in ContentStream(stream_obj, pdf_reader).operations:
        if op == b"q":
            _push_gs(gs_stack, gs)
        elif op == b"Q":
            if not gs_stack:
                return f"unbalanced_gs_stack:{path}"
            gs = gs_stack.pop()
        elif op == b"cm":
            gs.matrix = compose(gs.matrix, tuple(float(v) for v in args))
        elif op in _PATH_OPS:
            gs.path_ops.append(_serialize_op(op, args))
        elif op in _CLIP_OPS:
            if not gs.path_ops:
                return f"clip_without_path:{path}:{op!r}"
            clip_entry = {
                "fill_rule": op.decode("latin-1"),
                "path_operands": list(gs.path_ops),
                "ctm_at_clip": [round(float(v), 6) for v in gs.matrix],
            }
            gs.applied_clips.append(clip_entry)
            gs.path_ops = []
        elif op == b"n":
            gs.path_ops = []
        elif op == b"Do":
            name = args[0]
            if name not in xres:
                return f"missing_xobject:{path}:{name}"
            obj = xres[name].get_object()
            subtype = obj.get("/Subtype")
            if subtype == "/Image":
                data = obj.get_data()
                state["ordinal"] = state.get("ordinal", 0) + 1
                ctm = tuple(round(v, 6) for v in gs.matrix)
                ext = _draw_extent_pt_from_ctm(ctm)
                clip_state = clip_fingerprint_from_state(
                    applied_clips=list(gs.applied_clips),
                    form_bboxes=gs.form_bboxes,
                    ctm=gs.matrix,
                )
                out.append(
                    {
                        "pdf_page": page_num,
                        "page_rotation": page_rotation,
                        "source_stream_sha256": sha256_bytes(data),
                        "stream_width_px": int(obj.get("/Width", 0)),
                        "stream_height_px": int(obj.get("/Height", 0)),
                        "ctm_page_space": list(ctm),
                        "draw_extent_pt": [ext[0], ext[1]],
                        "clip_state": clip_state,
                        "form_path": path,
                        "page_image_do_ordinal": state["ordinal"],
                        "resource": str(name),
                    }
                )
            elif subtype == "/Form":
                fm = _form_matrix(obj)
                bbox = _form_bbox(obj)
                nested = _GraphicsState(
                    matrix=compose(gs.matrix, fm),
                    form_bboxes=list(gs.form_bboxes),
                    path_ops=list(gs.path_ops),
                    applied_clips=list(gs.applied_clips),
                )
                if bbox:
                    nested.form_bboxes.append(bbox)
                nested_stack: list[_GraphicsState] = []
                err = _walk(
                    pdf_reader,
                    obj,
                    obj.get("/Resources") or resources,
                    nested,
                    nested_stack,
                    out,
                    f"{path}>{name}",
                    page_num,
                    page_rotation,
                    state,
                )
                if err:
                    return err
        elif op in (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s"):
            gs.path_ops = []
        elif op == b"sh":
            return f"unsupported_shading_paint:{path}"
    return None


def enumerate_pdf_source_image_draws(pdf_path: str, *, expected_hash: str) -> list[dict]:
    verify_source_hash(pdf_path, expected_hash)
    reader = PdfReader(pdf_path)
    draws: list[dict] = []
    for i, page in enumerate(reader.pages):
        page_num = i + 1
        rotation = int(page.get("/Rotate") or 0)
        resources = page.get("/Resources") or {}
        gs = _GraphicsState(matrix=(1.0, 0.0, 0.0, 1.0, 0.0, 0.0), form_bboxes=[])
        gs_stack: list[_GraphicsState] = []
        state: dict[str, Any] = {"ordinal": 0}
        err = _walk(reader, page.get_contents(), resources, gs, gs_stack, draws, "page", page_num, rotation, state)
        if err:
            raise ValueError(err)
    for d in draws:
        d["source_hash"] = expected_hash
    return draws


def authority_by_stream(draws: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for d in draws:
        out.setdefault(d["source_stream_sha256"], []).append(d)
    return out


def build_clip_sidecar_from_pdf(pdf_path: str, *, expected_hash: str) -> dict[tuple[int, str, int], dict]:
    draws = enumerate_pdf_source_image_draws(pdf_path, expected_hash=expected_hash)
    return {
        (int(d["pdf_page"]), str(d["source_stream_sha256"]), int(d["page_image_do_ordinal"])): d.get("clip_state")
        for d in draws
    }


def preserved_candidate_draw_record(
    stencil_draw: dict,
    *,
    source_hash: str,
    clip_sidecar: dict[tuple[int, str, int], dict] | None = None,
) -> dict[str, Any]:
    m = stencil_draw.get("matrix") or stencil_draw.get("ctm")
    if not m:
        raise ValueError("missing_matrix")
    ctm = [float(v) for v in m]
    ext = _draw_extent_pt_from_ctm(tuple(ctm))
    clip = stencil_draw.get("clip_state")
    if clip is None and clip_sidecar is not None:
        key = (
            int(stencil_draw["pdf_page"]),
            str(stencil_draw["source_stream_sha256"]),
            int(stencil_draw.get("page_image_do_ordinal") or 0),
        )
        clip = clip_sidecar.get(key)
    return {
        "source_hash": source_hash,
        "pdf_page": int(stencil_draw["pdf_page"]),
        "source_stream_sha256": str(stencil_draw["source_stream_sha256"]),
        "object_identity": stencil_draw.get("identity"),
        "page_image_do_ordinal": stencil_draw.get("page_image_do_ordinal"),
        "ctm_page_space": ctm,
        "draw_extent_pt": [ext[0], ext[1]],
        "stream_width_px": int(stencil_draw.get("width") or stencil_draw.get("stream_width") or 0),
        "stream_height_px": int(stencil_draw.get("height") or stencil_draw.get("stream_height") or 0),
        "form_path": stencil_draw.get("form_path"),
        "resource": stencil_draw.get("resource"),
        "clip_state": clip,
    }


def _float_eq(a: float, b: float, *, ulp: int = 4) -> bool:
    if not (math.isfinite(a) and math.isfinite(b)):
        return False
    return abs(a - b) <= ulp * max(math.ulp(a), math.ulp(b), 1e-9)


def compare_preserved_to_pdf_authority(preserved: dict, authority: dict) -> tuple[bool, str | None]:
    if preserved.get("source_hash") != authority.get("source_hash"):
        return False, "source_hash_mismatch"
    if int(preserved.get("pdf_page", -1)) != int(authority.get("pdf_page", -2)):
        return False, "pdf_page_mismatch"
    if preserved.get("source_stream_sha256") != authority.get("source_stream_sha256"):
        return False, "source_stream_sha256_mismatch"
    pc = preserved.get("ctm_page_space")
    ac = authority.get("ctm_page_space")
    if not pc or not ac or len(pc) != 6 or len(ac) != 6:
        return False, "invalid_ctm"
    for a, b in zip(pc, ac):
        if not _float_eq(float(a), float(b)):
            return False, "ctm_mismatch_vs_fresh_pdf"
    pe = preserved.get("draw_extent_pt") or []
    ae = authority.get("draw_extent_pt") or []
    if len(pe) != 2 or len(ae) != 2:
        return False, "draw_extent_missing"
    if not _float_eq(float(pe[0]), float(ae[0])) or not _float_eq(float(pe[1]), float(ae[1])):
        return False, "draw_extent_pt_mismatch"
    if int(preserved.get("stream_width_px", -1)) != int(authority.get("stream_width_px", -2)):
        return False, "stream_width_px_mismatch"
    if int(preserved.get("stream_height_px", -1)) != int(authority.get("stream_height_px", -2)):
        return False, "stream_height_px_mismatch"
    if preserved.get("page_image_do_ordinal") is not None:
        if int(preserved.get("page_image_do_ordinal", -1)) != int(authority.get("page_image_do_ordinal", -2)):
            return False, "page_image_do_ordinal_mismatch"
    pres_clip = preserved.get("clip_state") or {}
    auth_clip = authority.get("clip_state") or {}
    pf = pres_clip.get("clip_fingerprint_sha256")
    af = auth_clip.get("clip_fingerprint_sha256")
    if auth_clip.get("explicit_clip_in_path") or auth_clip.get("applied_clips"):
        if not pf:
            return False, "preserved_missing_clip_fingerprint"
        if pf != af:
            return False, "clip_fingerprint_mismatch"
    elif pf and pf != af:
        return False, "preserved_invented_clip_fingerprint"
    return True, None


def mutate_png_file(png: Path, tmp_dir: Path) -> Path:
    from PIL import Image, ImageDraw

    img = Image.open(png)
    out = tmp_dir / f"mut-{png.name}"
    m = img.copy()
    ImageDraw.Draw(m).rectangle([0, 0, min(20, m.width), min(20, m.height)], fill=(255, 255, 255))
    m.save(out)
    return out
