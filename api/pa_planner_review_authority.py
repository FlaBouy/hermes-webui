"""Process-local Project Reviews filing capability; never accepted from HTTP/model JSON."""

import copy
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass

_KEY = os.urandom(32)


def _digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


@dataclass(frozen=True)
class _Authority:
    payload_hash: str
    expiry: float
    signature: bytes
    live: object
    source_check: object


def authorize_review_filing(handler, payload, *, validate_source):
    """Call from the existing signed Project Reviews controller, with its real item revalidator.

    validate_source(source, fields) must establish the caller's exact project/item/revision
    and requested private task fields from authoritative controller state. It is server code,
    never a boolean/callback supplied by a browser or model.
    """
    from api.pa_planner_http import authorize
    from api.pa_planner_writes import _review_request

    _review_request(payload)
    if not callable(validate_source):
        raise PermissionError("Authoritative review source revalidator required")
    live = authorize(handler, mutating=True)
    source = copy.deepcopy(payload["source"])
    fields = copy.deepcopy(payload["fields"])

    def source_check():
        if validate_source(copy.deepcopy(source), copy.deepcopy(fields)) is not True:
            raise PermissionError("Project Review source or requested filing changed")

    live()
    source_check()
    expiry = time.monotonic() + 60
    value = _digest(payload)
    signature = hmac.digest(_KEY, repr((value, expiry)).encode(), "sha256")
    return _Authority(value, expiry, signature, live, source_check)


def check(authority, payload):
    if (
        not isinstance(authority, _Authority)
        or authority.payload_hash != _digest(payload)
        or time.monotonic() >= authority.expiry
    ):
        raise PermissionError(
            "Exact fresh server-side review filing authority required"
        )
    if not hmac.compare_digest(
        authority.signature,
        hmac.digest(
            _KEY, repr((authority.payload_hash, authority.expiry)).encode(), "sha256"
        ),
    ):
        raise PermissionError("Invalid review filing authority")
    authority.live()
    authority.source_check()
