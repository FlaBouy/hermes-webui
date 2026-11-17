"""Font hints for pdfium chars overlapping a Poppler word bbox."""
from __future__ import annotations

import pypdfium2.raw as raw


def font_hints_for_word(page, textpage, chars: list, bbox: dict, *, tol: float = 0.2) -> list[dict]:
    l = float(bbox["xMin"]) - tol
    r = float(bbox["xMax"]) + tol
    b = float(bbox["yMin"]) - tol
    t = float(bbox["yMax"]) + tol
    hints: list[dict] = []
    seen: set[tuple] = set()
    for ci, (ch, box) in enumerate(chars):
        cl, cb, cr, ct = box
        cx, cy = (cl + cr) / 2, (cb + ct) / 2
        if not (l <= cx <= r and b <= cy <= t):
            continue
        idx = ci if ci < textpage.count_chars() else None
        if idx is None:
            continue
        size = raw.FPDFText_GetFontSize(textpage, idx)
        buf = raw.create_string_buffer(256)
        n = raw.FPDFText_GetFontInfo(textpage, idx, buf, 256, None)
        name = buf.value[: max(0, n)] if n > 0 else ""
        if isinstance(name, bytes):
            name = name.decode("utf-8", errors="replace")
        key = (name, round(float(size), 2))
        if key in seen:
            continue
        seen.add(key)
        hints.append(
            {
                "font_name": name,
                "font_size_pt": float(size),
                "sample_char": ch,
            }
        )
    return hints
