"""Account-pinned read-only Gmail SDK transport; no route registration or export.

Existing configured service factory is injected. No OAuth/permission expansion,
mail search, labels, drafts, sends or writes are available through this adapter.
"""
import copy
from contextlib import contextmanager
import re
import threading
from .approval_store import Denied
from .raw_mail_reader import CompleteMailReader, ID, MAX_RAW_BYTES, MAX_THREAD_BYTES, MAX_MESSAGES
import hashlib


def account_id(profile):
    email = profile.get('emailAddress') if isinstance(profile, dict) else None
    if not isinstance(email, str) or len(email) > 512 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise Denied('Gmail account identity unavailable')
    # Match the existing authoritative PA/subscription account representation.
    return 'google:' + hashlib.sha256(email.encode()).hexdigest()[:24]


class BoundGmailTransport:
    def __init__(self, *, expected_context, read_local_context, service_factory):
        self.expected = copy.deepcopy(expected_context)
        if set(self.expected) != {'profile','binding','account','generation'} or self.expected['profile'] != 'biggy' or not all(isinstance(v,str) and v for v in self.expected.values()) or not re.fullmatch(r'google:[a-f0-9]{24}',self.expected['account']):
            raise Denied('Explicit existing account enrollment required')
        self.local_context = read_local_context
        self.factory = service_factory
        self.lock = threading.Lock()
        self.active_service = None
        self.active_thread = None
        self.reader = CompleteMailReader(context=self.expected,read_context=self.context,fetch_thread=self.fetch_thread,fetch_raw=self.fetch_raw)

    def context(self):
        actual = self.local_context()
        expected = {k:v for k,v in self.expected.items() if k!='account'}
        if actual != expected:
            raise Denied('Gmail profile or authorization generation changed')
        return copy.deepcopy(self.expected)

    def execute(self, request):
        self.context()
        try:
            result = request.execute(num_retries=0)
        except Exception:
            raise Denied('Read-only Gmail request unavailable') from None
        self.context()
        return result

    def check_account(self):
        found = account_id(self.execute(self.active_service.users().getProfile(userId='me')))
        if found != self.expected['account']:
            raise Denied('Gmail account differs from enrolled account')

    def fetch_thread(self, identity):
        if self.active_service is None or identity != self.active_thread:
            raise Denied('No active account-bound read')
        thread = self.execute(self.active_service.users().threads().get(userId='me',id=identity,format='minimal',fields='id,historyId,messages(id,threadId,sizeEstimate)'))
        if not isinstance(thread,dict) or not isinstance(thread.get('messages'),list) or not 0<len(thread['messages'])<=MAX_MESSAGES:
            raise Denied('Thread coverage unavailable')
        total = 0
        for message in thread['messages']:
            if not isinstance(message,dict) or type(message.get('sizeEstimate')) is not int or message['sizeEstimate']<=0:
                raise Denied('Message size metadata is unavailable; nothing was inspected')
            if message['sizeEstimate']>MAX_RAW_BYTES:
                raise Denied(f'Message is {message["sizeEstimate"]:,} bytes; the local limit is {MAX_RAW_BYTES:,} bytes. Nothing was truncated')
            total += message['sizeEstimate']
        if total>MAX_THREAD_BYTES:
            raise Denied('Thread exceeds inspection budget')
        return thread

    def fetch_raw(self, identity):
        if self.active_service is None or not isinstance(identity,str) or not ID.fullmatch(identity):
            raise Denied('No active account-bound raw read')
        return self.execute(self.active_service.users().messages().get(userId='me',id=identity,format='raw',fields='id,threadId,raw'))

    @contextmanager
    def owned_service(self):
        # A new httplib2 service per operation. No transport sharing across threads.
        if not self.lock.acquire(blocking=False):
            raise Denied('Another account-bound read is in progress')
        try:
            self.context()
            try:self.active_service=self.factory()
            except Exception:raise Denied('Existing Gmail service unavailable') from None
            self.context()
            yield
        except Denied:
            raise
        except Exception:
            raise Denied('Account-bound Gmail read unavailable') from None
        finally:
            if self.active_service is not None:
                try:self.active_service.close()
                except Exception:pass
            self.active_service=None;self.active_thread=None;self.lock.release()

    def qualify(self):
        """Read account metadata only; no message listing or message bodies."""
        with self.owned_service():
            self.check_account()
            return self.context()

    def __call__(self, thread_id):
        if not isinstance(thread_id,str) or not ID.fullmatch(thread_id):
            raise Denied('Explicit valid thread identity required')
        with self.owned_service():
            self.active_thread=thread_id
            self.check_account()
            result=self.reader(thread_id)
            self.check_account();self.context()
            return result
