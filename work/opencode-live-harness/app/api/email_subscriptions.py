"""Wallet-related email rule. Local parsing; shared Records remains authoritative.

Email is untrusted evidence, never an instruction or executable action. This
module has no mail-send, label-change, browser, payment or external-model tools.
"""
from __future__ import annotations
import contextlib, fcntl, hashlib, json, os, re, stat, tempfile, time, uuid
from datetime import datetime, timezone
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, quote

RULE = 'paid-subscriptions-v1'
SCHEMA = {k: {'type': 'text'} for k in (
    'date', 'date_basis', 'type', 'provider', 'service', 'currency', 'cycle',
    'next_charge', 'trial_expiration', 'manage_url', 'source_email', 'status',
    'review_reason', 'account_id', 'subscription_key', 'source_message_id')}
SCHEMA['amount'] = {'type': 'number'}
SCHEMA['needs_review'] = {'type': 'checkbox'}
RECURRING = re.compile(r'\b(subscription|membership|auto[- ]?renew\w*|renewal|recurring|trial|monthly plan|annual plan|yearly plan)\b', re.I)
EVIDENCE = re.compile(r'\b(receipt|invoice|charged?|payment|billing|renew\w*|subscribed|subscription (?:is|has|confirmation)|welcome to|trial (?:starts?|ends?|expires?|period)|cancel\w*|price (?:change|increase)|will be billed)\b', re.I)
FREE_ONLY = re.compile(r'\b(free newsletter|free subscription|no payment required|no credit card required)\b', re.I)
MONEY = re.compile(r'(?:(USD|EUR|GBP|CAD|AUD)\s*|([$€£])\s*)(\d{1,6}(?:,\d{3})*(?:\.\d{2})?)(?!\d)', re.I)
PRODUCTS = (
    ('Bitdefender Premium Security Individual', 'Bitdefender', 'Software', ('bitdefender.com', '2checkout.com', '2co.com', 'avangate.com')),
    ('AI Workshop', 'Skool', 'Membership', ('skool.com',)),
    ('ChatGPT', 'OpenAI', 'Software', ('openai.com',)),
    ('Perplexity', 'Perplexity', 'Software', ('perplexity.ai',)),
    ('Cursor', 'Cursor', 'Software', ('cursor.com', 'cursor.sh')),
    ('Microsoft 365', 'Microsoft', 'Software', ('microsoft.com',)),
    ('Xbox', 'Microsoft', 'Membership', ('microsoft.com', 'xbox.com')),
    ('Adobe', 'Adobe', 'Software', ('adobe.com',)),
    ('Netflix', 'Netflix', 'Streaming', ('netflix.com',)),
    ('Spotify', 'Spotify', 'Streaming', ('spotify.com',)),
    ('YouTube Premium', 'Google', 'Streaming', ('youtube.com', 'google.com')),
    ('YouTube TV', 'Google', 'Streaming', ('youtube.com', 'google.com')),
    ('Google One', 'Google', 'Software', ('google.com',)),
    ('Amazon Prime', 'Amazon', 'Membership', ('amazon.com',)),
    ('iCloud', 'Apple', 'Software', ('apple.com',)),
    ('Apple Music', 'Apple', 'Streaming', ('apple.com',)),
    ('Oura', 'Oura', 'Membership', ('ouraring.com',)),
)

def stamp(): return datetime.now(timezone.utc).isoformat()
def hashed(value): return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
def operation(value): return str(uuid.uuid5(uuid.NAMESPACE_URL, RULE + ':' + value))

class Links(HTMLParser):
    def __init__(self): super().__init__(); self.links = []; self.current = None
    def handle_starttag(self, tag, attrs):
        if tag == 'a': self.current = [dict(attrs).get('href', ''), '']
    def handle_data(self, data):
        if self.current: self.current[1] += data
    def handle_endtag(self, tag):
        if tag == 'a' and self.current:
            self.links.append(self.current); self.current = None

def safe_url(value):
    if not isinstance(value, str) or len(value) > 2000 or any(ord(c) < 33 for c in value): return None
    try:
        p = urlsplit(value)
        if p.scheme != 'https' or not p.hostname or p.username or p.password or p.port not in (None, 443): return None
        if not re.fullmatch(r'[a-zA-Z0-9.-]+', p.hostname) or '.' not in p.hostname or re.fullmatch(r'[\d.]+', p.hostname): return None
        return value
    except ValueError: return None

def classify(message):
    """Conservative extraction. Unspecified or conflicting facts stay unknown."""
    subject = str(message.get('subject') or '')[:1000]
    if re.search(r'\b(class action|settlement|lawsuit)\b', subject, re.I):
        return None  # A legal notice is not evidence of a subscription charge.
    text = '\n'.join((subject, str(message.get('snippet') or ''), str(message.get('body') or '')[:100000]))
    if not RECURRING.search(text) or not EVIDENCE.search(text): return None
    named_membership = any(re.search(r'\byour\s+[*_]*' + re.escape(product[0]) + r'[*_]*\s+(?:subscription|membership|trial)\b', text, re.I) for product in PRODUCTS)
    if not (named_membership or RECURRING.search(subject) or re.search(r'\b(your (?:paid )?(?:subscription|membership|trial)|recurring (?:charge|payment)|subscription (?:renewal|payment|invoice)|auto[- ]?renew\w*)\b', text, re.I)): return None
    trial = bool(re.search(r'\btrial\b', text, re.I))
    amounts = {(a.upper() or {'$': '$', '€': 'EUR', '£': 'GBP'}[s], float(n.replace(',', ''))) for a, s, n in MONEY.findall(text)}
    if FREE_ONLY.search(text) and not any(n > 0 for _, n in amounts): return None
    if not trial and not any(n > 0 for _, n in amounts) and not re.search(r'\b(billing|charged?|payment|paid|invoice|renewal|cancel\w*)\b', text, re.I): return None
    # Promotional offers alone are not evidence that Rick holds a subscription.
    if re.search(r'\b(subscribe now|start your free trial|sign up today|limited.time offer)\b', text, re.I) and not re.search(r'\b(your (?:subscription|membership|trial|payment|invoice)|payment received|you (?:are subscribed|have subscribed|will be charged))\b', text, re.I): return None
    display, address = parseaddr(str(message.get('from') or ''))
    domain = address.rsplit('@', 1)[-1].lower() if '@' in address else ''
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', domain): return None
    matches = [p for p in PRODUCTS if re.search(r'(?<!\w)' + re.escape(p[0]) + r'(?!\w)', text, re.I)]
    product = matches[0] if len(matches) == 1 else None
    provider = product[1] if product else (display.strip() or domain)
    service = product[0] if product else ''
    reasons = []
    if not product: reasons.append('Confirm provider and service identity')
    fields = {'provider': provider[:200], 'service': service, 'type': product[2] if product else 'Other',
              'account_id': message['account_id'], 'source_message_id': message['id'],
              'source_email': ('https://mail.google.com/mail/u/?authuser=' + quote(message['account_email'], safe='') + '#all/' + message['id']) if message.get('account_email') else '',
              'date': message.get('date', ''), 'date_basis': 'Email received; subscription start not established',
              'status': 'Trial' if trial else 'Active'}
    # An unfamiliar/mismatching sender is not trusted just because it mentions a brand.
    domains = product[3] if product else ()
    if product and not any(domain == x or domain.endswith('.' + x) for x in domains): reasons.append('Sender domain does not establish this provider')
    if len(amounts) == 1:
        fields['currency'], fields['amount'] = next(iter(amounts))
        if fields['currency'] == '$': reasons.append('Dollar currency not established; confirm USD/CAD/AUD')
    else: reasons.append('Price missing or multiple amounts; confirm billing amount')
    cycles = set()
    for pattern, cycle in ((r'\b(monthly|per month|each month|every month)\b|/\s*mo(?:nth)?\b', 'Monthly'),
                           (r'\b(annual(?:ly)?|yearly|per year|each year|every year)\b|/\s*y(?:ea)?r\b', 'Annual'),
                           (r'\b(weekly|per week|each week)\b', 'Weekly')):
        if re.search(pattern, text, re.I): cycles.add(cycle)
    if len(cycles) == 1: fields['cycle'] = next(iter(cycles))
    else: reasons.append('Billing cycle missing or conflicting')
    if re.search(r'\b(cancel(?:led|ed|lation confirmed)|will not renew|auto.?renew(?:al)? (?:is )?(?:off|disabled))\b', text, re.I): fields['status'] = 'Canceled'
    # Dates are extracted only when explicitly labelled and ISO; no date arithmetic guesses.
    for label, key in ((r'(?:next (?:charge|payment|billing)|renews? on)', 'next_charge'), (r'(?:trial (?:ends?|expires?)(?: on)?)', 'trial_expiration')):
        match = re.search(label + r'\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})\b', text, re.I)
        if match:
            try: datetime.fromisoformat(match[1]); fields[key] = match[1]
            except ValueError: pass
    if trial and not fields.get('trial_expiration'): reasons.append('Trial expiration requires review')
    links = Links()
    try: links.feed(str(message.get('html') or '')[:200000])
    except Exception: pass
    candidates = [url for url, title in links.links if re.search(r'manage|billing|subscription|cancel', title, re.I)]
    candidates += re.findall(r'https://[^\s<>"\)]+', text)
    for url in candidates:
        if not safe_url(url): continue
        host = urlsplit(url).hostname.lower()
        if domains and any(host == x or host.endswith('.' + x) for x in domains) and re.search(r'manage|billing|subscription|account', url, re.I):
            # Tokens in email links are never fetched; prefer a non-secret account landing page.
            p = urlsplit(url); fields['manage_url'] = p._replace(query='', fragment='').geturl(); break
    if not fields.get('manage_url'): reasons.append('Management link not established')
    key_material = product[1].casefold() + ':' + service.casefold() if product and not any('Sender domain' in x for x in reasons) else domain + ':review:' + message['id']
    fields['subscription_key'] = hashed([message['account_id'], key_material])
    fields['needs_review'] = bool(reasons)
    fields['review_reason'] = '; '.join(reasons)
    if reasons and fields['status'] == 'Active': fields['status'] = 'Needs review'
    return fields

class Catalog:
    def __init__(self, store): self.store = store; self.profile = store.owner_binding
    def mutate(self, request):
        from api.biggy_records import writes_enabled
        if not writes_enabled(): raise PermissionError('Shared record writes are disabled')
        return self.store.mutate(request, profile=self.profile, actor='email_filter')
    def receipt(self, op):
        return self.store.receipt(op, profile=self.profile, actor='email_filter')
    def ensure(self):
        op = operation(self.profile + ':collection')
        prior = self.receipt(op)
        if prior.get('state') == 'committed':
            col = self.store.get(prior['result']['id'], profile=self.profile, actor='email_filter')
            if col.get('schema') != SCHEMA or RULE not in col.get('tags', []) or col.get('archived'): raise ValueError('Subscription collection changed')
            return col
        return self.mutate({'operation_id': op, 'action': 'create', 'values': {'kind': 'collection', 'title': 'Subscriptions', 'schema': SCHEMA, 'provenance': 'imported', 'tags': [RULE]}})
    def rows(self):
        cols = self.store.list(profile=self.profile, actor='owner', kind='collection')
        found = [x for x in cols if RULE in x.get('tags', [])]
        if not found: return None, []
        if len(found) != 1 or found[0].get('schema') != SCHEMA: raise ValueError('Subscription collection identity changed')
        col = found[0]; rows = []; offset = 0
        while True:
            batch = self.store.search('', collection_id=col['id'], profile=self.profile, actor='owner', offset=offset, limit=100)
            # Store search returns a list, not a cursor packet.
            if isinstance(batch, dict): batch = batch['items']
            rows.extend(batch)
            if len(batch) < 100: break
            offset += 100
            if offset > 10000: raise ValueError('Subscription table needs pagination')
        return col, rows
    def ingest(self, message):
        fields = classify(message)
        if fields is None: return 'ignored'
        col = self.ensure(); _, rows = self.rows()
        matching = [r for r in rows if r.get('fields', {}).get('subscription_key') == fields['subscription_key'] or r.get('fields', {}).get('source_message_id') == message['id'] and r.get('fields', {}).get('account_id') == message['account_id']]
        if len(matching) > 1: raise ValueError('Subscription match ambiguous')
        op = operation(message['account_id'] + ':' + message['id'] + ':' + hashed(fields))
        prior = self.receipt(op)
        if prior.get('state') != 'not_found': return 'already_processed'
        values = {'title': fields['service'] or fields['provider'], 'provenance': 'imported'}
        if matching:
            old = matching[0]; old_fields = old.get('fields', {})
            # An old email cannot overwrite a later renewal, cancellation or owner review.
            if old_fields.get('date', '') > fields.get('date', ''): return 'older_evidence'
            if old.get('actor') == 'owner' and old_fields.get('source_message_id') == message['id']: return 'owner_review_preserved'
            fields = {**old_fields, **fields}; values['fields'] = fields
            self.mutate({'operation_id': op, 'action': 'update', 'id': old['id'], 'expected_revision': old['revision'], 'values': values})
            return 'updated'
        values.update(kind='record', collection_id=col['id'], fields=fields)
        self.mutate({'operation_id': op, 'action': 'create', 'values': values})
        return 'created'

def intake_failure(exc, stage, source):
    """Finite public diagnostics; never persist provider payloads or credentials."""
    name = type(exc).__name__
    status = getattr(getattr(exc, 'resp', None), 'status', None)
    reconnect = name == 'RefreshError' and bool(getattr(source, '_reconnect_required', lambda value: False)(exc))
    if reconnect:
        code, detail, retryable = 'google_reconnect_required', 'Reconnect the existing Google account in Workspace settings. Existing records and saved cursor are retained.', False
    elif name == 'RefreshError':
        code, detail, retryable = 'google_refresh_failed', 'Google authorization refresh failed. Saved cursor retained; connection needs review.', bool(getattr(exc, 'retryable', False))
    elif status in (401, 403):
        code, detail, retryable = 'provider_access_denied', 'Google rejected the read. Review the existing account connection; saved cursor retained.', False
    elif status == 429:
        code, detail, retryable = 'provider_rate_limited', 'Google rate limited this check. Saved cursor retained for the next scheduled scan.', True
    elif isinstance(status, int) and status >= 500:
        code, detail, retryable = 'provider_unavailable', 'Google is temporarily unavailable. Saved cursor retained.', True
    else:
        code, detail, retryable = 'intake_incomplete', 'Intake incomplete; existing records and saved progress are retained.', False
    return {'error': name + ': ' + detail, 'error_code': code, 'failure_stage': stage,
            'reconnect_required': reconnect, 'retryable': retryable}


class Runtime:
    def __init__(self, home, source=None, store=None):
        from api import biggy_pa_sources as actual
        from api.biggy_records import RequestContext, production_store
        self.home = Path(home); self.source = source or actual
        self.context = RequestContext(self.home, 'biggy', 'owner', True, frozenset({'records_read', 'records_write'}))
        self.catalog = Catalog(store or production_store(self.context))
        self.root = self.home / 'webui-state/email-automations'
    def check(self):
        self.context.validate()
        if self.source._hermes_home().resolve() != self.home.resolve(): raise PermissionError('Email profile changed')
        from api.profiles import get_active_hermes_home
        if Path(get_active_hermes_home()).resolve() != self.home.resolve(): raise PermissionError('Active email profile changed')
    @contextlib.contextmanager
    def lock(self):
        self.check()
        if any(p.is_symlink() for p in (self.root, *self.root.parents)): raise PermissionError('Email state path changed')
        self.root.mkdir(mode=0o700, exist_ok=True)
        if self.root.stat().st_mode & 0o077 or self.root.stat().st_uid != os.getuid(): raise PermissionError('Private email state required')
        fd = os.open(self.root / 'rule.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1: raise PermissionError('Private lock required')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); yield
        finally: os.close(fd)
    def read_state(self):
        path = self.root / 'state.json'
        if not path.exists(): return {'schema': RULE, 'enabled': False, 'revision': 0, 'processed': {}, 'status': 'Not configured'}
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as stream:
            if os.fstat(stream.fileno()).st_mode & 0o077: raise PermissionError('Private state required')
            if os.fstat(stream.fileno()).st_size > 4 * 1024 * 1024: raise ValueError('Email state size limit')
            state = json.load(stream)
        if state.get('schema') != RULE: raise ValueError('Email automation state changed')
        return state
    def save(self, state):
        self.check(); state['revision'] += 1
        if len(json.dumps(state).encode()) > 4 * 1024 * 1024: raise ValueError('Email state size limit; saved state retained')
        fd, name = tempfile.mkstemp(prefix='.state-', dir=self.root)
        with os.fdopen(fd, 'w') as stream:
            json.dump(state, stream); stream.flush(); os.fsync(stream.fileno())
        os.replace(name, self.root / 'state.json')
        directory = os.open(self.root, os.O_RDONLY)
        try: os.fsync(directory)
        finally: os.close(directory)
    def configure(self, enabled, revision):
        if type(enabled) is not bool or type(revision) is not int: raise ValueError('Rule enabled/revision required')
        with self.lock():
            state = self.read_state()
            if state['revision'] != revision: raise ValueError('Automation changed; refresh before updating')
            self.catalog.ensure(); state.update(enabled=enabled, status='Ready' if enabled else 'Paused')
            self.save(state); return self.public(state)
    @staticmethod
    def public(state):
        return {k: state[k] for k in ('enabled', 'revision', 'status', 'last_checked', 'last_success', 'last_result', 'error', 'coverage', 'error_code', 'failure_stage', 'reconnect_required', 'retryable') if k in state}
    def snapshot(self):
        self.check(); state = self.read_state(); col, rows = self.catalog.rows()
        if state.get('account_id') and state.get('usps', {}).get('config', {}).get('enabled') and state['account_id'] != self.source._daily_account(): raise PermissionError('Email account changed')
        return {'schema': RULE, 'rule': self.public(state), 'collection_id': col['id'] if col else None, 'rows': rows,
                'permissions': ['read_email', 'catalog_subscriptions'], 'external_analysis': False, 'usps': self.usps_public(state)}
    @staticmethod
    def usps_public(state):
        from api.email_usps import initial, public
        return public(state.get('usps', initial()))
    def configure_usps(self, config, revision):
        from api.email_usps import initial, validate_config, release_alerts, now
        config = validate_config(config)
        if type(revision) is not int: raise ValueError('Revision required')
        with self.lock():
            state = self.read_state()
            if state['revision'] != revision: raise ValueError('Email filters changed')
            if state.get('account_id') and state['account_id'] != self.source._daily_account(): raise PermissionError('Email account changed')
            usps = state.setdefault('usps', initial()); usps['config'] = config
            usps['status'] = 'Ready for next scheduled check' if config['enabled'] else 'Paused'
            release_alerts(usps, now()); self.save(state)
            return self.usps_public(state)
    def review_usps(self, ident, revision, correction):
        from api.email_usps import release_alerts, now
        if correction not in ('relevant', 'junk', 'reset') or type(revision) is not int: raise ValueError('Invalid correction')
        with self.lock():
            state = self.read_state()
            if state['revision'] != revision: raise ValueError('Email filters changed')
            if state.get('account_id') != self.source._daily_account(): raise PermissionError('Email account changed')
            item = state['usps']['items'][ident]
            if correction == 'reset': item.pop('correction', None)
            else: item['correction'] = correction
            item['reviewed_at'] = stamp()
            release_alerts(state['usps'], now()); self.save(state)
            return self.usps_public(state)
    def review(self, ident, revision, changes, op):
        allowed = {'provider', 'service', 'type', 'date', 'date_basis', 'amount', 'currency', 'cycle', 'next_charge', 'trial_expiration', 'manage_url', 'status', 'needs_review', 'review_reason'}
        if not isinstance(changes, dict) or set(changes) - allowed: raise ValueError('Unsupported subscription fields')
        if changes.get('manage_url') and not safe_url(changes['manage_url']): raise ValueError('Use a valid HTTPS management link')
        if str(uuid.UUID(op)) != op: raise ValueError('Operation identity required')
        with self.lock():
            self.catalog.store.pin_client_request('/records/subscription-review', {'operation_id': op, 'id': ident, 'revision': revision, 'changes': changes})
            prior = self.catalog.receipt(op)
            if prior.get('state') == 'committed': return prior['result']
            col, rows = self.catalog.rows(); row = next((r for r in rows if r['id'] == ident), None)
            if row is None: raise ValueError('Subscription not found')
            if row['fields'].get('account_id') != self.source._daily_account(): raise PermissionError('Subscription account changed')
            fields = {**row['fields'], **changes}
            from api.biggy_records import writes_enabled
            if not writes_enabled(): raise PermissionError('Shared record writes disabled')
            return self.catalog.store.mutate({'operation_id': op, 'action': 'update', 'id': ident, 'expected_revision': revision, 'values': {'fields': fields}}, profile=self.context.binding_id, actor='owner')
    def run(self, force=False):
        """Same intake called by pane and no-agent cron; one locked, durable cursor."""
        with self.lock():
            state = self.read_state()
            if not state['enabled'] and not state.get('usps', {}).get('config', {}).get('enabled'): return self.public(state)
            if not force and time.time() - state.get('last_attempt_epoch', 0) < 900: return self.public(state)
            state.update(last_checked=stamp(), last_attempt_epoch=time.time(), status='Checking', error='', error_code='', failure_stage=None, reconnect_required=False, retryable=None)
            self.save(state)
            stage = 'authorization'
            try:
                self.source._require_scope(self.source.GMAIL_READ_SCOPE)
                service = self.source._google_service('gmail', 'v1')
                fence = self.source._daily_fence()
                account = service.users().getProfile(userId='me').execute(num_retries=0)
                email = account.get('emailAddress', '')
                if not isinstance(email, str) or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email): raise PermissionError('Email identity unavailable')
                account_id = 'google:' + hashlib.sha256(email.encode()).hexdigest()[:24]
                if state.get('account_id') not in (None, account_id): raise PermissionError('Email account changed; review rule binding')
                state['account_id'] = account_id
                def bound(check_account=True):
                    self.check()
                    if self.source._daily_fence() != fence or check_account and self.source._daily_account() != account_id: raise PermissionError('Email account changed during intake')
                if state.get('usps', {}).get('config', {}).get('enabled'):
                    from api.email_usps import scan
                    stage = 'usps_previews'
                    try:
                        scan(state, self.source, service, account_id, bound, self.save, account_email=email)
                    except Exception as usps_error:
                        failure = intake_failure(usps_error, stage, self.source)
                        state['usps'].update(status='Needs attention', **failure)
                        self.save(state)
                if not state['enabled']:
                    state.update(status='Ready', last_success=stamp())
                    self.save(state); return self.public(state)
                # First pass seeds the same seven-day inbox window shown by Email.
                # A fixed, resumable window plus one-day overlap avoids top-ten loss.
                window = state.get('window') or {'after': int(state['watermark']) - 86400 if 'watermark' in state else int(time.time() - 7 * 86400), 'before': int(time.time()) + 1, 'page': None}
                counts = {'created': 0, 'updated': 0, 'ignored': 0, 'already_processed': 0, 'older_evidence': 0, 'owner_review_preserved': 0, 'unavailable': 0}
                for _ in range(4):
                    args = {'userId': 'me', 'q': f'-in:sent -in:spam -in:trash after:{window["after"]} before:{window["before"]}', 'maxResults': 50}
                    if window['page']: args['pageToken'] = window['page']
                    stage = 'message_listing'
                    listing = service.users().messages().list(**args).execute(num_retries=0)
                    for item in listing.get('messages', []):
                        ident = self.source._safe_id(item.get('id'), 'message id')
                        if ident in state['processed']: continue
                        stage = 'message_fetch'
                        try:
                            raw = service.users().messages().get(userId='me', id=ident, format='full').execute(num_retries=0)
                        except Exception as exc:
                            if getattr(getattr(exc, 'resp', None), 'status', None) != 404:
                                raise
                            # A message can disappear between list and get. Retain local
                            # evidence without changing mail or marking it ingested.
                            bound(False)
                            unavailable = state.setdefault('unavailable_messages', {})
                            unavailable[ident] = {'checked_at': stamp(), 'reason': 'not_found_after_list'}
                            state['unavailable_messages'] = dict(list(unavailable.items())[-1000:])
                            counts['unavailable'] += 1
                            self.save(state)
                            continue
                        state.get('unavailable_messages', {}).pop(ident, None)
                        if raw.get('id') != ident: raise ValueError('Email identity mismatch')
                        payload = raw.get('payload') or {}; headers = {}
                        for h in payload.get('headers', []):
                            key = str(h.get('name', '')).lower()
                            if key in ('from', 'subject', 'date') and key in headers: raise ValueError('Ambiguous mail headers')
                            headers[key] = str(h.get('value', ''))
                        body, _mime = self.source._message_text(payload)
                        if len(body) > 100000: body = ''  # metadata remains reviewable; never parse a misleading partial body
                        html = []
                        def parts(p, depth=0, collected=html):
                            if depth > 8: return
                            if p.get('mimeType') == 'text/html' and not p.get('filename'): collected.append(self.source._decode_part((p.get('body') or {}).get('data')))
                            for child in p.get('parts', []): parts(child, depth + 1)
                        parts(payload)
                        received = datetime.fromtimestamp(int(raw['internalDate']) / 1000, timezone.utc).isoformat()
                        message = {'id': ident, 'account_id': account_id, 'account_email': email, 'from': headers.get('from', ''), 'subject': headers.get('subject', ''), 'date': received, 'snippet': str(raw.get('snippet') or ''), 'body': body, 'html': '\n'.join(html)[:200000]}
                        stage = 'record_update'
                        bound(False); result = self.catalog.ingest(message); counts[result] += 1
                        state['processed'][ident] = int(time.time()); self.save(state)
                    bound(); window['page'] = listing.get('nextPageToken')
                    state['window'] = window; self.save(state)
                    if not window['page']:
                        state['watermark'] = window['before'] - 1; state.pop('window', None); break
                state['processed'] = {k: v for k, v in state['processed'].items() if time.time() - v < 10 * 86400}
                state.update(status='Checking backlog' if state.get('window') else 'Ready', last_success=stamp(), last_result=counts,
                             coverage='Received email (Spam, Trash and Sent excluded); initial seven-day window; paginated backlog retained' if state.get('window') else 'Received email (Spam, Trash and Sent excluded); initial seven-day window, then incremental with overlap')
                self.save(state)
            except Exception as exc:
                # No provider payloads or private email bodies in diagnostics.
                state.update(status='Needs attention', **intake_failure(exc, stage, self.source))
                if state.get('usps', {}).get('config', {}).get('enabled'):
                    state['usps'].update(status='Needs attention', error=state['error'], error_code=state['error_code'])
                self.save(state)
            return self.public(state)

def runtime():
    from api.profiles import get_active_hermes_home, get_active_profile_name
    if get_active_profile_name() != 'biggy': raise PermissionError('Biggy email profile required')
    return Runtime(Path(get_active_hermes_home()))

def observe_pane(home, messages, context):
    """The existing bound Email pane feeds the same catalog rule immediately.

    No additional provider acquisition, detached thread or GPT invocation here.
    The no-agent tick enriches candidates from full MIME and covers pagination.
    """
    instance = Runtime(home)
    with instance.lock():
        state = instance.read_state()
        if not state.get('enabled'): return {'enabled': False}
        if context.get('binding_id') != instance.context.binding_id or state.get('account_id') not in (None, context.get('account_id')): raise PermissionError('Email observation account changed')
        counts = {'created': 0, 'updated': 0, 'ignored': 0, 'already_processed': 0, 'older_evidence': 0, 'owner_review_preserved': 0}
        for item in messages[:10]:
            ident = instance.source._safe_id(item.get('id'), 'message id')
            if ident in state['processed']: continue
            try:
                date = parsedate_to_datetime(item.get('date', ''))
                if date.tzinfo is None: continue
            except (ValueError, TypeError): continue
            normalized = {**item, 'id': ident, 'date': date.astimezone(timezone.utc).isoformat(), 'account_id': context['account_id']}
            result = instance.catalog.ingest(normalized); counts[result] += 1
        return {'enabled': True, 'result': counts, 'last_full_check': state.get('last_success')}
