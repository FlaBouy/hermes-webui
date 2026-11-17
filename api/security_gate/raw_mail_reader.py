"""Conservative local RFC822 reader. Injected read-only transport; no live registration.

Complete bounded text MIME trees are inspected locally. HTML stays inert text;
attachments and unknown encodings are refused rather than silently discarded.
"""
import base64
import copy
import hashlib
import re
import html
from email import policy
from email.parser import BytesParser

from .approval_store import Denied, hashed

from .limits import LIMITS

MAX_RAW_BYTES = LIMITS["raw_message_bytes"]
MAX_THREAD_BYTES = LIMITS["raw_thread_bytes"]
MAX_MESSAGES = 20
MAX_PARTS = 64
MAX_DEPTH = 8
ID = re.compile(r'[A-Za-z0-9_-]{1,160}')


def decode_raw(value):
    if not isinstance(value, str) or not value or len(value) > (MAX_RAW_BYTES + 2) // 3 * 4:
        raise Denied('Raw mail size or encoding is unsupported')
    if not re.fullmatch(r'[A-Za-z0-9_-]+={0,2}', value):
        raise Denied('Malformed raw mail encoding')
    try:
        raw = base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)
    except (ValueError, TypeError):
        raise Denied('Malformed raw mail encoding') from None
    if not raw or len(raw) > MAX_RAW_BYTES or b'\x00' in raw:
        raise Denied('Raw mail is empty, excessive or contains NUL')
    # Require a header/body separator: a parser accepting a body-only blob is not proof.
    if b'\r\n\r\n' not in raw and b'\n\n' not in raw:
        raise Denied('Raw mail lacks a complete header block')
    return raw


def inspect_raw(raw):
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        count = 0
        texts = []

        def validate_text(value):
            if any(0xD800<=ord(c)<=0xDFFF or (ord(c)<32 and c not in '\t\r\n') for c in value):
                raise Denied('Unsupported body control character')

        def walk(part, depth):
            nonlocal count
            count += 1
            if depth > MAX_DEPTH or count > MAX_PARTS or part.defects:
                raise Denied('Malformed or excessive MIME tree')
            # Preserve every decoded header in the scanned payload, including repeated
            # and nonstandard headers. No selected-header allowlist can hide private data.
            headers = []
            names = []
            for name, value in part.items():
                if getattr(value, 'defects', ()):
                    raise Denied('Malformed MIME header')
                rendered = str(value)
                if '\ufffd' in rendered or any(0xD800 <= ord(c) <= 0xDFFF or (ord(c) < 32 and c not in '\t\r\n') for c in rendered):
                    raise Denied('Unsupported control character in header')
                headers.append([name, rendered]); names.append(name.lower())
            for singleton in ('content-type', 'content-transfer-encoding', 'content-disposition', 'mime-version'):
                if names.count(singleton) > 1:
                    raise Denied('Ambiguous duplicate MIME header')
            if part.get_filename() is not None or part.get_content_disposition() not in (None, 'inline'):
                raise Denied('Attachments are local-only')
            mime = part.get_content_type().lower()
            cte = str(part.get('Content-Transfer-Encoding', '7bit')).strip().lower()
            if part.is_multipart():
                if mime not in ('multipart/mixed', 'multipart/alternative', 'multipart/related') or cte not in ('7bit', '8bit'):
                    raise Denied('Unsupported multipart content')
                children = list(part.iter_parts())
                if not children:
                    raise Denied('Empty multipart message')
                framing={}
                for key in ('preamble','epilogue'):
                    value=getattr(part,key,None)
                    if value:
                        validate_text(value);framing[key]=value
                return {'headers': headers, 'mime': mime, **framing, 'parts': [walk(p, depth + 1) for p in children]}
            if mime not in ('text/plain','text/html') or cte not in ('7bit', '8bit', 'base64', 'quoted-printable'):
                raise Denied('This MIME type or transfer encoding is not supported for local text inspection')
            charset = (part.get_content_charset() or 'us-ascii').lower()
            if charset not in ('utf-8', 'us-ascii', 'ascii', 'iso-8859-1', 'windows-1252'):
                raise Denied('Unsupported character encoding')
            encoded = part.get_payload(decode=False)
            if not isinstance(encoded, str):
                raise Denied('Incomplete MIME leaf')
            if cte == 'quoted-printable' and re.search(r'=(?![0-9A-Fa-f]{2}|\r?\n)', encoded):
                raise Denied('Malformed quoted-printable')
            if cte == 'base64':
                try:
                    base64.b64decode(re.sub(r'\s+', '', encoded), validate=True)
                except ValueError:
                    raise Denied('Malformed base64 MIME leaf') from None
            decoded = part.get_payload(decode=True)
            if part.defects or not isinstance(decoded, bytes):
                raise Denied('Malformed MIME leaf')
            if cte == '7bit' and any(b > 127 for b in decoded):
                raise Denied('Invalid seven-bit MIME body')
            text = decoded.decode(charset, errors='strict')
            validate_text(text)
            if mime=='text/html':
                # Decode entities while retaining every markup/attribute/script/
                # comment character as INERT source. Never parse into DOM or fetch.
                text=html.unescape(text);validate_text(text)
                if re.search(r'(?i)\bdata\s*:',text):
                    raise Denied('Embedded data resources require local attachment inspection')
            texts.append(text)
            return {'headers': headers, 'mime': mime, 'text': text}

        tree = walk(message, 0)
        body=[];offset=0
        def flatten(node):
            nonlocal offset
            def append(key):
                nonlocal offset
                if key not in node:return
                value=node.pop(key)
                if body:body.append('\n');offset+=1
                start=offset;body.append(value);offset+=len(value);node[key+'_range']=[start,offset]
            append('preamble');append('text')
            for child in node.get('parts',[]):flatten(child)
            append('epilogue')
        flatten(tree)
        return {'tree': tree, 'text': ''.join(body), 'part_count': count}
    except Denied:
        raise
    except Exception:
        raise Denied('Raw MIME parsing failed') from None


class CompleteMailReader:
    """Snapshot membership/history before and after reads; caller supplies authority.

    fetch_thread(id) returns a Gmail thread metadata snapshot (id, historyId,
    messages with id/threadId). fetch_raw(id) returns Gmail format=raw shape.
    Neither callback is called with any mutation operation.
    """
    def __init__(self, *, context, read_context, fetch_thread, fetch_raw):
        self.context = copy.deepcopy(context)
        self.read_context = read_context
        self.fetch_thread = fetch_thread
        self.fetch_raw = fetch_raw
        if set(self.context) != {'profile', 'binding', 'account', 'generation'} or self.context['profile'] != 'biggy' or not all(isinstance(v, str) and v for v in self.context.values()):
            raise Denied('Trusted backend account binding required')

    def bound(self):
        if self.read_context() != self.context:
            raise Denied('Source authorization changed during read')

    @staticmethod
    def snapshot(thread, identity):
        if not isinstance(thread, dict) or thread.get('id') != identity or not isinstance(thread.get('historyId'), str) or not thread['historyId']:
            raise Denied('Unqualified thread snapshot')
        messages = thread.get('messages')
        if not isinstance(messages, list) or not 0 < len(messages) <= MAX_MESSAGES or thread.get('nextPageToken') or thread.get('error'):
            raise Denied('Incomplete or excessive thread')
        ids = []
        for m in messages:
            if not isinstance(m, dict) or m.get('threadId') != identity or not isinstance(m.get('id'), str) or not ID.fullmatch(m['id']):
                raise Denied('Unqualified message identity')
            ids.append(m['id'])
        if len(set(ids)) != len(ids):
            raise Denied('Duplicate message identity')
        return {'id': identity, 'history': thread['historyId'], 'messages': ids}

    def __call__(self, identity):
        if not isinstance(identity, str) or not ID.fullmatch(identity):
            raise Denied('Invalid thread identity')
        self.bound()
        try:
            before = self.snapshot(self.fetch_thread(identity), identity)
            messages, hashes, size = [], [], 0
            for mid in before['messages']:
                self.bound()
                response = self.fetch_raw(mid)
                if not isinstance(response, dict) or response.get('id') != mid or response.get('threadId') != identity or response.get('error'):
                    raise Denied('Raw response identity mismatch')
                raw = decode_raw(response.get('raw'))
                size += len(raw)
                if size > MAX_THREAD_BYTES:
                    raise Denied('Thread exceeds local inspection budget')
                inspected = inspect_raw(raw)
                messages.append({'id': mid, 'thread_id': identity, 'body': inspected['text'], 'body_mime': 'text/plain', 'body_truncated': False, 'mime_tree': inspected['tree']})
                hashes.append({'id': mid, 'raw_sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw), 'part_count': inspected['part_count']})
            after = self.snapshot(self.fetch_thread(identity), identity)
            self.bound()
            if before != after:
                raise Denied('Thread changed during complete read')
            packet = {'schema': 'biggy.pa.mail.thread.v1', 'connected': True, 'error': '', 'thread_id': identity, 'operational_state': 'verified_read', 'omitted_earlier': 0, 'message_count': len(messages), 'messages': messages}
            attestation = {'schema': 'local.raw-mail-inspection.v1', 'complete_mime_scan': True, 'attachments_found': 0, 'account': self.context['account'], 'generation': self.context['generation'], 'snapshot': before, 'raw_messages': hashes, 'packet_hash': hashed(packet)}
            return {'packet': packet, 'mime_attestation': attestation}
        except Denied:
            raise
        except Exception:
            # Remote exception messages can contain content, addresses or credentials.
            raise Denied('Read-only mail source unavailable') from None
