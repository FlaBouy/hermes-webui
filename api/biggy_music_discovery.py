"""Read-only open music discovery. No audio retrieval or library writes.

Provider IDs are resolved here; the browser cannot supply fetch URLs. Eligibility
is evidence for owner review, never an instruction to download or import.
"""
import copy
import html
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PAGE_SIZE = 5
MAX_AUDIO_BYTES = 100 * 1024 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
AUDIO = {'.mp3': 'audio/mpeg', '.ogg': 'audio/ogg', '.oga': 'audio/ogg',
         '.flac': 'audio/flac', '.wav': 'audio/wav', '.opus': 'audio/ogg', '.m4a': 'audio/mp4'}
IA_FORMATS = {'VBR MP3': 'audio/mpeg', '128Kbps MP3': 'audio/mpeg', '64Kbps MP3': 'audio/mpeg',
              'MP3': 'audio/mpeg', 'Ogg Vorbis': 'audio/ogg', 'Flac': 'audio/flac',
              'WAVE': 'audio/wav', 'WAV': 'audio/wav', 'MPEG-4 Audio': 'audio/mp4'}


def plain(value):
    if isinstance(value, list):
        value = '; '.join(str(x) for x in value)
    return html.unescape(re.sub(r'<[^>]*>', '', str(value or '')))[:3000].strip()


def safe_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 240 and
            not name.startswith('/') and not any(x in name for x in ('\\', '%', '\x00')) and
            not any(ord(x) < 32 for x in name) and all(x not in ('', '.', '..') for x in name.split('/')))


def canonical_license_url(url):
    """Recognize documented CC canonical URLs and their English deed alias only."""
    raw = str(url or '')
    if any(c.isspace() or ord(c) < 32 for c in raw):
        return ''
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ''
    if parsed.scheme not in ('https', 'http') or parsed.netloc.lower() not in ('creativecommons.org', 'www.creativecommons.org') or parsed.query or parsed.fragment:
        return ''
    match = re.fullmatch(r'(/(?:licenses/(?:by|by-sa)/(?:1\.0|2\.0|2\.5|3\.0|4\.0)|publicdomain/(?:zero|mark)/1\.0))(?:/deed\.en|/)?', parsed.path)
    return 'https://creativecommons.org' + match[1] + '/' if match else ''


def license_evidence(url, rights):
    rights = plain(rights)
    if re.search(r'all rights reserved|non.?commercial|no derivatives|copyright retained|composition only|\bby[- ](?:nc|nd)\b', rights, re.I):
        return '', False, 'Conflicting or restrictive rights statement'
    canonical = canonical_license_url(url)
    if not canonical:
        return '', False, 'Recording license needs verification'
    path = urlsplit(canonical).path.rstrip('/')
    cc = re.fullmatch(r'/licenses/(by|by-sa)/(1\.0|2\.0|2\.5|3\.0|4\.0)', path)
    if cc:
        return 'CC ' + cc[1].upper() + ' ' + cc[2], True, 'Item recording license available; owner review required'
    if path == '/publicdomain/zero/1.0':
        return 'CC0 1.0', True, 'Item CC0 declaration available; owner review required'
    if path == '/publicdomain/mark/1.0' and re.search(r'(sound recording|audio recording|this recording).{0,80}(public domain)|public domain.{0,80}(sound recording|audio recording|this recording)', rights, re.I):
        return 'Public-domain recording', True, 'Recording-specific public-domain statement; owner review required'
    return '', False, 'Recording license needs verification'


def commons_media_url(raw, identifier):
    """Validate metadata's original upload URL; remove only known analytics fields.

    This never requests media. Unknown queries/redirects/hosts stay disallowed.
    """
    raw = str(raw or '')
    if any(c.isspace() or ord(c) < 32 for c in raw) or '\\' in raw:
        return ''
    try:
        parsed = urlsplit(raw)
        params = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    except ValueError:
        return ''
    expected = {'utm_source': 'commons.wikimedia.org', 'utm_campaign': 'imageinfo', 'utm_content': 'original'}
    if parsed.scheme != 'https' or parsed.netloc != 'upload.wikimedia.org' or parsed.fragment:
        return ''
    if params and (len(params) != 3 or dict(params) != expected):
        return ''
    if not re.fullmatch(r'/wikipedia/commons/[0-9a-f]/[0-9a-f]{2}/[^/]+', parsed.path):
        return ''
    filename = unquote(parsed.path.rsplit('/', 1)[-1])
    if not safe_name(filename) or '/' in filename or filename.replace(' ', '_') != identifier[5:].replace(' ', '_'):
        return ''
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, '', ''))


def integer(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return 0


def duration_seconds(value):
    text = str(value or '').strip()
    try:
        parts = text.split(':')
        if len(parts) > 3 or any(not re.fullmatch(r'\d+(?:\.\d+)?', part) for part in parts):
            return None
        if len(parts) > 1 and any(float(part) >= 60 for part in parts[1:]):
            return None
        result = 0.0
        for part in parts:
            result = result * 60 + float(part)
        return round(result, 2) if 0 < result <= 86400 else None
    except (ValueError, OverflowError):
        return None


def normalize_ia(identifier, data):
    validate_id('ia', identifier)
    metadata = data.get('metadata') or {}
    if metadata.get('mediatype') not in ('audio', 'etree'):
        return []
    license_url = metadata.get('licenseurl') or ''
    # Multiple licenses require inspection; do not silently choose one.
    if isinstance(license_url, list):
        license_url = license_url[0] if len(license_url) == 1 else ''
    rights = plain(metadata.get('rights'))
    label, allowed, reason = license_evidence(license_url, rights)
    rows = []
    for file in (data.get('files') or [])[:2000]:
        name = file.get('name')
        if not safe_name(name):
            continue
        ext = '.' + name.rsplit('.', 1)[-1].lower()
        if ext not in AUDIO:
            continue
        size = integer(file.get('size'))
        # A filename alone cannot prove audio. Require the provider's format/MIME
        # to agree with the extension within an explicitly audio item.
        declared = str(file.get('mime') or '')
        declared_mime = declared if declared in set(AUDIO.values()) else IA_FORMATS.get(str(file.get('format') or ''), '')
        audio_verified = declared_mime == AUDIO[ext] and (not declared or declared == declared_mime)
        eligible = allowed and audio_verified and 0 < size <= MAX_AUDIO_BYTES and not file.get('private')
        performer = plain(file.get('performer') or metadata.get('performer'))
        rows.append({'id': 'ia:' + identifier + ':' + name, 'provider': 'ia', 'provider_item_id': identifier,
                     'title': plain(file.get('title')) or name, 'artist': performer,
                     'performer': performer or 'Unknown', 'creator_credit': plain(metadata.get('creator')),
                     'album': plain(metadata.get('album') or metadata.get('title')),
                     'album_artist': plain(metadata.get('albumartist') or metadata.get('album_artist')),
                     'duration_seconds': duration_seconds(file.get('length')), 'source_format': plain(file.get('format')),
                     'quality': '; '.join(k + ': ' + plain(file[k]) for k in ('bitrate', 'samplerate', 'bits') if file.get(k)),
                     'source_notes': plain(metadata.get('description'))[:500],
                     'preview': {'available': bool(audio_verified and not file.get('private') and not data.get('is_dark') and not metadata.get('access-restricted-item')),
                                 'kind': 'ia_official', 'label': 'Internet Archive official player'}, 'genre': plain(metadata.get('subject')),
                     'source': 'Internet Archive', 'source_url': 'https://archive.org/details/' + quote(identifier),
                     'license': label or 'Unverified', 'license_url': canonical_license_url(license_url), 'eligible': bool(eligible),
                     'eligibility_reason': reason if eligible or not allowed else 'Provider audio format, privacy or size needs verification',
                     'download_enabled': False, 'filename': name, 'mime': declared_mime, 'size_bytes': size,
                     'sha1': str(file.get('sha1') or ''),
                     'provenance': {'metadata_url': 'https://archive.org/metadata/' + quote(identifier),
                                    'rights_text': rights, 'license_evidence': str(license_url), 'scope': 'audio item',
                                    'provider_format': plain(file.get('format')), 'creator_credit': plain(metadata.get('creator')),
                                    'album_evidence': plain(metadata.get('album') or metadata.get('title')),
                                    'album_artist_evidence': plain(metadata.get('albumartist') or metadata.get('album_artist')),
                                    'performer_evidence': performer, 'credit_role': 'performer explicit; creator role unspecified',
                                    'observed_at': datetime.now(timezone.utc).isoformat()}})
    return rows


def normalize_commons(page):
    identifier = page.get('title') or ''
    validate_id('commons', identifier)
    info = (page.get('imageinfo') or [{}])[0]
    meta = info.get('extmetadata') or {}
    def value(key):
        return plain((meta.get(key) or {}).get('value'))
    url = value('LicenseUrl')
    rights = '; '.join(filter(None, [value('Copyrighted'), value('Restrictions'), value('UsageTerms'), value('LicenseShortName'), value('Permission')]))
    label, allowed, reason = license_evidence(url, rights)
    canonical_media = commons_media_url(info.get('url'), identifier)
    provider_mime = str(info.get('mime') or '')
    mediatype = str(info.get('mediatype') or '')
    mime = 'audio/ogg' if provider_mime == 'application/ogg' and mediatype == 'AUDIO' and canonical_media else provider_mime
    extension = '.' + identifier.rsplit('.', 1)[-1].lower()
    audio_verified = mime in set(AUDIO.values()) and mediatype in ('', 'AUDIO') and AUDIO.get(extension) == mime
    size = integer(info.get('size'))
    eligible = allowed and bool(canonical_media) and audio_verified and 0 < size <= MAX_AUDIO_BYTES and not value('Restrictions')
    credit = value('Credit')
    performer = value('Performer')
    performer_evidence = performer
    # Exact role-bearing Credit text in the captured Bach recording. Do not
    # infer performer from Artist, a username, filename, Own work or composer.
    performance = re.fullmatch(r'\(?(?:(?:Piano )?Performance|Performed) by ([^()\n]{1,200})\)?', credit, re.I)
    if not performer and performance:
        performer = performance[1].strip()
        performer_evidence = credit
    return {'id': 'commons:' + identifier, 'provider': 'commons', 'provider_item_id': identifier,
            'title': value('ObjectName') or identifier.removeprefix('File:'), 'artist': performer,
            'performer': performer or 'Unknown', 'creator_credit': value('Artist'),
            'album': '', 'genre': '', 'duration_seconds': duration_seconds(info.get('duration') or value('Duration')),
            'source_format': provider_mime, 'quality': '', 'source_notes': value('ImageDescription')[:500],
            'preview': {'available': bool(eligible), 'kind': 'commons_licensed', 'label': 'Licensed Commons audio'},
            'source': 'Wikimedia Commons',
            'source_url': 'https://commons.wikimedia.org/wiki/' + quote(identifier, safe=':'),
            'license': label or 'Unverified', 'license_url': canonical_license_url(url), 'eligible': bool(eligible),
            'eligibility_reason': reason if eligible or not allowed else 'File URL, audio MIME or size needs verification',
            'download_enabled': False, 'filename': identifier.removeprefix('File:'), 'mime': mime,
            'size_bytes': size, 'sha1': str(info.get('sha1') or ''),
            'provenance': {'metadata_url': 'https://commons.wikimedia.org/w/api.php?' + urlencode({'action': 'query', 'titles': identifier, 'prop': 'imageinfo', 'iiprop': 'url|mime|mediatype|size|sha1|extmetadata', 'format': 'json'}),
                           'rights_text': rights, 'license_evidence': url, 'scope': 'audio file',
                           'media_url_evidence': str(info.get('url') or ''), 'canonical_media_url': canonical_media,
                           'provider_mime': provider_mime, 'provider_mediatype': mediatype,
                           'creator_credit': value('Artist'), 'recording_credit': credit, 'attribution_credit': value('Attribution'),
                           'performer_evidence': performer_evidence, 'credit_role': 'performer explicit; Artist role unspecified',
                           'observed_at': datetime.now(timezone.utc).isoformat()}}


def deduplicate(rows):
    seen = set()
    result = []
    for row in rows:
        sha1 = row.get('sha1', '')
        key = 'sha1:' + sha1.lower() if re.fullmatch(r'[0-9a-fA-F]{40}', sha1) else row['id']
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def validate_id(provider, identifier):
    valid = (provider == 'ia' and isinstance(identifier, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', identifier))
    valid = valid or (provider == 'commons' and isinstance(identifier, str) and identifier.startswith('File:') and safe_name(identifier[5:]) and len(identifier) < 240)
    if not valid:
        raise ValueError('Invalid provider item ID')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Provider redirect refused')


def fetch_json(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.query and any(ord(c) < 32 for c in parsed.query) or parsed.fragment:
        raise ValueError('Invalid provider metadata URL')
    if not ((parsed.netloc == 'archive.org' and (parsed.path == '/advancedsearch.php' or re.fullmatch(r'/metadata/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', parsed.path))) or
            (parsed.netloc == 'commons.wikimedia.org' and parsed.path == '/w/api.php')):
        raise ValueError('Unrecognized provider metadata URL')
    request = Request(url, headers={'User-Agent': 'BiggyMusicDiscovery/0.1 (metadata-only owner-reviewed POC)' + (' (AI-assisted qualification: GPT-6)' if parsed.netloc == 'archive.org' else ''), 'Accept': 'application/json'})
    with build_opener(NoRedirect()).open(request, timeout=8) as response:
        if response.headers.get_content_type() != 'application/json':
            raise ValueError('Provider returned non-JSON metadata')
        body = response.read(MAX_JSON_BYTES + 1)
    if len(body) > MAX_JSON_BYTES:
        raise ValueError('Provider metadata exceeds size limit')
    data = json.loads(body)
    if not isinstance(data, dict) or data.get('error'):
        raise ValueError('Provider metadata unavailable')
    return data


def retry_seconds(value):
    try:
        return max(1, int(value))
    except (ValueError, TypeError, OverflowError):
        try:
            return max(1, int((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()) + 1)
        except (ValueError, TypeError, OverflowError):
            return 60


class ProviderBusy(RuntimeError):
    def __init__(self, seconds):
        self.seconds = max(1, int(seconds) + 1)
        super().__init__('Provider busy; try again later')


class MetadataClient:
    def __init__(self, fetch=fetch_json, clock=time.monotonic, sleeper=time.sleep):
        self.fetch = fetch
        self.clock = clock
        self.sleeper = sleeper
        self.cache = OrderedDict()
        self.next_request = {}
        self.cooldown = {}
        self.lock = threading.Lock()

    def get(self, provider, url, fresh=False):
        with self.lock:
            now = self.clock()
            if self.cooldown.get(provider, 0) > now:
                raise ProviderBusy(self.cooldown[provider] - now)
            cached = self.cache.get(url)
            if not fresh and cached and cached[0] > now:
                self.cache.move_to_end(url)
                return copy.deepcopy(cached[1])
            wait = self.next_request.get(provider, 0) - now
            if wait > 0:
                self.sleeper(min(wait, 1))
            self.next_request[provider] = self.clock() + 1
            try:
                data = self.fetch(url)
            except HTTPError as exc:
                if exc.code in (429, 503):
                    seconds = retry_seconds(exc.headers.get('Retry-After'))
                    self.cooldown[provider] = self.clock() + seconds
                    raise ProviderBusy(seconds) from None
                raise RuntimeError('Provider request failed') from None
            self.cache[url] = (self.clock() + 60, copy.deepcopy(data))
            while len(self.cache) > 128:
                self.cache.popitem(last=False)
            return data


CLIENT = MetadataClient()


def validate_search(provider, field, query, page):
    if provider not in ('ia', 'commons') or field not in ('artist', 'song', 'album', 'genre'):
        raise ValueError('Choose an enabled provider and search type')
    if not isinstance(query, str) or not query.strip() or len(query) > 160 or any(ord(c) < 32 for c in query):
        raise ValueError('Enter a search between 1 and 160 characters')
    if type(page) is not int or not 0 <= page <= 99:
        raise ValueError('Invalid search page')


def collection_evidence(metadata, get):
    collections = metadata.get('collection') or []
    if isinstance(collections, str):
        collections = [collections]
    evidence = []
    for identifier in collections[:2]:
        if not isinstance(identifier, str) or identifier.startswith('fav-'):
            continue
        try:
            validate_id('ia', identifier)
            data = get('ia', 'https://archive.org/metadata/' + quote(identifier))
            item = data.get('metadata') or {}
            if item.get('mediatype') != 'collection':
                continue
            evidence.append({'identifier': identifier, 'title': plain(item.get('title')),
                             'url': 'https://archive.org/details/' + quote(identifier),
                             'rights_text': plain(item.get('rights'))[:1000],
                             'rights_sha256': hashlib.sha256(str(item.get('rights') or '').encode()).hexdigest(),
                             'parent_collections': item.get('collection') or [],
                             'license_url': canonical_license_url(item.get('licenseurl')),
                             'description': plain(item.get('description'))[:600]})
        except (ValueError, OSError, RuntimeError):
            evidence.append({'identifier': identifier, 'unavailable': True})
    return evidence


def apply_artist_download_policy(rows, metadata, policies):
    """One audited non-CC policy, never generic collection membership.

    Jack Johnson's Archive artist permission and current official taping policy
    permit noncommercial sharing of audience recordings. Board/matrix/venue
    exceptions are excluded; a changed policy digest requires a new review.
    """
    collections = metadata.get('collection') or []
    if isinstance(collections, str): collections = [collections]
    source = plain(metadata.get('source'))
    policy = next((p for p in policies if p.get('identifier') == 'JackJohnson'), {})
    allowed = (plain(metadata.get('creator')).casefold() == 'jack johnson' and 'JackJohnson' in collections
               and policy.get('rights_sha256') == '8121a84b72efb2321de41858bb49698cdbeb7a61a29af7f35fcb854d564a8c48'
               and 'etree' in policy.get('parent_collections', []) and not plain(metadata.get('rights'))
               and re.search(r'\b(?:audience|aud)\b', source, re.I)
               and not re.search(r'\b(?:sbd|soundboard|matrix|radio|restricted|no taping|not permitted)\b', source + ' ' + plain(metadata.get('rights')), re.I))
    if not allowed: return
    for row in rows:
        if (not row['eligible'] and row.get('preview', {}).get('available')
                and 0 < row['size_bytes'] <= MAX_AUDIO_BYTES and row['license'] == 'Unverified'):
            row.update(eligible=True, license='Artist-authorized personal download', license_url='https://archive.org/details/JackJohnson',
                       eligibility_reason='Audited Jack Johnson audience-recording policy: personal noncommercial use; owner review required')
            row['provenance']['download_permission'] = {'kind':'artist-policy','collection':'JackJohnson','policy_sha256':policy['rights_sha256'],
                'scope':'live audience recording; personal noncommercial download only', 'recording_source':source,
                'policy_url':'https://archive.org/details/JackJohnson','artist_policy_url':'https://jackjohnsonmusic.com/taping-photo-policy/'}


def resolve(provider, identifier, get=None):
    validate_id(provider, identifier)
    get = get or CLIENT.get
    if provider == 'ia':
        data = get(provider, 'https://archive.org/metadata/' + quote(identifier))
        rows = normalize_ia(identifier, data)
        policies = collection_evidence(data.get('metadata') or {}, get) if rows and not any(row['eligible'] for row in rows) else []
        apply_artist_download_policy(rows, data.get('metadata') or {}, policies)
        for row in rows:
            row['provenance']['collection_evidence'] = policies
            row['permission_summary'] = (row['eligibility_reason'] if row['eligible'] else
                                         'Import held: item recording permission not established. Collection membership alone is not permission.')
        from api.biggy_music_import import fingerprint
        for row in rows:
            row['review_fingerprint'] = fingerprint(row)
        return rows
    url = 'https://commons.wikimedia.org/w/api.php?' + urlencode({'action': 'query', 'format': 'json', 'titles': identifier, 'prop': 'imageinfo', 'iiprop': 'url|mime|mediatype|size|sha1|extmetadata', 'maxlag': 5})
    data = get(provider, url)
    rows = [normalize_commons(p) for p in data.get('query', {}).get('pages', {}).values() if p.get('imageinfo')]
    from api.biggy_music_import import fingerprint
    for row in rows:
        row['review_fingerprint'] = fingerprint(row)
    return rows


def search(provider, field, query, page=0, get=None):
    validate_search(provider, field, query, page)
    get = get or CLIENT.get
    query = query.strip()
    rows = []
    more = False
    if provider == 'ia':
        escaped = query.replace('\\', '\\\\').replace('"', '\\"')
        key = {'artist': 'creator', 'song': 'title', 'album': 'title', 'genre': 'subject'}[field]
        url = 'https://archive.org/advancedsearch.php?' + urlencode({'q': f'(mediatype:audio OR mediatype:etree) AND {key}:"{escaped}"', 'fl[]': 'identifier', 'rows': PAGE_SIZE, 'page': page + 1, 'output': 'json'})
        data = get(provider, url).get('response') or {}
        for doc in (data.get('docs') or [])[:PAGE_SIZE]:
            rows.extend(resolve(provider, doc.get('identifier', ''), get))
        more = integer(data.get('numFound')) > (page + 1) * PAGE_SIZE
        note = 'Song and Album search item titles; file titles and album tagging vary.'
    else:
        # Quote user text so search operators cannot change the bounded audio namespace.
        term = query.replace('"', ' ')
        url = 'https://commons.wikimedia.org/w/api.php?' + urlencode({'action': 'query', 'format': 'json', 'generator': 'search', 'gsrsearch': f'filetype:audio "{term}"', 'gsrnamespace': 6, 'gsrlimit': PAGE_SIZE, 'gsroffset': page * PAGE_SIZE, 'prop': 'imageinfo', 'iiprop': 'url|mime|mediatype|size|sha1|extmetadata', 'maxlag': 5})
        data = get(provider, url)
        pages = (data.get('query') or {}).get('pages') or {}
        rows = [normalize_commons(p) for p in list(pages.values())[:PAGE_SIZE] if p.get('imageinfo')]
        more = bool(data.get('continue'))
        note = 'Commons searches file descriptions for every selector; artist, album and genre tags are often absent.'
    from api.biggy_music_import import fingerprint
    for row in rows:
        row['review_fingerprint'] = fingerprint(row)
    return {'results': deduplicate(rows)[:100], 'page': page, 'next_page': page + 1 if more and page < 99 else None,
            'provider': provider, 'query_url': url, 'note': note, 'poc': True, 'imports_enabled': True}


def attribution_manifest(row):
    return {'schema': 'biggy_music_attribution_v1', 'imported': False, 'owner_review_required': True,
            'provider': row['provider'], 'provider_item_id': row['provider_item_id'], 'file_id': row['id'],
            'attribution': {'title': row['title'], 'creator': row.get('creator_credit') or row['artist'],
                            'album': row.get('album', ''), 'album_artist': row.get('album_artist', ''),
                            'creator_credit': row.get('creator_credit', ''), 'performer': row.get('performer', 'Unknown'),
                            'recording_credit': row['provenance'].get('recording_credit', ''), 'source': row['source_url'],
                            'license': row['license'], 'license_url': row['license_url']},
            'provenance': row['provenance'], 'sha1': row['sha1'], 'size_bytes': row['size_bytes']}


def handle_http(handler, parsed, method, respond):
    if method != 'GET':
        return respond(handler, {'error': 'Music discovery is read-only; downloads and imports are disabled'}, status=405)
    try:
        params = parse_qs(parsed.query, max_num_fields=8)
        if any(len(v) != 1 for v in params.values()):
            raise ValueError('Repeated parameters are unsupported')
        def arg(key, default=''):
            return params.get(key, [default])[0]
        if parsed.path == '/biggy-music/discovery/search':
            if set(params) - {'provider', 'field', 'q', 'page'}:
                raise ValueError('Unknown search parameter')
            result = search(arg('provider'), arg('field'), arg('q'), int(arg('page', '0')))
        elif parsed.path == '/biggy-music/discovery/resolve':
            if set(params) - {'provider', 'id'}:
                raise ValueError('Unknown item parameter')
            rows = resolve(arg('provider'), arg('id'))
            result = {'results': rows, 'sidecars': [attribution_manifest(r) for r in rows], 'imports_enabled': True}
        else:
            return respond(handler, {'error': 'Unknown discovery endpoint'}, status=404)
        return respond(handler, result)
    except ProviderBusy as exc:
        return respond(handler, {'error': str(exc), 'retry_after': exc.seconds}, status=429)
    except ValueError as exc:
        return respond(handler, {'error': str(exc)}, status=400)
    except (OSError, RuntimeError, KeyError, TypeError):
        return respond(handler, {'error': 'Provider unavailable. Try again later; library unchanged.'}, status=502)
