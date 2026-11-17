"""Fixed production adapter; transport authentication is injected separately."""
from pathlib import Path
import threading
import hashlib
import sys
ADAPTER_BUILD_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class ProductionBackend:
    def __init__(self, home, *, execute=None, store_class=None):
        if execute is None:
            from api.coordinator_armory import execute
        if store_class is None:
            from api.coordinator_armory_pkg.core import ReviewStore
            store_class = ReviewStore
        self.home = Path(home)
        self.execute = execute
        self.store_class = store_class
        module = sys.modules.get(execute.__module__)
        self.source_binding_sha256 = hashlib.sha256(
            (ADAPTER_BUILD_SHA256 + ':' + str(getattr(module, 'BUILD_SHA256', 'unattested-test-backend'))).encode()).hexdigest()
        self.lock = threading.RLock()

    def __call__(self, operation, arguments):
        with self.lock:
            if operation in {'registry', 'supervise', 'dependencies'}:
                source = self.execute('overview', 'GET', {}, {}, self.home)
                key = {'registry': 'registry', 'supervise': 'workers', 'dependencies': 'dependencies'}[operation]
                if source[key] is None:
                    raise RuntimeError('canonical_source_unavailable')
                return {key: source[key], 'release': source['release'],
                        'build_sha256': source['build_sha256'], 'observed_at': source['observed_at']}
            if operation == 'skill':
                source = self.execute('skills', 'GET', {}, {}, self.home)
                return next(item for item in source['skills'] if item['name'] == arguments['name'])
            if operation == 'continuity':
                return self.execute(operation, 'GET', {}, {'document': [arguments['document']]}, self.home)
            if operation == 'route':
                arguments = {**arguments, 'purpose': 'status'}
            method = 'GET' if operation in {'overview', 'skills'} else 'POST'
            return self.execute(operation, method, arguments, {}, self.home)

    def save_receipt(self, receipt):
        with self.lock:
            state = self.home / 'webui' / 'coordinator-armory'
            state.mkdir(parents=True, exist_ok=True, mode=0o700)
            store = self.store_class(state / 'review.sqlite')
            try:
                store.record('tool-invocation', receipt['receipt_id'], receipt)
            finally:
                store.close()
