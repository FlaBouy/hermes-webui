"""Document-viewer sidecar proxy helpers (authenticated /api/biggy/rag/preview/*)."""
from __future__ import annotations

import re
import html
import io
import zipfile
import xml.etree.ElementTree as ET

DOCX_MAX_BYTES = 8 * 1024 * 1024
DOCX_XML_MAX_BYTES = 16 * 1024 * 1024
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _render_original_docx(data: bytes, source: str) -> bytes:
    """Render bounded original OOXML text/tables; never follow package links."""
    if len(data) > DOCX_MAX_BYTES:
        raise ValueError("DOCX preview exceeds size limit")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        if len(package.infolist()) > 2048:
            raise ValueError("DOCX preview has too many package members")
        info = package.getinfo("word/document.xml")
        if info.file_size > DOCX_XML_MAX_BYTES or info.flag_bits & 1:
            raise ValueError("DOCX document XML exceeds limit or is encrypted")
        with package.open(info) as member:
            xml = member.read(DOCX_XML_MAX_BYTES + 1)
        if len(xml) > DOCX_XML_MAX_BYTES or b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
            raise ValueError("DOCX document XML is unsupported")
        document = ET.fromstring(xml)
        body = document.find(_W + "body")
        if body is None:
            raise ValueError("DOCX document body is missing")
        graphics = sum(n.startswith(("word/media/", "media/")) for n in package.namelist())

    def paragraph(node):
        text = []
        for element in node.iter():
            if element.tag == _W + "t":
                text.append(html.escape(element.text or ""))
            elif element.tag == _W + "tab":
                text.append("&#9;")
            elif element.tag in {_W + "br", _W + "cr"}:
                text.append("<br>")
        return "<p>" + "".join(text) + "</p>"

    def blocks(parent):
        out = []
        for child in parent:
            if child.tag == _W + "p":
                out.append(paragraph(child))
            elif child.tag == _W + "tbl":
                out.append("<table><tbody>")
                for row in child.findall(_W + "tr"):
                    out.append("<tr>")
                    for cell in row.findall(_W + "tc"):
                        out.append("<td>" + blocks(cell) + "</td>")
                    out.append("</tr>")
                out.append("</tbody></table>")
            elif child.tag in {_W + "sdt", _W + "sdtContent"}:
                out.append(blocks(child))
        return "".join(out)

    content = blocks(body)
    label = html.escape(source)
    notice = ("Text and tables read from the original DOCX. "
              "Document layout and embedded graphics are not reproduced.")
    if graphics:
        notice += f" {graphics} embedded graphic(s) require the original document."
    return ("<!doctype html><meta charset=utf-8><title>" + label + "</title>"
            "<style>body{font:16px/1.5 sans-serif;color:#111;background:white;padding:24px}"
            "p{white-space:pre-wrap}table{border-collapse:collapse}td{border:1px solid #777;padding:6px}</style>"
            "<h1>" + label + "</h1><p role=note>" + notice + "</p><hr>"
            "<main>" + content + "</main>").encode("utf-8")


def render_original_docx(data: bytes, source: str) -> bytes:
    try:
        return _render_original_docx(data, source)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, RuntimeError, RecursionError) as exc:
        raise ValueError("Original DOCX preview is unavailable or unsupported") from exc

_FRAME_ANCESTORS_RE = re.compile(r"(?i)(^|[;\s])(frame-ancestors\s+)([^;]*)")
_CSP_ENFORCED = "content-security-policy"
_CSP_REPORT_ONLY = "content-security-policy-report-only"


_CSP_SUBSTANTIVE_MARKERS = ("sandbox", "default-src", "script-src")


def _upstream_enforced_csp_is_substantive(value: str) -> bool:
    lower = str(value or "").lower()
    return any(marker in lower for marker in _CSP_SUBSTANTIVE_MARKERS)


def rewrite_csp_frame_ancestors_for_self(value: str) -> str:
    """Preserve upstream CSP directives; allow same-origin iframe embedding only."""

    def repl(match: re.Match[str]) -> str:
        return f"{match.group(1)}{match.group(2)}'self'"

    if _FRAME_ANCESTORS_RE.search(value):
        return _FRAME_ANCESTORS_RE.sub(repl, value, count=1)
    trimmed = value.rstrip("; ")
    return f"{trimmed}; frame-ancestors 'self'"


def rewrite_document_viewer_header(name: str, value: str) -> tuple[str, str] | None:
    lower = str(name).lower()
    if lower in {_CSP_ENFORCED, _CSP_REPORT_ONLY}:
        return (str(name), rewrite_csp_frame_ancestors_for_self(str(value)))
    if lower == "x-frame-options":
        return ("X-Frame-Options", "SAMEORIGIN")
    return (str(name), str(value))


def apply_document_viewer_upstream_headers(
    handler,
    headers,
    *,
    blocked_headers: set[str],
) -> tuple[bool, int | None, bool, bool, bool]:
    """Returns (sent_content_type, content_length, upstream_enforced_csp, upstream_report_only_csp, sent_x_frame_options)."""
    sent_content_type = False
    content_length = None
    upstream_enforced_csp = False
    upstream_report_only_csp = False
    sent_x_frame_options = False
    sent_enforced_csp_header = False
    _RESPONSE_BLOCKED = {
        "authorization",
        "cookie",
        "set-cookie",
        "content-length",
        "transfer-encoding",
    }
    if headers and hasattr(headers, "items"):
        for name, value in headers.items():
            lower = str(name).lower()
            if (
                lower in blocked_headers
                or lower in _RESPONSE_BLOCKED
                or lower.startswith("x-hermes-")
            ):
                continue
            rewritten = rewrite_document_viewer_header(name, value)
            if rewritten is None:
                continue
            out_name, out_value = rewritten
            out_lower = out_name.lower()
            if out_lower == "content-type":
                sent_content_type = True
            if out_lower == _CSP_ENFORCED:
                if sent_enforced_csp_header:
                    continue
                sent_enforced_csp_header = True
                if _upstream_enforced_csp_is_substantive(out_value):
                    upstream_enforced_csp = True
                else:
                    upstream_enforced_csp = False
            elif out_lower == _CSP_REPORT_ONLY:
                upstream_report_only_csp = True
            elif out_lower == "x-frame-options":
                if sent_x_frame_options:
                    continue
                sent_x_frame_options = True
            handler.send_header(out_name, out_value)
        if hasattr(headers, "get"):
            raw_len = headers.get("Content-Length")
            if raw_len not in (None, ""):
                try:
                    content_length = int(str(raw_len).strip())
                except (TypeError, ValueError):
                    content_length = None
    return sent_content_type, content_length, upstream_enforced_csp, upstream_report_only_csp, sent_x_frame_options


def finish_document_viewer_response_headers(
    handler,
    *,
    content_length: int | None,
    sent_content_type: bool,
    upstream_enforced_csp: bool,
    sent_x_frame_options: bool = False,
) -> None:
    if not sent_content_type:
        handler.send_header("Content-Type", "application/octet-stream")
    if content_length is not None:
        handler.send_header("Content-Length", str(content_length))
    handler.send_header("Cache-Control", "no-store")
    if not upstream_enforced_csp:
        from api.biggy_workspace_embed import _embed_security_headers

        _embed_security_headers(handler)
    else:
        handler.send_header("X-Content-Type-Options", "nosniff")
        if not sent_x_frame_options:
            handler.send_header("X-Frame-Options", "SAMEORIGIN")
        handler.send_header("Referrer-Policy", "strict-origin")
        handler.send_header(
            "Permissions-Policy",
            "camera=(), microphone=(self), display-capture=(self), "
            "geolocation=(), clipboard-write=(self)",
        )
        handler._skip_default_csp_report_only_once = True


def stream_document_viewer_sidecar(
    handler,
    status: int,
    stream,
    headers,
    *,
    blocked_headers: set[str],
    stream_max_bytes: int,
    chunk_bytes: int,
    original_docx_source: str | None = None,
) -> bool:
    """Document-viewer branch of routes._send_extension_sidecar_proxy_stream."""
    if original_docx_source is not None and status == 200:
        # The upstream textutil converter can return success with an empty body
        # for valid OOXML. Read the original package instead of trusting it.
        data = stream.read(DOCX_MAX_BYTES + 1)
        rendered = render_original_docx(data, original_docx_source)
        handler.send_response(status)
        preserved = {name: value for name, value in headers.items()
                     if str(name).lower() not in {"content-type", "content-length", "content-disposition"}}
        _ct, _length, enforced_csp, _report_only, sent_xfo = apply_document_viewer_upstream_headers(
            handler, preserved, blocked_headers=blocked_headers,
        )
        for name, value in (("Content-Type", "text/html; charset=utf-8"),
                            ("Content-Length", str(len(rendered)))):
            handler.send_header(name, value)
        finish_document_viewer_response_headers(
            handler, content_length=None, sent_content_type=True,
            upstream_enforced_csp=enforced_csp, sent_x_frame_options=sent_xfo,
        )
        handler.end_headers()
        handler.wfile.write(rendered)
        return True
    handler.send_response(status)
    sent_content_type, content_length, upstream_enforced_csp, _report_only, sent_xfo = apply_document_viewer_upstream_headers(
        handler, headers, blocked_headers=blocked_headers
    )
    if content_length is not None and content_length > stream_max_bytes:
        raise ValueError("Extension sidecar response too large")
    finish_document_viewer_response_headers(
        handler,
        content_length=content_length,
        sent_content_type=sent_content_type,
        upstream_enforced_csp=upstream_enforced_csp,
        sent_x_frame_options=sent_xfo,
    )
    handler.end_headers()
    total = 0
    while True:
        chunk = stream.read(chunk_bytes)
        if not chunk:
            break
        total += len(chunk)
        if total > stream_max_bytes:
            raise ValueError("Extension sidecar response too large")
        if content_length is not None and total > content_length:
            raise ValueError("Extension sidecar response too large")
        handler.wfile.write(chunk)
    return True


def viewer_url_for_library_source(rel: str) -> str:
    from urllib.parse import quote

    rel = rel.strip().lstrip("/")
    if path_traversal_rejected(rel):
        raise ValueError("invalid library path")
    lower = rel.lower()
    if lower.endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx")):
        return "/api/biggy/rag/preview/" + quote(rel, safe="/")
    return "/api/biggy/rag-file?path=" + quote(rel, safe="/")


def path_traversal_rejected(rel: str) -> bool:
    s = str(rel or "").strip()
    if not s or s.startswith(("/", "~")) or "\\" in s or "\x00" in s:
        return True
    return any(p in {"", ".", ".."} for p in s.replace("\\", "/").split("/"))


def rag_preview_library_path(rel: str) -> str | None:
    if path_traversal_rejected(rel):
        return None
    return viewer_url_for_library_source(rel)
