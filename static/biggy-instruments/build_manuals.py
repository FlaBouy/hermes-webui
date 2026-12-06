#!/usr/bin/env python3
"""Build the Help assets for an instrument pane from every PDF in its Build Docs folder.

  python build_manuals.py oscilloscope "/Users/rick/Mounts/Z/DATA/Build Docs/Hephaestus/Instruments/Oscilloscope"

For each PDF: page images (JPEG, 96 dpi) and per-page text go to
  static/biggy-instruments/<instrument>/manuals/<slug>/   (p-001.jpg ..., index.json)
and manuals.json lists every manual in display order. A PDF that has not changed is skipped.
Drop a new PDF in the folder and run this again to add it to Help. Needs pdftoppm, pdftotext, pdfinfo (poppler).
"""
import json, os, re, subprocess, sys, glob, shutil, tempfile

NAMES = {'UserManual': 'User Manual', 'QuickStart': 'Quick Start', 'ProgrammingGuide': 'Programming Guide',
         'ProgrammingManual': 'Programming Manual', 'ServiceManual': 'Service Manual', 'Datasheet': 'Data Sheet', 'DataSheet': 'Data Sheet'}
ORDER = ['User Manual', 'Quick Start', 'Programming Guide', 'Programming Manual', 'Service Manual']


def names(stem):
    t = stem
    for k, v in NAMES.items():
        t = t.replace(k, v)
    title = re.sub(r'\s+', ' ', re.sub(r'[_\-]+', ' ', t)).strip()
    short = re.sub(r'\s+(EN\d\d\w|\d{8})$', '', title)
    short = re.sub(r'\s+V\d+(\.\d+)*$', '', short)
    short = re.sub(r'^(SDS800X HD|UTG900E Series)\s+', '', short)
    return title, short


def rank(short):
    for i, k in enumerate(ORDER):
        if short == k or short.endswith(' ' + k) and 'SigScope' not in short:
            return i
    return len(ORDER)


def main():
    instrument, src = sys.argv[1], sys.argv[2]
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), instrument, 'manuals')
    os.makedirs(out, exist_ok=True)
    catalog, keep = [], set()
    for pdf in sorted(glob.glob(os.path.join(src, '*.pdf'))):
        stem = os.path.splitext(os.path.basename(pdf))[0]
        slug = re.sub(r'[^a-z0-9]+', '-', stem.lower()).strip('-')
        title, short = names(stem)
        d = os.path.join(out, slug); keep.add(slug)
        idx = os.path.join(d, 'index.json')
        stamp = f'{os.path.getsize(pdf)}:{int(os.path.getmtime(pdf))}'
        meta = None
        if os.path.exists(idx):
            try:
                meta = json.load(open(idx, encoding='utf-8'))
            except Exception:
                meta = None
        thin = lambda pages: [i for i, p in enumerate(pages) if len(p.strip()) < 80]     # pages with no text of their own (scans)
        stale = bool(meta) and len(thin(meta.get('pages', []))) > 0.3 * max(1, meta.get('count', 1)) and sum(len(p) for p in meta.get('pages', [])) < 80 * meta.get('count', 1)
        if not meta or meta.get('stamp') != stamp or stale:
            shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
            info = subprocess.run(['pdfinfo', pdf], capture_output=True, text=True).stdout
            n = int(re.search(r'^Pages:\s+(\d+)', info, re.M).group(1))
            subprocess.run(['pdftoppm', '-r', '96', '-jpeg', '-jpegopt', 'quality=72', pdf, os.path.join(d, 'p')], check=True)
            text = subprocess.run(['pdftotext', '-layout', pdf, '-'], capture_output=True).stdout.decode('utf-8', 'replace')
            pages = text.split('\f')[:n]
            pages += [''] * (n - len(pages))
            scans = thin(pages)                                    # scanned pages are read with tesseract so Lookup can find them
            ocr = len(scans) > 0.3 * n
            if ocr:
                with tempfile.TemporaryDirectory() as tmp:
                    for i in scans:
                        subprocess.run(['pdftoppm', '-f', str(i + 1), '-l', str(i + 1), '-r', '170', '-gray', '-png', '-singlefile', pdf, os.path.join(tmp, 'o')], check=True)
                        # run in the folder with a bare file name: leptonica remaps absolute /tmp paths on macOS and then cannot find the file
                        r = subprocess.run(['tesseract', 'o.png', 'stdout', '--psm', '6'], capture_output=True, cwd=tmp)
                        if r.returncode != 0:
                            raise SystemExit(f'{stem}: OCR failed on page {i + 1}: ' + r.stderr.decode('utf-8', 'replace')[:200])
                        pages[i] = r.stdout.decode('utf-8', 'replace')
            pages = [re.sub(r'\n\s*\n+', '\n', re.sub(r'[ \t]+', ' ', p)).strip() for p in pages]
            images = sorted(os.path.basename(f) for f in glob.glob(os.path.join(d, 'p-*.jpg')))
            if len(images) != n:
                raise SystemExit(f'{stem}: {len(images)} images for {n} pages')
            meta = {'stamp': stamp, 'count': n, 'images': images, 'pages': pages, 'ocr': ocr}
            json.dump(meta, open(idx, 'w', encoding='utf-8'), ensure_ascii=False)
            print('built  ', slug, n, 'pages', '(text read by OCR)' if ocr else '')
        else:
            print('current', slug, meta['count'], 'pages')
        catalog.append({'slug': slug, 'title': title, 'short': short, 'count': meta['count'], 'file': os.path.basename(pdf)})
    for name in os.listdir(out):                                  # a manual whose PDF was removed goes too
        p = os.path.join(out, name)
        if os.path.isdir(p) and name not in keep:
            shutil.rmtree(p); print('removed', name)
    catalog.sort(key=lambda c: (rank(c['short']), c['short'].lower()))
    json.dump({'manuals': catalog}, open(os.path.join(out, 'manuals.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('catalog:', [f"{c['short']} ({c['count']})" for c in catalog])


if __name__ == '__main__':
    main()
