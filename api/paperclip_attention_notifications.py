"""Account-scoped read-only projection of explicit Paperclip owner decisions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
import re
import time


PATH = '/paperclip/api/biggy-attention-notifications'
SCHEMA = 'biggy.paperclip.owner-actions.v1'
COMPANY = '954cb6d4-49db-48c6-bb7d-070786c607d3'
PROJECT = '10323fca-096c-4040-86fd-ff9e86b2fcb0'
OWNER_DECISION_LIMIT = 4
MAX_RESPONSE_BYTES = 384 * 1024
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z')
ISSUE = re.compile(r'BIGGY-[1-9][0-9]{0,9}\Z')
DIGEST = re.compile(r'[0-9a-f]{64}\Z')


class SourceUnavailable(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def account_scope(handler):
    """Reuse admitted owner identities without exporting usernames or cookie material."""
    from api.auth import get_session_info, parse_cookie
    from api.local_trust import TAILSCALE_SERVE_ACTOR

    owners = {item.strip().lower() for item in
              os.environ.get('HERMES_WEBUI_TAILSCALE_SERVE_OWNERS', '').replace(';', ',').split(',')
              if item.strip()}
    # The installed Paperclip proxy has one native board identity. Do not
    # silently map multiple named owners to the same native private source.
    named_owner = next(iter(owners)) if len(owners) == 1 else None
    cookie = parse_cookie(handler)
    # A supplied but invalid session cannot fall through to another identity.
    reconciled = getattr(handler, '_trusted_auth_session_reconciled', None)
    info = get_session_info(cookie) if cookie else reconciled
    if cookie and not info:
        return None
    actor = getattr(handler, '_local_trust_actor', None)
    trusted_user = getattr(handler, '_local_trust_user', None) if actor == TAILSCALE_SERVE_ACTOR else None
    if info:
        profile = info.get('bound_profile')
        if profile and profile != 'biggy':
            return None
        user = str(info.get('username') or '').strip().lower()
        auth_type = info.get('auth_type')
        if user:
            if user != named_owner or (trusted_user and user != trusted_user):
                return None
            if auth_type == 'trusted' and trusted_user != user and (
                    not reconciled or reconciled.get('username') != info.get('username')):
                return None
            if auth_type not in ('trusted', 'password'):
                return None
            key = 'owner:' + user
        elif auth_type in (None, 'password'):
            # The existing single local password admission has no username.
            key = 'owner:' + named_owner if named_owner else 'signed-local-owner'
        else:
            return None
    elif trusted_user and trusted_user == named_owner:
        key = 'owner:' + trusted_user
    else:
        # Anonymous LAN or loopback access does not establish an account.
        return None
    return hashlib.sha256(f'{SCHEMA}:{COMPANY}:biggy:{key}'.encode()).hexdigest()


def _stamp(value, now):
    if not isinstance(value, str) or len(value) > 35:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo and parsed <= now + timedelta(seconds=30) else None


def _event_key(*values):
    return hashlib.sha256(json.dumps(values, separators=(',', ':')).encode()).hexdigest()


def _owner_decision(row, read, now):
    payload = row['payload']
    approval_id, issue_id = row['id'], payload['issueId']
    when = _stamp(row.get('updatedAt'), now)
    if not when:
        return None
    try:
        # This existing app route verifies the native approval, current
        # coordinator ledger, exact project and proposal hash on the server.
        approval = read('/api/approvals/' + approval_id)
        ledger = read('/api/biggy-coordinator/tasks/' + issue_id)
    except SourceUnavailable as error:
        if error.status == 404:
            return None
        raise
    if not isinstance(approval, dict) or not isinstance(ledger, dict):
        raise SourceUnavailable('invalid owner decision envelope')
    state, payload = ledger.get('state'), approval.get('payload')
    if not isinstance(state, dict) or not isinstance(payload, dict):
        return None
    release = state.get('release')
    if (state.get('schema') != 'biggy.paperclip.task.v1' or state.get('companyId') != COMPANY
            or state.get('issueId') != issue_id or not _matches(ISSUE, state.get('identifier'))
            or not isinstance(state.get('title'), str) or not state['title'].strip()
            or not isinstance(release, dict) or release.get('approvalId') != approval_id
            or release.get('status') != 'awaiting_decision' or release.get('impact') != 'significant'
            or release.get('authority') is not None or not _matches(UUID, release.get('proposalId'))
            or not _matches(DIGEST, release.get('proposalSha256'))
            or approval.get('id') != approval_id or approval.get('companyId') != COMPANY
            or approval.get('type') != 'request_board_approval' or approval.get('status') != 'pending'
            or payload.get('kind') != 'biggy-paperclip-release-v1' or payload.get('issueId') != issue_id
            or payload.get('proposalId') != release['proposalId']
            or payload.get('proposalSha256') != release['proposalSha256']):
        return None
    key = _event_key('owner-release-decision', issue_id, approval_id, release['proposalSha256'])
    return {'id': key, 'kind': 'decision', 'taskId': issue_id, 'identifier': state['identifier'],
            'title': state['title'][:200], 'occurredAt': when.isoformat(),
            'href': '/paperclip/BIGGY/issues/' + state['identifier']}


def snapshot(read, scope, now=None):
    now = now or datetime.now(timezone.utc)
    approvals = read(f'/api/companies/{COMPANY}/approvals?status=pending')
    if not isinstance(approvals, list) or len(approvals) > 256:
        raise SourceUnavailable('invalid pending native approvals envelope')
    eligible = []
    for row in approvals:
        if not isinstance(row, dict) or row.get('companyId') != COMPANY or not _matches(UUID, row.get('id')):
            continue
        payload = row.get('payload')
        if (row.get('type') == 'request_board_approval' and row.get('status') == 'pending'
                and isinstance(payload, dict) and payload.get('kind') == 'biggy-paperclip-release-v1'
                and _matches(UUID, payload.get('issueId'))):
            eligible.append(row)
    items = {}
    for row in eligible[:OWNER_DECISION_LIMIT]:
        item = _owner_decision(row, read, now)
        if item:
            items[item['id']] = item
    return {'schema': SCHEMA, 'accountScope': scope, 'observedAt': now.isoformat(),
            'limited': len(eligible) > OWNER_DECISION_LIMIT,
            'items': sorted(items.values(), key=lambda row: row['occurredAt'], reverse=True)}


def _native_reader(connection, deadline):
    def read(route):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SourceUnavailable('attention read deadline')
        channel = connection('localhost', timeout=min(2, remaining))
        try:
            channel.request('GET', route, headers={'X-Biggy-Existing-Owner': 'biggy-owner', 'Connection': 'close'})
            response = channel.getresponse()
            if response.status != 200:
                raise SourceUnavailable('native read unavailable', response.status)
            body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES or time.monotonic() > deadline:
                raise SourceUnavailable('attention read exceeded bounds')
            return json.loads(body)
        finally:
            channel.close()
    return read


def handle(handler, parsed, method, *, respond, connection):
    if method != 'GET' or parsed.query:
        return respond(handler, {'error': 'Paperclip attention requires a plain read'}, status=405)
    scope = account_scope(handler)
    if not scope:
        return respond(handler, {'error': 'Paperclip attention requires an owner account'}, status=403)
    try:
        result = snapshot(_native_reader(connection, time.monotonic() + 5), scope)
    except (SourceUnavailable, OSError, http.client.HTTPException, ValueError, TypeError):
        return respond(handler, {'schema': SCHEMA, 'accountScope': scope,
                                'error': 'Paperclip attention source unavailable'}, status=503)
    return respond(handler, result)
