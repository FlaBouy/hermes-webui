#!/usr/bin/env python3
"""READ-ONLY PDF audit for Smedley WB3339 project."""
import os
from pathlib import Path

try:
    import fitz  # pymupdf
except ImportError:
    print("ERROR: pymupdf not available")
    exit(1)

PDF_DIR = Path("/Users/rick/Mounts/RAG_Pool/Library/Projects/Projects - 2026/26HOS-006")
EVIDENCE_DIR = Path("/Users/rick/.jarvis_rag_status/project_review_evidence")

def audit_pdf(pdf_path: Path):
    """Audit a single PDF file."""
    result = {
        "filename": pdf_path.name,
        "size_bytes": pdf_path.stat().st_size,
        "page_count": 0,
        "dimensions_by_page": [],
        "text_chars_by_page": [],
        "images_total": 0,
        "drawing_vectors_estimate": 0,
        "fonts_used": set(),
        "has_native_tables": False,
        "table_headers_extracted": []
    }
    
    try:
        doc = fitz.open(pdf_path)
        result["page_count"] = len(doc)
        
        for page_num in range(len(doc)):
            page = doc[page_num]
            rect = page.rect
            result["dimensions_by_page"].append({
                "page": page_num + 1,
                "width_pt": round(rect.width, 2),
                "height_pt": round(rect.height, 2)
            })
            
            # Native text extraction (no OCR)
            text_dict = page.get_text("dict")
            char_count = sum(len(block["spans"] and block["spans"][0].get("chars", [])) 
                           for block in text_dict.get("blocks", []) if block.get("type") == 0)
            
            # More accurate: count actual characters
            page_text = page.get_text().strip()
            result["text_chars_by_page"].append({
                "page": page_num + 1,
                "char_count": len(page_text),
                "sample_5_tokens": page_text[:200].split()[:5] if page_text else []
            })
            
            # Fonts used on this page
            for font in page.get_fonts():
                result["fonts_used"].add(font[-1])  # Font name is last element
            
            # Images count (raster images embedded)
            image_list = page.get_images()
            result["images_total"] += len(image_list)
            
            # Check for table-like structure in text blocks
            blocks = page.get_text("dict").get("blocks", [])
            for block in blocks:
                if block.get("type") == 0:  # Text block
                    lines = block.get("lines", [])
                    for line in lines:
                        spans = line.get("spans", [])
                        if len(spans) > 1:
                            text_parts = [s.get("text", "") for s in spans]
                            # Simple heuristic: short repeated patterns may indicate table cells
                            if any(len(p.strip()) < 50 and p.strip() for p in text_parts):
                                result["has_native_tables"] = True
        
        doc.close()
        
    except Exception as e:
        result["error"] = str(e)
    
    return result

# Main audit
print("=" * 60)
print("SMEEDLEY WB3339 PDF AUDIT - READ ONLY")
print("=" * 60)

pdf_files = sorted([f for f in PDF_DIR.iterdir() if f.is_file() and f.suffix.lower() == '.pdf'])

# Skip testonly files
target_pdfs = [f for f in pdf_files if 'testonly' not in f.name.lower() and '12-1-0104.pdf' not in f.name]

print(f"\nTarget PDFs ({len(target_pdfs)}):")
for p in target_pdfs:
    print(f"  {p.name}")

results = []
for pdf_path in target_pdfs:
    result = audit_pdf(pdf_path)
    results.append(result)
    
    # Print summary for each PDF
    print("\n" + "-" * 60)
    print(f"FILE: {result['filename']}")
    print(f"SIZE: {result['size_bytes']:,} bytes")
    print(f"PAGES: {result['page_count']}")
    
    if result.get("dimensions_by_page"):
        dims = result["dimensions_by_page"][:3]  # First 3 pages
        for d in dims:
            print(f"  Page {d['page']}: {d['width_pt']}x{d['height_pt']} pt")
    
    if result.get("text_chars_by_page"):
        total_chars = sum(t["char_count"] for t in result["text_chars_by_page"])
        print(f"TOTAL NATIVE CHAR COUNT: {total_chars:,}")
        for t in result["text_chars_by_page"]:
            print(f"  Page {t['page']}: {t['char_count']} chars")
    
    if result.get("images_total"):
        print(f"IMAGES (embedded): {result['images_total']}")
    
    if result.get("fonts_used"):
        fonts = list(result["fonts_used"])[:5]  # First 5 unique fonts
        print(f"FONTS: {', '.join(fonts)}")
    
    print(f"NATIVE TABLE DETECTED: {'Yes' if result['has_native_tables'] else 'No'}")

# Evidence directory summary
print("\n" + "=" * 60)
print("EXISTING EVIDENCE DIRECTORIES:")
if EVIDENCE_DIR.exists():
    for item in sorted(EVIDENCE_DIR.iterdir()):
        print(f"  {item.name}/")

print("=" * 60)
