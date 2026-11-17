"""Fresh password verification for a single candidate, isolated integration only.

Uses existing configured verifier through an injected auth module; does not enroll
an owner or assume loopback/LAN trust identifies one. No passwords are retained.
"""
import time
import threading
from .approval_store import Denied


class FreshOwnerApproval:
    def __init__(self, gateway, *, owner_binding, clock=time.time):
        # Mapping comes from trusted deployment enrollment, never a request body.
        if owner_binding != {'owner': gateway.owner, 'profile': gateway.profile, 'method': 'password'}:
            raise Denied('Explicit owner enrollment is required')
        self.gateway = gateway
        self.clock = clock
        self.attempt_lock = threading.Lock()

    def approve(self, candidate_id, preview_hash, cookie, csrf, origin, *, password, reviewed=False):
        g = self.gateway
        # Validate source, cookie, CSRF and review before invoking a verifier.
        actor, session = g.identity(cookie, csrf=csrf, origin=origin, write=True)
        if reviewed is not True:
            raise Denied('Explicit preview review required')
        body = g.store.preview(candidate_id)
        g.verify_live_source(body)
        if body['state'] != 'STAGED' or body['binding'] != preview_hash:
            raise Denied('Candidate does not match this review')
        info = g.auth.get_session_info(cookie)
        if not info or info.get('auth_type') != 'password':
            raise Denied('Explicit password session required; local trust is insufficient')
        if not isinstance(password, str) or not 1 <= len(password) <= 1024:
            raise Denied('Fresh owner verification required')
        # Existing verifier limiter keys are a trusted fixed owner scope, not an
        # attacker-supplied address or newly minted session that resets the budget.
        rate_key = 'security-gate-owner:' + actor
        with self.attempt_lock:
            if not g.auth._check_login_rate(rate_key):
                raise Denied('Fresh owner verification temporarily limited')
            # Reserve before expensive verification: parallel requests cannot all
            # pass a check-then-record gap. Success also consumes a rate slot.
            g.auth._record_login_attempt(rate_key)
        started = self.clock()
        try:
            verified = g.auth.verify_password(password)
        except Exception:
            raise Denied('Fresh owner verification unavailable') from None
        finally:
            password = None
        ended = self.clock()
        if verified is not True:
            raise Denied('Fresh owner verification refused')
        if ended < started or ended - started > 10:
            raise Denied('Fresh owner verification expired')
        # Do not clear failure counts after success: approval cannot erase a
        # concurrent attack's rate history. Recheck session/source after verifier.
        g.approve(candidate_id, preview_hash, cookie, csrf, origin, reviewed=True, ttl=60)
