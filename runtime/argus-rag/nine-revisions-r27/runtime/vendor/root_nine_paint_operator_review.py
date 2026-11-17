"""Root-pinned exact-source paint operator audit (0049/0050 only)."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ContentStream

PINNED_LIBRARY = {
    "2490029a990c8bc08844eac7f9e6b44d5404e14cf453d0cdfc9f7f219cd049b6": {
        "basename": "05B-2-0049.pdf",
        "library_source": "Projects/Projects - 2026/26BR-120/Revisions/05B-2-0049.pdf",
    },
    "8533f44c03d1543e02ccd6e037e7e04d8a7b673ab03b745073f0f83d83afe919": {
        "basename": "05B-2-0050.pdf",
        "library_source": "Projects/Projects - 2026/26BR-120/Revisions/05B-2-0050.pdf",
    },
}

ROOT_PAINT_REVIEW_SCHEMA = "cursor-rag-infra.root-nine-paint-operator-review.v1"

# Root observed /GS1 keys only (no /ca /CA /SMask /BM).
ALLOWED_EXTGSTATE_GS1_KEYS = frozenset({"/OP", "/OPM", "/SA", "/SM", "/Type", "/op"})


def _json_safe(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    return str(val)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_pinned_library_pdf(pdf: Path) -> tuple[str, dict[str, str]]:
    sh = sha256_file(pdf)
    meta = PINNED_LIBRARY.get(sh)
    if meta is None:
        raise ValueError(f"source_hash_not_pinned:{sh}")
    if pdf.name != meta["basename"]:
        raise ValueError("source_basename_mismatch")
    return sh, meta


@dataclass
class OperatorAudit:
    op_counts: Counter[str]
    q_count: int
    q_pop_count: int
    do_count: int
    extgstate: dict[str, dict[str, Any]]


def audit_page_operators(reader: PdfReader, page_index: int = 0) -> OperatorAudit:
    page = reader.pages[page_index]
    counts: Counter[str] = Counter()
    q = qpop = do = 0
    extg: dict[str, dict[str, Any]] = {}
    resources = page.get("/Resources") or {}
    gs_res = resources.get("/ExtGState") or {}
    for name, ref in gs_res.items():
        obj = ref.get_object()
        extg[str(name)] = {str(k): _json_safe(obj.get(k)) for k in obj.keys()}

    def walk(holder: Any, res: dict) -> None:
        nonlocal q, qpop, do
        cs = ContentStream(holder, reader)
        xo = (res or {}).get("/XObject") or {}
        for args, op in cs.operations:
            name = op.decode("latin-1", errors="replace")
            counts[name] += 1
            if op == b"q":
                q += 1
            elif op == b"Q":
                qpop += 1
            elif op == b"Do":
                do += 1
                if args:
                    ref = xo.get(args[0])
                    if ref is not None:
                        obj = ref.get_object()
                        if str(obj.get("/Subtype", "")) == "/Form":
                            form_res = obj.get("/Resources") or res
                            walk(obj, form_res)

    walk(page.get_contents(), resources)
    return OperatorAudit(counts, q, qpop, do, extg)


def build_root_paint_operator_review(pdf: Path) -> dict[str, Any]:
    source_hash, meta = verify_pinned_library_pdf(pdf)
    reader = PdfReader(str(pdf))
    audit = audit_page_operators(reader, 0)
    return {
        "schema": ROOT_PAINT_REVIEW_SCHEMA,
        "source_path": str(pdf.resolve()),
        "source_hash": source_hash,
        "library_source": meta["library_source"],
        "page_count": len(reader.pages),
        "operator_counts": dict(sorted(audit.op_counts.items())),
        "q_count": audit.q_count,
        "q_pop_count": audit.q_pop_count,
        "do_count": audit.do_count,
        "extgstate_resources": audit.extgstate,
        "root_observed_absent_operators": {
            "W": audit.op_counts.get("W", 0),
            "W*": audit.op_counts.get("W*", 0),
            "n": audit.op_counts.get("n", 0),
            "Tr": audit.op_counts.get("Tr", 0),
            "sh": audit.op_counts.get("sh", 0),
        },
        "narrow_exact_source_proof_only": True,
        "not_a_general_pdf_paint_engine_claim": True,
    }


def load_root_paint_review(work_root: Path, *, source_hash: str | None = None) -> dict[str, Any]:
    path = work_root / "work" / "root-nine-paint-operator-review.json"
    if not path.is_file():
        raise FileNotFoundError(str(path))
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != ROOT_PAINT_REVIEW_SCHEMA:
        raise ValueError("root_paint_review_schema_invalid")
    if "sources" in doc:
        if source_hash is None:
            return doc
        entry = (doc.get("sources") or {}).get(source_hash)
        if entry is None:
            raise ValueError("root_paint_review_missing_source_hash")
        return entry
    return doc


def write_root_paint_operator_review_bundle(work_root: Path, pdfs: list[Path]) -> Path:
    out_dir = work_root / "work"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "root-nine-paint-operator-review.json"
    sources: dict[str, Any] = {}
    for pdf in pdfs:
        row = build_root_paint_operator_review(pdf)
        sources[row["source_hash"]] = row
    bundle = {
        "schema": ROOT_PAINT_REVIEW_SCHEMA,
        "narrow_exact_source_proof_only": True,
        "sources": sources,
    }
    out.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    return out


def verify_live_pdf_matches_root_review(pdf: Path, review: dict[str, Any]) -> None:
    source_hash, _meta = verify_pinned_library_pdf(pdf)
    if review.get("source_hash") != source_hash:
        raise ValueError("root_paint_review_source_hash_mismatch")
    if str(pdf.resolve()) != review.get("source_path"):
        raise ValueError("root_paint_review_source_path_mismatch")
    fresh = build_root_paint_operator_review(pdf)
    for key in ("q_count", "q_pop_count", "do_count"):
        if fresh.get(key) != review.get(key):
            raise ValueError(f"root_paint_operator_count_drift:{key}")
    for op in ("W", "W*", "n", "Tr", "sh"):
        if fresh["root_observed_absent_operators"].get(op) != review["root_observed_absent_operators"].get(op):
            raise ValueError(f"root_paint_absent_operator_drift:{op}")


def extgstate_allowed_for_nine_revisions(extgstate: dict[str, dict[str, Any]]) -> tuple[bool, str | None]:
    if set(extgstate.keys()) != {"/GS1"}:
        return False, "unexpected_extgstate_names"
    gs1 = extgstate.get("/GS1") or {}
    keys = {str(k) for k in gs1.keys()}
    if keys - ALLOWED_EXTGSTATE_GS1_KEYS:
        return False, f"unknown_extgstate_keys:{sorted(keys - ALLOWED_EXTGSTATE_GS1_KEYS)}"
    if gs1.get("/ca") is not None or gs1.get("/CA") is not None:
        return False, "alpha_extgstate_present"
    return True, None
