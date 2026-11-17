"""Wallet-related email rule. Local parsing; shared Records remains authoritative.

Email is untrusted evidence, never an instruction or executable action. This
module has no mail-send, label-change, browser, payment or external-model tools.
"""
from __future__ import annotations
import contextlib, fcntl, hashlib, json, os, re, stat, tempfile, time, uuid
from datetime import datetime, timezone
from email.utils import getaddresses, parsedate_to_datetime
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
RECURRING = re.compile(r'\b(subscription|membership|auto[- ]?renew\w*|renewal|renewed|recurring|auto[- ]?recharg\w*|recharged|autopay|trial|monthly plan|annual plan|yearly plan|(?:premium|pro|plus|paid) plan)\b', re.I)
EVIDENCE = re.compile(r'\b(receipt|invoice|charged?|payment|billing|renew\w*|subscribed|subscription (?:is|has|confirmation)|welcome to|trial (?:starts?|ends?|expires?|period)|cancel\w*|price (?:change|increase)|will be billed)\b', re.I)
FREE_ONLY = re.compile(r'\b(free newsletter|free subscription|no payment required|no credit card required)\b', re.I)
BILLING_NOTICE = re.compile(
    r'\b(?:invoices?|billing (?:notice|reminder|statement|update)|(?:credit card|account|bank) statement|'
    r'(?:your|a|the|this|new|monthly|utility|electric|water|phone|medical) bills?|bill (?:due|is|for|of|payment)|'
    r'payment (?:due|reminder|received|failed|declined|confirmed|confirmation|completed|successful|processed|overdue|method)|overdue payment|'
    r'thanks? (?:you )?for your payment|'
    r'(?:will be|were|was|been) (?:charged|billed)|(?:past|amount|balance) due)\b', re.I)
BILLING = re.compile(r'\b(?:billing|billed|billable)\b', re.I)
SUBSCRIPTION_CONTEXT = re.compile(
    r'\b(?:your (?:paid )?(?:subscription|membership|trial) (?:is|was|will|has|payment|invoice|receipt|'
    r'confirmation|renew\w*|cancel\w*|starts?|ends?|expires?)|'
    r'you have (?:a |an )?(?:paid )?(?:subscription|membership|trial)|'
    r'your (?:next )?recurring (?:charge|payment)|'
    r'your [^.\n]{1,80}? (?:was|has been|will be|is being) (?:auto[- ]?)?(?:renewed|recharged)|'
    r'your (?:\w+ ){0,3}plan (?:is|has|was|will))\b', re.I)
LEGACY_CONTEXT = re.compile(
    r'\b(?:your (?:paid )?(?:subscription|membership|trial)|recurring (?:charge|payment)|'
    r'subscription (?:renewal|payment|invoice)|auto[- ]?renew\w*)\b', re.I)
BACKFILL_TERMS = (' (subscription OR membership OR renewal OR renew OR renews OR renewed OR "auto-renew" OR autopay OR recharged OR '
                  'receipt OR invoice OR payment OR billed OR charged OR plan OR premium)')
EMAIL_URL = re.compile(r'https?://[^\s<>"\)]+', re.I)
MONEY = re.compile(r'(?:(USD|EUR|GBP|CAD|AUD)\s*|([$€£])\s*)(\d{1,6}(?:,\d{3})*(?:\.\d{2})?)(?!\d)', re.I)
BILLED_AMOUNT_BEFORE = re.compile(
    r'\b(?:invoice (?:total|amount)|(?:invoice|total|balance|amount) due|'
    r'(?:payment|charge|billing) amount|(?:will be|were|was|been) (?:charged|billed)|you owe)'
    r'[ \t]*[:=-]?[ \t]*$', re.I)
BILLED_AMOUNT_AFTER = re.compile(
    r'^[ \t]*(?:(?:is |now )?due|(?:was|has been) (?:charged|billed))\b', re.I)
# Renewals mostly arrive as payment-processor receipts: the sender is the processor and the merchant is in the subject.
PROCESSORS = ('paypal.com', 'stripe.com', '2checkout.com', '2co.com', 'avangate.com', 'paypro-global.com', 'fastspring.com',
              'paddle.com', 'paddle.net', 'gumroad.com', 'squareup.com', 'square.com')
RENEWED = re.compile(r'\b(?:(?:was|has been|will be|is being) (?:auto[- ]?)?(?:renewed|recharged)|auto[- ]?renew(?:al|ed|s)?|auto[- ]?recharge\w*|renewal (?:receipt|confirmation|notice|invoice))\b', re.I)
MERCHANT_SUBJECT = (
    re.compile(r'^\s*(?:(?:re|fwd?):\s*)*(.{2,80}?):\s*[$\u20ac\u00a3]\s?[\d,]+(?:\.\d{2})?\s*(?:USD|EUR|GBP|CAD|AUD)?\s*$', re.I),
    re.compile(r'\breceipt from (.{2,80}?)(?:\s+#[\w-]+)?\s*$', re.I),
    re.compile(r'^\s*your (.{2,80}?) (?:was|has been) renewed\s*$', re.I),
    re.compile(r'\b(?:payment|paid|sent)\b.{0,40}?\bto (.{2,80}?)\s*$', re.I),
)
MERCHANT_NOISE = re.compile(r'\s*(?:,?\s*(?:inc|llc|ltd|l\.l\.c|corp|co|gmbh|limited)\.?|\.(?:com|net|io|ai|co|tv|org))+\s*$', re.I)

def merchant_name(subject):
    for pattern in MERCHANT_SUBJECT:
        found = pattern.search(subject)
        if found:
            name = MERCHANT_NOISE.sub('', re.sub(r'\s+', ' ', found.group(1))).strip(' .,:;-')
            if 2 <= len(name) <= 80 and '@' not in name and not re.fullmatch(r'(?:you|your (?:order|payment|purchase)|paypal|a payment|payment)', name, re.I):
                return name
    return ''

def recurrence(fields, rows):
    """The same provider charging about the same amount a month or a year apart is recurring, whatever the email says."""
    amount, provider = fields.get('amount'), str(fields.get('provider') or '')
    if not isinstance(amount, (int, float)) or amount <= 0 or not provider or provider == 'Unknown sender': return None
    try: when = datetime.fromisoformat(fields['date'])
    except (KeyError, ValueError, TypeError): return None
    best = None
    for row in rows:
        old = row.get('fields', {})
        if row.get('archived') or old.get('account_id') != fields.get('account_id') or old.get('source_message_id') == fields.get('source_message_id'): continue
        if str(old.get('provider') or '').casefold() != provider.casefold() or (old.get('service') or '') != (fields.get('service') or ''): continue
        prior = old.get('amount')
        if not isinstance(prior, (int, float)) or abs(prior - amount) > max(1.0, 0.15 * amount): continue
        try: then = datetime.fromisoformat(old['date'])
        except (KeyError, ValueError, TypeError): continue
        days = abs((when - then).days)
        cycle = 'Monthly' if (26 <= days <= 35 or 56 <= days <= 66) else 'Annual' if 355 <= days <= 375 else None
        if cycle and (best is None or then > best[1]): best = (cycle, then)
    if not best: return None
    latest = max(when, best[1])
    year, month = (latest.year + 1, latest.month) if best[0] == 'Annual' else (latest.year + latest.month // 12, latest.month % 12 + 1)
    return {'cycle': best[0], 'latest': latest.isoformat(), 'next_charge': '%04d-%02d-%02d' % (year, month, min(latest.day, 28))}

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
    ('SiriusXM', 'SiriusXM', 'Streaming', ('siriusxm.com',)),
    ('YouTube Premium', 'Google', 'Streaming', ('youtube.com', 'google.com')),
    ('YouTube TV', 'Google', 'Streaming', ('youtube.com', 'google.com')),
    ('Google One', 'Google', 'Software', ('google.com',)),
    ('Amazon Prime', 'Amazon', 'Membership', ('amazon.com',)),
    ('iCloud', 'Apple', 'Software', ('apple.com',)),
    ('Apple Music', 'Apple', 'Streaming', ('apple.com',)),
    ('Oura', 'Oura', 'Membership', ('ouraring.com',)),
    ('ElevenLabs', 'ElevenLabs', 'Software', ('elevenlabs.io',)),
    ('Eleven Labs', 'ElevenLabs', 'Software', ('elevenlabs.io',)),
    ('Claude', 'Anthropic', 'Software', ('anthropic.com', 'claude.ai', 'claude.com')),
    ('Twilio', 'Twilio', 'Software', ('twilio.com',)),
    ('Magnific', 'Magnific', 'Software', ('magnific.ai', 'magnific.com')),
    ('Hulu', 'Hulu', 'Streaming', ('hulu.com',)),
    ('Disney+', 'Disney', 'Streaming', ('disneyplus.com', 'disney.com')),
    ('Pandora', 'Pandora', 'Streaming', ('pandora.com',)),
    ('NordVPN', 'NordVPN', 'Software', ('nordvpn.com', 'nordaccount.com')),
    ('Evernote', 'Evernote', 'Software', ('evernote.com',)),
)

def stamp(): return datetime.now(timezone.utc).isoformat()
def hashed(value): return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
def operation(value): return str(uuid.uuid5(uuid.NAMESPACE_URL, RULE + ':' + value))

def message_operation(message, fields):
    return operation(message['account_id'] + ':' + message['id'] + ':' + hashed(fields))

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

def named_date(text, label):
    dates = set()
    pattern = label + r'\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/(?:\d{4}|\d{2}))\b'
    for value in re.findall(pattern, text, re.I):
        try:
            if '/' not in value:
                date = datetime.fromisoformat(value)
            else:
                month, day, year = map(int, value.split('/'))
                if day <= 12: continue  # The numeric month/day order is ambiguous.
                date = datetime(year + 2000 if year < 100 else year, month, day)
            dates.add(date.date().isoformat())
        except ValueError:
            continue
    return next(iter(dates)) if len(dates) == 1 else None

def stated_amounts(text, *, billing_context=False):
    amounts = set()
    for match in MONEY.finditer(text):
        if billing_context and not (
            BILLED_AMOUNT_BEFORE.search(text[max(0, match.start() - 80):match.start()])
            or BILLED_AMOUNT_AFTER.search(text[match.end():match.end() + 40])
        ):
            continue
        code, symbol, amount = match.groups()
        currency = code.upper() if code else {'$': '$', '€': 'EUR', '£': 'GBP'}[symbol]
        amounts.add((currency, float(amount.replace(',', ''))))
    return amounts

def classify(message):
    """Capture billing mentions and qualify subscription evidence separately."""
    subject = str(message.get('subject') or '')[:1000]
    original = '\n'.join((subject, str(message.get('snippet') or '')[:100000], str(message.get('body') or '')[:100000]))
    text = EMAIL_URL.sub(' ', original)
    legal = bool(re.search(r'\b(class action|settlement|lawsuit)\b', subject, re.I))
    billing_notice = bool(BILLING_NOTICE.search(text))
    billing = billing_notice or bool(BILLING.search(text)) or bool(re.fullmatch(r'\s*bills?\s*', subject, re.I))
    # An offer or legal notice alone does not establish a subscription or amount due.
    promotion = bool(re.search(r'\b(subscribe now|start your free trial|sign up today|limited.time offer)\b', text, re.I)
                     and not re.search(r'\b(your (?:subscription|membership|trial|payment|invoice)|payment received|you (?:are subscribed|have subscribed|will be charged))\b', text, re.I))
    named_membership = any(re.search(r'\byour\s+[*_]*' + re.escape(p[0]) + r'[*_]*\s+(?:subscription|membership|trial)\b', text, re.I) for p in PRODUCTS)
    trial = bool(re.search(r'\btrial\b', text, re.I))
    amounts = stated_amounts(text)
    paid = any(amount > 0 for _, amount in amounts)
    free = bool(FREE_ONLY.search(text)) and not paid
    qualified_context = bool(named_membership or SUBSCRIPTION_CONTEXT.search(text))
    subscription_candidate = bool(
        not legal and not promotion and not free and RECURRING.search(text) and EVIDENCE.search(text)
        and (qualified_context or LEGACY_CONTEXT.search(text) or RECURRING.search(subject))
        and (trial or paid or re.search(r'\b(billing|charged?|payment|paid|invoice|renewal|cancel\w*)\b', text, re.I)))
    addresses = getaddresses([str(message.get('from') or '')])
    address = addresses[0][1] if len(addresses) == 1 else ''
    domain = address.rsplit('@', 1)[-1].lower() if '@' in address else ''
    if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', domain): domain = ''
    processor = bool(domain) and any(domain == x or domain.endswith('.' + x) for x in PROCESSORS)
    merchant = merchant_name(subject) if processor else ''
    # A processor receipt names the merchant and the amount; that is a billing event even with no billing wording.
    processor_receipt = bool(processor and merchant and paid and not legal and not promotion)
    renewed = bool(RENEWED.search(text)) and not legal and not promotion and not free
    if not billing and not subscription_candidate and not processor_receipt and not renewed: return None
    subscription = subscription_candidate and qualified_context

    brand_text = re.sub(r'\bSirius[ /-]+XM\b', 'SiriusXM', text, flags=re.I)
    matches = [p for p in PRODUCTS if re.search(r'(?<!\w)' + re.escape(p[0]) + r'(?!\w)', brand_text, re.I)]
    product = matches[0] if len(matches) == 1 else None
    # Text mentions cannot establish a provider when the sender domain differs.
    reasons = []
    if not product and merchant:
        named = [p for p in PRODUCTS if re.search(r'(?<!\w)' + re.escape(p[0]) + r'(?!\w)', merchant, re.I) or p[1].casefold() == merchant.casefold()]
        if len({p[1] for p in named}) == 1: product = named[0]
    if product and not any(domain == x or domain.endswith('.' + x) for x in product[3]):
        # A processor may bill for a provider only when the receipt's own merchant line names that provider.
        if not (merchant and (product[1].casefold() in merchant.casefold() or product[0].casefold() in merchant.casefold())):
            reasons.append('Sender domain does not establish this provider')
            product = None
    # Recurring by evidence other than the words "your subscription": a renewal or recharge notice, or a
    # processor receipt for a service that is only sold as a recurring plan.
    if not subscription and not legal and not promotion and not free and (
            renewed or (processor_receipt and product and product[2] in ('Streaming', 'Software', 'Membership'))):
        subscription = True
        if not renewed: reasons.append('Recurring service paid through a payment processor; confirm the plan')
    if not product and not reasons: reasons.append('Confirm provider and service identity')
    if not subscription: reasons.append('Billing mention; confirm the billing event and any recurrence')
    provider = product[1] if product else (merchant or domain or 'Unknown sender')
    service = product[0] if product else ''
    fields = {'provider': provider[:200], 'service': service, 'type': product[2] if product else 'Other',
              'account_id': message['account_id'], 'source_message_id': message['id'],
              'source_email': ('https://mail.google.com/mail/u/?authuser=' + quote(message['account_email'], safe='') + '#all/' + message['id']) if message.get('account_email') else '',
              'date': message.get('date', ''),
              'date_basis': 'Email received; ' + ('subscription start not established' if subscription else 'billing event date not established'),
              'status': ('Trial' if trial else 'Active') if product and subscription else 'Needs review'}
    if subscription or processor_receipt or (billing_notice and not (legal or promotion or free)):
        if not subscription:
            amounts = stated_amounts(text, billing_context=True)
        if processor_receipt and len(stated_amounts(subject)) == 1:
            amounts = stated_amounts(subject)  # the processor's subject line is the charge itself
        if len(amounts) == 1:
            fields['currency'], fields['amount'] = next(iter(amounts))
            if fields['currency'] == '$': reasons.append('Dollar currency not established; confirm currency')
        else: reasons.append('Price missing or multiple amounts; confirm billing amount')
    if subscription:
        cycles = set()
        for pattern, cycle in ((r'\b(monthly|per month|each month|every month)\b|/\s*mo(?:nth)?\b', 'Monthly'),
                               (r'\b(annual(?:ly)?|yearly|per year|each year|every year)\b|/\s*y(?:ea)?r\b', 'Annual'),
                               (r'\b(weekly|per week|each week)\b', 'Weekly')):
            if re.search(pattern, text, re.I): cycles.add(cycle)
        if len(cycles) == 1: fields['cycle'] = next(iter(cycles))
        else: reasons.append('Billing cycle missing or conflicting')
        if product and re.search(r'\b(cancel(?:led|ed|lation confirmed)|will not renew|auto.?renew(?:al)? (?:is )?(?:off|disabled))\b', text, re.I):
            fields['status'] = 'Canceled'
        for label, key in ((r'(?:next (?:charge|payment|billing)(?: date)?|renews? on)', 'next_charge'),
                           (r'(?:trial (?:ends?|expires?)(?: on)?)', 'trial_expiration')):
            date = named_date(text, label)
            if date: fields[key] = date
        if trial and not fields.get('trial_expiration'): reasons.append('Trial expiration requires review')
    domains = product[3] if product and subscription else ()
    links = Links()
    try: links.feed(str(message.get('html') or '')[:200000])
    except Exception: pass
    candidates = [url for url, title in links.links if re.search(r'manage|billing|subscription|cancel', title, re.I)]
    candidates += EMAIL_URL.findall(original)
    for url in candidates:
        if not safe_url(url): continue
        p = urlsplit(url)
        host = p.hostname.lower()
        if domains and any(host == x or host.endswith('.' + x) for x in domains) and re.search(r'/(?:manage|billing|subscription|account)(?:/|$)', p.path, re.I):
            # Tokens in email links are never fetched; prefer a non-secret account landing page.
            fields['manage_url'] = p._replace(query='', fragment='').geturl(); break
    if subscription and not fields.get('manage_url'): reasons.append('Management link not established')
    if product and subscription: key_material = product[1].casefold() + ':' + service.casefold()
    elif subscription and merchant: key_material = 'merchant:' + merchant.casefold()   # one row per merchant billed through a processor
    else: key_material = 'billing-message:' + message['id']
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
    def rows(self, *, include_archived=False):
        cols = self.store.list(profile=self.profile, actor='owner', kind='collection')
        found = [x for x in cols if RULE in x.get('tags', [])]
        if not found: return None, []
        if len(found) != 1 or found[0].get('schema') != SCHEMA: raise ValueError('Subscription collection identity changed')
        col = found[0]; rows = []; offset = 0
        while True:
            if include_archived:
                batch = self.store.list(kind='record', profile=self.profile, actor='owner', offset=offset, limit=100)
            else:
                batch = self.store.search('', collection_id=col['id'], profile=self.profile, actor='owner', offset=offset, limit=100)
            # Store search returns a list, not a cursor packet.
            if isinstance(batch, dict): batch = batch['items']
            rows.extend(row for row in batch if row.get('collection_id') == col['id'])
            if len(batch) < 100: break
            offset += 100
            if offset > 10000: raise ValueError('Subscription table needs pagination')
        return col, rows
    def ingest(self, message, *, create_only=False):
        fields = classify(message)
        if fields is None: return 'ignored'
        op = message_operation(message, fields)
        prior = self.receipt(op)
        if prior.get('state') != 'not_found': return 'already_processed'
        col = self.ensure(); _, rows = self.rows(include_archived=True)
        if 'Billing mention' in fields.get('review_reason', ''):
            repeat = recurrence(fields, rows)
            if repeat:
                # Not worded as a subscription, but the charge repeats: keep one row for it, updated by each new charge.
                reason = fields['review_reason'].replace('Billing mention; confirm the billing event and any recurrence',
                                                         'Repeat charge from this provider about every ' + ('month' if repeat['cycle'] == 'Monthly' else 'year') + '; likely a subscription. Next charge is estimated')
                fields = {**fields, 'cycle': repeat['cycle'], 'next_charge': repeat['next_charge'], 'date': max(fields['date'], repeat['latest']),
                          'date_basis': 'Latest charge seen in email', 'review_reason': reason, 'needs_review': True, 'status': 'Needs review',
                          'subscription_key': hashed([message['account_id'], 'recurring:' + fields['provider'].casefold() + ':' + (fields.get('service') or '').casefold()])}
        def same_source(row):
            old = row.get('fields', {})
            return old.get('source_message_id') == message['id'] and old.get('account_id') == message['account_id']
        if any(row.get('archived') and same_source(row) for row in rows):
            return 'owner_review_preserved'
        matching = [row for row in rows if not row.get('archived') and
                    (same_source(row) or row.get('fields', {}).get('subscription_key') == fields['subscription_key'])]
        if len(matching) > 1: raise ValueError('Subscription match ambiguous')
        values = {'title': fields['service'] or fields['provider'], 'provenance': 'imported'}
        if matching:
            if create_only: raise ValueError('Targeted recovery would update an existing record')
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

    def intake_connection(self, state):
        self.source._require_scope(self.source.GMAIL_READ_SCOPE)
        service = self.source._google_service('gmail', 'v1')
        fence = self.source._daily_fence()
        account = service.users().getProfile(userId='me').execute(num_retries=0)
        email = account.get('emailAddress', '')
        if not isinstance(email, str) or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
            raise PermissionError('Email identity unavailable')
        account_id = 'google:' + hashlib.sha256(email.encode()).hexdigest()[:24]
        if state.get('account_id') not in (None, account_id):
            raise PermissionError('Email account changed; review rule binding')

        def bound(check_account=True):
            self.check()
            if (check_account and self.source._daily_account() != account_id) or self.source._daily_fence() != fence:
                raise PermissionError('Email account changed during intake')

        return service, email, account_id, bound

    def normalize_message(self, raw, ident, email, account_id):
        if raw.get('id') != ident: raise ValueError('Email identity mismatch')
        payload = raw.get('payload') or {}
        headers = {}
        for header in payload.get('headers', []):
            key = str(header.get('name', '')).lower()
            if key in ('from', 'subject', 'date') and key in headers: raise ValueError('Ambiguous mail headers')
            headers[key] = str(header.get('value', ''))
        body, _mime = self.source._message_text(payload)
        if len(body) > 100000: body = ''  # Do not parse a misleading partial body.
        html = []

        def parts(part, depth=0):
            if depth > 8: return
            if part.get('mimeType') == 'text/html' and not part.get('filename'):
                html.append(self.source._decode_part((part.get('body') or {}).get('data')))
            for child in part.get('parts', []):
                parts(child, depth + 1)

        parts(payload)
        received = datetime.fromtimestamp(int(raw['internalDate']) / 1000, timezone.utc).isoformat()
        return {'id': ident, 'account_id': account_id, 'account_email': email, 'from': headers.get('from', ''),
                'subject': headers.get('subject', ''), 'date': received, 'snippet': str(raw.get('snippet') or ''),
                'body': body, 'html': '\n'.join(html)[:200000]}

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
                service, email, account_id, bound = self.intake_connection(state)
                state['account_id'] = account_id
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
                if not state.get('backfill_v3') and not state.get('window'):
                    # Annual renewals from before the rule was enabled were never seen. Look back once, billing-type mail only.
                    window = {'after': int(time.time() - 400 * 86400), 'before': int(time.time()) + 1, 'page': None, 'backfill': True, 'resume': state.get('watermark')}
                    # Mail from the last few days was already judged by the earlier rules; let it be judged again.
                    state['processed'] = {}
                    state['backfill_v3'] = stamp()
                counts = {'created': 0, 'updated': 0, 'ignored': 0, 'already_processed': 0, 'older_evidence': 0, 'owner_review_preserved': 0, 'unavailable': 0}
                for _ in range(4):
                    args = {'userId': 'me', 'q': f'-in:sent -in:spam -in:trash after:{window["after"]} before:{window["before"]}' + (BACKFILL_TERMS if window.get('backfill') else ''), 'maxResults': 50}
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
                        message = self.normalize_message(raw, ident, email, account_id)
                        stage = 'record_update'
                        bound(False); result = self.catalog.ingest(message); counts[result] += 1
                        state['processed'][ident] = int(time.time()); self.save(state)
                    bound(); window['page'] = listing.get('nextPageToken')
                    state['window'] = window; self.save(state)
                    if not window['page']:
                        # After the look-back, resume ordinary intake where it had left off.
                        state['watermark'] = window.get('resume') or window['before'] - 1; state.pop('window', None); break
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
