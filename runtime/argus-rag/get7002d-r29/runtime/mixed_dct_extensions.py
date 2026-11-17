"""Staged mixed-profile extensions for DCT (R17)."""
from __future__ import annotations

import hashlib
import re


def mixed_settings_signature_dct_v5(obj) -> str:
    import json

    body = {
        "filter": str(obj.get("/Filter")),
        "bpc": int(obj.get("/BitsPerComponent", 0)),
        "colorspace": str(obj.get("/ColorSpace")),
        "width": int(obj.get("/Width", 0)),
        "height": int(obj.get("/Height", 0)),
    }
    dp = obj.get("/DecodeParms")
    if dp is not None:
        body["decode_parms"] = str(dp)
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def verify_dct_xobject_v5(obj, record) -> None:
    filt = str(obj.get("/Filter", ""))
    cs = str(obj.get("/ColorSpace", ""))
    bpc = int(obj.get("/BitsPerComponent", 0))
    if "/DCTDecode" not in filt:
        raise ValueError("Not a staged DCT XObject")
    fmt = record.get("source_format")
    if fmt == "gray":
        if cs not in {"/DeviceGray", "DeviceGray"}:
            raise ValueError("Not a staged DCT gray XObject")
    elif fmt == "cmyk":
        if cs not in {"/DeviceCMYK", "DeviceCMYK"}:
            raise ValueError("Not a staged DCT CMYK XObject")
    else:
        raise ValueError("Profile format mismatch for DCT")
    if record.get("colorspace_family") != cs or record.get("bpc") != bpc:
        raise ValueError("DCT profile colorspace/bpc mismatch")


def validate_mixed_draw_dct_staged_v5(draw) -> None:
    import math

    if not re.fullmatch(r"[0-9a-f]{64}", draw.get("source_stream_sha256", "")):
        raise ValueError("DCT draw missing stream sha")
    if not re.fullmatch(r"[0-9a-f]{64}", draw.get("source_settings_sha256", "")):
        raise ValueError("DCT draw missing settings sha")
    if (
        draw.get("source_format") not in {"gray", "cmyk"}
        or type(draw.get("matrix")) is not list
        or len(draw["matrix"]) != 6
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in draw["matrix"])
    ):
        raise ValueError("Invalid staged DCT draw")
