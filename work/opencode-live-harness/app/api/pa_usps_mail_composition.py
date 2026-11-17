"""Supplied normalized mail_thread evidence -> passive brief. No mailbox client."""
from datetime import datetime
import json

from .pa_brief_preview import PassiveAdapter
from .pa_usps_digest import DigestInput, classify_digest, planner_read_projection


def classify_mail_thread(profile, thread, message_id, *, observed_at,
                         sender_qualified, digest_date=None):
    """Select one exact captured message. Sender qualification is caller evidence.

    Never infer a trusted sender from display text, fetch links/images or treat
    omitted messages as proof that mail or shipments are clear.
    """
    if not isinstance(thread, dict) or not isinstance(thread.get('messages'), list):
        raise ValueError('captured normalized mail_thread required')
    matches = [m for m in thread['messages'] if isinstance(m, dict) and m.get('id') == message_id]
    if len(matches) != 1:
        raise ValueError('one exact captured message required')
    message = matches[0]
    digest = classify_digest(DigestInput(profile, message_id, message.get('subject', ''),
        message.get('body', ''), message.get('date'), observed_at, sender_qualified,
        message.get('body_truncated', False), digest_date))
    if thread.get('omitted_earlier'):
        digest['gaps'] = sorted(set(digest['gaps']) | {'mail_thread_earlier_messages_omitted'})
        digest['complete'] = False
    return digest


def usps_mail_adapter(profile, digest, max_age_seconds=86400):
    """Mail source uses digest-issue age, explicitly never carrier-update age."""
    if digest.get('profile') != profile:
        raise ValueError('mail profile differs')
    frozen = json.dumps(planner_read_projection(digest), allow_nan=False)
    async def reader():
        value = json.loads(frozen)
        if not value['collection_success'] or not value['source_observed_at'] or not value['revision']:
            return {'state': 'unavailable'}
        observed = datetime.fromisoformat(value['source_observed_at'].replace('Z', '+00:00'))
        rows = [{'kind': row['type'], 'source_id': row['source_id'],
                 'text': row['text'] + ' Source time is digest issuance; carrier update time is unknown.'}
                for row in value['rows']]
        return {'state': 'verified', 'observation_kind': 'source', 'revision': value['revision'],
                'observed_at': observed, 'rows': rows,
                'coverage': {'complete': value['complete'],
                             'collection_success': value['collection_success'],
                             'source_timestamp_kind': value['source_timestamp_kind'],
                             'gaps': value['gaps']}}
    adapter = PassiveAdapter('mail', profile, 'usps-normalized-mail-v1', reader, max_age_seconds)
    adapter.validate(profile)
    return adapter
