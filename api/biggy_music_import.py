"""Explicit selected-track imports. No catalog or GET request starts a download."""
import contextlib
from email.utils import parsedate_to_datetime
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import ssl
import struct
import subprocess
import tempfile
import threading
import time
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
import uuid

MUSIC_ROOT = Path('/Users/rick/Media/Music')
STATE_ROOT = Path('/Users/rick/Library/Application Support/BiggyNavidrome/selected-imports')
LIBRARY_DB = Path('/Users/rick/Library/Application Support/BiggyNavidrome/data/navidrome.db')
FFMPEG = '/opt/homebrew/bin/ffmpeg'
FFPROBE = '/opt/homebrew/bin/ffprobe'
MAX_BYTES = 100 * 1024 * 1024
MAX_BATCH = 10
USER_AGENT = 'BiggyMusicImport/1.0 (owner-selected open-license recording import)'
COOLDOWNS = {}
COOLDOWN_DIAGNOSTICS = {}


class ImportFailure(ValueError):
    pass


class SourceHTTPFailure(ImportFailure):
    def __init__(self, message, diagnostics):
        self.diagnostics = diagnostics
        super().__init__(message)


class SourceBusy(SourceHTTPFailure):
    def __init__(self, seconds, diagnostics=None):
        self.retry_at = time.time() + seconds
        evidence = diagnostics or {'response_observed': False, 'cooldown_only': True}
        status = evidence.get('http_status')
        detail = ' (HTTP ' + str(status) + ')' if status else ''
        super().__init__('Source busy' + detail + '; retry after ' + str(max(1, int(seconds))) + ' seconds', evidence)


def response_diagnostics(response, host, redirect_count, started):
    # Persist only typed status/timing and a valid Retry-After value. Never persist
    # arbitrary headers, response bodies, paths, query strings, cookies or tokens.
    value = response.getheader('Retry-After')
    valid = False
    if isinstance(value, str) and len(value) <= 128:
        valid = bool(re.fullmatch(r'[0-9]{1,12}', value))
        if not valid and re.fullmatch(r'(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT', value):
            try:
                valid = parsedate_to_datetime(value).tzinfo is not None
            except (ValueError, TypeError, OverflowError):
                pass
    return {'response_observed': True, 'http_status': response.status,
            'source_host': host, 'redirect_count': redirect_count,
            'elapsed_ms': max(0, int((time.monotonic() - started) * 1000)),
            'retry_after_present': value is not None,
            'retry_after_header': value if valid else None,
            'retry_after_valid': valid}



def fingerprint(row):
    fields = {key: row.get(key) for key in ('id', 'provider', 'provider_item_id', 'sha1', 'size_bytes', 'license_url', 'title', 'artist', 'creator_credit', 'album', 'album_artist')}
    fields['rights'] = row.get('provenance', {}).get('rights_text')
    fields['download_permission'] = row.get('provenance', {}).get('download_permission')
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def secure_directory(path):
    path = Path(path)
    if not path.is_absolute():
        raise ImportFailure('Absolute server directory required')
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        if current.is_symlink():
            raise ImportFailure('Symlink directory refused')
        if not current.exists():
            current.mkdir(mode=0o700)
        if not current.is_dir():
            raise ImportFailure('Invalid import directory')
    return path


def save_json(path, data):
    fd, temp = tempfile.mkstemp(prefix='.job-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(data, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def validated_url(row, raw):
    from api.biggy_music_discovery import commons_media_url, safe_name
    parsed = urlsplit(raw)
    if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port not in (None, 443) or parsed.fragment:
        raise ImportFailure('Unqualified media URL')
    if row['provider'] == 'commons':
        canonical = commons_media_url(raw, row['provider_item_id'])
        if not canonical:
            raise ImportFailure('Unqualified Commons asset')
        return canonical
    if row['provider'] != 'ia' or parsed.query:
        raise ImportFailure('Unqualified provider')
    host = parsed.hostname or ''
    if host != 'archive.org' and not re.fullmatch(r'(?:ia|dn)[0-9]+\.(?:us|eu|ca)\.archive\.org', host):
        raise ImportFailure('Unqualified archive host')
    path = unquote(parsed.path)
    identifier = row['provider_item_id']
    filename = row['filename']
    if not safe_name(filename) or not (path == '/download/' + identifier + '/' + filename or
            re.fullmatch(r'/[0-9]+/items/' + re.escape(identifier) + '/' + re.escape(filename), path)):
        raise ImportFailure('Unqualified archive asset path')
    return raw


def source_url(row):
    if row['provider'] == 'commons':
        raw = row['provenance'].get('canonical_media_url', '')
    else:
        raw = 'https://archive.org/download/' + quote(row['provider_item_id'], safe='') + '/' + quote(row['filename'], safe='/')
    return validated_url(row, raw)


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address):
        super().__init__(host, timeout=20, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        # Connect to the validated address, retaining hostname TLS verification.
        connection = socket.create_connection((self.address, 443), self.timeout)
        self.sock = self._context.wrap_socket(connection, server_hostname=self.host)


def public_addresses(host):
    addresses = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ImportFailure('Nonpublic media address refused')
    return addresses


def download(row, destination, progress):
    url = source_url(row)
    started = time.monotonic()
    for redirect in range(4):
        url = validated_url(row, url)
        parsed = urlsplit(url)
        if COOLDOWNS.get(parsed.hostname, 0) > time.time():
            raise SourceBusy(COOLDOWNS[parsed.hostname] - time.time(),
                             dict(COOLDOWN_DIAGNOSTICS.get(parsed.hostname, {}), response_observed=False, cooldown_only=True))
        addresses = public_addresses(parsed.hostname)
        connection = PinnedHTTPS(parsed.hostname, addresses[0])
        try:
            target = parsed.path + ('?' + parsed.query if parsed.query else '')
            connection.request('GET', target, headers={'User-Agent': USER_AGENT + (' (AI-assisted qualification: GPT-6)' if row['provider'] == 'ia' else ''), 'Accept': 'audio/*, application/ogg', 'Accept-Encoding': 'identity'})
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                if redirect == 3:
                    raise ImportFailure('Too many media redirects')
                url = urljoin(url, response.getheader('Location') or '')
                continue
            if response.status in (429, 503):
                from api.biggy_music_discovery import retry_seconds
                seconds = retry_seconds(response.getheader('Retry-After'))
                COOLDOWNS[parsed.hostname] = time.time() + seconds
                evidence = response_diagnostics(response, parsed.hostname, redirect, started)
                evidence['retry_after_seconds'] = seconds
                COOLDOWN_DIAGNOSTICS[parsed.hostname] = evidence
                raise SourceBusy(seconds, evidence)
            if response.status != 200:
                raise SourceHTTPFailure('Source download refused (HTTP ' + str(response.status) + ')',
                                        response_diagnostics(response, parsed.hostname, redirect, started))
            expected = row['mime']
            mime = (response.getheader('Content-Type') or '').split(';')[0].lower()
            aliases = {'audio/x-wav': 'audio/wav', 'audio/wave': 'audio/wav', 'audio/x-flac': 'audio/flac', 'application/ogg': 'audio/ogg'}
            if aliases.get(mime, mime) != expected or response.getheader('Content-Encoding') not in (None, 'identity'):
                raise ImportFailure('Source returned unexpected audio MIME or encoding')
            size = int(response.getheader('Content-Length') or '0')
            if not 0 < size <= MAX_BYTES or size != row['size_bytes']:
                raise ImportFailure('Source size changed or exceeds limit')
            sha1 = hashlib.sha1()
            sha256 = hashlib.sha256()
            total = 0
            with open(destination, 'xb') as output:
                while chunk := response.read(65536):
                    if time.monotonic() - started > 120:
                        raise ImportFailure('Download time limit exceeded; retry this track')
                    total += len(chunk)
                    if total > MAX_BYTES or total > size:
                        raise ImportFailure('Audio byte limit exceeded')
                    output.write(chunk)
                    sha1.update(chunk)
                    sha256.update(chunk)
                    progress(total, size)
                output.flush()
                os.fsync(output.fileno())
            if total != size or sha1.hexdigest() != row['sha1'].lower():
                raise ImportFailure('Source checksum or byte count changed')
            return {'source_sha256': sha256.hexdigest(), 'source_sha1': sha1.hexdigest(), 'bytes': total, 'resolved_url': url}
        finally:
            connection.close()
    raise ImportFailure('Media redirect failed')


def probe(path):
    result = subprocess.run([FFPROBE, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-show_entries', 'stream=codec_type,codec_name:format=format_name,duration', '-of', 'json', str(path)], capture_output=True, timeout=30, check=True)
    data = json.loads(result.stdout)
    audio = [s for s in data.get('streams', []) if s.get('codec_type') == 'audio']
    if len(audio) != 1 or audio[0].get('codec_name') not in {'mp3', 'vorbis', 'opus', 'flac', 'aac', 'pcm_s16le', 'pcm_s24le', 'pcm_s32le', 'pcm_f32le', 'pcm_f64le', 'pcm_u8'}:
        raise ImportFailure('Unsupported or invalid audio content')
    if not 0 < float(data.get('format', {}).get('duration') or 0) <= 14400:
        raise ImportFailure('Audio duration invalid or exceeds four hours')
    data['streams'] = audio
    return data


def write_wav_id3(path, values):
    """Preserve album artist in a standard RIFF ID3 chunk without changing PCM.

    FFmpeg's WAV INFO tags omit album artist. TagLib/Navidrome reads TPE2.
    Only bounded, freshly generated staging output reaches this function.
    """
    frames = bytearray()
    for key, value in values.items():
        body = b'\x01' + str(value)[:3000].encode('utf-16')
        frames += key.encode('ascii') + struct.pack('>I', len(body)) + b'\x00\x00' + body
    size = len(frames)
    encoded_size = bytes((size >> shift) & 127 for shift in (21, 14, 7, 0))
    tag = b'ID3\x03\x00\x00' + encoded_size + frames
    chunk = b'id3 ' + struct.pack('<I', len(tag)) + tag + (b'\x00' if len(tag) % 2 else b'')
    with path.open('r+b') as handle:
        header = handle.read(12)
        if header[:4] != b'RIFF' or header[8:] != b'WAVE' or path.stat().st_size > MAX_BYTES + 1048576:
            raise ImportFailure('Unsupported staged WAV container')
        handle.seek(0, os.SEEK_END)
        handle.write(chunk)
        size = handle.tell() - 8
        handle.seek(4)
        handle.write(struct.pack('<I', size))


def tag_audio(source, destination, row):
    before = probe(source)
    artist = row.get('artist') or 'Unknown performer'
    album = row.get('album') or row['title'] + ' — ' + row['provider_item_id']
    album_artist = row.get('album_artist') or 'Unknown album artist'
    comment = 'Biggy source SHA1=' + row['sha1'] + '; ' + row['source_url'] + '; ' + row['license_url'] + '; credit=' + row.get('creator_credit', '')
    args = [FFMPEG, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-i', str(source), '-map', '0:a:0', '-c:a', 'copy', '-map_metadata', '0']
    for key, value in {'title': row['title'], 'artist': artist, 'album_artist': album_artist, 'album': album, 'comment': comment, 'copyright': row['license'] + ' ' + row['license_url']}.items():
        args += ['-metadata', key + '=' + str(value)[:3000]]
    args += ['-n', str(destination)]
    subprocess.run(args, capture_output=True, timeout=45, check=True)
    if destination.suffix.lower() == '.wav':
        write_wav_id3(destination, {'TIT2': row['title'], 'TPE1': artist, 'TALB': album, 'TPE2': album_artist,
                                    'TCOP': row['license'] + ' ' + row['license_url']})
    after = probe(destination)
    if before['streams'][0]['codec_name'] != after['streams'][0]['codec_name'] or destination.stat().st_size > MAX_BYTES + 1048576:
        raise ImportFailure('Tagged audio verification failed')
    return {'title': row['title'], 'artist': artist, 'album': album, 'album_artist': album_artist, 'artwork': {'status': 'unqualified', 'display': 'Navidrome native placeholder', 'reason': 'No separately authorized source artwork was supplied; no image was downloaded'}, 'duration': after['format']['duration']}


def library_visibility(relative, database=LIBRARY_DB):
    if not database.is_file():
        return False
    try:
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=1) as connection:
            # Read only the exact imported media path; never account/config tables.
            row = connection.execute('SELECT id FROM media_file WHERE path = ? OR path = ?', (relative, str(MUSIC_ROOT / relative))).fetchone()
        return bool(row)
    except sqlite3.Error:
        return False



def library_details(relative, database=LIBRARY_DB):
    if not database.is_file(): return {}
    try:
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=1) as connection:
            row = connection.execute('SELECT id,album_id FROM media_file WHERE path=? OR path=?', (relative, str(MUSIC_ROOT / relative))).fetchone()
        if row and all(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value) for value in row):
            return {'library_track_id': row[0], 'library_album_id': row[1]}
    except sqlite3.Error: pass
    return {}


def request_scan():
    # Existing fixed local identity only. Failure is reported; no admin escalation.
    params = urlencode({'v': '1.16.1', 'c': 'Biggy', 'f': 'json'})
    request = Request('http://127.0.0.1:4533/biggy-music/rest/startScan.view?' + params, headers={'X-Biggy-Music-User': 'biggy-media'})
    try:
        with urlopen(request, timeout=5) as response:
            data = json.loads(response.read(65536))
        return data.get('subsonic-response', {}).get('status') == 'ok'
    except (OSError, ValueError):
        return False


class Importer:
    def __init__(self, music_root=MUSIC_ROOT, state_root=STATE_ROOT, resolver=None, downloader=download, tagger=tag_audio, visible=library_visibility, scanner=request_scan, details=None):
        self.music_root = Path(music_root)
        self.state_root = Path(state_root)
        self.resolver = resolver
        self.downloader = downloader
        self.tagger = tagger
        self.visible = visible
        self.scanner = scanner
        self.details = details or (library_details if visible is library_visibility else lambda relative: {})
        self.lock = threading.Lock()
        self.active = set()

    def dirs(self):
        secure_directory(self.music_root)
        secure_directory(self.state_root)
        return secure_directory(self.state_root / 'jobs')

    def resolve(self, selection):
        from api import biggy_music_discovery as discovery
        resolve = self.resolver or (lambda provider, identifier: discovery.resolve(provider, identifier, lambda p, u: discovery.CLIENT.get(p, u, fresh=True)))
        rows = resolve(selection['provider'], selection['provider_item_id'])
        row = next((r for r in rows if r['id'] == selection['id']), None)
        if not row or not row['eligible'] or fingerprint(row) != selection['review_fingerprint']:
            raise ImportFailure('Recording metadata or rights changed; search and review again')
        if not re.fullmatch('[a-fA-F0-9]{40}', row.get('sha1', '')) or not 0 < row['size_bytes'] <= MAX_BYTES:
            raise ImportFailure('Verified source checksum and bounded size required')
        source_url(row)  # Validate again at the point of use.
        return row

    def import_one(self, selection, progress=lambda received, size: None):
        from api.biggy_music_discovery import attribution_manifest, AUDIO
        row = self.resolve(selection)
        self.dirs()
        imports = secure_directory(self.music_root / 'Biggy Imports')
        lock_fd = os.open(self.state_root / 'import.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock_fd, 'a') as guard, contextlib.ExitStack() as stack:
            fcntl.flock(guard, fcntl.LOCK_EX)
            # Sidecar identity/checksum prevents a retry from downloading again.
            for metadata in imports.glob('*/attribution.json'):
                if metadata.is_symlink() or metadata.parent.is_symlink():
                    raise ImportFailure('Symlink import entry refused')
                if metadata.stat().st_size > 65536:
                    raise ImportFailure('Import attribution exceeds safe size')
                saved = json.loads(metadata.read_text())
                if saved.get('file_id') == row['id'] and saved.get('source_sha1') == row['sha1'].lower():
                    if not re.fullmatch(r'track\.(?:mp3|ogg|oga|flac|wav|opus|m4a)', str(saved.get('stored_filename', ''))):
                        raise ImportFailure('Invalid stored import filename')
                    audio = metadata.parent / saved['stored_filename']
                    if audio.is_symlink() or not audio.is_file() or audio.stat().st_size > MAX_BYTES + 1048576 or hashlib.sha256(audio.read_bytes()).hexdigest() != saved['stored_sha256']:
                        raise ImportFailure('Existing import needs integrity review; nothing overwritten')
                    relative = str(audio.relative_to(self.music_root))
                    return {'state': 'duplicate', 'path': relative, 'library_visible': self.visible(relative), 'title': row['title'], 'reviewed_attribution': attribution_manifest(row)}
            extension = '.' + row['filename'].rsplit('.', 1)[-1].lower()
            if AUDIO.get(extension) != row['mime']:
                raise ImportFailure('Audio extension/MIME mismatch')
            staging = stack.enter_context(tempfile.TemporaryDirectory(prefix='selected-', dir=self.state_root))
            staging = Path(staging)
            source = staging / ('source' + extension)
            receipt = self.downloader(row, source, progress)
            # Independently verify injected/downloaded bytes before processing.
            if source.stat().st_size != row['size_bytes'] or source.stat().st_size > MAX_BYTES or hashlib.sha1(source.read_bytes()).hexdigest() != row['sha1'].lower():
                raise ImportFailure('Downloaded bytes failed verification')
            tagged = staging / ('track' + extension)
            tags = self.tagger(source, tagged, row)
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            stored = hashlib.sha256(tagged.read_bytes()).hexdigest()
            manifest = attribution_manifest(row)
            manifest.update(imported=True, owner_review_required=False, source_sha1=row['sha1'].lower(), source_sha256=digest,
                            stored_sha256=stored, stored_filename=tagged.name, tags=tags, download_receipt=receipt, imported_at=time.time())
            destination = imports / digest
            if destination.exists() or destination.is_symlink():
                metadata = destination / 'attribution.json'
                if destination.is_symlink() or metadata.is_symlink() or not metadata.is_file():
                    raise ImportFailure('Destination collision; existing music untouched')
                saved = json.loads(metadata.read_text())
                name = str(saved.get('stored_filename', ''))
                if not re.fullmatch(r'track\.(?:mp3|ogg|oga|flac|wav|opus|m4a)', name):
                    raise ImportFailure('Stored import filename invalid')
                existing = destination / name
                if saved.get('source_sha256') != digest or existing.is_symlink() or not existing.is_file() or existing.stat().st_size > MAX_BYTES + 1048576 or hashlib.sha256(existing.read_bytes()).hexdigest() != saved.get('stored_sha256'):
                    raise ImportFailure('Destination integrity check failed; existing music untouched')
                relative = str(existing.relative_to(self.music_root))
                return {'state': 'duplicate', 'path': relative, 'title': row['title'], 'library_visible': self.visible(relative), 'reviewed_attribution': attribution_manifest(row)}
            # Pin the target parent and refuse collision/symlink overwrite.
            directory_fd = os.open(imports, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, directory_fd)
            try:
                os.mkdir(digest, mode=0o755, dir_fd=directory_fd)
            except FileExistsError as error:
                raise ImportFailure('Destination already exists; integrity review required') from error
            dest_fd = os.open(digest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
            stack.callback(os.close, dest_fd)
            try:
                fd = os.open('attribution.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dest_fd)
                with os.fdopen(fd, 'w') as handle:
                    json.dump(manifest, handle, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                # The scanner sees a complete tagged audio file only at this link.
                os.link(tagged, tagged.name, dst_dir_fd=dest_fd, follow_symlinks=False)
            except Exception:
                with contextlib.suppress(OSError):
                    os.unlink('attribution.json', dir_fd=dest_fd)
                    os.rmdir(digest, dir_fd=directory_fd)
                raise
            relative = str((destination / tagged.name).relative_to(self.music_root))
            try:
                scan = self.scanner()
            except Exception:
                scan = False  # Audio is committed; do not report it as lost.
            return {'state': 'imported', 'path': relative, 'title': row['title'], 'library_visible': self.visible(relative), 'scan_requested': scan}

    def submit(self, request_id, selections, retry=False, background=True):
        if not isinstance(request_id, str) or str(uuid.UUID(request_id)) != request_id or not isinstance(selections, list) or not 1 <= len(selections) <= MAX_BATCH:
            raise ImportFailure('Choose one to ten reviewed tracks')
        clean = []
        for item in selections:
            if set(item) != {'provider', 'provider_item_id', 'id', 'review_fingerprint'} or item['provider'] not in ('ia', 'commons'):
                raise ImportFailure('Only reviewed provider IDs are accepted')
            if any(not isinstance(value, str) or len(value) > 500 for value in item.values()) or not re.fullmatch('[a-f0-9]{64}', item['review_fingerprint']):
                raise ImportFailure('Invalid reviewed selection')
            if item['id'] not in [x['id'] for x in clean]:
                clean.append(dict(item))
        jobs = self.dirs()
        path = jobs / (request_id + '.json')
        with self.lock:
            prior = json.loads(path.read_text()) if path.exists() else None
            if prior and prior['selections'] != clean:
                raise ImportFailure('Import request identity already used for other tracks')
            if request_id in self.active:
                return self.status(request_id)
            if self.active:
                raise ImportFailure('Another import is running; wait before starting another selection')
            if prior and not retry:
                return self.status(request_id)
            job = prior or {'id': request_id, 'selections': clean, 'items': [{'id': s['id'], 'state': 'queued'} for s in clean]}
            if retry:
                for item in job['items']:
                    if item['state'] not in ('imported', 'duplicate'):
                        if item.get('retry_at', 0) > time.time():
                            continue
                        item.update(state='queued', error=None)
            job.update(state='running', updated_at=time.time())
            save_json(path, job)
            self.active.add(request_id)
        if background:
            threading.Thread(target=self.run, args=(request_id,), daemon=True).start()
        else:
            self.run(request_id)
        return self.status(request_id)

    def run(self, request_id):
        path = self.state_root / 'jobs' / (request_id + '.json')
        job = json.loads(path.read_text())
        try:
            for selection, item in zip(job['selections'], job['items'], strict=True):
                if item['state'] != 'queued':
                    continue
                item.update(state='downloading', received_bytes=0)
                item.pop('source_diagnostics', None)
                item.pop('retry_at', None)
                save_json(path, job)
                last = [0.0]
                def progress(received, size, item=item, last=last):
                    item.update(received_bytes=received, total_bytes=size)
                    if time.monotonic() - last[0] >= 0.5:
                        save_json(path, job)
                        last[0] = time.monotonic()
                try:
                    item.update(self.import_one(selection, progress))
                except Exception as error:
                    # Do not expose subprocess stderr, URLs with credentials or paths.
                    message = str(error) if isinstance(error, ImportFailure) else 'Import failed safely; retry this selection'
                    item.update(state='failed', error=message)
                    if isinstance(error, SourceHTTPFailure):
                        item['source_diagnostics'] = error.diagnostics
                    if isinstance(error, SourceBusy):
                        item['retry_at'] = error.retry_at
                save_json(path, job)
            job['state'] = 'partial' if any(i['state'] == 'failed' for i in job['items']) else 'complete'
        finally:
            job['updated_at'] = time.time()
            save_json(path, job)
            with self.lock:
                self.active.discard(request_id)

    def recent(self):
        jobs = self.state_root / 'jobs'
        if not jobs.is_dir() or jobs.is_symlink(): return {'jobs': []}
        paths = [p for p in jobs.iterdir() if re.fullmatch(r'[0-9a-f-]{36}\.json', p.name) and p.is_file() and not p.is_symlink()]
        result = []
        for path in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            try:
                if path.stat().st_size > 1048576: continue
                job = self.status(path.stem)
                result.append({'id': job['id'], 'state': job['state'], 'title': next((i.get('title') or i['id'] for i in job.get('items', [])), 'Selected import')})
            except (OSError, ValueError, KeyError): continue
        return {'jobs': result}

    def status(self, request_id):
        if str(uuid.UUID(request_id)) != request_id:
            raise ImportFailure('Invalid import job')
        path = self.state_root / 'jobs' / (request_id + '.json')
        if not path.is_file() or path.is_symlink():
            raise ImportFailure('Import job not found')
        job = json.loads(path.read_text())
        if job['state'] == 'running' and request_id not in self.active:
            job['state'] = 'interrupted'
            for item in job['items']:
                if item['state'] not in ('imported', 'duplicate', 'failed'):
                    item.update(state='failed', error='Server interrupted; explicitly retry to resume safely')
        for item in job['items']:
            if item.get('path'):
                item['library_visible'] = self.visible(item['path'])
                if item['library_visible']: item.update(self.details(item['path']))
                # Retained import identity owns artwork after the discovery menu
                # is closed; no provider request or new import is needed.
                relative = item['path']
                try:
                    if re.fullmatch(r'Biggy Imports/[a-f0-9]{64}/track\.(?:mp3|ogg|oga|flac|wav|opus|m4a)', relative):
                        folder = self.music_root / relative
                        evidence = folder.with_name('attribution.json')
                        if not self.music_root.is_symlink() and not (self.music_root / 'Biggy Imports').is_symlink() and not folder.is_symlink() and not folder.parent.is_symlink() and evidence.is_file() and not evidence.is_symlink() and evidence.stat().st_size <= 1048576:
                            saved = json.loads(evidence.read_text())
                            if saved.get('imported') and saved.get('file_id') == item['id']:
                                attribution = saved.get('attribution', {})
                                artwork = {}
                                art_file = folder.with_name('biggy-artwork.json')
                                cover_file = folder.with_name('cover.png')
                                if art_file.is_file() and not art_file.is_symlink() and art_file.stat().st_size <= 65536 and cover_file.is_file() and not cover_file.is_symlink():
                                    prior = json.loads(art_file.read_text())
                                    if prior.get('track_id') == item['id']:
                                        artwork = {'saved': True, 'credit': str(prior.get('credit', ''))[:1500]}

                                item['saved_record'] = {'id': item['id'], 'provider': saved.get('provider'),
                                    'provider_item_id': saved.get('provider_item_id'), 'title': attribution.get('title') or item.get('title'),
                                    'album': attribution.get('album', ''), 'artist': attribution.get('creator_credit', ''),
                                    'license': attribution.get('license', ''), 'license_url': attribution.get('license_url', ''),
                                    'source_url': attribution.get('source', ''), 'artwork': artwork}
                except (OSError, ValueError, TypeError, KeyError):
                    item['artwork_notice'] = 'Saved image/attribution metadata needs review; import status is retained and existing files are unchanged'
        return job


MANAGER = Importer()


def handle_http(handler, parsed, method, respond):
    prefix = '/biggy-music/discovery/imports'
    try:
        parts = parsed.path.removeprefix(prefix).strip('/').split('/')
        if method == 'GET' and parts == ['recent']:
            return respond(handler, MANAGER.recent())
        if method == 'GET' and len(parts) == 1 and parts[0]:
            return respond(handler, MANAGER.status(parts[0]))
        if method != 'POST' or not handler.headers.get('Origin'):
            return respond(handler, {'error': 'Explicit same-origin Import action required'}, status=405)
        if handler.headers.get('Content-Type', '').split(';')[0] != 'application/json' or handler.headers.get('Transfer-Encoding'):
            raise ImportFailure('JSON selection required')
        size = int(handler.headers.get('Content-Length', '0'))
        if not 1 <= size <= 16384:
            raise ImportFailure('Invalid import selection size')
        data = json.loads(handler.rfile.read(size))
        if parts != [''] and not (len(parts) == 2 and parts[1] == 'retry' and parts[0] == data.get('request_id')):
            raise ImportFailure('Invalid selected import route')
        if set(data) != {'action', 'request_id', 'selections'} or data['action'] != 'import_selected':
            raise ImportFailure('Explicit reviewed selection required')
        job = MANAGER.submit(data['request_id'], data['selections'], retry=parts[-1] == 'retry')
        return respond(handler, job, status=202)
    except (ValueError, TypeError, KeyError) as error:
        return respond(handler, {'error': str(error) if isinstance(error, ImportFailure) else 'Invalid import request'}, status=400)
    except OSError:
        return respond(handler, {'error': 'Import storage unavailable; no existing music was overwritten'}, status=503)
