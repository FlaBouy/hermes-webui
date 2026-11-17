"""CCITT / image XObject paint metadata from PDF object (explicit polarity, no pass-picking)."""
from __future__ import annotations

from typing import Any


def decode_parms_dict(obj) -> dict[str, Any]:
    dp = obj.get("/DecodeParms") or {}
    if not isinstance(dp, dict):
        return {}
    return {str(k): dp[k] for k in dp}


def _parse_pdf_bool(v) -> bool:
    if hasattr(v, "get_object"):
        v = v.get_object()
    if type(v).__name__ == "BooleanObject":
        return v == True  # noqa: E712 — pypdf BooleanObject identity
    if v is True or v is False:
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in {"true", "false"}:
            return s == "true"
        return s in {"yes", "1"}
    return bool(v)


def black_is_1_from_metadata(decode_parms: dict, *, bits_per_component: int = 1) -> bool:
    """Expected CCITT polarity from /BlackIs1; PDF default false when absent."""
    if bits_per_component != 1:
        return False
    key = "/BlackIs1"
    if key not in decode_parms and "BlackIs1" in decode_parms:
        key = "BlackIs1"
    if key not in decode_parms:
        return False
    return _parse_pdf_bool(decode_parms[key])


def _json_safe(v):
    if hasattr(v, "get_object"):
        v = v.get_object()
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    return str(v)


def image_object_metadata(obj) -> dict:
    parms = decode_parms_dict(obj)
    bpc = int(obj.get("/BitsPerComponent", 1))
    bi1 = black_is_1_from_metadata(parms, bits_per_component=bpc)
    return {
        "width": int(obj["/Width"]),
        "height": int(obj["/Height"]),
        "filter": str(obj.get("/Filter", "")),
        "decode": _json_safe(obj.get("/Decode")),
        "decode_parms": {k: _json_safe(v) for k, v in parms.items()},
        "image_mask": bool(obj.get("/ImageMask")),
        "bits_per_component": bpc,
        "black_is_1_expected": bi1,
        "colorspace": str(obj.get("/ColorSpace", "")),
    }
