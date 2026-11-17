"""Rolodex: Rick's Google Contacts, read-only, for the Office Planner, Biggy and the Brain card.

One source for all three. Contacts are held in memory for a few minutes and never written to disk or logs.
"""
from __future__ import annotations

import difflib
import re
import threading
import time
from typing import Any

CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts.readonly"
_TTL = 600.0
_MAX_PAGES = 20
_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "rows": None}


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def _row(person: dict, *, identity_read: bool = False) -> dict | None:
    names = person.get("names") or []
    orgs = person.get("organizations") or []
    name = str((names[0].get("displayName") if names else "") or (orgs[0].get("name") if orgs else "") or "").strip()
    phones = [{"label": str(p.get("formattedType") or p.get("type") or "").strip()[:30], "number": str(p.get("value") or "").strip()[:40]}
              for p in person.get("phoneNumbers") or [] if str(p.get("value") or "").strip()]
    emails = [str(e.get("value") or "").strip()[:200] for e in person.get("emailAddresses") or [] if str(e.get("value") or "").strip()]
    if not name or not identity_read and not (phones or emails):
        return None
    nick = [str(n.get("value") or "").strip() for n in person.get("nicknames") or [] if n.get("value")]
    groups = [str((m.get("contactGroupMembership") or {}).get("contactGroupResourceName") or "") for m in person.get("memberships") or []]
    org = str((orgs[0].get("name") if orgs else "") or "")
    result = {"name": name if identity_read else name[:120], "nicknames": nick if identity_read else nick[:3],
              "phones": phones[:6], "emails": emails[:4], "org": org if identity_read else org[:120],
              "groups": [g for g in groups if g][:20]}
    if identity_read:
        result["phone_values_complete"] = len(phones) <= 6 and all(len(str(p.get("value") or "").strip()) <= 40 for p in person.get("phoneNumbers") or [])
        result["email_values_complete"] = len(emails) <= 4 and all(len(str(e.get("value") or "").strip()) <= 200 for e in person.get("emailAddresses") or [])
    return result


def _group_names(service) -> dict:
    """Google contact labels (resource name -> label). Labels are optional; any failure means none."""
    try:
        page = service.contactGroups().list(pageSize=200).execute()
        return {str(g.get("resourceName")): str(g.get("name") or "")[:60] for g in page.get("contactGroups") or []
                if g.get("groupType") == "USER_CONTACT_GROUP"}
    except Exception:
        return {}


def _fetch(*, identity_read: bool = False) -> list[dict]:
    from api import biggy_pa_sources as src

    if CONTACTS_SCOPE not in src._token_scopes():
        raise PermissionError("contacts permission missing")
    service = src._google_service("people", "v1")
    rows, token = [], None
    for _ in range(_MAX_PAGES):
        page = service.people().connections().list(
            resourceName="people/me", pageSize=1000, pageToken=token, sortOrder="FIRST_NAME_ASCENDING",
            personFields="names,nicknames,emailAddresses,phoneNumbers,organizations,memberships").execute()
        rows.extend(r for r in (_row(p, identity_read=identity_read) for p in page.get("connections") or []) if r)
        token = page.get("nextPageToken")
        if not token:
            break
    if token:
        raise IncompleteContactsRead("Contact page bound reached")
    names = _group_names(service) if rows else {}
    for row in rows:
        row["labels"] = sorted({names[g] for g in row.pop("groups", []) if g in names})
    rows.sort(key=lambda r: _norm(r["name"]))
    return rows


def _rows(refresh: bool = False) -> list[dict]:
    with _lock:
        if not refresh and _cache["rows"] is not None and time.monotonic() - _cache["at"] < _TTL:
            return _cache["rows"]
    rows = _fetch()
    with _lock:
        _cache.update(at=time.monotonic(), rows=rows)
    return rows


def clear() -> None:
    with _lock:
        _cache.update(at=0.0, rows=None)


class IncompleteContactsRead(Exception):
    """Do not identify a person from a silently truncated contact population."""


def _unavailable(exc: Exception) -> dict:
    if isinstance(exc, IncompleteContactsRead):
        return {"connected": False, "reason": "incomplete", "detail": "The contact list exceeded the read limit; no match is safe."}
    text = str(exc)
    if isinstance(exc, PermissionError):
        return {"connected": False, "reason": "needs_permission",
                "detail": "Google Contacts is not allowed yet. Use Allow Google Contacts once to add it."}
    if "has not been used in project" in text or "is disabled" in text or "SERVICE_DISABLED" in text:
        return {"connected": False, "reason": "api_disabled",
                "detail": "The People API is switched off in the Google Cloud project behind Biggy's sign-in. Enable it there, then refresh."}
    if isinstance(exc, RuntimeError):
        return {"connected": False, "reason": "reconnect", "detail": "Google sign-in needs to be renewed. Use Allow Google Contacts."}
    return {"connected": False, "reason": "unavailable", "detail": "Google Contacts could not be read just now. Try Refresh."}


def _match(rows: list[dict], query: str) -> tuple[list[dict], list[dict]]:
    """Return (matches, near): every query word must start a word of the name; near = close spellings of a name word."""
    words = _norm(query).split()
    if not words:
        return rows, []
    digits = re.sub(r"\D", "", query)
    exact, near = [], []
    for row in rows:
        hay = (_norm(row["name"]) + " " + " ".join(_norm(n) for n in row["nicknames"]) + " " + _norm(row["org"])).split()
        if all(any(h.startswith(w) for h in hay) for w in words):
            exact.append(row)
        elif len(digits) >= 4 and any(digits in re.sub(r"\D", "", p["number"]) for p in row["phones"]):
            exact.append(row)
        elif all(any(difflib.SequenceMatcher(None, w, h).ratio() >= 0.8 for h in hay) for w in words):
            near.append(row)
    return exact, near


def search(query: Any = "", limit: int = 25, refresh: bool = False, *, identity_read: bool = False) -> dict:
    q = str(query or "").strip()[:80]
    try:
        rows = _fetch(identity_read=True) if identity_read else _rows(refresh)
    except Exception as exc:  # the caller always gets a plain, structured answer
        return {**_unavailable(exc), "query": q, "matches": [], "near": [], "total": 0}
    exact, near = _match(rows, q)
    def public(r):
        value = {"name": r["name"], "phones": r["phones"], "emails": r["emails"], "org": r["org"], "labels": r.get("labels", [])}
        if identity_read:
            value.update(phone_values_complete=r["phone_values_complete"], email_values_complete=r["email_values_complete"])
        return value
    return {"connected": True, "query": q, "total": len(rows), "count": len(exact),
            "matches": [public(r) for r in exact[:limit]], "near": [public(r) for r in near[:8]],
            "source": "Google Contacts", **({"identity_complete": True} if identity_read else {})}


def people_with_phones() -> list[dict] | None:
    """Everyone who has a phone number, for the Phone panel. None when the Rolodex is unavailable."""
    try:
        rows = _rows()
    except Exception:
        return None
    return [{"name": r["name"], "phones": r["phones"], "org": r["org"], "labels": r.get("labels", [])} for r in rows if r["phones"]]
