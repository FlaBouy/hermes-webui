"""Physical-mail review inside the existing Email intake; offline OCR only.

Never follow HTML links or remote images. MIME CID images are read with the
same account-qualified Gmail client. All decisions are suggestions from covers.
"""
from __future__ import annotations
import base64
import copy
import hashlib
import io
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from email.utils import parseaddr
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

SENDER = 'uspsinformeddelivery@email.informeddelivery.usps.com'
DOMAIN = 'email.informeddelivery.usps.com'
ZONE = ZoneInfo('America/Chicago')
DEFAULTS = {'enabled': False, 'important_senders': [], 'ignore_senders': [],
            'quiet_start': 21, 'quiet_end': 8}
CATEGORIES = (
    ('government / VA', r'\b(department of veterans affairs|veterans benefits|social security administration|department of the treasury|internal revenue service|department of motor vehicles)\b'),
    ('bills / account notices', r'\b(amount due|payment due|account statement|billing statement|past due|account notice)\b'),
    ('insurance / medical', r'\b(explanation of benefits|policy renewal|medical billing|patient statement|coverage determination|claim determination)\b'),
    ('legal / tax', r'\b(tax document|tax statement|jury summons|court summons|legal notice|form 1099|form w-2|notice of assessment)\b'),
)
ADS = re.compile(r'\b(presorted standard|prsrt std|big\s+savings|customizable\s+coverage|limited time offer|current resident|free gold ownership|guide inside|mailin.? it|official usps podcast|no physical mail)\b', re.I)


def now(): return datetime.now(timezone.utc)
def iso(value): return value.astimezone(timezone.utc).isoformat()
def aware(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None: raise ValueError('Source offset required')
    return result

def key(value): return hashlib.sha256(value.encode()).hexdigest()

def initial():
    return {'config': copy.deepcopy(DEFAULTS), 'items': {}, 'digests': {}, 'status': 'Not configured', 'gaps': [], 'source_failures': {}}

def validate_config(config):
    if not isinstance(config, dict) or set(config) != set(DEFAULTS): raise ValueError('Exact USPS configuration required')
    if type(config['enabled']) is not bool: raise ValueError('Enabled must be boolean')
    for field in ('quiet_start', 'quiet_end'):
        if type(config[field]) is not int or not 0 <= config[field] <= 23: raise ValueError('Quiet hours must be 0–23')
    if config['quiet_start'] == config['quiet_end']: raise ValueError('Quiet hours must leave an active window')
    result = copy.deepcopy(config)
    for field in ('important_senders', 'ignore_senders'):
        values = config[field]
        if not isinstance(values, list) or len(values) > 50 or any(not isinstance(x, str) or not 2 <= len(x.strip()) <= 100 or any(ord(c) < 32 for c in x) for x in values): raise ValueError('Invalid sender list')
        result[field] = list(dict.fromkeys(x.strip() for x in values))
    if {x.casefold() for x in result['important_senders']} & {x.casefold() for x in result['ignore_senders']}: raise ValueError('Sender lists conflict')
    return result

def quiet(config, at):
    hour = at.astimezone(ZONE).hour
    start, end = config['quiet_start'], config['quiet_end']
    return start <= hour < end if start < end else hour >= start or hour < end


def decision(item, config):
    if item.get('correction') in ('relevant', 'junk'):
        return ('important' if item['correction'] == 'relevant' else 'junk', 'Owner marked this preview ' + item['correction'], 'owner')
    text = item.get('ocr_text', '')
    cues = item.get('sender_cue', '') + '\n' + '\n'.join(text.splitlines()[:5])
    def matches(field):
        return any(re.search(r'(?<!\w)' + re.escape(x) + r'(?!\w)', cues, re.I) for x in config[field])
    important, ignored = matches('important_senders'), matches('ignore_senders')
    if important and ignored: return ('review', 'Conflicting sender rules; review preview', 'low')
    if important: return ('important', 'Matches your important sender list; envelope contents unknown', 'medium')
    if ignored: return ('junk', 'Matches your ignore sender list', 'medium')
    category = next((name for name, pattern in CATEGORIES if re.search(pattern, text, re.I)), None)
    ad = ADS.search(text)
    if ad and category: return ('review', 'Advertising and correspondence cues conflict; review preview', 'low')
    if ad: return ('junk', 'Likely advertising or digital promotion from visible cover cues', 'medium')
    if category: return ('important', 'Possible ' + category + ' correspondence; contents and urgency unknown', 'medium')
    return ('review', item.get('preview_issue') or 'Sender or importance is unclear from this preview', 'low')


class Layout(HTMLParser):
    """Known USPS template IDs plus conservative legacy mailpiece IDs."""
    def __init__(self):
        super().__init__(); self.images = []; self.sender = ''; self.capture = None; self.count = None; self.text = []; self.date = None
    def handle_starttag(self, tag, attrs):
        a = dict(attrs); ident = a.get('id', '').lower()
        if ident in ('campaign-from-span-id', 'mailpiece-from-span-id'): self.capture = 'sender'; self.sender = ''
        if ident == 'total-mailpieces': self.capture = 'count'
        if tag == 'img' and ('representative-image' in ident or 'mailpiece' in ident and 'image' in ident or a.get('alt', '').lower() in ('mailpiece', 'mailpiece image', 'mail image')):
            self.images.append({'src': a.get('src', ''), 'sender_cue': self.sender[:120]})
    def handle_data(self, data):
        self.text.append(data)
        if self.capture == 'sender': self.sender += data
        if self.capture == 'count' and data.strip().isdigit(): self.count = min(int(data.strip()), 100)
    def handle_endtag(self, tag):
        if tag == 'span': self.capture = None


def headers(raw):
    result = {}
    for h in raw.get('payload', {}).get('headers', []):
        name = str(h.get('name', '')).lower(); value = str(h.get('value', ''))
        if name in ('from', 'subject', 'date') and name in result: raise ValueError('Ambiguous USPS headers')
        # Recipient Gmail's first Authentication-Results is authoritative; do
        # not accept a later sender-injected result if the first one fails.
        result.setdefault(name, value)
    return result


def authentic(h):
    auth = h.get('authentication-results', '')
    return (parseaddr(h.get('from', ''))[1].casefold() == SENDER and
            re.fullmatch(r'Your Daily Digest for [A-Za-z]{3}, \d{1,2}/\d{1,2} is ready to view', h.get('subject', '')) is not None and
            auth.lstrip().startswith('mx.google.com;') and
            re.search(r'\bdkim=pass\s+header\.i=@' + re.escape(DOMAIN) + r'(?:\s|;)', auth) is not None and
            re.search(r'\bdmarc=pass\b[^;]*\bheader\.from=usps\.com(?:\s|;|$)', auth) is not None)


def mime_parts(payload, depth=0):
    if depth > 10: raise ValueError('MIME depth limit')
    yield payload
    for child in payload.get('parts', []): yield from mime_parts(child, depth + 1)


def decode(data):
    if not isinstance(data, str) or len(data) > 3_000_000: raise ValueError('Preview size limit')
    return base64.b64decode(data + '=' * (-len(data) % 4), altchars=b'-_', validate=True)


def local_preview(blob):
    """Decode/re-encode pixels; installed Tesseract gets a temporary local PNG."""
    from PIL import Image
    if len(blob) > 2_000_000: raise ValueError('Preview size limit')
    with Image.open(io.BytesIO(blob)) as image:
        if image.format not in ('PNG', 'JPEG') or image.width * image.height > 8_000_000: raise ValueError('Unsupported preview')
        image.load(); raster = image.convert('RGB')
    text = ''; issue = ''
    executable = shutil.which('tesseract')
    if executable:
        try:
            with tempfile.TemporaryDirectory(prefix='usps-ocr-') as folder:
                path = folder + '/preview.png'; raster.save(path)
                run = subprocess.run([executable, path, 'stdout', '--psm', '11', 'tsv'], capture_output=True, timeout=12, check=True)
                words = []
                for line in run.stdout.decode('utf-8', 'replace').splitlines()[1:]:
                    cells = line.split('\t', 11)
                    if len(cells) == 12 and float(cells[10]) >= 55 and cells[11].strip(): words.append(cells[11])
                # Keep line groupings for sender-list matching.
                text = '\n'.join(' '.join(words[i:i+8]) for i in range(0, len(words), 8))[:6000]
        except (subprocess.SubprocessError, OSError, ValueError): issue = 'Local OCR failed; inspect preview'
    else: issue = 'Installed local OCR unavailable; inspect preview'
    if not text and not issue: issue = 'Preview is illegible or contains no confident text'
    raster.thumbnail((420, 280)); buf = io.BytesIO(); raster.save(buf, format='JPEG', quality=55)
    if buf.tell() > 20000:
        raster.thumbnail((280, 180)); buf = io.BytesIO(); raster.save(buf, format='JPEG', quality=40)
    return text, 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode(), issue


def extract(raw, source, service, account_id, at, guard, preview=local_preview):
    h = headers(raw)
    if not authentic(h): return None, ['USPS source authentication unavailable or failed']
    issued = datetime.fromtimestamp(int(raw['internalDate']) / 1000, timezone.utc)
    day = issued.astimezone(ZONE).date().isoformat()
    match = re.search(r', (\d{1,2})/(\d{1,2}) ', h['subject'])
    if (issued.astimezone(ZONE).month, issued.astimezone(ZONE).day) != tuple(map(int, match.groups())): return None, ['USPS digest date conflicts with received date']
    if (at - issued).total_seconds() < -300: return None, ['USPS digest timestamp is in the future']
    pieces = list(mime_parts(raw['payload']))
    html = []
    for part in pieces:
        if part.get('mimeType') == 'text/html' and not part.get('filename'):
            value = source._decode_part(part.get('body', {}).get('data'))
            if len(value) > 500_000: return None, ['USPS HTML exceeds parsing limit']
            html.append(value)
    layout = Layout(); layout.feed('\n'.join(html))
    cids = {}
    for part in pieces:
        values = [x.get('value', '').strip('<>') for x in part.get('headers', []) if x.get('name', '').lower() == 'content-id']
        if values:
            cid = values[0]
            if cid in cids: raise ValueError('Ambiguous preview CID')
            cids[cid] = part
    records = []; seen = set(); gaps = []
    for item in layout.images[:30]:
        src = item['src']
        if src in seen: continue
        seen.add(src); text = ''; thumb = ''; issue = ''; digest = key(src)
        if not src.startswith('cid:'): issue = 'Remote preview retained for review; remote images are not fetched'
        elif src[4:] not in cids: issue = 'MIME preview is missing'
        else:
            part = cids[src[4:]]; body = part.get('body', {})
            if part.get('mimeType') not in ('image/jpeg', 'image/png') or body.get('size', 0) > 2_000_000:
                issue = 'Unsupported or oversized preview'
            else:
                try:
                    data = body.get('data')
                    if not data:
                        guard(); attachment = service.users().messages().attachments().get(userId='me', messageId=raw['id'], id=body['attachmentId']).execute(num_retries=0); guard()
                        data = attachment.get('data')
                    blob = decode(data); digest = key(blob.hex()); text, thumb, issue = preview(blob)
                except (ValueError, KeyError, OSError): issue = 'Preview is missing or unreadable'
        ident = key(account_id + ':' + day + ':' + digest)
        records.append({'id': ident, 'message_id': raw['id'], 'source_date': iso(issued), 'digest_date': day,
                        'sender_cue': item['sender_cue'], 'ocr_text': text, 'preview': thumb,
                        'preview_issue': issue, 'observed_at': iso(at), 'source': 'USPS Informed Delivery'})
        if issue: gaps.append(issue)
    if len(layout.images) > 30: gaps.append('Preview limit reached; additional items require source review')
    missing = max(0, (layout.count or 0) - len(records))
    if missing or not records and layout.count != 0:
        gaps.append('Mailpiece count or previews could not be fully reconciled')
        for index in range(min(missing or 1, 30)):
            records.append({'id': key(account_id + ':' + day + ':missing:' + str(index)), 'message_id': raw['id'],
                            'source_date': iso(issued), 'digest_date': day, 'sender_cue': '', 'ocr_text': '', 'preview': '',
                            'preview_issue': 'Mailpiece preview missing; review source digest', 'observed_at': iso(at), 'source': 'USPS Informed Delivery'})
    return records, list(dict.fromkeys(gaps))


def scan(state, source, service, account_id, guard, save, at=None, preview=local_preview, account_email=''):
    at = at or now(); usps = state.setdefault('usps', initial())
    if not usps['config']['enabled']: return
    usps.update(last_checked=iso(at), status='Checking', error='', gaps=[])
    query = 'from:' + SENDER + ' subject:"Your Daily Digest" newer_than:7d -in:spam -in:trash -in:sent'
    args = {'userId': 'me', 'q': query, 'maxResults': 20}
    if usps.get('page'): args['pageToken'] = usps['page']
    guard(); listing = service.users().messages().list(**args).execute(num_retries=0); guard()
    failures = usps.setdefault('source_failures', {})
    for entry in listing.get('messages', []):
        ident = source._safe_id(entry.get('id'), 'message id')
        if ident in usps['digests']: continue
        try: raw = service.users().messages().get(userId='me', id=ident, format='full').execute(num_retries=0)
        except Exception as exc:
            if getattr(getattr(exc, 'resp', None), 'status', None) != 404: raise
            failures[ident] = 'Digest unavailable after listing'; save(state); continue
        guard()
        if raw.get('id') != ident: raise ValueError('USPS message identity mismatch')
        records, gaps = extract(raw, source, service, account_id, at, guard, preview)
        usps['gaps'].extend(gaps)
        if records is None:
            failures[ident] = '; '.join(gaps); continue  # failed source stays visible and retryable
        failures.pop(ident, None)
        for item in records:
            from urllib.parse import quote
            item['source_url'] = 'https://mail.google.com/mail/u/?authuser=' + quote(account_email, safe='') + '#all/' + raw['id'] if account_email else ''
            old = usps['items'].get(item['id'])
            if old:
                for field in ('correction', 'reviewed_at', 'alerted_at'): 
                    if field in old: item[field] = old[field]
            usps['items'][item['id']] = item
        usps['digests'][ident] = {'checked_at': iso(at), 'source_date': iso(datetime.fromtimestamp(int(raw['internalDate']) / 1000, timezone.utc)), 'gaps': gaps}; save(state)
    usps['page'] = listing.get('nextPageToken')
    # Bound private state, retaining ten days of account-bound dedup identities.
    usps['digests'] = {k: v for k, v in usps['digests'].items() if (at - aware(v['checked_at'])).days < 10}
    retained = [x for x in usps['items'].values() if (at - aware(x['source_date'])).days < 10]
    retained.sort(key=lambda x: (x['source_date'], x['id']), reverse=True)
    if len(retained) > 100: usps['gaps'].append('Review retention limit reached; open source digests for older mail')
    usps['items'] = {x['id']: x for x in retained[:100]}
    usps['source_failures'] = dict(list(failures.items())[-100:])
    usps['gaps'].extend(usps['source_failures'].values())
    for digest in usps['digests'].values(): usps['gaps'].extend(digest['gaps'])
    dates = [d['source_date'] for d in usps['digests'].values()]
    usps['latest_digest_at'] = max(dates) if dates else None
    usps['gaps'] = list(dict.fromkeys(usps['gaps']))[:20]
    usps.update(last_success=iso(at), status='Needs attention' if usps['gaps'] else 'Checking backlog' if usps.get('page') else 'Ready')
    release_alerts(usps, at); save(state)


def release_alerts(usps, at):
    if not usps['config']['enabled'] or quiet(usps['config'], at): return
    for item in usps['items'].values():
        verdict, _, _ = decision(item, usps['config'])
        age = (at - aware(item['source_date'])).total_seconds()
        if verdict == 'important' and 0 <= age <= 48 * 3600 and not item.get('alerted_at'): item['alerted_at'] = iso(at)


def public(usps, at=None):
    at = at or now(); result = {k: copy.deepcopy(v) for k, v in usps.items() if k not in ('items', 'digests', 'page', 'source_failures')}
    result.update(timezone='America/Chicago', quiet=quiet(usps['config'], at), items=[])
    last = usps.get('last_success')
    latest = usps.get('latest_digest_at')
    result['stale'] = bool(usps['config']['enabled'] and (not last or (at - aware(last)).total_seconds() > 26 * 3600 or not latest or (at - aware(latest)).total_seconds() > 48 * 3600))
    for item in sorted(usps['items'].values(), key=lambda x: (x['source_date'], x['id']), reverse=True):
        verdict, reason, confidence = decision(item, usps['config'])
        row = {k: v for k, v in item.items() if k != 'ocr_text'}
        row.update(classification=verdict, reason=reason, confidence=confidence,
                   stale=(at - aware(item['source_date'])).total_seconds() > 48 * 3600,
                   heads_up=bool(usps['config']['enabled'] and item.get('alerted_at') and verdict == 'important' and not quiet(usps['config'], at) and (at - aware(item['source_date'])).total_seconds() <= 48 * 3600))
        result['items'].append(row)
    result['heads_up_count'] = sum(x['heads_up'] for x in result['items'])
    return result


def brief_projection(usps, at=None):
    """Read-only important-mail rows; same saved decisions and quiet-hour gate.

    No image/OCR payload, new release marker, source fetch or notification send.
    Stable mailpiece IDs let the existing Brief deduplicate repeated refreshes.
    """
    at = at or now(); snapshot = public(usps, at)
    failures = bool(snapshot.get('error') or snapshot.get('gaps') or snapshot.get('status') == 'Needs attention')
    state = ('paused' if not snapshot['config']['enabled'] else 'unavailable' if failures else
             'stale' if snapshot['stale'] else 'quiet' if snapshot['quiet'] else 'ready')
    rows = []; seen = set()
    if state == 'ready':
        for item in snapshot['items']:
            if item['classification'] != 'important' or not item['heads_up'] or item['stale']: continue
            ident = item['id']
            if not re.fullmatch(r'[0-9a-f]{64}', ident) or ident in seen: continue
            age = (at - aware(item['source_date'])).total_seconds()
            if not 0 <= age <= 48 * 3600: continue
            seen.add(ident)
            cue = item.get('sender_cue', '').strip()
            cue = re.sub(r'[\x00-\x1f\x7f]', ' ', cue)[:120]
            text = 'Possibly important expected physical mail · USPS digest ' + item['digest_date'] + '. '
            if cue: text += 'Visible sender cue: ' + cue + '. '
            text += item['reason'] + '. Confidence: ' + item['confidence'] + '. '
            text += 'Digest issued ' + item['source_date'] + '; contents, urgency and arrival unconfirmed.'
            rows.append({'kind': 'inference', 'source_id': 'usps:mailpiece:' + ident,
                         'text': text, 'source_message_id': item['message_id'],
                         'source_issued_at': item['source_date'], 'source_url': item.get('source_url', ''),
                         'confidence': item['confidence'], 'expected_mail': True})
    return {'rows': rows, 'coverage': {'state': state, 'complete': state in ('ready', 'quiet'),
            'source_scope': 'authenticated_usps_preview_filter_only_not_all_physical_mail',
            'source_observed_at': snapshot.get('last_success'), 'latest_digest_at': snapshot.get('latest_digest_at'),
            'gaps': list(snapshot.get('gaps', [])), 'important_rows': len(rows),
            'quiet_hours': 'America/Chicago', 'mailbox_mutation': 'none'}}
