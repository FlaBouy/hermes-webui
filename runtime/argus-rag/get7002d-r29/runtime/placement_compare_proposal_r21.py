"""Conservative two-engine crop compare constants — NOT an Oct31 owner contract."""
from __future__ import annotations

# Staged GET-7002D R18/R20 lane: luma crop agreement after ±2px shift search.
# Negative evidence: repo search under startup-guard-20261031 found no module defining
# MIN_MATCHING_FRACTION=0.985 or LUMA_TOLERANCE=24 for pdfium-vs-poppler page crops.
# See evidence/get7002d-r21/placement-threshold-provenance-r21.json

LABEL = "conservative_two_engine_crop_proposal_r21"
LUMA_TOLERANCE = 24
MIN_MATCHING_FRACTION = 0.985
MAX_SUBPIXEL_ALIGNMENT_SHIFT = 2

ARGUS_NATIVE_TEXT_PRIMARY = {
    "module": "/Users/rick/hermes-webui/runtime/argus-rag/review_native_recovery.py",
    "policy": "Independent Poppler word geometry + pdfium glyph conservation; sequence_equal and conservation gates — not luma matching_fraction.",
    "lines_approx": "657-705 (sequence_equal, conservation, mismatches)",
}
