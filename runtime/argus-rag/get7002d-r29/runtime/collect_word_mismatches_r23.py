"""Collect ALL unresolved word-box mismatches (no [:20] truncation) for staged review."""
from __future__ import annotations

import sys
from pathlib import Path

ARGUS = Path("/Users/rick/hermes-webui/runtime/argus-rag")
if str(ARGUS) not in sys.path:
    sys.path.insert(0, str(ARGUS))

import review_native_recovery as rnr  # noqa: E402


def collect_final_mismatches(
    pdf_path: str,
    page_index: int,
    *,
    exporter: str = "bbox",
    unique_glyph_assignment: bool = True,
    vertical_glyph_assignment: bool = True,
    oblique_glyph_assignment: bool = True,
    short_vertical_glyph_assignment: bool = False,
) -> dict:
    """page_index: 0-based."""
    path = str(Path(pdf_path).resolve())
    tree = rnr.geometry_document(path, exporter)
    xml_pages = [x for x in tree.iter() if x.tag.endswith("}page")]
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(path)
    xp = xml_pages[page_index]
    page = doc[page_index]
    tp = page.get_textpage()
    words = []
    mismatches = []
    chars = []
    loose_chars = []
    char_indices = []
    seen_chars = set()
    for ci in range(tp.count_chars()):
        import pypdfium2.raw as raw

        u = raw.FPDFText_GetUnicode(tp, ci)
        if not u:
            continue
        c = (
            "-"
            if raw.FPDFText_IsHyphen(tp, ci) == 1
            else chr(u)
        )
        box = tp.get_charbox(ci)
        loose = tp.get_charbox(ci, loose=True)
        key = (c, tuple(round(v, 3) for v in box))
        if key in seen_chars and not c.isspace():
            continue
        seen_chars.add(key)
        chars.append((c, box))
        char_indices.append(ci)
        loose_chars.append((c, loose))

    for word in xp.iter():
        if not word.tag.endswith("}word"):
            continue
        text = "".join(word.itertext())
        a = word.attrib
        w = {k: float(a[k]) for k in ["xMin", "xMax", "yMin", "yMax"]}
        w["text"] = text
        words.append(w)
        try:
            l, b, rr, t = rnr.word_bounds(page, a)
            got = "".join(
                c
                for c, (cl, cb, cr, ct) in chars
                if l - 0.15 <= (cl + cr) / 2 <= rr + 0.15 and b - 0.15 <= (cb + ct) / 2 <= t + 0.15
            )
            if rnr.norm(text) != rnr.norm(got):
                alternate = "".join(
                    c
                    for c, (cl, cb, cr, ct) in loose_chars
                    if l - 0.15 <= (cl + cr) / 2 <= rr + 0.15 and b - 0.15 <= (cb + ct) / 2 <= t + 0.15
                )
                if rnr.norm(text) == rnr.norm(alternate):
                    got = alternate
                elif exporter == "html":
                    for candidates in [chars, loose_chars]:
                        region = [
                            (c, box)
                            for c, box in candidates
                            if l - 0.15 <= (box[0] + box[2]) / 2 <= rr + 0.15
                            and b - 0.15 <= (box[1] + box[3]) / 2 <= t + 0.15
                        ]
                        ordered = rnr.spatial_text(region)
                        if rnr.norm(text) == rnr.norm(ordered):
                            got = ordered
                            break
            if rnr.norm(text) != rnr.norm(got):
                mismatches.append({"native": text, "independent_region": got, "bbox": dict(a)})
        except Exception as exc:
            mismatches.append({"native": text, "error": str(exc), "bbox": dict(a)})

    whole = "".join(c for c, box in chars)
    native = "".join(w["text"] for w in words)
    import collections

    conservation = collections.Counter(rnr.norm(whole)) == collections.Counter(rnr.norm(native))
    sequence_equal = rnr.norm(whole) == rnr.norm(native)
    geometry_repairs = 0

    if mismatches and sequence_equal and page.get_rotation() == 0:
        glyphs = [(c, box) for c, box in chars for c in rnr.norm(c)]
        cursor = 0
        height = page.get_size()[1]
        for word in words:
            length = len(rnr.norm(word["text"]))
            segment = glyphs[cursor : cursor + length]
            cursor += length
            if segment:
                boxes = [box for c, box in segment]
                word.update(
                    xMin=min(b[0] for b in boxes),
                    xMax=max(b[2] for b in boxes),
                    yMin=height - max(b[3] for b in boxes),
                    yMax=height - min(b[1] for b in boxes),
                )
        geometry_repairs = len(mismatches)
        mismatches = []

    if mismatches and conservation and page.get_rotation() == 0:
        unresolved = []
        height = page.get_size()[1]
        for mismatch in mismatches:
            a = mismatch.get("bbox", {})
            target = rnr.norm(mismatch.get("native", ""))
            if not a or float(a["yMax"]) - float(a["yMin"]) < height * 0.15:
                unresolved.append(mismatch)
                continue
            l, b, rr, t = rnr.word_bounds(page, a)
            candidates = [
                (c, box)
                for c, box in chars
                if rnr.norm(c) and l - 0.15 <= (box[0] + box[2]) / 2 <= rr + 0.15 and b - 0.15 <= (box[1] + box[3]) / 2 <= t + 0.15
            ]
            matches = [
                candidates[k : k + len(target)]
                for k in range(len(candidates) - len(target) + 1)
                if rnr.norm("".join(c for c, box in candidates[k : k + len(target)])) == target
            ]
            if len(matches) != 1:
                unresolved.append(mismatch)
                continue
            boxes = [box for c, box in matches[0]]
            word = next(
                w
                for w in words
                if w["text"] == mismatch["native"]
                and all(abs(w[k] - float(a[k])) < 0.001 for k in ["xMin", "xMax", "yMin", "yMax"])
            )
            word.update(
                xMin=min(z[0] for z in boxes),
                xMax=max(z[2] for z in boxes),
                yMin=height - max(z[3] for z in boxes),
                yMax=height - min(z[1] for z in boxes),
            )
            geometry_repairs += 1
        mismatches = unresolved

    if mismatches and conservation and unique_glyph_assignment and vertical_glyph_assignment:
        updates, mismatches, _ = rnr.repair_zero_width_vertical_words(
            page, tp, words, chars, char_indices, mismatches, allow_short=short_vertical_glyph_assignment
        )
        geometry_repairs += len(updates)

    if mismatches and conservation and unique_glyph_assignment and oblique_glyph_assignment:
        updates, mismatches, _ = rnr.repair_oblique_words(page, tp, words, chars, char_indices, mismatches)
        geometry_repairs += len(updates)

    if mismatches and conservation and unique_glyph_assignment:
        assignment = rnr.unique_word_glyph_assignment(page, words, chars)
        if assignment is not None:
            updates, _ev = assignment
            for word, update in zip(words, updates):
                word.update(update)
            geometry_repairs += len(mismatches)
            mismatches = []

    pw, ph = page.get_size()
    rotation = int(page.get_rotation())
    doc.close()
    return {
        "pdf_page": page_index + 1,
        "page_size_pt": [float(pw), float(ph)],
        "rotation": rotation,
        "glyph_conservation": conservation,
        "sequence_equal": sequence_equal,
        "geometry_repairs_applied": geometry_repairs,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "exporter": exporter,
        "note": "Full list; production manifest truncates to 20.",
    }
