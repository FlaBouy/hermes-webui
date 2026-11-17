# Native geometry and semantic glyph review scopes

`native_vertical_glyph_assignment: true` enables the zero-width vertical-label
repair for one selected source. It also requires `native_glyph_assignment: true`.
The default remains off. Existing source selectors and hash-bound page reviews
therefore retain their previous native text and item geometry.

The repair changes coordinates only. It requires full native/PDFium character
conservation, a collapsed Poppler box, exact independent text, coherent vertical
character angles, the original source anchor, unique candidate glyph ownership
and finite, bounded coordinates. Duplicate or uncertain candidates remain
flagged. Per-page evidence records the original box, independent character
indices and resulting box. Raster, revision and annotation warnings remain
independent gates.

A `reviewed_glyphs` entry may include `allowed_source_hashes`, a nonempty list of
exact lowercase SHA-256 source identities. Such a review applies only to those
qualified source bytes. Entries without this field retain legacy behavior.
Malformed scope lists fail closed. Newly added semantic mappings should be
scoped, since adding an unscoped mapping can change the native preimage of an
older page review even when the PDF bytes have not changed.

Do not enable a new projection for an already reviewed source merely to make its
review replay. Preserve the existing review's `native_text_sha256` and use a
separately qualified source selection when a projection change is intentional.
No generation becomes active until normal ingestion, provenance readback and
retrieval checks succeed. Older index generations and original PDFs remain
preserved.


## Source review context in indexed excerpts

When a qualified page has `visual_review.source_limitations`, every derived
index chunk carries that context before its source text. The reader therefore
returns the limitation even when another chunk from the page was retrieved.
This preserves known source inconsistencies and occlusion; it does not certify
engineering values or clear unresolved extraction gates. Native page text,
structured items, reviewed-page hashes and original files are unchanged. Pages
without limitation context keep their existing chunk output. Invalid context
fails before embedding. Retrieval canaries continue to use a substantive source
line, excluding the added context prefix. Existing generations are retained;
only explicitly submitted sources receive newly generated chunks.
