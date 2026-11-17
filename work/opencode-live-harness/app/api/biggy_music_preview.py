"""User-requested source player pages. Never fetch, store or autoplay audio."""
import html
from urllib.parse import parse_qs, quote

from api import biggy_music_discovery as discovery


def player_document(row):
    preview = row.get('preview') or {}
    if not preview.get('available'):
        raise ValueError('Source playback is unavailable for this recording')
    title = html.escape(row.get('title') or 'Recording')
    if row['provider'] == 'ia' and preview.get('kind') == 'ia_official':
        discovery.validate_id('ia', row['provider_item_id'])
        if not discovery.safe_name(row.get('filename')):
            raise ValueError('Invalid source recording')
        # Documented single-file embed. Autoplay is opt-in at IA; never set it.
        url = 'https://archive.org/embed/' + quote(row['provider_item_id'], safe='') + '/' + quote(row['filename'], safe='/')
        player = '<iframe title="Internet Archive official player" sandbox="allow-scripts allow-same-origin" allow="autoplay \'none\'" referrerpolicy="no-referrer" src="' + html.escape(url, quote=True) + '"></iframe>'
        note = 'Press Play in the official source player. Internet Archive controls stream availability. Listening does not grant download permission.'
    elif row['provider'] == 'commons' and preview.get('kind') == 'commons_licensed' and row.get('eligible'):
        discovery.validate_id('commons', row['provider_item_id'])
        url = discovery.commons_media_url(row.get('provenance', {}).get('canonical_media_url'), row['provider_item_id'])
        if not url:
            raise ValueError('Verified source audio URL unavailable')
        player = '<audio controls preload="none" controlslist="nodownload" src="' + html.escape(url, quote=True) + '"></audio>'
        note = 'Press Play to listen to the licensed source recording. Nothing is imported by this player.'
    else:
        raise ValueError('Unsupported source player')
    return ('<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<style>body{margin:0;padding:8px;background:#09161f;color:#d7e4ec;font:12px/1.45 ui-monospace,monospace}p{margin:0 0 8px}iframe{width:100%;height:120px;border:0}audio{width:100%;min-height:44px}</style>'
            '<body><p>' + title + '</p>' + player + '<p>' + note + '</p></body></html>').encode()


def send_document(handler, document, status=200, retry_after=None):
    handler.send_response(status)
    for name, value in [('Content-Type', 'text/html; charset=utf-8'), ('Content-Length', str(len(document))),
                            ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
                            ('X-Frame-Options', 'SAMEORIGIN'), ('Referrer-Policy', 'no-referrer'),
                            ('Permissions-Policy', 'autoplay=(), camera=(), microphone=(), geolocation=()'),
                            ('Content-Security-Policy', "default-src 'none'; frame-src https://archive.org; media-src https://upload.wikimedia.org; style-src 'unsafe-inline'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'; form-action 'none'")]:
        handler.send_header(name, value)
    # Existing one-shot mechanism for scoped embedded pages; no global
    # security settings or access-control policy is changed.
    handler._skip_default_csp_report_only_once = True
    if retry_after is not None:
        handler.send_header('Retry-After', str(retry_after))
    handler.end_headers()
    handler.wfile.write(document)
    return True


def player_error(handler, message, status, retry_after=None):
    safe = html.escape(str(message), quote=True)
    document = ('<!doctype html><html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                '<style>body{background:#09161f;color:#d7e4ec;font:14px/1.5 ui-monospace,monospace;padding:12px}</style>'
                '<body data-player-error="' + safe + '"><p>Source preview unavailable: ' + safe + '</p>'
                '<p>Your selections and library playback are unchanged. Stop this preview and try Listen again later.</p></body></html>').encode()
    return send_document(handler, document, status, retry_after)


def handle_http(handler, parsed, method, respond, resolve=None):
    if method != 'GET':
        return respond(handler, {'error': 'Source player requires GET'}, status=405)
    try:
        params = parse_qs(parsed.query, max_num_fields=3)
        if set(params) != {'provider', 'id', 'track'} or any(len(v) != 1 for v in params.values()):
            raise ValueError('Source player requires exact provider, item and recording IDs')
        provider, identifier, track = (params[k][0] for k in ('provider', 'id', 'track'))
        discovery.validate_id(provider, identifier)
        if len(track) > 600:
            raise ValueError('Invalid recording ID')
        # Provider IDs only. Fresh metadata revalidates visibility and Commons
        # license evidence, while IA's official player enforces its own access.
        resolver = resolve or (lambda p, i: discovery.resolve(p, i, lambda key, url: discovery.CLIENT.get(key, url, fresh=True)))
        row = next((r for r in resolver(provider, identifier) if r['id'] == track), None)
        if not row:
            raise ValueError('Recording not found at source')
        document = player_document(row)
        return send_document(handler, document)
    except discovery.ProviderBusy as error:
        return player_error(handler, str(error), 429, error.seconds)
    except ValueError as error:
        return player_error(handler, str(error), 400)
    except (OSError, RuntimeError, KeyError, TypeError):
        return player_error(handler, 'Source player temporarily unavailable; library unchanged', 502)
