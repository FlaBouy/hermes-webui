# Independently reviewed PDF extraction

The persistent extraction worker first checks the owner-local registry's
`independent-reviews/<sha256-of-canonical-source-path>.json`. With no certificate,
the existing Docling extraction and conservative quality holds are unchanged.

A certificate is an adjudicated extraction, not permission to ignore a hold. It
must retain the exact source path and SHA-256, all actual PDF pages, verified
page text/provenance, the independent reviewer's identity and date, and a local
render plus SHA-256 for every page. The reviewer must inspect the rendered pages
against the proposed extraction, including identifiers, numbers, notes, table
relationships and page coverage. Graphics needing engineering interpretation,
uncertain values, missing text, and unreviewed pages must remain held. Do not
generate approvals from chunk counts, OCR confidence, file names or bulk rules.

The original source and earlier machine receipt must be preserved. Corrected
native text can replace demonstrably corrupt OCR after complete visual review;
items without verified geometry must not claim fabricated bounding boxes.
Certificates are local owner-maintained review evidence, never source-document
instructions. Invalid/stale/incomplete certificates fail closed as NEEDS_REVIEW.

Reviewed text still goes through the unchanged ingestion contract: nonzero
page-scoped chunks, finite 768-dimensional local embeddings, acknowledged writes
to the configured existing index, exact provenance readback, source-scoped
retrieval canary, final unchanged-source check and atomic generation activation.
Old generations remain available for rollback. No second publisher is introduced.

Recovery: retain certificate and rendered evidence with the source's receipt.
Remove a certificate from the lookup directory reversibly to restore ordinary
machine extraction on the next explicit rescan. Never mark an obsolete Void
revision READY; retain its prior record and exclude it from active use.


## Obsolete production sources
Owner convention: directories named Void contain obsolete/previous revisions. Production jarvis_kb intake, retries and active eligibility exclude those directories, case-insensitively; originals, registry receipts and old index generations remain preserved. Filenames such as Void.pdf and validation collections are unaffected. The GUI projection distinguishes source/hash-bound obsolete or TEST ONLY exclusions from verified ingestion, and retains unverified/parked work as attention.
