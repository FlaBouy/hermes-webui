#!/usr/bin/env python3
"""
jarvis_rag_poc.py  —  Transparent RAG for Rick's fleet (Smedley)
================================================================
Pipeline (all already-live services, no black boxes):
  - Embeddings : LM Studio @127.0.0.1:1234  model text-embedding-nomic-embed-text-v1.5 (768d)
  - Answers    : LM Studio @127.0.0.1:1234  model from rag_config (DEFAULT_MODEL)
  - Vectors    : Qdrant @192.168.0.25:6333  collection 'jarvis_kb' (768d, Cosine)

Extraction by type:
  .doc/.docx/.rtf/.html -> macOS textutil
  .txt/.md/.log         -> read as text
  .pdf                  -> sidecar-first: if <file>.ocr.txt exists alongside the PDF,
                           read that instead of running docling (fast, no timeout risk).
                           If no sidecar: docling (DEFAULT). OCR is ON when the PDF has
                           no readable text layer or contains a high-resolution raster
                           engineering sheet behind incidental vector text.
  .xlsx                 -> openpyxl
  .xls                  -> SKIPPED (old format; needs xlrd) -- documented gap
  other                 -> skipped

DOCLING IS THE DEFAULT FOR ALL RUNTIMES (Rick directive 2026-06-15). docling remains
the engine for EVERY pdf that lacks a sidecar. v2 change (2026-06-16) — OCR GATING:
docling's full-page OCR pass is what pushed large/scanned PDFs past the watcher's
per-file timeout (quarantining 18 docs, 14 of them text-bearing). We now probe for a
text layer first; text-bearing PDFs run docling with do_ocr=False (proven 506pp HP13:
>600s timeout -> 273s, tables intact), and only genuinely scanned PDFs incur the OCR
pass. do_table_structure stays ON for all. pypdf remains an EMERGENCY fallback ONLY
and is LOUD.
v3 change (2026-06-18) — READABILITY CHECK: PDFs with Identity-H / Windows-1252 shift
fonts produce a character-count that passes the text-layer probe but is >40% non-ASCII
garbage. Added _is_readable() check so garbled-encoding PDFs now correctly get OCR.
v4 change (2026-06-19) — Added Coin Database to DEFAULT_FOLDERS.
v5 change (2026-06-20) — CONFIG CONSOLIDATION (GUI Mods_V3 #1): EMBED_MODEL, COLLECTION,
and CHAT_MODEL now come from rag_config.py (single source of truth). CHAT_MODEL is
DEFAULT_MODEL (27B). Retrieval/ingestion logic UNCHANGED from v4 — byte-for-byte.
v6 change (2026-06-22) — SIDECAR-FIRST: if <file>.ocr.txt exists alongside a PDF,
read that instead of invoking docling. Eliminates timeout quarantine for pre-OCR'd
scanned docs. Sidecar is always preferred; docling path unchanged for PDFs without one.
v7 change (2026-09-01) — ENGINEERING RASTER OCR: detect large 200+ PPI raster sheets,
force full-page OCR even when a vector title block exists, cache OCR markdown outside
the library by file identity, preserve table whitespace during chunking, and fail closed
when raster OCR does not meet the extraction quality floor.

Commands:
  python3 jarvis_rag_poc.py ingest [folder ...]   # default = the 4 canonical folders; RECREATES collection
  python3 jarvis_rag_poc.py ingest-file <path>    # single file, upsert (no recreate) -- used by the watcher
  python3 jarvis_rag_poc.py ask "question"
  python3 jarvis_rag_poc.py count
"""
import sys, os, json, glob, time, uuid, zipfile, subprocess, urllib.request, urllib.error, ssl, re, hashlib

# rag_config lives in this script's directory; ensure it resolves both when this
# file is run standalone AND when smedley-rag-api.py imports it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rag_config import EMBED_MODEL, COLLECTION, DEFAULT_MODEL

# ---------- config ----------
LMS         = "http://127.0.0.1:1234/v1"
CHAT_MODEL  = DEFAULT_MODEL                      # from rag_config (27B default)
QDRANT      = "http://192.168.0.25:6333"
QKEY_DOCX   = "/Users/rick/Mounts/Z/DATA/n8n_share/API Keys/qdrant API.docx"
LIB_ROOT    = "/Users/rick/Mounts/RAG_Pool/Library"
DEFAULT_FOLDERS = [
    LIB_ROOT + "/Coin Database",
    LIB_ROOT + "/Electrical Resources",
    LIB_ROOT + "/Network Mappings",
    LIB_ROOT + "/Projects/Projects - 2026",
    LIB_ROOT + "/Vendor Data",
]
CHUNK_CHARS = 1000
CHUNK_OVERLAP = 150
EMB_BATCH = 16
TOPK = 6
PDFTOTEXT   = "/opt/homebrew/bin/pdftotext"     # poppler; used only for the fast text-layer probe
PDFIMAGES   = "/opt/homebrew/bin/pdfimages"     # detects large raster sheets hidden behind incidental text
TEXT_PROBE_PAGES = 3                            # pages sampled to detect a text layer
TEXT_PROBE_MIN   = 120                          # >= this many chars over the sample => text-bearing
ENGINEERING_RASTER_MIN_PIXELS = 1_000_000
ENGINEERING_RASTER_MIN_PPI = 200
OCR_MIN_CHARS = 500
OCR_CACHE_VERSION = "page-selective-ocr-v2"
OCR_CACHE_ROOT = os.path.expanduser(os.environ.get("JARVIS_RAG_OCR_CACHE", "~/.cache/jarvis-rag/ocr"))
OCR_PAGE_MIN_CHARS = 80
SCAN_COVERAGE_THRESHOLD = 0.12
FULL_RASTER_COVERAGE_THRESHOLD = 0.55
_SSL = ssl.create_default_context(); _SSL.check_hostname = False; _SSL.verify_mode = ssl.CERT_NONE

# ---------- qdrant key ----------
def qdrant_key():
    with zipfile.ZipFile(QKEY_DOCX) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    txt = re.sub(r"<[^>]+>", " ", xml)
    m = re.findall(r"[A-Za-z0-9_\-]{30,}", txt)
    if not m:
        raise RuntimeError("no qdrant key found in docx")
    return max(m, key=len)
QKEY = qdrant_key()

# ---------- http helpers ----------
def _req(url, data=None, headers=None, method=None, ctx=None, timeout=120):
    h = {"Content-Type": "application/json"}
    if headers: h.update(headers)
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(url, data=body, headers=h, method=method)
    with urllib.request.urlopen(r, context=ctx, timeout=timeout) as resp:
        return json.loads(resp.read().decode())

def qd(path, data=None, method="POST"):
    return _req(QDRANT + path, data=data, headers={"api-key": QKEY}, method=method, ctx=_SSL)

def embed(texts):
    out = []
    for i in range(0, len(texts), EMB_BATCH):
        batch = texts[i:i+EMB_BATCH]
        res = _req(LMS + "/embeddings", {"model": EMBED_MODEL, "input": batch})
        out.extend([d["embedding"] for d in res["data"]])
    return out

def chat(messages):
    res = _req(LMS + "/chat/completions",
               {"model": CHAT_MODEL, "messages": messages, "temperature": 0.2, "stream": False},
               timeout=300)
    return res["choices"][0]["message"]["content"]

# ---------- extraction ----------
def _textutil(path):
    r = subprocess.run(["textutil", "-convert", "txt", "-stdout", path],
                       capture_output=True, text=True, timeout=120)
    return r.stdout or ""

def _is_readable(sample, max_garble=0.40):
    """Return True if sample text is human-readable (not garbled encoding).
    PDFs with Identity-H / Windows-1252 shift fonts produce text that passes
    a character-count check but is >40% non-ASCII garbage. Treat those as
    no-text-layer so OCR runs instead."""
    if not sample:
        return False
    non_ascii = sum(1 for c in sample if ord(c) > 127)
    return (non_ascii / len(sample)) < max_garble

def _classify_pdf_page(page_number, text, page_width_in, page_height_in, images):
    sample = str(text or "").strip()
    readable = len(sample) >= TEXT_PROBE_MIN and _is_readable(sample)
    page_area = max(float(page_width_in), 0.01) * max(float(page_height_in), 0.01)
    raster_area = scan_area = 0.0
    qualifying_images = 0
    for image in images or []:
        pixels = image["width"] * image["height"]
        ppi = min(image["x_ppi"], image["y_ppi"])
        if pixels < ENGINEERING_RASTER_MIN_PIXELS or ppi < ENGINEERING_RASTER_MIN_PPI:
            continue
        qualifying_images += 1
        area = (image["width"] / max(image["x_ppi"], 1)) * (
            image["height"] / max(image["y_ppi"], 1)
        )
        raster_area += area
        if (image["bpc"] <= 1 or image["color"] in {"gray", "index", "mono"}
                or image["encoding"] == "ccitt"):
            scan_area += area
    raster_coverage = min(1.0, raster_area / page_area)
    scan_coverage = min(1.0, scan_area / page_area)
    if not readable:
        needs_ocr, reason = True, "missing_or_unreadable_text"
    elif scan_coverage >= SCAN_COVERAGE_THRESHOLD:
        needs_ocr, reason = True, "raster_engineering_content"
    elif raster_coverage >= FULL_RASTER_COVERAGE_THRESHOLD and len(sample) < TEXT_PROBE_MIN * 10:
        needs_ocr, reason = True, "raster_dominant_page"
    else:
        needs_ocr, reason = False, "native_text"
    return {
        "page": int(page_number), "text_chars": len(sample), "readable_text": readable,
        "qualifying_images": qualifying_images,
        "raster_coverage": round(raster_coverage, 4),
        "scan_coverage": round(scan_coverage, 4),
        "needs_ocr": needs_ocr, "reason": reason,
    }

def _pdf_page_profiles(path):
    """Classify every page as native text or OCR-required.

    Classification is deliberately page-scoped.  Vendor manuals commonly mix
    searchable prose, scanned certificates, and raster drawings.  OCRing the
    whole manual is wasteful; trusting one title block is incomplete.
    """
    from pypdf import PdfReader

    reader = PdfReader(path)
    page_count = len(reader.pages)
    page_text = []
    try:
        r = subprocess.run([PDFTOTEXT, "-layout", path, "-"], capture_output=True,
                           text=True, timeout=180, check=False)
        page_text = (r.stdout or "").split("\f")
    except (OSError, subprocess.SubprocessError):
        page_text = []
    if len(page_text) < page_count:
        page_text.extend([""] * (page_count - len(page_text)))

    images = {page: [] for page in range(1, page_count + 1)}
    try:
        r = subprocess.run([PDFIMAGES, "-list", path], capture_output=True,
                           text=True, timeout=180, check=False)
        for line in (r.stdout or "").splitlines():
            cols = line.split()
            if len(cols) < 14 or not cols[0].isdigit() or cols[2] != "image":
                continue
            page = int(cols[0])
            if page not in images:
                continue
            images[page].append({
                "width": int(cols[3]), "height": int(cols[4]),
                "color": str(cols[5]).lower(), "components": int(cols[6]),
                "bpc": int(cols[7]), "encoding": str(cols[8]).lower(),
                "x_ppi": int(cols[12]), "y_ppi": int(cols[13]),
            })
    except (OSError, ValueError, subprocess.SubprocessError):
        pass

    profiles = []
    for index, page_obj in enumerate(reader.pages, start=1):
        text = page_text[index - 1] if index - 1 < len(page_text) else ""
        if not text.strip():
            try:
                text = page_obj.extract_text() or ""
            except Exception:
                text = ""
        width_in = max(float(page_obj.mediabox.width) / 72.0, 0.01)
        height_in = max(float(page_obj.mediabox.height) / 72.0, 0.01)
        profiles.append(_classify_pdf_page(index, text, width_in, height_in,
                                            images.get(index, [])))
    return profiles

def _pdf_has_text_layer(path):
    return any(not page["needs_ocr"] for page in _pdf_page_profiles(path))

def _pdf_has_engineering_raster(path):
    return any(page["reason"] in {"raster_engineering_content", "raster_dominant_page"}
               for page in _pdf_page_profiles(path))

def _page_runs(profiles):
    runs = []
    for page in profiles:
        mode = "ocr" if page["needs_ocr"] else "text"
        number = int(page["page"])
        if runs and runs[-1][0] == mode and runs[-1][2] + 1 == number:
            runs[-1] = (mode, runs[-1][1], number)
        else:
            runs.append((mode, number, number))
    return runs

def _ocr_cache_path(path):
    stat = os.stat(path)
    identity = "\0".join((
        OCR_CACHE_VERSION,
        os.path.realpath(path),
        str(stat.st_size),
        str(stat.st_mtime_ns),
    ))
    return os.path.join(OCR_CACHE_ROOT, hashlib.sha256(identity.encode()).hexdigest() + ".md")

def _ocr_manifest_path(path):
    return _ocr_cache_path(path)[:-3] + ".manifest.json"

def _read_ocr_cache(path):
    try:
        cache = _ocr_cache_path(path)
        with open(cache, "r", encoding="utf-8", errors="strict") as f:
            text = f.read()
        return text if text.strip() else ""
    except (OSError, UnicodeError):
        return ""

def _read_ocr_manifest(path):
    try:
        with open(_ocr_manifest_path(path), "r", encoding="utf-8") as f:
            payload = json.load(f)
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError, json.JSONDecodeError):
        return None

def _write_ocr_cache(path, text, manifest):
    cache = _ocr_cache_path(path)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    tmp = "%s.tmp.%s" % (cache, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, cache)
    mpath = _ocr_manifest_path(path)
    mtmp = "%s.tmp.%s" % (mpath, os.getpid())
    with open(mtmp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(mtmp, mpath)

def _pdf_with_manifest(path):
    # SIDECAR-FIRST (v6): if a pre-OCR'd <file>.ocr.txt exists alongside this PDF,
    # read that instead of invoking docling. Zero timeout risk, full text fidelity.
    # Sidecar is always preferred; docling runs only when no sidecar is present.
    base = os.path.basename(path)
    sidecar = os.path.splitext(path)[0] + ".ocr.txt"
    if os.path.isfile(sidecar):
        try:
            with open(sidecar, "r", errors="ignore") as f:
                text = f.read()
            if text.strip():
                print("      [pdf] sidecar OK  %s  -> %s" % (base, os.path.basename(sidecar)), flush=True)
                manifest = {
                    "schema": "jarvis.pdf_extraction.v2", "source": os.path.realpath(path),
                    "quality_state": "needs_review", "extraction_mode": "sidecar",
                    "ocr_verification_state": "unverified",
                    "page_count": None, "ocr_pages": [], "text_pages": [],
                    "extracted_chars": len(text),
                    "warnings": ["Independent OCR/table verification required for sidecar extractions."],
                    "sidecar_path": os.path.realpath(sidecar),
                }
                return text, manifest
            else:
                print("      [pdf] sidecar empty, falling through to docling  %s" % base, flush=True)
        except Exception as e:
            print("      [pdf] sidecar read failed (%s), falling through to docling  %s" % (e, base), flush=True)

    cached = _read_ocr_cache(path)
    if cached:
        manifest = _read_ocr_manifest(path)
        if manifest is None:
            profiles = _pdf_page_profiles(path)
            manifest = _build_pdf_manifest(path, profiles, cached, cache_hit=True)
            _write_ocr_cache(path, cached, manifest)
        else:
            manifest["cache_hit"] = True
        print("      [pdf] OCR cache OK  %s" % base, flush=True)
        return cached, manifest

    # DOCLING IS THE DEFAULT (engine for every pdf without a sidecar). OCR is GATED:
    # on when there is no readable text layer OR a high-resolution raster sheet
    # carries engineering content behind incidental title-block text.
    # ONLY, and it is LOUD: a missing-docling runtime must never again degrade
    # silently (Rick directive 2026-06-15).
    try:
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        profiles = _pdf_page_profiles(path)
        runs = _page_runs(profiles)
        converters = {}
        segments = []
        run_chars = {}
        for mode, start, end in runs:
            if mode not in converters:
                opts = PdfPipelineOptions()
                opts.do_ocr = mode == "ocr"
                opts.ocr_options.force_full_page_ocr = mode == "ocr"
                opts.do_table_structure = True
                converters[mode] = DocumentConverter(format_options={
                    InputFormat.PDF: PdfFormatOption(pipeline_options=opts)
                })
            result = converters[mode].convert(path, page_range=(start, end))
            segment = result.document.export_to_markdown().strip()
            run_chars["%d-%d" % (start, end)] = len(segment)
            segments.append("<!-- JARVIS PDF PAGES %d-%d // %s -->\n%s" %
                            (start, end, mode.upper(), segment))
        md = "\n\n".join(segments).strip()
        manifest = _build_pdf_manifest(path, profiles, md, run_chars=run_chars)
        if manifest["quality_state"] == "failed":
            raise RuntimeError("PDF extraction quality gate failed: %s" % "; ".join(manifest["warnings"]))
        _write_ocr_cache(path, md, manifest)
        print("      [pdf] docling OK  (mode=%s ocr_pages=%d/%d quality=%s)  %s" %
              (manifest["extraction_mode"], len(manifest["ocr_pages"]),
               manifest["page_count"], manifest["quality_state"], base), flush=True)
        return md, manifest
    except ImportError:
        print("      [pdf] !! DOCLING NOT IMPORTABLE in this runtime (python %s) -- "
              "this runtime is NOT docling-default. FALLING BACK to pypdf (NO OCR): %s"
              % (sys.version.split()[0], base), flush=True)
    except Exception as e:
        print("      [pdf] !! docling FAILED on this file (%s: %s) -- "
              "falling back to pypdf for this file only: %s"
              % (e.__class__.__name__, str(e)[:120], base), flush=True)
    profiles = _pdf_page_profiles(path)
    if any(page["needs_ocr"] for page in profiles):
        raise RuntimeError("OCR failed for raster engineering PDF; refusing text-only fallback: %s" % base)
    from pypdf import PdfReader
    reader = PdfReader(path)
    text = "\n".join((pg.extract_text() or "") for pg in reader.pages)
    return text, _build_pdf_manifest(path, profiles, text)

def _build_pdf_manifest(path, profiles, text, *, run_chars=None, cache_hit=False):
    ocr_pages = [int(page["page"]) for page in profiles if page["needs_ocr"]]
    text_pages = [int(page["page"]) for page in profiles if not page["needs_ocr"]]
    if ocr_pages and text_pages:
        mode = "mixed_selective_ocr"
    elif ocr_pages:
        mode = "full_ocr"
    else:
        mode = "native_text"
    warnings = []
    if not str(text or "").strip():
        warnings.append("no extractable text produced")
        quality = "failed"
    else:
        for key, chars in (run_chars or {}).items():
            start, end = (int(value) for value in key.split("-", 1))
            ocr_count = sum(1 for page in profiles
                            if start <= int(page["page"]) <= end and page["needs_ocr"])
            if ocr_count and chars < OCR_PAGE_MIN_CHARS * ocr_count:
                warnings.append("low OCR yield on pages %s (%d chars)" % (key, chars))
        if mode in {"full_ocr", "mixed_selective_ocr"}:
            quality = "needs_review"
            if "Independent OCR/table verification required." not in warnings:
                warnings.append("Independent OCR/table verification required.")
        else:
            quality = "needs_review" if warnings else "verified"
    return {
        "schema": "jarvis.pdf_extraction.v2",
        "source": os.path.realpath(path),
        "fingerprint": os.path.basename(_ocr_cache_path(path))[:-3],
        "quality_state": quality,
        "extraction_mode": mode,
        "ocr_verification_state": (
            "unverified" if mode in {"full_ocr", "mixed_selective_ocr", "sidecar"} else "not_applicable"
        ),
        "page_count": len(profiles),
        "ocr_pages": ocr_pages,
        "text_pages": text_pages,
        "extracted_chars": len(str(text or "")),
        "table_rows": sum(1 for line in str(text or "").splitlines() if line.lstrip().startswith("|")),
        "warnings": warnings,
        "cache_hit": bool(cache_hit),
        "pages": profiles,
        "run_chars": run_chars or {},
        "manifest_path": _ocr_manifest_path(path),
    }

def _pdf(path):
    return _pdf_with_manifest(path)[0]

def _xlsx(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        parts.append("# Sheet: %s" % ws.title)
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells: parts.append("\t".join(cells))
    return "\n".join(parts)

def extract(path):
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".dxf":
            text_out, _manifest = extract_with_manifest(path)
            return text_out
        if ext in (".doc", ".docx", ".rtf", ".html", ".htm"):
            return _textutil(path)
        if ext in (".txt", ".md", ".log", ".csv"):
            with open(path, "r", errors="ignore") as f: return f.read()
        if ext == ".pdf":
            return _pdf(path)
        if ext == ".xlsx":
            return _xlsx(path)
    except Exception as e:
        print("      ! extract fail %s : %s" % (os.path.basename(path), e))
        if ext == ".pdf":
            raise
        return ""
    return ""  # unsupported (.xls, .msg, .lnk, .accdb ...)

def extract_with_manifest(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".dxf":
        try:
            import sys
            hermes_root = "/Users/rick/hermes-webui"
            if hermes_root not in sys.path:
                sys.path.insert(0, hermes_root)
            from api.smedley_dxf_extract import extract_dxf
            from api.jarvis_rag_ingest_events import evidence_root_for, file_sha256
            sha = file_sha256(path)
            evidence_dir = evidence_root_for(sha, basename=os.path.basename(path))
            payload = extract_dxf(path, evidence_dir=evidence_dir, update_ledger=False, source_sha256=sha)
            texts = payload.get("texts") or []
            text_out = "\n".join(str(item.get("text") or "") for item in texts)
            manifest = {
                "schema": "jarvis.dxf_extraction.v1",
                "source": os.path.realpath(path),
                "quality_state": payload.get("quality_state") or "needs_review",
                "extraction_mode": "dxf_native",
                "ocr_verification_state": "not_applicable",
                "page_count": None,
                "ocr_pages": [],
                "text_pages": [],
                "extracted_chars": len(text_out),
                "table_rows": 0,
                "warnings": list(payload.get("warnings") or []),
                "manifest_path": payload.get("manifest_path"),
            }
            return text_out, manifest
        except Exception as exc:
            print("      [dxf] hermes extractor unavailable (%s); skipping DXF" % exc, flush=True)
            return "", {
                "schema": "jarvis.dxf_extraction.v1",
                "source": os.path.realpath(path),
                "quality_state": "failed",
                "extraction_mode": "dxf_native",
                "ocr_verification_state": "not_applicable",
                "warnings": ["DXF extractor unavailable: %s" % exc],
                "page_count": None,
                "ocr_pages": [],
                "text_pages": [],
                "extracted_chars": 0,
                "table_rows": 0,
                "manifest_path": None,
            }
    if ext == ".pdf":
        return _pdf_with_manifest(path)
    text = extract(path)
    quality = "verified" if str(text or "").strip() else "failed"
    return text, {
        "schema": "jarvis.extraction.v2",
        "source": os.path.realpath(path),
        "quality_state": quality,
        "extraction_mode": "native_text",
        "page_count": None,
        "ocr_pages": [],
        "text_pages": [],
        "extracted_chars": len(str(text or "")),
        "table_rows": 0,
        "warnings": [] if quality == "verified" else ["no extractable text produced"],
        "manifest_path": None,
    }

# ---------- chunking ----------
def chunks_of(text):
    # Preserve tabs and markdown table columns.  Flattening all horizontal
    # whitespace made OCR'd schedules searchable only as an undifferentiated
    # word stream and destroyed the row/column relationships Smedley needs.
    text = "\n".join(line.rstrip() for line in str(text or "").splitlines())
    text = re.sub(r"\n{4,}", "\n\n\n", text).strip()
    if not text: return []
    out, i, n = [], 0, len(text)
    while i < n:
        end = min(i + CHUNK_CHARS, n)
        out.append(text[i:end])
        if end == n: break
        i = end - CHUNK_OVERLAP
    return out

def pid(source, idx):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "%s#%d" % (source, idx)))

# ---------- collection ----------
def recreate():
    try: qd("/collections/" + COLLECTION, method="DELETE")
    except Exception: pass
    qd("/collections/" + COLLECTION,
       {"vectors": {"size": 768, "distance": "Cosine"}}, method="PUT")

def count():
    r = qd("/collections/%s/points/count" % COLLECTION, {"exact": True})
    return r["result"]["count"]

def delete_source(source):
    qd("/collections/%s/points/delete" % COLLECTION,
       {"filter": {"must": [{"key": "source", "match": {"value": source}}]}})

# ---------- ingest ----------
def list_files(folder):
    return [p for p in glob.glob(os.path.join(folder, "**", "*"), recursive=True)
            if os.path.isfile(p) and "/~" not in p and "/." not in p]

def ingest_one(path, total_holder, result_holder=None):
    source = os.path.relpath(path, LIB_ROOT)
    text, manifest = extract_with_manifest(path)
    cks = chunks_of(text)
    if not cks:
        raise RuntimeError("Extraction produced no indexable content: %s" % source)
    vecs = embed(cks)
    pts = [{"id": pid(source, i), "vector": vecs[i],
            "payload": {
                "source": source, "abspath": path, "chunk": i, "text": cks[i],
                "extraction_quality": manifest.get("quality_state"),
                "extraction_mode": manifest.get("extraction_mode"),
                "extraction_manifest": manifest.get("manifest_path"),
                "page_count": manifest.get("page_count"),
                "ocr_pages": manifest.get("ocr_pages", []),
            }}
           for i in range(len(cks))]
    for j in range(0, len(pts), 64):
        qd("/collections/%s/points" % COLLECTION, {"points": pts[j:j+64]}, method="PUT")
    total_holder[0] += len(pts)
    if result_holder is not None:
        result_holder.update({"chunks": len(pts), "manifest": manifest})
    return len(pts)

def ingest(folders, recreate_first=True):
    if recreate_first:
        print("[1/4] (re)creating collection '%s'" % COLLECTION); recreate()
    total = [0]
    allfiles = []
    for f in folders:
        fs = list_files(f)
        print("[corpus] %s -> %d files" % (f, len(fs)))
        allfiles += [(f, p) for p in fs]
    print("[2/4] extracting + embedding %d files ..." % len(allfiles))
    done = 0
    for _, p in allfiles:
        n = ingest_one(p, total)
        done += 1
        if n: print("      [%d/%d] %-55s +%d  (total %d)" % (done, len(allfiles), os.path.basename(p)[:55], n, total[0]))
    print("[3/4] verifying count ...")
    c = count()
    print("[4/4] DONE. collection '%s' holds %d vectors." % (COLLECTION, c))

def ingest_file(path):
    source = os.path.relpath(path, LIB_ROOT)
    print("ingest-file: %s" % source)
    delete_source(source)            # clear old chunks for this file (handles edits)
    total = [0]
    result = {}
    n = ingest_one(path, total, result)
    print("  upserted %d chunks. collection holds %d." % (n, count()))
    manifest = result.get("manifest", {})
    machine = {
        "chunks": n,
        "quality_state": manifest.get("quality_state", "failed"),
        "extraction_mode": manifest.get("extraction_mode"),
        "ocr_verification_state": manifest.get("ocr_verification_state"),
        "page_count": manifest.get("page_count"),
        "ocr_pages": manifest.get("ocr_pages", []),
        "text_pages": manifest.get("text_pages", []),
        "extracted_chars": manifest.get("extracted_chars", 0),
        "table_rows": manifest.get("table_rows", 0),
        "warnings": manifest.get("warnings", []),
        "manifest_path": manifest.get("manifest_path"),
    }
    print("INGEST_RESULT_JSON=" + json.dumps(machine, ensure_ascii=False,
                                                separators=(",", ":")), flush=True)

# ---------- ask ----------
def ask(question):
    qv = embed([question])[0]
    res = qd("/collections/%s/points/search" % COLLECTION,
             {"vector": qv, "limit": TOPK, "with_payload": True})
    hits = res["result"]
    if not hits:
        print("No matches. Is the collection populated? (count = %d)" % count()); return
    ctx = "\n\n".join("[%d] (%s)\n%s" % (i+1, h["payload"]["source"], h["payload"]["text"])
                      for i, h in enumerate(hits))
    sys_p = ("/no_think You are a precise engineering assistant. Answer ONLY from the "
             "provided context. Cite the source filename in brackets. If the context does "
             "not contain the answer, say so plainly.")
    ans = chat([{"role": "system", "content": sys_p},
                {"role": "user", "content": "Context:\n%s\n\nQuestion: %s" % (ctx, question)}])
    ans = re.sub(r"<think>.*?</think>", "", ans, flags=re.S).strip()
    print("\n=== ANSWER ===\n" + ans)
    print("\n=== RETRIEVED FROM ===")
    seen = set()
    for h in hits:
        s = h["payload"]["source"]
        tag = "%s (score %.3f)" % (s, h["score"])
        if s not in seen:
            print("  - " + tag); seen.add(s)

# ---------- main ----------
if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ingest":
        folders = sys.argv[2:] or DEFAULT_FOLDERS
        ingest(folders, recreate_first=True)
    elif cmd == "ingest-file":
        ingest_file(sys.argv[2])
    elif cmd == "ask":
        ask(sys.argv[2])
    elif cmd == "count":
        print("collection '%s' holds %d vectors." % (COLLECTION, count()))
    else:
        print(__doc__)
