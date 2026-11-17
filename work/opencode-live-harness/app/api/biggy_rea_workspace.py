"""Isolated full-catalog REA jobs. HTTP owns authentication; Core owns admission.

One persistent MCP process per actor/conversation retains native sessions and
evidence handles. Restarted jobs are interrupted, never silently replayed.
"""
from __future__ import annotations
import copy
import atexit
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import queue
import re
import selectors
import signal
import stat
import struct
import math
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from jsonschema import Draft202012Validator

VERSION = '6.5.0'
MAX_TARGET = 268435456
MAX_OUTPUT = 33554432
UUID = re.compile(r'^[a-f0-9-]{36}$')
ANDROID = {'inspect_android_package', 'search_android_classes', 'inspect_android_class',
           'inspect_android_method', 'trace_android_references'}
STATIC_EFFECTS = {'mutatesTarget', 'changesUiState', 'mayDiscardData',
                 'executesForeignCode', 'mutatesDevice'}
ACTIVE_ARTIFACT = {'inspect_artifact', 'extract_artifact', 'decode_interface_builder',
                  'inspect_keyed_archive', 'inspect_asset_catalog', 'trace_dylib_resolution'}
PRIMARY_PATHS = {'path', 'input_path', 'artifact_path', 'assembly_path', 'package_path', 'apk_path', 'local_path'}
OUTPUT_FIELDS = {
    'export_evidence_bundle': ('path', False), 'close_binary': ('snapshot_path', False),
    **{name: ('output_directory', True) for name in ['pull_adb_package', 'pull_adb_file',
        'capture_adb_screen', 'collect_adb_bugreport', 'extract_firmware', 'export_web_scripts', 'recover_javascript_sources']},
}

INPUT_FIELDS = {
    'inspect_plist': {'path'},
    'inspect_pe_resources': {'path'},
    'inspect_binary_layout': {'path'},
    'inspect_recorded_crash': {'path'},
    'inspect_evm_interface': {'path'},
    'inspect_go_binary': {'path'},
    'inspect_rust_binary': {'path'},
    'inspect_wasm_artifact': {'candidate_paths', 'path', 'glue_paths'},
    'inspect_sqlite_database': {'path'},
    'inspect_packet_capture': {'path'},
    'decode_signal_recording': {'path'},
    'inspect_managed_artifact': {'path'},
    'inspect_managed_members': {'path'},
    'inspect_managed_native_boundaries': {'path'},
    'inspect_android_package': {'path'},
    'search_android_classes': {'path'},
    'inspect_android_class': {'path'},
    'inspect_android_method': {'path'},
    'trace_android_references': {'path'},
    'decode_android_resources': {'path'},
    'inspect_pcap_capture': {'path'},
    'identify_flutter_build': {'path'},
    'inspect_dart_aot': {'path'},
    'open_jeb_project': {'path'},
    'push_adb_file': {'local_path'},
    'install_adb_package': {'apk_path'},
    'inspect_firmware_regions': {'path'},
    'extract_firmware': {'path'},
    'analyze_javascript_application': {'input_path'},
    'capture_electron_scenario': {'application_root', 'application_path', 'executable_path'},
    'inspect_electron_fuses': {'path'},
    'trace_web_source_location': {'manifest_path'},
    'trace_web_module_imports': {'manifest_path'},
    'export_web_scripts': {'capture_path'},
    'inspect_web_network_capture': {'capture_path'},
    'recover_javascript_sources': {'additional_paths', 'path'},
    'open_binary': {'path', 'snapshot_path'},
    'import_evidence_bundle': {'path'},
    'capture_process_scenario': {'executable', 'filesystem_observation_paths', 'working_directory'},
    'observe_native_calls': {'working_directory'},
    'compare_bundles': {'right_bundle_path', 'left_bundle_path'},
    'inspect_with_objdump': {'path'},
    'execute_rizin_command': {'path'},
    'start_rizin_debug_session': {'path'},
    'load_frida_script': {'path'},
    'instrument_with_frida': {'path'},
}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(value):
    # Typed binary64 numbers avoid Python/JavaScript decimal formatting drift.
    # Every node is tagged, so user objects cannot impersonate number encodings.
    def encoded(item):
        if item is None:
            return ['null']
        if isinstance(item, bool):
            return ['boolean', item]
        if isinstance(item, (int, float)):
            if isinstance(item, int) and abs(item) > 9007199254740991:
                raise ValueError('Integer exceeds cross-runtime safe range.')
            if not math.isfinite(float(item)):
                raise ValueError('Non-finite numbers are not supported.')
            return ['number', struct.pack('>d', float(item)).hex()]
        if isinstance(item, str):
            return ['string', item]
        if isinstance(item, (list, tuple)):
            return ['array', [encoded(v) for v in item]]
        if isinstance(item, dict):
            return ['object', [[key, encoded(item[key])] for key in sorted(item)]]
        raise ValueError('Unsupported hash input.')
    return hashlib.sha256(canonical(encoded(value)).encode()).hexdigest()


def file_hash(path, limit=MAX_TARGET, *, with_mode=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            raise ValueError('Selected file exceeds the supported size/type.')
        result = hashlib.sha256()
        while chunk := os.read(fd, 65536):
            result.update(chunk)
        after = os.fstat(fd)
        if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_mode) != (after.st_ino, after.st_size, after.st_mtime_ns, after.st_mode):
            raise ValueError('Selected file changed while reading.')
        return (result.hexdigest(), after.st_size, stat.S_IMODE(after.st_mode)) if with_mode else (result.hexdigest(), after.st_size)
    finally:
        os.close(fd)


def open_selected_file(path):
    """Traverse held directory descriptors so parent-link swaps cannot redirect reads."""
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Select an absolute path without traversal.')
    directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        return os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)


def save(path, value):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
        json.dump(value, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def check_archive(path):
    """Never extract to validate: reject unsafe names, links, bombs and duplicates."""
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 100000:
            raise ValueError('Archive contains too many entries.')
        total, names = 0, set()
        for entry in entries:
            name = entry.filename
            if ('\\' in name or '\x00' in name or PurePosixPath(name).is_absolute()
                    or '..' in PurePosixPath(name).parts or re.match(r'^[A-Za-z]:', name)
                    or name in names or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG, stat.S_IFDIR} or entry.flag_bits & 1):
                raise ValueError('Archive contains unsafe, duplicate, linked or encrypted entries.')
            names.add(name)
            total += entry.file_size
            if total > 1073741824 or entry.file_size > 268435456:
                raise ValueError('Archive expansion exceeds the analysis budget.')
        if 'AndroidManifest.xml' not in names:
            raise ValueError('Standalone APK must contain AndroidManifest.xml.')
        return {'entries': len(entries), 'uncompressed_bytes': total,
                'has_dex': any(re.fullmatch(r'classes\d*\.dex', n) for n in names)}


class Bridge:
    def __init__(self, node, package, script, directory, environment):
        self.lock = threading.Lock()
        self.current = None
        self.cleanup = 'not_requested'
        self.responses = queue.Queue()
        self.process = subprocess.Popen([str(node), str(script), str(package)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=directory, env=environment, start_new_session=True)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            # readline(limit) never buffers unlimited provider output.
            while line := self.process.stdout.readline(MAX_OUTPUT + 1):
                if len(line) > MAX_OUTPUT:
                    self.responses.put(RuntimeError('REA output exceeds retained result budget.'))
                    self.close()
                    return
                try:
                    self.responses.put(json.loads(line))
                except (ValueError, UnicodeError):
                    self.responses.put(RuntimeError('REA protocol output is malformed.'))
                    return
        finally:
            self.responses.put(RuntimeError('REA session ended. Open a new session; nothing was replayed.'))

    def send(self, row):
        with self.lock:
            if self.process.poll() is not None:
                raise RuntimeError('REA session ended; retained handles are no longer live.')
            self.process.stdin.write((json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n').encode())
            self.process.stdin.flush()

    def call(self, row, cancel, timeout=180):
        self.current = row['id']
        self.send(row)
        end, cancelled = time.monotonic() + timeout, False
        try:
            while True:
                if cancel.is_set() and not cancelled:
                    self.send({'action': 'cancel', 'request_id': row['id']})
                    cancelled, end = True, min(end, time.monotonic() + 5)
                if time.monotonic() > end:
                    # A broken provider invalidates the session and handles explicitly.
                    self.close()
                    raise RuntimeError('Cancelled' if cancelled else 'REA deadline exceeded; session closed.')
                try:
                    reply = self.responses.get(timeout=.1)
                except queue.Empty:
                    continue
                if isinstance(reply, Exception):
                    raise reply
                if reply.get('id') != row['id']:
                    self.close()
                    raise RuntimeError('REA response identity mismatch; session closed.')
                if reply.get('error'):
                    raise RuntimeError(reply['error'])
                return reply['result']
        finally:
            self.current = None

    def close(self):
        def group_exists():
            try:
                os.killpg(self.process.pid, 0)
                return True
            except ProcessLookupError:
                return False
        self.cleanup = 'pending'
        try:
            os.killpg(self.process.pid, signal.SIGTERM)
        except ProcessLookupError:
            self.process.wait(timeout=1)
            self.cleanup = 'completed'
            return
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.cleanup = 'uncertain'
                raise RuntimeError('REA cleanup uncertain; process did not exit after TERM/KILL.')
        # Root exit alone does not establish that owned descendants exited.
        if group_exists():
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            end = time.monotonic() + 3
            while group_exists() and time.monotonic() < end:
                time.sleep(.05)
        if self.process.poll() is None or group_exists():
            self.cleanup = 'uncertain'
            raise RuntimeError('REA cleanup uncertain; session cannot be reused.')
        self.cleanup = 'completed'


class Workspace:
    def __init__(self, root, *, package, node, bridge, catalog, authorize,
                 provider_environment=None, readiness=None, provider_artifacts=None, provider_inventory=None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.package, self.node, self.bridge_script = Path(package).resolve(), Path(node).resolve(), Path(bridge).resolve()
        self.catalog = json.loads(Path(catalog).read_text())
        if self.catalog['package']['version'] != VERSION:
            raise ValueError('Catalog release changed.')
        self.tools = {row['name']: row for row in self.catalog['tools']}
        self.authorize = authorize
        # Only trusted server setup can supply this. Browser inputs never become env.
        self.environment = dict(provider_environment or {})
        allowed = {'JAVA_HOME', 'REA_JADX_MCP_JAR', 'REA_JADX_HEAP_MIB',
                   'REA_JADX_ACTIVE_PROCESSOR_COUNT', 'CHROME_EXECUTABLE_PATH',
                   'REA_APKTOOL_COMMAND', 'REA_ADB_PATH', 'GHIDRA_INSTALL_DIR',
                   'REA_BROWSER_EXECUTABLE', 'REA_WABT_BIN_DIRECTORY', 'REA_RIZIN_COMMAND'}
        if set(self.environment) - allowed:
            raise ValueError('Provider environment contains unreviewed settings.')
        self.readiness = dict(readiness or {})
        self.provider_artifacts = dict(provider_artifacts or {})
        self.provider_inventory = list(provider_inventory or [])
        self.lock = threading.RLock()
        self.sessions, self.jobs = {}, {}
        self.stopping = False
        self._recover()
        atexit.register(self.shutdown)

    def _scope(self, sid, actor):
        if not isinstance(sid, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', sid):
            raise ValueError('Invalid conversation identity.')
        if not isinstance(actor, str) or not re.fullmatch(r'[a-f0-9]{64}', actor):
            raise PermissionError('Authenticated actor is required.')
        return digest({'sid': sid, 'actor': actor})

    def _directory(self, scope):
        directory = self.root / scope
        directory.mkdir(mode=0o700, exist_ok=True)
        for child in ['targets', 'reports', 'exports', 'home', 'tmp']:
            (directory / child).mkdir(mode=0o700, exist_ok=True)
        return directory

    def _recover(self):
        for path in self.root.glob('*/reports/*.json'):
            try:
                row = json.loads(path.read_text())
                if row['status'] in {'authorizing', 'running', 'cancelling'}:
                    row.update(status='interrupted', error='Previous process ended; nothing was replayed.', session_live=False)
                    save(path, row)
                elif row.get('session_live'):
                    row.update(session_live=False, session_exit='process_restart')
                    save(path, row)
                self.jobs[row['request_id']] = row
            except (ValueError, KeyError, OSError):
                continue

    def input_roles(self, operation):
        tool = self.tools[operation]
        schema = tool['input_schema']
        roles = {}
        for field in INPUT_FIELDS.get(operation, set()):
            node = schema.get('properties', {}).get(field, {})
            seen = set()
            while '$ref' in node and node['$ref'] not in seen:
                seen.add(node['$ref'])
                node = schema.get('$defs', {}).get(node['$ref'].split('/')[-1], {})
            suffix = '[]' if node.get('type') == 'array' else ''
            role = 'input-directory' if field in {'working_directory', 'application_root'} else 'input-file-or-directory' if field in {'input_path', 'application_path', 'filesystem_observation_paths'} or operation == 'open_binary' and field == 'path' else 'input-file'
            roles[field + suffix] = role
        if operation in OUTPUT_FIELDS:
            field, is_directory = OUTPUT_FIELDS[operation]
            roles[field] = 'output-directory' if is_directory else 'output-file'
        if operation == 'capture_browser_scenario': roles['browser.executable_path'] = 'input-file'
        if operation == 'trace_web_source_location': roles['source_map.path'] = 'input-file'
        if operation == 'trace_web_module_imports': roles['import_map.path'] = 'input-file'
        if operation == 'inspect_keyed_archive': roles['path'] = 'relative-member'
        if operation == 'trace_dylib_resolution': roles['roots[]'] = 'relative-member'
        if operation == 'analyze_javascript_application': roles['source_paths[]'] = 'relative-member'
        if operation == 'binary_session': roles['expected_server_path'] = 'runtime-identity'
        if operation == 'list_jeb_units': roles['parent_unit_path'] = 'engine-unit'
        if operation == 'decompile_jeb_item': roles['unit_path'] = 'engine-unit'
        if tool['kind'] == 'adb-provider' and 'device_path' in schema.get('properties', {}): roles['device_path'] = 'device-path'
        if operation in {'start_frida_session', 'instrument_with_frida'}: roles['program'] = 'device-program'
        return roles

    def catalog_view(self, *, sid=None, actor=None):
        result = copy.deepcopy(self.catalog)
        scope = self._scope(sid, actor) if sid is not None else None
        state = self.sessions.get(scope) or {}
        candidates = (state.get('provider_status') or {}).get('analysis_provider_candidates') or self.provider_inventory
        result['providers'] = [{'id': row['provider']['id'], 'title': row['provider']['name'],
            'available': row['availability']['status'] == 'available', 'detail': row['availability'].get('reason')}
            for row in candidates]
        bridge = state.get('bridge')
        live = bool(bridge and bridge.process.poll() is None and not state.get('cleanup_uncertain'))
        availability = (state.get('availability') or {}) if live else {}
        for row in result['tools']:
            row['input_roles'] = self.input_roles(row['name'])
            row['readiness'] = copy.deepcopy(self.readiness.get(row['name'], {
                'status': 'unverified', 'detail': 'Provider/executor has not been qualified on this host.'}))
            live = availability.get(row['name'])
            # This upstream command admits its explicit path without active native state;
            # generic target_required inventory does not describe its special admission.
            explicit_rizin = row['name'] == 'execute_rizin_command' and 'REA_RIZIN_COMMAND' in self.environment and row['readiness'].get('status') == 'ready'
            if live and not row['readiness'].get('hard_blocked') and not explicit_rizin:
                row['readiness'].update(status='ready' if live['available'] else 'unavailable',
                    detail='Available in this exact active provider/session.' if live['available'] else (live.get('remediation') or live['reason']),
                    availability_reason=live['reason'], live_session_id=state['id'])
        return result

    def import_target(self, *, sid, actor, path):
        scope = self._scope(sid, actor)
        source = Path(path)
        if source.is_dir():
            if (source / 'base.apk').is_file():
                return self.import_apk_set(sid=sid, actor=actor, path=path)
            return self.import_directory(sid=sid, actor=actor, path=path)
        if not source.is_absolute():
            raise ValueError('Select a local analysis artifact by absolute path.')
        # Reject symlinks in every component, not only the final filename.
        directory = self._directory(scope) / 'targets' / str(uuid.uuid4())
        directory.mkdir(mode=0o700)
        suffix = source.suffix.lower() if re.fullmatch(r'\.[a-z0-9]{1,12}', source.suffix.lower()) else '.bin'
        destination = directory / ('artifact' + suffix)
        input_fd = None
        try:
            input_fd = open_selected_file(source)
            before = os.fstat(input_fd)
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_TARGET:
                raise ValueError('Target must be a regular file no larger than 256 MiB.')
            sha, total = hashlib.sha256(), 0
            retained_mode = 0o500 if before.st_mode & 0o111 else 0o400
            with open(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, retained_mode), 'wb') as output:
                while chunk := os.read(input_fd, 65536):
                    total += len(chunk)
                    if total > MAX_TARGET:
                        raise ValueError('Target changed beyond the size budget.')
                    output.write(chunk)
                    sha.update(chunk)
                output.flush()
                os.fsync(output.fileno())
            after = os.fstat(input_fd)
            if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_mode) != (after.st_ino, after.st_size, after.st_mtime_ns, after.st_mode):
                raise ValueError('Target changed while importing; select it again.')
            archive = check_archive(destination) if source.suffix.lower() == '.apk' else None
            manifest = {'schema': 'biggy.rea.target.v3', 'target_id': directory.name,
                'name': source.name, 'path': str(destination), 'sha256': sha.hexdigest(),
                'bytes': total, 'kind': suffix[1:], 'archive': archive, 'mode': retained_mode,
                'scope': scope, 'imported_at': int(time.time())}
            save(directory / 'manifest.json', manifest)
            return manifest
        except Exception:
            destination.unlink(missing_ok=True)
            directory.rmdir()
            raise
        finally:
            if input_fd is not None:
                os.close(input_fd)

    def import_directory(self, *, sid, actor, path):
        """Bounded descriptor traversal into an immutable filesystem snapshot."""
        scope = self._scope(sid, actor)
        source = Path(path)
        if not source.is_absolute() or '..' in source.parts:
            raise ValueError('Choose an absolute application directory.')
        parent = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        destination = None
        try:
            for component in source.parts[1:]:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                os.close(parent)
                parent = child
            destination = self._directory(scope) / 'targets' / str(uuid.uuid4())
            destination.mkdir(mode=0o700)
            tree = destination / ('artifact.app' if source.suffix == '.app' else 'artifact.directory')
            tree.mkdir(mode=0o700)
            files, directories, total = [], [], [0]
            def walk(fd, output, relative='', depth=0):
                if depth > 32:
                    raise ValueError('Application directory exceeds traversal depth.')
                before_directory = os.fstat(fd)
                for name in sorted(os.listdir(fd)):
                    if name in {'.', '..'} or '\\' in name or '\x00' in name:
                        raise ValueError('Unsupported directory entry name.')
                    item = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if stat.S_ISLNK(item.st_mode):
                        raise ValueError('Application directory contains symbolic links; select a regular-file export instead.')
                    if not (stat.S_ISDIR(item.st_mode) or stat.S_ISREG(item.st_mode)):
                        raise ValueError('Application directory contains a non-regular entry.')
                    child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                    try:
                        if stat.S_ISDIR(item.st_mode):
                            directories.append(relative + name)
                            (output / name).mkdir(mode=0o700)
                            walk(child, output / name, relative + name + '/', depth + 1)
                        elif stat.S_ISREG(item.st_mode):
                            if len(files) >= 10000:
                                raise ValueError('Application directory exceeds 10,000 files.')
                            initial = os.fstat(child)
                            sha = hashlib.sha256()
                            retained_mode = 0o500 if initial.st_mode & 0o111 else 0o400
                            with open(os.open(output / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, retained_mode), 'wb') as sink:
                                while chunk := os.read(child, 65536):
                                    total[0] += len(chunk)
                                    if total[0] > MAX_TARGET:
                                        raise ValueError('Application directory exceeds 256 MiB.')
                                    sha.update(chunk)
                                    sink.write(chunk)
                            final = os.fstat(child)
                            if (initial.st_ino, initial.st_size, initial.st_mtime_ns, initial.st_mode) != (final.st_ino, final.st_size, final.st_mtime_ns, final.st_mode):
                                raise ValueError('Application directory file changed while importing.')
                            files.append({'name': relative + name, 'path': str(output / name),
                                'sha256': sha.hexdigest(), 'bytes': final.st_size, 'mode': retained_mode})
                        else:
                            raise ValueError('Application directory contains a non-regular entry.')
                    finally:
                        os.close(child)
                after_directory = os.fstat(fd)
                if (before_directory.st_ino, before_directory.st_mtime_ns) != (after_directory.st_ino, after_directory.st_mtime_ns):
                    raise ValueError('Application directory entries changed during import.')
            walk(parent, tree)
            if not files:
                raise ValueError('Application directory contains no regular files.')
            manifest = {'schema': 'biggy.rea.target.v3', 'target_id': destination.name,
                'name': source.name, 'path': str(tree), 'sha256': digest({'files': files, 'directories': directories}), 'bytes': total[0],
                'kind': 'app' if source.suffix == '.app' else 'directory', 'mode': None, 'files': files, 'directories': directories,
                'archive': None, 'scope': scope, 'imported_at': int(time.time()),
                'limitations': ['Immutable bounded directory copy; symbolic links and non-regular files were refused.']}
            save(destination / 'manifest.json', manifest)
            return manifest
        except Exception:
            if destination:
                import shutil
                shutil.rmtree(destination)
            raise
        finally:
            os.close(parent)

    def import_apk_set(self, *, sid, actor, path):
        """Preserve split APK identities; never merge or claim the base is the whole app."""
        scope = self._scope(sid, actor)
        source = Path(path)
        if not source.is_absolute() or '..' in source.parts:
            raise ValueError('Select an absolute APK-set folder.')
        # Open parent directories through held descriptors; read top-level APKs only.
        parent = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        destination = None
        try:
            for component in source.parts[1:]:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                os.close(parent)
                parent = child
            names = sorted(name for name in os.listdir(parent) if name.lower().endswith('.apk'))
            if 'base.apk' not in names or not 1 <= len(names) <= 64:
                raise ValueError('APK set must contain base.apk and at most 63 split APKs.')
            if any(not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}\.apk', name) for name in names):
                raise ValueError('APK set contains unsupported filenames.')
            destination = self._directory(scope) / 'targets' / str(uuid.uuid4())
            destination.mkdir(mode=0o700)
            files, total = [], 0
            for name in names:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                try:
                    before = os.fstat(fd)
                    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_TARGET:
                        raise ValueError('APK set member exceeds size/type budget.')
                    target = destination / name
                    sha = hashlib.sha256()
                    retained_mode = 0o500 if before.st_mode & 0o111 else 0o400
                    with open(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, retained_mode), 'wb') as output:
                        while chunk := os.read(fd, 65536):
                            total += len(chunk)
                            if total > MAX_TARGET:
                                raise ValueError('Combined APK-set bytes exceed budget.')
                            sha.update(chunk)
                            output.write(chunk)
                        output.flush()
                        os.fsync(output.fileno())
                    after = os.fstat(fd)
                    if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_mode) != (after.st_ino, after.st_size, after.st_mtime_ns, after.st_mode):
                        raise ValueError('APK set changed during import.')
                    files.append({'name': name, 'path': str(target), 'sha256': sha.hexdigest(),
                        'bytes': after.st_size, 'mode': retained_mode, 'archive': check_archive(target)})
                finally:
                    os.close(fd)
            # Reopen each named entry under the same source directory descriptor
            # to detect replacements during the multi-file copy.
            for item in files:
                fd = os.open(item['name'], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                try:
                    sha = hashlib.sha256()
                    while chunk := os.read(fd, 65536):
                        sha.update(chunk)
                    if sha.hexdigest() != item['sha256']:
                        raise ValueError('APK-set member changed during import.')
                finally:
                    os.close(fd)
            manifest = {'schema': 'biggy.rea.target.v3', 'target_id': destination.name,
                'name': source.name, 'path': str(destination / 'base.apk'),
                'sha256': digest(files), 'bytes': total, 'kind': 'apk-set', 'mode': None, 'files': files,
                'archive': None, 'scope': scope, 'imported_at': int(time.time()),
                'limitations': ['JADX observes one selected APK part at a time; base.apk does not include split resources/native code.',
                    'All imported part hashes are retained; the set is not merged, installed or executed.']}
            save(destination / 'manifest.json', manifest)
            return manifest
        except Exception:
            if destination:
                for item in destination.iterdir():
                    item.unlink()
                destination.rmdir()
            raise
        finally:
            os.close(parent)

    def targets(self, *, sid, actor):
        scope = self._scope(sid, actor)
        return [json.loads(p.read_text()) for p in (self._directory(scope) / 'targets').glob('*/manifest.json')]

    def members_page(self, *, sid, actor, target_id, cursor=None, query=''):
        scope = self._scope(sid, actor)
        target = self._target(scope, target_id)
        if target['kind'] not in {'app', 'directory', 'apk-set'}:
            raise ValueError('This target is not a member collection.')
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str) or not re.fullmatch(r'[0-9]{1,6}', cursor):
                raise ValueError('Invalid member cursor.')
            offset = int(cursor)
        rows = [{'relative_path': item['name'], 'kind': 'file', 'sha256': item['sha256'], 'bytes': item['bytes'], 'mode': item['mode']} for item in target['files']]
        rows += [{'relative_path': name, 'kind': 'directory'} for name in target.get('directories', [])]
        if not isinstance(query, str) or len(query) > 200 or '\x00' in query:
            raise ValueError('Member search is limited to200 characters.')
        rows = [row for row in rows if query.casefold() in row['relative_path'].casefold()]
        rows.sort(key=lambda item: item['relative_path'])
        if offset > len(rows):
            raise ValueError('Member cursor is outside this snapshot.')
        return {'target_id': target_id, 'target_sha256': target['sha256'], 'target_kind': target['kind'],
            'members': rows[offset:offset + 100], 'total': len(rows), 'query': query,
            'next_cursor': str(offset + 100) if offset + 100 < len(rows) else None}

    def _target(self, scope, target_id):
        if target_id is None:
            return None
        uuid.UUID(target_id)
        path = self._directory(scope) / 'targets' / target_id / 'manifest.json'
        row = json.loads(path.read_text())
        if row.get('schema') != 'biggy.rea.target.v3':
            raise ValueError('This existing import predates permission binding; explicitly reimport it. Saved reports are unchanged.')
        if row['scope'] != scope or row['target_id'] != target_id:
            raise PermissionError('Target belongs to another conversation.')
        if row['kind'] in {'apk-set', 'directory', 'app'}:
            for item in row['files']:
                if item.get('mode') not in {0o400, 0o500} or file_hash(item['path'], with_mode=True) != (item['sha256'], item['bytes'], item['mode']):
                    raise ValueError('Imported APK-set member changed; execution refused.')
            commitment = digest({'files': row['files'], 'directories': row['directories']}) if row['kind'] in {'directory', 'app'} else digest(row['files'])
            if commitment != row['sha256']:
                raise ValueError('Imported collection identity changed.')
            if row['kind'] in {'directory', 'app'}:
                actual_files, actual_directories = set(), set()
                for child in Path(row['path']).rglob('*'):
                    if child.is_symlink():
                        raise ValueError('Imported directory acquired a symbolic link.')
                    if child.is_file():
                        actual_files.add(str(child))
                    elif child.is_dir():
                        actual_directories.add(str(child.relative_to(row['path'])))
                    else:
                        raise ValueError('Imported directory acquired a non-regular entry.')
                if actual_files != {item['path'] for item in row['files']} or actual_directories != set(row['directories']):
                    raise ValueError('Imported directory entries changed after capture.')
        else:
            sha, size, mode = file_hash(row['path'], with_mode=True)
            if row.get('mode') not in {0o400, 0o500} or (sha, size, mode) != (row['sha256'], row['bytes'], row['mode']):
                raise ValueError('Imported target changed; execution refused.')
        return row

    def _output_path(self, directory, value, *, is_directory, overwrite=False):
        # Exports are separate from saved report JSON and imported/runtime bytes.
        root = directory / 'exports'
        if not isinstance(value, str):
            raise ValueError('Choose a bounded owned export name.')
        name = Path(value).name
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', name):
            raise ValueError('Choose a bounded owned export name.')
        if value != name and value != str(root / name):
            raise ValueError('Outputs must stay in this owner conversation exports folder.')
        fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in root.parts[1:]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
            try:
                existing = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass  # Directory exporters that require an absent destination create it themselves.
            else:
                if is_directory:
                    if not stat.S_ISDIR(existing.st_mode):
                        raise ValueError('Output directory must be an owned directory without symbolic links.')
                    count = [0]
                    def inspect_tree(parent, depth=0):
                        if depth > 32:
                            raise ValueError('Existing output directory is too deeply nested.')
                        for leaf in os.listdir(parent):
                            count[0] += 1
                            if count[0] > 10000:
                                raise ValueError('Existing output directory exceeds the safety bound.')
                            current = os.stat(leaf, dir_fd=parent, follow_symlinks=False)
                            if stat.S_ISDIR(current.st_mode):
                                child = os.open(leaf, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                                try: inspect_tree(child, depth + 1)
                                finally: os.close(child)
                            elif not stat.S_ISREG(current.st_mode):
                                raise ValueError('Existing output directory contains a symbolic link or non-regular entry.')
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try: inspect_tree(child)
                    finally: os.close(child)
                elif not stat.S_ISREG(existing.st_mode):
                    raise ValueError('Output destination must be an owned regular file.')
                elif not overwrite:
                    raise ValueError('Replacing an existing output requires explicit overwrite.')
        finally:
            os.close(fd)
        return str(root / name)

    def _member_path(self, target, relative):
        if not target or target['kind'] not in {'app', 'directory', 'apk-set'}:
            raise ValueError('Member selection requires an imported collection.')
        if not isinstance(relative, str) or not relative or len(relative) > 4096 or PurePosixPath(relative).is_absolute() or '\\' in relative or '\x00' in relative or '..' in PurePosixPath(relative).parts:
            raise ValueError('Member selector cannot escape the imported collection.')
        if relative == '.' and target['kind'] in {'app', 'directory'}:
            return target['path']
        for member in target['files']:
            if member['name'] == relative:
                return member['path']
        if relative in target.get('directories', []):
            return str(Path(target['path']) / relative)
        raise ValueError('Member is not present in this exact immutable collection.')

    def _input_path(self, value, target, *, references=None, scope=None):
        if isinstance(value, list):
            if len(value) > 10000:
                raise ValueError('Input path collection exceeds bound.')
            return [self._input_path(item, target, references=references, scope=scope) for item in value]
        if not isinstance(value, str) or not value or len(value) > 4096 or '\x00' in value:
            raise ValueError('Select an owned immutable input or collection member.')
        selected = target
        if value.startswith('@target:'):
            identity, separator, relative = value[len('@target:'):].partition('#')
            selected = self._target(scope, identity)
            if references is not None:
                references[selected['target_id']] = selected
            return self._member_path(selected, relative) if separator else selected['path']
        if value == '@target' and selected:
            return selected['path']
        if value.startswith('@member:') or value.startswith('@part:'):
            return self._member_path(selected, value.split(':', 1)[1])
        candidates = [selected] if selected else []
        candidates += list((references or {}).values())
        for manifest in candidates:
            paths = [manifest['path'], *[member['path'] for member in manifest.get('files', [])],
                *[str(Path(manifest['path']) / name) for name in manifest.get('directories', [])]]
            if value in paths:
                return value
        raise ValueError('Filesystem inputs require an owned imported target or exact member.')

    def _arguments(self, value, target, directory, depth=0, *, operation=None, references=None, scope=None, active_path=None):
        # Authority is an audited operation/field role, never a substring heuristic.
        # Other fields are typed data: Evidence paths, UI index arrays, URL
        # descriptors, code/arguments and remote program names stay unchanged.
        if not isinstance(value, dict):
            raise ValueError('Operation inputs must be a typed object.')
        schema = self.tools.get(operation, {}).get('input_schema', {})
        if schema.get('additionalProperties') is False and set(value) - set(schema.get('properties', {})):
            raise ValueError('Unknown operation input field.')
        result = copy.deepcopy(value)
        for field in INPUT_FIELDS.get(operation, set()):
            if field in value:
                if operation == 'inspect_plist' and target and target['kind'] in {'app', 'directory'} and isinstance(value[field], str) and not value[field].startswith(('/', '@')):
                    result[field] = self._member_path(target, value[field])
                elif operation == 'capture_process_scenario' and field == 'executable' and isinstance(value[field], str) and value[field] in {'node', '@runtime:node', str(self.node)}:
                    result[field] = str(self.node)
                else:
                    result[field] = self._input_path(value[field], target, references=references, scope=scope)
        for parent in {'capture_browser_scenario': ['browser'], 'trace_web_source_location': ['source_map'], 'trace_web_module_imports': ['import_map']}.get(operation, []):
            if isinstance(value.get(parent), dict):
                field = 'executable_path' if parent == 'browser' else 'path'
                if field in value[parent]:
                    result[parent][field] = self._input_path(value[parent][field], target, references=references, scope=scope)
        if operation in OUTPUT_FIELDS:
            field, is_directory = OUTPUT_FIELDS[operation]
            if field in value:
                result[field] = self._output_path(directory, value[field], is_directory=is_directory, overwrite=value.get('overwrite') is True)
        if operation == 'binary_session' and 'expected_server_path' in value:
            if value['expected_server_path'] != str(self.package / 'scripts/rea.mjs'):
                raise ValueError('Server identity must match the configured trusted REA dispatcher.')
        if operation in {'list_jeb_units', 'decompile_jeb_item'}:
            field = 'parent_unit_path' if operation == 'list_jeb_units' else 'unit_path'
            if field in value and (not isinstance(value[field], str) or not 1 <= len(value[field]) <= 4096 or '\x00' in value[field]):
                raise ValueError('Choose a bounded JEB engine unit selector.')
        if self.tools.get(operation, {}).get('kind') == 'adb-provider' and 'device_path' in value:
            item = value['device_path']
            if not isinstance(item, str) or not item.startswith('/') or '\x00' in item or '..' in PurePosixPath(item).parts:
                raise ValueError('Choose an absolute bounded device path.')
        relative_field = {'inspect_keyed_archive': 'path', 'trace_dylib_resolution': 'roots', 'analyze_javascript_application': 'source_paths'}.get(operation)
        if relative_field and relative_field in value:
            if not target:
                raise ValueError('Relative selectors require the selected imported artifact.')
            if operation == 'inspect_keyed_archive' and active_path and active_path != target['path']:
                member = next((row for row in target.get('files', []) if row['path'] == active_path), None)
                if not member or value[relative_field] not in {'.', Path(active_path).name, member['name']}:
                    raise ValueError('Archive selector must select the exact active collection member.')
                result[relative_field] = Path(active_path).name
                return result
            entries = value[relative_field] if isinstance(value[relative_field], list) else [value[relative_field]]
            for relative in entries:
                if not isinstance(relative, str) or not relative or len(relative) > 4096 or PurePosixPath(relative).is_absolute() or '\\' in relative or '\x00' in relative or '..' in PurePosixPath(relative).parts:
                    raise ValueError('Relative selectors cannot escape the imported artifact.')
                if target['kind'] in {'app', 'directory'}:
                    known = {row['name'] for row in target['files']}
                    if operation == 'analyze_javascript_application':
                        known |= set(target['directories']) | {'.'}
                    if relative not in known:
                        raise ValueError('Relative selector is not in this exact immutable snapshot.')
                elif operation == 'inspect_keyed_archive' and (target['kind'] != 'plist' or relative not in {'.', Path(target['path']).name}):
                    raise ValueError('Select the active standalone plist basename.')
                elif operation == 'trace_dylib_resolution':
                    raise ValueError('Dylib roots require the active imported application bundle.')
        if operation == 'start_rizin_debug_session' and 'inferior_tty' in value:
            raise ValueError('An external terminal path requires an owned qualified terminal; omit inferior_tty.')
        return result

    def _runtime(self):
        metadata = json.loads((self.package / 'package.json').read_text())
        if metadata.get('name') != 'rea-agents' or metadata.get('version') != VERSION:
            raise RuntimeError('Installed REA release changed.')
        files = {'node': self.node, 'bridge': self.bridge_script,
            'python': Path(sys.executable).resolve(), 'executor': Path(__file__).resolve(),
            'authorizer': Path(__file__).with_name('biggy_rea_workspace_core.py').resolve(),
            'http_auth': Path(__file__).with_name('biggy_rea_workspace_http.py').resolve(),
            'package_lock': self.package / 'package-lock.json',
            'dispatcher': self.package / 'scripts/rea.mjs',
            'mcp_entry': self.package / 'dist/mcp/main.js'}
        package_inventory = []
        for directory in ['dist', 'scripts', 'bridge', 'node_modules']:
            for path in sorted((self.package / directory).rglob('*')):
                if path.is_symlink():
                    # npm's own .bin links are not imported by this bridge.
                    if 'node_modules/.bin/' in str(path):
                        continue
                    raise RuntimeError('Runtime contains an unreviewed symbolic link.')
                if path.is_file():
                    package_inventory.append((str(path.relative_to(self.package)), file_hash(path)[0]))
        provider_bytes = {}
        for key in ['REA_JADX_MCP_JAR', 'REA_APKTOOL_COMMAND', 'REA_ADB_PATH', 'REA_BROWSER_EXECUTABLE', 'REA_RIZIN_COMMAND']:
            if key in self.environment:
                provider_bytes[key] = file_hash(self.environment[key])[0]
        for key, path in self.provider_artifacts.items():
            provider_bytes['artifact/' + key] = file_hash(path)[0]
        if 'JAVA_HOME' in self.environment:
            for name in ['bin/java', 'bin/javac', 'lib/modules']:
                provider_bytes['JAVA_HOME/' + name] = file_hash(Path(self.environment['JAVA_HOME']) / name)[0]
        provider_trees = {}
        if 'GHIDRA_INSTALL_DIR' in self.environment:
            root = Path(self.environment['GHIDRA_INSTALL_DIR'])
            inventory = []
            for path in sorted(root.rglob('*')):
                relative = path.relative_to(root)
                if '.gradle' in relative.parts:
                    continue
                if 'build' in relative.parts:
                    index = relative.parts.index('build')
                    if len(relative.parts) <= index + 1 or relative.parts[index + 1] != 'os':
                        continue
                if path.is_symlink():
                    raise RuntimeError('Ghidra runtime contains an unreviewed symbolic link.')
                if path.is_file():
                    inventory.append([str(relative), file_hash(path)[0]])
            provider_trees['ghidra'] = digest(inventory)
        if 'REA_RIZIN_COMMAND' in self.environment:
            root = Path(self.environment['REA_RIZIN_COMMAND']).parent.parent
            inventory = []
            for path in sorted(root.rglob('*')):
                relative = str(path.relative_to(root))
                if path.is_symlink():
                    path.resolve(strict=True).relative_to(root.resolve())
                    inventory.append([relative, 'link', os.readlink(path)])
                elif path.is_file():
                    inventory.append([relative, file_hash(path)[0], stat.S_IMODE(path.stat().st_mode)])
                elif not path.is_dir():
                    raise RuntimeError('Rizin runtime contains a non-regular entry.')
            provider_trees['rizin'] = digest(inventory)
        return {'version': VERSION, 'package': str(self.package), 'package_tree_sha256': digest(package_inventory),
                'paths': {key: {'path': str(path), 'sha256': file_hash(path)[0]} for key, path in files.items()},
                'provider_environment_hash': digest(self.environment), 'provider_bytes': provider_bytes,
                'provider_trees': provider_trees}

    def _persist(self, job):
        save(self._directory(job['scope']) / 'reports' / (job['request_id'] + '.json'),
             {k: v for k, v in job.items() if k != '_cancel'})

    def start(self, *, sid, actor, owner, request_id, operation, arguments, target_id=None, effects_confirmed=False):
        uuid.UUID(request_id)
        scope = self._scope(sid, actor)
        if not isinstance(effects_confirmed, bool):
            raise ValueError('Effect confirmation must be an explicit boolean.')
        if operation not in self.tools or not isinstance(arguments, dict):
            raise ValueError('Select an installed operation and its typed inputs.')
        tool = self.tools[operation]
        ready = next(row['readiness'] for row in self.catalog_view(sid=sid, actor=actor)['tools'] if row['name'] == operation)
        if ready.get('status') != 'ready':
            raise ValueError(ready.get('detail', 'This provider has not been qualified on this host.'))
        if any(tool['effects'].get(key) for key in STATIC_EFFECTS) and not effects_confirmed:
            raise ValueError('Review the operation effects before explicitly starting it.')
        directory = self._directory(scope)
        target = self._target(scope, target_id)
        if target is None and operation in ACTIVE_ARTIFACT:
            previous = (self.sessions.get(scope) or {}).get('active_target')
            if previous:
                target = self._target(scope, previous['target_id'])
        if target is None and operation in {'inspect_managed_artifact', 'inspect_managed_members', 'inspect_managed_native_boundaries'} and 'path' not in arguments:
            previous = (self.sessions.get(scope) or {}).get('managed_target')
            if not previous:
                raise ValueError('Select an imported managed target before using its retained context.')
            target = self._target(scope, previous['target_id'])
        references = {target['target_id']: target} if target else {}
        supplied_arguments = dict(arguments)
        # Explicit path binding prevents managed providers from silently reusing
        # their previously selected assembly when the GUI selects another one.
        if target and operation != 'export_evidence_bundle' and ('path' in tool['input_schema'].get('required', []) or operation in {'inspect_managed_artifact', 'inspect_managed_members', 'inspect_managed_native_boundaries'}) and 'path' not in supplied_arguments:
            supplied_arguments['path'] = '@target'
        prepared_active_path = (self.sessions.get(scope) or {}).get('active_path')
        args = self._arguments(supplied_arguments, target, directory, operation=operation, references=references, scope=scope, active_path=prepared_active_path)
        # The selected target is convenience UI, never authority for an unrelated
        # engine path. Primary path operations must agree with the resolved bytes.
        primary = None if operation in {'inspect_keyed_archive', 'export_evidence_bundle', 'load_frida_script', 'instrument_with_frida'} else next((args[key] for key in PRIMARY_PATHS if isinstance(args.get(key), str)), None)
        if primary:
            actual = next((manifest for manifest in references.values()
                if primary in [manifest['path'], *[part['path'] for part in manifest.get('files', [])], *[str(Path(manifest['path']) / name) for name in manifest.get('directories', [])]]), None)
            if actual is None:
                raise ValueError('Primary artifact path has no imported identity.')
            if target and actual['target_id'] != target['target_id']:
                raise ValueError('Primary artifact path differs from the selected target.')
            target = actual
        if operation == 'open_binary' and (not target or args.get('path') not in [target['path'], *[part['path'] for part in target.get('files', [])], *[str(Path(target['path']) / name) for name in target.get('directories', [])]]):
            raise ValueError('Open binary requires the exact selected target or owned collection member.')
        archive_validation = None
        if operation in ANDROID:
            if not target or not primary or not primary.lower().endswith('.apk'):
                raise ValueError('Select an imported APK file or exact APK collection member.')
            member = next((part for part in target.get('files', []) if part['path'] == primary), None)
            identity = member if member else target if target['kind'] == 'apk' and primary == target['path'] else None
            if identity is None:
                raise ValueError('Android analysis requires an exact imported regular APK file.')
            archive_validation = {'path': primary, 'sha256': identity['sha256'],
                'archive': check_archive(primary)}
        errors = list(Draft202012Validator(tool['input_schema']).iter_errors(args))
        if errors:
            raise ValueError('Check operation inputs: ' + '; '.join(error.message[:200] for error in errors[:3]))
        if len(canonical(args).encode()) > 1048576:
            raise ValueError('Operation inputs exceed budget.')
        with self.lock:
            if request_id in self.jobs:
                old = self.owned(request_id, sid, actor)
                if (old['operation'], old['arguments']) != (operation, args):
                    raise ValueError('Request identity was already used for different inputs.')
                return self.public(old)
            state = self.sessions.setdefault(scope, {'id': str(uuid.uuid4()), 'bridge': None, 'busy': False,
                'active_target': None, 'history_head': None})
            if self.stopping or state.get('closing') or state.get('cleanup_uncertain'):
                raise ValueError('REA session is closing or cleanup is uncertain; no new operation started.')
            if state['busy']:
                raise ValueError('This REA session already has an active operation.')
            if state['bridge'] and state['bridge'].process.poll() is not None:
                raise ValueError('REA session ended. Close it before creating a new one; old handles remain historical.')
            active = state['active_target']
            if operation == 'inspect_keyed_archive' and prepared_active_path != state.get('active_path'):
                raise ValueError('Active member changed while preparing selectors; select it again.')
            if active:
                references[active['target_id']] = active
            native_bound = ready.get('requires_active_target') or tool['kind'] in {'official-proxy', 'enhanced'} or operation in ACTIVE_ARTIFACT | {
                'inspect_macho', 'inspect_signature', 'inspect_plist', 'list_architectures',
                'start_gdb_session', 'binary_session'}
            if native_bound and operation != 'binary_session':
                if not active:
                    raise ValueError('Open the selected target with its native provider first.')
                if target and target['target_id'] != active['target_id']:
                    raise ValueError('Selected artifact differs from the active native target. Explicitly open it first.')
                target = active
                references[active['target_id']] = active
            binding = {'id': state['id'], 'active_target_id': (active or {}).get('target_id'),
                'active_target_manifest_hash': digest(active), 'active_path': state.get('active_path', (active or {}).get('path')) if active else None, 'history_head': state['history_head']}
            job = {'schema': 'biggy.rea.workspace-job.v1', 'request_id': request_id,
                'session_id': sid, 'actor': actor, 'scope': scope, 'rea_session_id': state['id'],
                'operation': operation, 'arguments': args, 'target': target,
                'input_manifests': list(references.values()), 'session_binding': binding,
                **({'archive_validation': archive_validation} if archive_validation else {}),
                'effects': tool['effects'], 'effects_confirmed': bool(effects_confirmed), 'status': 'authorizing', 'created_at': int(time.time()),
                'result': None, 'error': None, 'session_live': True, '_cancel': threading.Event()}
            self.jobs[request_id], state['busy'] = job, True
            timer = state.pop('idle_timer', None)
            if timer:
                timer.cancel()
            state['auth_expires_at'] = owner.get('expires_at', int(time.time()) + 900)
            self._persist(job)
            threading.Thread(target=self._execute, args=(job, state, owner), daemon=True).start()
            return self.public(job)

    def _execute(self, job, state, owner):
        outcome = 'failed'
        try:
            runtime = self._runtime()
            action = {'request_id': job['request_id'], 'session_id': job['session_id'],
                'scope_hash': hashlib.sha256(('biggy:' + job['session_id']).encode()).hexdigest(),
                'owner': owner, 'operation': job['operation'], 'arguments': job['arguments'],
                'arguments_hash': digest(job['arguments']), 'target_manifest': job['target'],
                'target_manifest_hash': digest(job['target']), 'catalog_sha256': self.catalog['catalog_sha256'],
                'input_manifests': job['input_manifests'], 'session_binding': job['session_binding'],
                'postflight': {'operation': 'binary_session', 'arguments': {'expected_package_version': VERSION}},
                'effects': job['effects'], 'effects_confirmed': job['effects_confirmed'], 'rea_session_id': state['id'], 'runtime': runtime,
                'limits': {'wall_seconds': 180, 'max_output_bytes': MAX_OUTPUT},
                'created_at': job['created_at'], 'action': 'execute'}
            if 'archive_validation' in job:
                action['archive_validation'] = job['archive_validation']
            job['core_receipt'] = self.authorize(action)
            if job['_cancel'].is_set():
                raise InterruptedError('Owner cancelled before execution.')
            if self._runtime() != runtime:
                raise RuntimeError('Core-bound runtime changed before execution.')
            if state['bridge'] and state.get('runtime') != runtime:
                state['bridge'].close()
                raise RuntimeError('Persistent REA runtime identity changed. Close this session before continuing.')
            self._target(job['scope'], (job['target'] or {}).get('target_id'))
            for manifest in job['input_manifests']:
                self._target(job['scope'], manifest['target_id'])
            if 'archive_validation' in job and check_archive(job['archive_validation']['path']) != job['archive_validation']['archive']:
                raise RuntimeError('Core-bound APK archive validation changed before execution.')
            if not state['bridge']:
                directory = self._directory(job['scope'])
                env = {'PATH': str(self.node.parent) + ':/usr/bin:/bin',
                    'HOME': str(directory / 'home'), 'TMPDIR': str(directory / 'tmp'),
                    'XDG_CACHE_HOME': str(directory / 'home/cache'), 'REA_LOG_LEVEL': 'error',
                    **self.environment}
                state['bridge'] = Bridge(self.node, self.package, self.bridge_script, directory, env)
                state['runtime'] = runtime
            job['status'] = 'running'
            self._persist(job)
            result = state['bridge'].call({'id': job['request_id'], 'action': 'call',
                'name': job['operation'], 'arguments': job['arguments'], 'timeout_ms': 165000}, job['_cancel'])
            job['result'] = result
            evidence = result.get('structuredContent') or {}
            if job['operation'] in ANDROID | {'decode_android_resources', 'inspect_macho', 'inspect_plist', 'inspect_signature', 'list_architectures'} and not result.get('isError'):
                actual_hash = ((evidence.get('subject') or {}).get('digest') or {}).get('sha256')
                expected_hashes = set()
                if job['operation'] in ANDROID | {'decode_android_resources'}:
                    primary_path = job['arguments'].get('path') or (job['target'] or {}).get('path')
                    for manifest in job['input_manifests']:
                        if manifest['path'] == primary_path and manifest['kind'] not in {'apk-set', 'app', 'directory'}:
                            expected_hashes.add(manifest['sha256'])
                        expected_hashes.update(part['sha256'] for part in manifest.get('files', []) if part['path'] == primary_path)
                else:
                    # Native Evidence describes the active executable/plist, even
                    # when an operation separately reads an owned bundle member.
                    active_manifest = job['target'] or {}
                    active_path = job['session_binding'].get('active_path')
                    if active_manifest.get('kind') in {'app', 'directory', 'apk-set'}:
                        subject_path = (evidence.get('subject') or {}).get('local_path')
                        for part in active_manifest.get('files', []):
                            if part['path'] == active_path or part['path'] == subject_path:
                                expected_hashes.add(part['sha256'])
                        if active_path == active_manifest.get('path') and subject_path == active_path:
                            expected_hashes.update(part['sha256'] for part in active_manifest.get('files', []))
                    elif active_path == active_manifest.get('path'):
                        expected_hashes.add(active_manifest.get('sha256'))
                if not expected_hashes or actual_hash not in expected_hashes:
                    raise RuntimeError('REA evidence artifact identity differs from the authorized bytes. Result retained as failed.')
            self._target(job['scope'], (job['target'] or {}).get('target_id'))
            outcome = 'cancelled' if job['_cancel'].is_set() else ('failed' if result.get('isError') else 'completed')
            if outcome == 'completed':
                if job['operation'] in {'inspect_managed_artifact', 'inspect_managed_members', 'inspect_managed_native_boundaries'}:
                    state['managed_target'] = job['target']
                if job['operation'] == 'open_binary':
                    state['active_target'] = job['target']
                    state['active_path'] = job['arguments']['path']
                elif job['operation'] in {'close_binary', 'execute_rizin_command'}:
                    state['active_target'] = None
                    state['active_path'] = None
                state['history_head'] = digest({'previous': state['history_head'],
                    'request_id': job['request_id'], 'result_hash': digest(result)})
                status_result = result if job['operation'] == 'binary_session' else state['bridge'].call({
                    'id': job['request_id'] + ':postflight', 'action': 'call', 'name': 'binary_session',
                    'arguments': {'expected_package_version': VERSION}, 'timeout_ms': 15000}, job['_cancel'], timeout=20)
                status = (status_result.get('structuredContent') or {}).get('result') or {}
                groups = (status.get('tool_availability') or {}).get('groups') or []
                if sum(len(group['names']) for group in groups) != len(self.tools):
                    raise RuntimeError('REA postflight availability did not cover the exact installed catalog.')
                state['availability'] = {name: group for group in groups for name in group['names']}
                state['provider_status'] = status
                job['provider_status'] = status
        except Exception as exc:
            outcome = 'cancelled' if job['_cancel'].is_set() else 'failed'
            job['error'] = str(exc)[:1200]
        finally:
            if outcome in {'cancelled', 'failed'} and state['bridge']:
                try:
                    state['bridge'].close()
                except RuntimeError as exc:
                    job['error'] = (job.get('error') or '') + ' ' + str(exc)
            with self.lock:
                job['status'] = outcome
                job['finished_at'] = int(time.time())
                job['cleanup'] = state['bridge'].cleanup if state['bridge'] else 'not_started'
                job['session_live'] = bool(state['bridge'] and state['bridge'].process.poll() is None and state['bridge'].cleanup != 'uncertain')
                state['busy'] = False
                self._persist(job)
                if not self.stopping and job['session_live']:
                    delay = max(1, min(900, state['auth_expires_at'] - time.time()))
                    timer = threading.Timer(delay, self._idle_close, args=(job['scope'], state))
                    timer.daemon = True
                    state['idle_timer'] = timer
                    timer.start()

    def _idle_close(self, scope, state):
        with self.lock:
            if self.sessions.get(scope) is not state or state['busy']:
                return
            state['closing'] = True
        try:
            if state['bridge']:
                state['bridge'].close()
        except RuntimeError:
            with self.lock:
                state['cleanup_uncertain'] = True
                state['closing'] = False
            return
        with self.lock:
            if self.sessions.get(scope) is state:
                self.sessions.pop(scope)
            for job in self.jobs.values():
                if job['scope'] == scope and job['rea_session_id'] == state['id']:
                    job['session_live'] = False
                    job['session_exit'] = 'idle_or_auth_expiry'
                    self._persist(job)

    def shutdown(self):
        with self.lock:
            self.stopping = True
            states = list(self.sessions.values())
            for state in states:
                timer = state.pop('idle_timer', None)
                if timer:
                    timer.cancel()
            for job in self.jobs.values():
                if job['status'] in {'authorizing', 'running', 'cancelling'} and '_cancel' in job:
                    job['_cancel'].set()
        for state in states:
            if state['bridge']:
                try:
                    state['bridge'].close()
                except RuntimeError:
                    state['cleanup_uncertain'] = True

    def owned(self, request_id, sid, actor):
        job = self.jobs[request_id]
        if job['scope'] != self._scope(sid, actor):
            raise PermissionError('Result belongs to another authenticated conversation.')
        return job

    def public(self, job):
        return copy.deepcopy({k: v for k, v in job.items() if k not in {'actor', 'scope', '_cancel'}})

    def history(self, *, sid, actor):
        return self.history_page(sid=sid, actor=actor)['jobs']

    def history_page(self, *, sid, actor, cursor=None):
        scope = self._scope(sid, actor)
        ordered = [job for job in sorted(self.jobs.values(),
            key=lambda job: (job['created_at'], job['request_id']), reverse=True) if job['scope'] == scope]
        start = 0
        if cursor:
            uuid.UUID(cursor)
            indexes = [index for index, job in enumerate(ordered) if job['request_id'] == cursor]
            if not indexes:
                raise ValueError('History page cursor is unavailable for this conversation.')
            start = indexes[0] + 1
        page = ordered[start:start + 50]
        result = []
        for job in page:
            row = {key: copy.deepcopy(job.get(key)) for key in ['request_id', 'operation', 'status',
                'created_at', 'finished_at', 'session_live', 'rea_session_id', 'error']}
            target = job.get('target')
            row['target'] = {key: target[key] for key in ['target_id', 'name', 'kind', 'sha256', 'bytes']} if target else None
            row['result_available'] = job.get('result') is not None
            result.append(row)
        return {'jobs': result, 'next_cursor': page[-1]['request_id'] if start + len(page) < len(ordered) else None}

    def cancel(self, *, sid, actor, request_id):
        with self.lock:
            job = self.owned(request_id, sid, actor)
            if job['status'] in {'authorizing', 'running', 'cancelling'}:
                job['_cancel'].set()
                job['status'] = 'cancelling'
                self._persist(job)
            return self.public(job)

    def close_session(self, *, sid, actor):
        scope = self._scope(sid, actor)
        with self.lock:
            state = self.sessions.get(scope)
            if state and state['busy']:
                raise ValueError('Cancel the active operation before closing its session.')
            if state and state.get('idle_timer'):
                state['idle_timer'].cancel()
            if state and state['bridge']:
                state['bridge'].close()
            self.sessions.pop(scope, None)
            for job in self.jobs.values():
                if job['scope'] == scope:
                    job['session_live'] = False
                    self._persist(job)
        return {'closed': True, 'retained_results_preserved': True}
