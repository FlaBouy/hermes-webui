"""One Google sign-in for every service behind Biggy's connection gate.

The gate is the profile's google_token.json. Mail, Calendar and Contacts read it directly.
YouTube kept a second credential with its own consent screen, and that credential was tied to
the gate's exact scope list, so any change to the gate forced a separate YouTube reconnect.

After the gate is reconnected with the YouTube permission included, this adopts the gate's own
grant as the YouTube credential, under the YouTube module's existing checks (same account,
exactly one channel). No second consent. Secrets are never logged or returned.
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

# The full list requested at sign-in lives in the Google skill's setup helper (SCOPES); this is the
# readable statement of what the gate covers. Add a service in both places, then reconnect once.
GATE_SERVICES = {
    "Mail": ("gmail.readonly", "gmail.compose"),
    "Calendar": ("calendar.events", "calendar.calendarlist.readonly"),
    "Contacts": ("contacts.readonly",),
    "YouTube": ("youtube.readonly",),
}
_PREFIX = "https://www.googleapis.com/auth/"
_CREDENTIAL_KEYS = ("token", "refresh_token", "token_uri", "client_id", "client_secret", "scopes",
                    "expiry", "universe_domain", "account", "type")


def coverage(granted) -> dict:
    """Which gate services the stored sign-in covers. `granted` is a list of scope URLs."""
    have = {str(s) for s in (granted or [])}
    return {name: all(_PREFIX + scope in have for scope in scopes) for name, scopes in GATE_SERVICES.items()}


def adopt_youtube(config=None) -> str:
    """Make the gate's grant the YouTube credential. Returns a short state word; never raises."""
    try:
        from api import pa_brief_youtube_auth as yt
        if config is None:
            from api.pa_brief_http import active_config
            config = active_config()
        with yt._lock(config) as root:
            token, _client, authority, fingerprint = yt._base(config)
            if yt.SCOPE not in yt._scopes(token):
                return "not_granted"
            creds = yt._credentials(token)
            account = yt._account(creds)
            channels = yt._channels(creds)
            if len(channels) != 1:
                return "channel_choice_needed"      # the existing YouTube connect flow handles this case
            if yt._base(config)[3] != fingerprint:
                return "changed_during_adoption"
            credentials = {key: token[key] for key in _CREDENTIAL_KEYS if key in token}
            credentials["scopes"] = yt._scopes(token)
            yt._save(root / "credential.json", {"schema": yt.SCHEMA, "profile": config.profile, "authority": authority,
                                                "account": account, "channel_id": channels[0]["id"],
                                                "credentials": credentials, "connected_at": time.time()})
        return "connected"
    except Exception as exc:
        logger.warning("YouTube adoption after Google reconnect did not complete (%s)", type(exc).__name__)
        return "not_connected"


def after_reconnect() -> dict:
    """Called once the gate has a fresh grant: bring every dependent service along."""
    result = {"youtube": adopt_youtube()}
    try:
        from api import pa_rolodex
        pa_rolodex.clear()
    except Exception:
        pass
    try:
        from api import biggy_pa_sources as sources
        result["services"] = coverage(sources._token_scopes())
    except Exception:
        result["services"] = {}
    return result
