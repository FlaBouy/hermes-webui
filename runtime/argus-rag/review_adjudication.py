"""Source-bound independent PDF review; absent evidence keeps machine behavior."""
import copy
import hashlib
import json
import os
from pathlib import Path

from review_pdf import extract_pdf
from review_readiness import NotReady, digest, validate_manifest


_REVIEW_ALIAS_ROOT = Path('/Users/rick/Mounts/ArgusProjectReview/Library')
_SELECTED_ROOT = Path('/Users/rick/Mounts/RAG_Pool/Library')
_SELECTED_ALIAS_HASHES = {
    'Projects/Projects - 2026/26BR-120/Revisions/05B-2-0049.pdf':
        '2490029a990c8bc08844eac7f9e6b44d5404e14cf453d0cdfc9f7f219cd049b6',
    'Projects/Projects - 2026/26BR-120/Revisions/05B-2-0050.pdf':
        '8533f44c03d1543e02ccd6e037e7e04d8a7b673ab03b745073f0f83d83afe919',
}


def selected_mount_equivalent(path):
    """Select only two byte-identical reviewed drawings across known mounts."""
    source = Path(path)
    for relative, expected in _SELECTED_ALIAS_HASHES.items():
        alias = _REVIEW_ALIAS_ROOT / relative
        if str(source) != str(alias):
            continue
        selected = _SELECTED_ROOT / relative
        try:
            if (source.is_symlink() or selected.is_symlink()
                    or source.resolve() != alias
                    or selected.resolve() != selected
                    or not source.is_file() or not selected.is_file()
                    or digest(source) != expected or digest(selected) != expected):
                raise NotReady('Reviewed drawing mount/source bytes are not identical')
        except OSError as exc:
            raise NotReady('Reviewed drawing mount/source unavailable') from exc
        return str(selected)
    return str(source)


def approval_path(path):
    root = os.environ.get('ARGUS_REVIEW_STATE_DIR')
    if not root:
        return None
    key = hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()
    return Path(root) / 'independent-reviews' / (key + '.json')


def extract_reviewed(path, state=lambda value: None):
    suffix = Path(path).suffix.lower()
    if suffix == '.docx':
        from review_docx import extract_selected
        return extract_selected(path,state)
    if suffix == '.xlsx':
        from review_xlsx_provenance import extract_selected
        return extract_selected(path, state)
    certificate = approval_path(path)
    if certificate is None or not certificate.is_file():
        # Exact source/hash opt-in only; machine evidence never poses as a
        # visual-review certificate. Unselected intake keeps its existing path.
        from review_native_recovery import extract_selected
        recovered = extract_selected(selected_mount_equivalent(path), state)
        return recovered if recovered is not None else extract_pdf(path, state)
    try:
        if certificate.stat().st_size > 12 * 1024 * 1024:
            raise ValueError('review evidence is oversized')
        raw = certificate.read_bytes()
        review = json.loads(raw)
        source_hash = digest(path)
        if (review.get('schema') != 'argus.independent-review.v1'
                or review.get('source_path') != str(Path(path).resolve())
                or review.get('source_hash') != source_hash):
            raise ValueError('review source identity mismatch')
        reviewer = review.get('reviewer') or {}
        if reviewer.get('kind') != 'codex_visual_review' or not reviewer.get('reviewed_at'):
            raise ValueError('independent reviewer provenance missing')
        from pypdf import PdfReader
        count = len(PdfReader(path).pages)
        pages = list(range(1, count + 1))
        manifest = copy.deepcopy(review['manifest'])
        if manifest.get('page_count') != count or review.get('approved_pages') != pages:
            raise ValueError('independent approval does not cover all pages')
        renders = review.get('renders') or []
        if [item.get('pdf_page') for item in renders] != pages:
            raise ValueError('page rendering evidence incomplete')
        for item in renders:
            name = item['file']
            if not isinstance(name, str) or Path(name).name != name or name in ('.', '..'):
                raise ValueError('render must be a local evidence basename')
            image = certificate.parent / name
            if image.is_symlink() or digest(image) != item.get('sha256'):
                raise ValueError('render evidence changed or missing')
        validate_manifest(manifest, source_hash)
        if digest(path) != source_hash:
            raise ValueError('source changed during independent review load')
        manifest['independent_review'] = {
            'schema': review['schema'], 'reviewer': reviewer,
            'certificate_sha256': hashlib.sha256(raw).hexdigest(),
            'approved_pages': pages, 'renders': renders,
        }
        return '\n\n'.join(page['text'] for page in manifest['pages']), manifest
    except (OSError, ValueError, KeyError, TypeError, NotReady) as exc:
        raise NotReady('Independent review evidence invalid: ' + str(exc)) from exc
