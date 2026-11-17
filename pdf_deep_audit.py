#!/usr/bin/env python3
"""Deep audit of PDF native content."""
import fitz
from pathlib import Path

PDF_DIR = Path("/Users/rick/Mounts/RAG_Pool/Library/Projects/Projects - 2026/26HOS-006")

def deep_audit(pdf_path: Path):
    """Deep audit with text extraction and metadata."""
    result = {
        "filename": pdf_path.name,
        "page_count": 0,
        "text_by_page": [],
        "fonts_used": set(),
        "metadata": {},
        "table_candidates": []
    }
    
    doc = fitz.open(pdf_path)
    result["page_count"] = len(doc)
    
    # PDF metadata
    meta = doc.metadata
    if meta:
        result["metadata"] = {k: v for k, v in meta.items() if v}
    
    for page_num in range(len(doc)):
        page = doc[page_num]
        
        # Get fonts used on this page
        fonts_info = page.get_fonts(xref=True)
        for xref, basefont, width, height in fonts_info:
            result["fonts_used"].add(basefont)
        
        # Full text extraction with structure
        text_dict = page.get_text("dict")
        blocks = text_dict.get("blocks", [])
        
        page_data = {
            "page": page_num + 1,
            "full_text": [],
            "table_candidates": []
        }
        
        for block_idx, block in enumerate(blocks):
            if block.get("type") == 0:  # Text block
                lines = block.get("lines", [])
                block_text_parts = []
                
                for line in lines:
                    spans = line.get("spans", [])
                    line_text_parts = [s.get("text", "") for s in spans]
                    
                    # Check for table-like structure (multiple short cells)
                    if len(spans) > 1 and all(len(s.get("text","").strip()) < 60 for s in spans):
                        page_data["table_candidates"].append({
                            "block": block_idx,
                            "line": lines.index(line),
                            "cells": line_text_parts[:5]  # First 5 cells
                        })
                    
                    block_text_parts.extend(line_text_parts)
                
                if block_text_parts:
                    page_data["full_text"].append(" ".join(block_text_parts))
        
        result["text_by_page"].append(page_data)
    
    doc.close()
    return result

# Audit each PDF
for pdf in sorted(PDF_DIR.iterdir()):
    if not (pdf.is_file() and pdf.suffix.lower() == '.pdf'):
        continue
    if 'testonly' in pdf.name.lower() or '12-1-0104.pdf' in pdf.name:
        continue
    
    print("=" * 70)
    print(f"FILE: {pdf.name}")
    print("=" * 70)
    
    result = deep_audit(pdf)
    
    # Metadata
    if result["metadata"]:
        print("\nMETADATA:")
        for k, v in result["metadata"].items():
            print(f"  {k}: {v}")
    
    # Text samples (first 5 tokens from each page)
    print("\nNATIVE TEXT SAMPLES (first 5 tokens per page):")
    for pdata in result["text_by_page"]:
        full_text = " ".join(pdata["full_text"])
        tokens = full_text.split()[:10]  # First 10 tokens
        sample = " ".join(tokens) if tokens else "(no text)"
        print(f"  Page {pdata['page']}: {sample[:200]}...")
    
    # Fonts
    if result["fonts_used"]:
        print(f"\nFONTS USED: {', '.join(sorted(result['fonts_used']))}")
    
    # Table candidates
    all_tables = []
    for pdata in result["text_by_page"]:
        all_tables.extend(pdata["table_candidates"])
    
    if all_tables:
        print(f"\nTABLE CANDIDATES (raster-like structure detected): {len(all_tables)}")
        for t in all_tables[:3]:  # First 3 candidates
            cells = ", ".join(t["cells"][:3])
            print(f"  Block {t['block']}, Line {t['line']}: [{cells}...]")
    else:
        print("\nNO TABLE STRUCTURE DETECTED (no native table headers/part numbers found)")
