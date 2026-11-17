"""Staged cohort-opt-in repair for zero-width vertical words on rotated pages (90/180/270).

Mirrors Argus repair_zero_width_vertical_words gates using display-space glyph quads
derived from PDFium char boxes. Rotation 0 delegates to live Argus unchanged.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
from typing import Any

import pypdfium2.raw as raw

from render_geometry import pdfium_bounds_to_display, word_bounds_pdfium


def _norm(s: str) -> str:
    import review_native_recovery as rnr

    return rnr.norm(s)


def _display_aabb(page: Any, l: float, b: float, r: float, t: float) -> tuple[float, float, float, float]:
    pw, ph = page.get_size()
    rot = int(page.get_rotation() or 0) % 360
    dl, dt, dr, db = pdfium_bounds_to_display(l, b, r, t, rotation=rot, page_w=pw, page_h=ph)
    return min(dl, dr), min(dt, db), max(dl, dr), max(dt, db)


def _glyphs_display(page: Any, chars: list, char_indices: list) -> list[tuple[str, tuple[float, float, float, float], int]]:
    glyphs: list[tuple[str, tuple[float, float, float, float], int]] = []
    for (value, box), ci in zip(chars, char_indices, strict=True):
        l, b, r, t = box
        da = _display_aabb(page, l, b, r, t)
        for c in _norm(value):
            glyphs.append((c, da, ci))
    return glyphs


def repair_zero_width_vertical_words_rotated(
    page: Any,
    tp: Any,
    words: list[dict[str, Any]],
    chars: list,
    char_indices: list,
    mismatches: list[dict[str, Any]],
    *,
    allow_short: bool = False,
) -> tuple[dict[int, dict], list[dict[str, Any]], dict[str, Any]]:
    empty: tuple[dict, list, dict] = ({}, mismatches, {})
    rot = int(page.get_rotation() or 0) % 360
    if rot not in (90, 180, 270):
        return empty
    if any(abs(v) > 0.01 for v in page.get_cropbox()[:2]):
        return empty
    glyphs = _glyphs_display(page, chars, char_indices)
    if not glyphs or len(glyphs) > 12000:
        return empty
    if collections.Counter("".join(g[0] for g in glyphs)) != collections.Counter(_norm("".join(w["text"] for w in words))):
        return empty
    sequence = "".join(g[0] for g in glyphs)
    angles: dict[int, float] = {}
    bad: dict[int, int] = {}
    for mi, m in enumerate(mismatches):
        a = m.get("bbox") or {}
        try:
            values = [float(a[k]) for k in ["xMin", "xMax", "yMin", "yMax"]]
            if not all(math.isfinite(v) for v in values):
                continue
            found = [
                i
                for i, w in enumerate(words)
                if w["text"] == m.get("native")
                and all(abs(w[k] - float(a[k])) < 0.0001 for k in ["xMin", "xMax", "yMin", "yMax"])
            ]
            if len(found) == 1:
                bad[mi] = found[0]
        except (KeyError, ValueError, TypeError):
            continue
    protected: set[int] = set()
    for wi, word in enumerate(words):
        if wi in bad.values():
            continue
        dl, dt, dr, db = float(word["xMin"]), float(word["yMin"]), float(word["xMax"]), float(word["yMax"])
        for i, (_, box, _) in enumerate(glyphs):
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            if dl - 0.15 <= cx <= dr + 0.15 and dt - 0.15 <= cy <= db + 0.15:
                protected.add(i)
    updates: dict[int, dict] = {}
    remaining: list[dict[str, Any]] = []
    used: set[int] = set()
    trace: list[dict[str, Any]] = []
    pw, ph = page.get_size()
    for mi, m in enumerate(mismatches):
        wi = bad.get(mi)
        target = _norm(m.get("native", ""))
        a = m.get("bbox") or {}
        if wi is None or not (1 if allow_short is True else 3) <= len(target) <= 128:
            remaining.append(m)
            continue
        if abs(float(words[wi]["xMax"]) - float(words[wi]["xMin"])) > 0.000001:
            remaining.append(m)
            continue
        dl, dt, dr, db = float(a["xMin"]), float(a["yMin"]), float(a["xMax"]), float(a["yMax"])
        anchor_height = db - dt
        if not 2 <= anchor_height <= 72:
            remaining.append(m)
            continue
        pl, pb, pr, pt = word_bounds_pdfium(rot, pw, ph, a)
        matches: list[tuple[tuple[int, ...], dict, float]] = []
        offset = 0
        attempts = 0
        while True:
            start = sequence.find(target, offset)
            if start < 0:
                break
            offset = start + 1
            attempts += 1
            if attempts > 256:
                matches = []
                break
            ids = tuple(range(start, start + len(target)))
            if protected.intersection(ids) or used.intersection(ids):
                continue
            span = [glyphs[i] for i in ids]
            boxes = [g[1] for g in span]
            if not all(all(math.isfinite(v) for v in z) and z[2] > z[0] and z[3] > z[1] for z in boxes):
                continue
            rotation_angles: list[float] = []
            for _, _, ci in span:
                if ci not in angles:
                    angles[ci] = float(raw.FPDFText_GetCharAngle(tp, ci))
                rotation_angles.append(angles[ci])
            xs = [(z[0] + z[2]) / 2 for z in boxes]
            ys = [(z[1] + z[3]) / 2 for z in boxes]
            width = max(z[2] - z[0] for z in boxes)
            if rot in (90, 270):
                if max(xs) - min(xs) > max(8.0, anchor_height * 0.2):
                    continue
                if not (min(ys) <= db + 0.5 and max(ys) >= dt - 0.5):
                    continue
            else:
                if not all(
                    math.isfinite(v) and abs(math.cos(v)) < 0.0001 and abs(math.sin(v) - math.sin(rotation_angles[0])) < 0.0001
                    for v in rotation_angles
                ):
                    continue
                direction = -math.sin(rotation_angles[0])
                if max(xs) - min(xs) > width * 0.7 + 0.15:
                    continue
                if not dt - 0.5 <= ys[0] <= db + 0.5:
                    continue
                if not all(-0.15 <= direction * (ys[i + 1] - ys[i]) <= width * 3 for i in range(len(ys) - 1)):
                    continue
            left = min(z[0] for z in boxes)
            right = max(z[2] for z in boxes)
            top = min(z[1] for z in boxes)
            bottom = max(z[3] for z in boxes)
            if rot in (90, 270):
                if not abs((left + right) / 2 - (dl + dr) / 2) <= max(8.0, anchor_height * 0.15):
                    continue
            else:
                if not left - 0.5 <= dl <= right + 0.5:
                    continue
                if not pl - 0.5 <= (left + right) / 2 <= pr + 0.5:
                    continue
            if not anchor_height * 0.05 <= right - left <= anchor_height * 2.5:
                continue
            update = dict(xMin=left, xMax=right, yMin=top, yMax=bottom)
            matches.append((ids, update, rotation_angles[0]))
        anchor_matches = [
            m
            for m in matches
            if abs(sum((glyphs[i][1][0] + glyphs[i][1][2]) / 2 for i in m[0]) / len(m[0]) - (dl + dr) / 2)
            <= max(8.0, anchor_height * 0.15)
            and min((glyphs[i][1][1] + glyphs[i][1][3]) / 2 for i in m[0]) <= db + 0.5
            and max((glyphs[i][1][1] + glyphs[i][1][3]) / 2 for i in m[0]) >= dt - 0.5
        ]
        if len(anchor_matches) != 1:
            remaining.append(m)
            continue
        ids, update, angle = anchor_matches[0]
        used.update(ids)
        updates[wi] = update
        trace.append(
            {
                "word": words[wi]["text"],
                "word_index": wi,
                "source_char_indices": [glyphs[i][2] for i in ids],
                "angle": angle,
                "original_bbox": dict(a),
                "repaired_bbox": update,
                "basis": "pdfium_glyph_display_quads",
            }
        )
    evidence = (
        {
            "kind": "staged_unique_anchored_vertical_glyph_span_rotated",
            "rotation": rot,
            "words": len(updates),
            "trace": trace,
            "trace_sha256": hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest(),
        }
        if updates
        else {}
    )
    return updates, remaining, evidence
