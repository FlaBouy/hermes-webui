"""Re-export R28 draw authority (clip fingerprints); R25 callers unchanged."""
from pdf_source_draw_authority_r28 import *  # noqa: F403

# mutation helpers for tests
def mutation_wrong_source_hash(preserved: dict) -> dict:
    out = dict(preserved)
    out["source_hash"] = "0" * 64
    return out


def mutation_translate_ctm(preserved: dict, *, dx: float = 12.0) -> dict:
    out = dict(preserved)
    ctm = list(out["ctm_page_space"])
    ctm[4] = float(ctm[4]) + dx
    out["ctm_page_space"] = ctm
    ext = (abs(float(ctm[0])), abs(float(ctm[3])))
    out["draw_extent_pt"] = [ext[0], ext[1]]
    return out


def mutation_draw_extent(preserved: dict) -> dict:
    out = dict(preserved)
    e = list(out["draw_extent_pt"])
    e[0] = float(e[0]) + 1.0
    out["draw_extent_pt"] = e
    return out


def mutation_swap_stream(preserved: dict, other: str) -> dict:
    out = dict(preserved)
    out["source_stream_sha256"] = other
    return out


def mutation_clip_state(preserved: dict) -> dict:
    out = dict(preserved)
    cs = dict(out.get("clip_state") or {})
    cs["clip_fingerprint_sha256"] = "deadbeef" * 8
    out["clip_state"] = cs
    return out
