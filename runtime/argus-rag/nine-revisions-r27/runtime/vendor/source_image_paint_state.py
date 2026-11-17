"""Track PDF paint/clip/graphics state while walking content streams."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from resource_color_fingerprint import colorspace_fingerprint

_TEXT_OPS_NO_TR = frozenset(
    {
        b"BT",
        b"ET",
        b"Tf",
        b"Tj",
        b"TJ",
        b"Tm",
        b"Tc",
        b"Tw",
        b"TD",
        b"TL",
        b"Ts",
        b"Td",
        b"T*",
        b"'",
        b'"',
    }
)
_LINE_STYLE_OPS = frozenset({b"d", b"j", b"J", b"M", b"i"})
_PATH_CONSTRUCT = frozenset({b"m", b"l", b"c", b"v", b"y", b"h", b"re"})
_PATH_PAINT = frozenset({b"S", b"s", b"f", b"F", b"f*", b"B", b"b", b"b*"})

ALLOWED_EXTGSTATE_KEYS_GS1 = frozenset({"/OP", "/OPM", "/SA", "/SM", "/Type", "/op"})


@dataclass
class PaintState:
    graphics_stack_depth: int = 0
    ctm: tuple[float, float, float, float, float, float] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stroke_cs: dict[str, Any] | None = None
    fill_cs: dict[str, Any] | None = None
    stroke_components: list[float] | None = None
    fill_components: list[float] | None = None
    fill_gray: float | None = None
    fill_rgb: tuple[float, float, float] | None = None
    stroke_gray: float | None = None
    stroke_rgb: tuple[float, float, float] | None = None
    clip_active: bool = False
    clip_path_hash: str | None = None
    pending_clip_rule: str | None = None
    line_width: float | None = None
    alpha_constant: float | None = None
    text_render_mode: int = 0


@dataclass
class PaintStateTracker:
    page: Any = None
    state: PaintState = field(default_factory=PaintState)
    stack: list[PaintState] = field(default_factory=list)
    unsupported_ops: list[str] = field(default_factory=list)
    _unsupported_stack: list[list[str]] = field(default_factory=list)
    paint_state_ops_seen: list[str] = field(default_factory=list)
    page_non_image_ops_seen: list[str] = field(default_factory=list)
    _path_segments: list[str] = field(default_factory=list)

    def snapshot(self, *, image_mask: bool = False) -> dict[str, Any]:
        s = self.state
        blockers = self.image_paint_blockers(image_mask=image_mask)
        return {
            "graphics_stack_depth": s.graphics_stack_depth,
            "ctm": [round(v, 5) for v in s.ctm],
            "stroke_colorspace": s.stroke_cs,
            "fill_colorspace": s.fill_cs,
            "stroke_components": s.stroke_components,
            "fill_components": s.fill_components,
            "fill_gray": s.fill_gray,
            "fill_rgb": list(s.fill_rgb) if s.fill_rgb else None,
            "stroke_gray": s.stroke_gray,
            "stroke_rgb": list(s.stroke_rgb) if s.stroke_rgb else None,
            "clip_active": s.clip_active,
            "clip_path_hash": s.clip_path_hash,
            "pending_clip_rule": s.pending_clip_rule,
            "line_width": s.line_width,
            "alpha_constant": s.alpha_constant,
            "text_render_mode": s.text_render_mode,
            "paint_proof_blockers_at_draw": blockers,
            "paint_proof_qualified": not blockers,
        }

    def image_paint_blockers(self, *, image_mask: bool) -> list[str]:
        blockers: list[str] = list(self.unsupported_ops)
        s = self.state
        fill_head = (s.fill_cs or {}).get("resolved_head") or ""
        stroke_head = (s.stroke_cs or {}).get("resolved_head") or ""
        if fill_head == "/Pattern":
            blockers.append("active_fill_pattern_at_do")
        if stroke_head == "/Pattern":
            blockers.append("active_stroke_pattern_at_do")
        if s.alpha_constant is not None and abs(float(s.alpha_constant) - 1.0) > 1e-5:
            blockers.append(f"non_opaque_fill_alpha:{s.alpha_constant}")
        if image_mask and fill_head == "/Pattern":
            blockers.append("imagemask_with_pattern_fill")
        if s.text_render_mode in (4, 5, 6, 7):
            blockers.append(f"text_clip_render_mode:{s.text_render_mode}")
        if s.pending_clip_rule is not None:
            blockers.append("pending_clip_path_at_do")
        return sorted(set(blockers))

    def note_op(self, op: bytes) -> None:
        name = op.decode("latin-1", errors="replace")
        if name not in self.paint_state_ops_seen:
            self.paint_state_ops_seen.append(name)

    def _hold(self, reason: str) -> None:
        if reason not in self.unsupported_ops:
            self.unsupported_ops.append(reason)

    def _path_hash(self) -> str:
        return hashlib.sha256(json.dumps(self._path_segments, sort_keys=False).encode()).hexdigest()[:16]

    def _commit_clip_from_pending(self) -> None:
        if self.state.pending_clip_rule is None:
            return
        self.state.clip_active = True
        self.state.clip_path_hash = self._path_hash()
        self.state.pending_clip_rule = None
        self._path_segments.clear()

    def handle(self, op: bytes, args: Any) -> None:
        self.note_op(op)
        if op == b"Tr":
            mode = int(args[0]) if args else 0
            self.state.text_render_mode = mode
            if mode in (4, 5, 6, 7):
                self._hold(f"text_clip_render_mode:{mode}")
            return
        if op in _TEXT_OPS_NO_TR:
            name = op.decode("latin-1", errors="replace")
            if name not in self.page_non_image_ops_seen:
                self.page_non_image_ops_seen.append(name)
            return
        if op in _LINE_STYLE_OPS:
            return
        page = self.page
        if op == b"q":
            self.stack.append(PaintState(**{k: getattr(self.state, k) for k in PaintState.__dataclass_fields__}))
            self._unsupported_stack.append(list(self.unsupported_ops))
            self.state.graphics_stack_depth += 1
        elif op == b"Q":
            if self.stack:
                self.state = self.stack.pop()
            if self._unsupported_stack:
                self.unsupported_ops = self._unsupported_stack.pop()
            self.state.graphics_stack_depth = max(0, self.state.graphics_stack_depth - 1)
        elif op == b"cm":
            a, b, c, d, e, f = (float(v) for v in args)
            cur = self.state.ctm
            self.state.ctm = (
                cur[0] * a + cur[2] * b,
                cur[1] * a + cur[3] * b,
                cur[0] * c + cur[2] * d,
                cur[1] * c + cur[3] * d,
                cur[0] * e + cur[2] * f + cur[4],
                cur[1] * e + cur[3] * f + cur[5],
            )
        elif op == b"CS" and page is not None:
            self.state.stroke_cs = colorspace_fingerprint(page, args[0] if args else None)
            if self.state.stroke_cs.get("resolved_head") == "/Pattern":
                self._hold("pattern_colorspace_stroke:Pattern")
        elif op == b"cs" and page is not None:
            self.state.fill_cs = colorspace_fingerprint(page, args[0] if args else None)
            if self.state.fill_cs.get("resolved_head") == "/Pattern":
                self._hold("pattern_colorspace_fill:Pattern")
        elif op in (b"G", b"g"):
            val = float(args[0]) if args else 0.0
            if op == b"g":
                self.state.fill_gray = val
                self.state.fill_rgb = None
                self.state.fill_components = [val]
            else:
                self.state.stroke_gray = val
                self.state.stroke_rgb = None
                self.state.stroke_components = [val]
        elif op in (b"RG", b"rg"):
            r, g, b = (float(args[0]), float(args[1]), float(args[2]))
            if op == b"rg":
                self.state.fill_rgb = (r, g, b)
                self.state.fill_gray = None
                self.state.fill_components = [r, g, b]
            else:
                self.state.stroke_rgb = (r, g, b)
                self.state.stroke_gray = None
                self.state.stroke_components = [r, g, b]
        elif op in (b"K", b"k"):
            comps = [float(v) for v in args[:4]]
            if op == b"k":
                self.state.fill_components = comps
            else:
                self.state.stroke_components = comps
        elif op in (b"SC", b"sc") and page is not None:
            cs = self.state.stroke_cs if op == b"SC" else self.state.fill_cs
            head = (cs or {}).get("resolved_head") or ""
            if head == "/Pattern" or (isinstance(args, (list, tuple)) and args and str(args[0]).startswith("/")):
                self._hold(f"pattern_paint:{'stroke' if op == b'SC' else 'fill'}")
                return
            comps = [float(v) for v in args]
            if op == b"SC":
                self.state.stroke_components = comps
            else:
                self.state.fill_components = comps
        elif op in (b"SCN", b"scn") and page is not None:
            cs = self.state.stroke_cs if op == b"SCN" else self.state.fill_cs
            head = (cs or {}).get("resolved_head") or ""
            if head == "/Pattern":
                self._hold(f"pattern_paint:{'SCN' if op == b'SCN' else 'scn'}")
                return
            if head == "/Separation" or head == "/DeviceN":
                self._hold(f"separation_or_devicen:{'SCN' if op == b'SCN' else 'scn'}")
                return
            comps = [float(v) for v in args]
            if op == b"SCN":
                self.state.stroke_components = comps
            else:
                self.state.fill_components = comps
        elif op == b"w":
            self.state.line_width = float(args[0])
        elif op in _PATH_CONSTRUCT:
            self._path_segments.append(f"{op.decode()}:{args!r}")
        elif op in (b"W", b"W*"):
            self._hold("clip_operator:W" if op == b"W" else "clip_operator:W*")
            self.state.pending_clip_rule = "evenodd" if op == b"W*" else "nonzero"
        elif op == b"n":
            self._path_segments.clear()
            self.state.pending_clip_rule = None
        elif op in _PATH_PAINT:
            self._path_segments.clear()
            self.state.pending_clip_rule = None
        elif op == b"gs" and args:
            ext = args[0]
            if page is not None:
                extg = (page.get("/Resources") or {}).get("/ExtGState") or {}
                gs = extg.get(ext)
                if gs is None:
                    self._hold(f"unknown_extgstate:{ext}")
                else:
                    gs_obj = gs.get_object()
                    keys = {str(k) for k in gs_obj.keys()}
                    if str(ext) == "/GS1":
                        unknown = keys - ALLOWED_EXTGSTATE_KEYS_GS1
                        if unknown:
                            self._hold(f"unknown_extgstate_keys:{sorted(unknown)}")
                    else:
                        self._hold(f"unknown_extgstate:{ext}")
                    if "/ca" in gs_obj or "/CA" in gs_obj:
                        self._hold("transparency_extgstate:alpha")
                    if "/SMask" in gs_obj or "/BM" in gs_obj or "/AIS" in gs_obj:
                        self._hold("transparency_extgstate:smask_or_blend")
        elif op == b"sh":
            self._hold("shading_paint:sh")
        elif op in (b"Do", b"INLINE IMAGE"):
            pass
        else:
            if op not in (b"",):
                self._hold(f"untracked:{op!r}")
