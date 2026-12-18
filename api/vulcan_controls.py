"""VulcanPrint inside the Biggy GUI: the VULCAN page (Rick 2026-12-14 10:06, 10:51, 11:10, 11:22, 11:28).

The page is VulcanPrint (OctoPrint 2.0.3 on the K8, http://192.168.0.127:5000) laid out as VulcanPrint is: Connection,
State and Files on the left; Temperature, Control, GCode Viewer, Terminal and Timelapse tabs on the right. Every call
goes through here with Rick's VulcanPrint key, which never reaches the browser.

GET  /api/biggy/printer/vulcan?part=live|setup|history|toolpath|terminal|timelapse_file
GET  /api/biggy/printer/camera                      one JPEG from the C920, proxied
POST /api/biggy/printer/vulcan          {"op": ..., "confirm": true}
POST /api/biggy/printer/vulcan/upload?name=...      raw G-code body -> VulcanPrint local storage

Gates (server side, whatever the page shows):
  always       connect, disconnect, select, delete, upload, timelapse settings/delete   (no heat, no motion)
  commissioned (HEPH_ENDER_CONTROLS=commissioned, Rick's call): print, pause, resume, cancel, temperatures, home, jog,
               extrude, fan, motors off, feed rate, flow rate, terminal commands
  never mid-job: connect changes, disconnect, select, delete, upload over the job file, temps/motion/extrude/fan/motors,
               terminal; pause/resume/cancel and feed/flow rate are the mid-job controls
  ranges:      nozzle 0-260 C, bed 0-100 C, jog 0.1/1/10/100 mm (Z at most 10), extrude 1-50 mm at 170 C or hotter,
               feed 50-200 %, flow 75-125 %, terminal one line of at most 96 characters, no line breaks
"""
import base64
import bisect
import io
import json
import math
import os
import re
import socket
import struct
import threading
import time
from array import array
from urllib import error, parse, request

from api import printer_bridge as pb

CAMERA_URL = 'http://192.168.0.127:8080/snapshot'
IDLE = ('Operational', 'Offline', 'Closed')


def is_idle(state):
    return state in IDLE or state.startswith(('Error', 'Offline after error', 'Closed with error'))
LIMITS = {'tool': 260, 'bed': 100}
JOG_STEPS = (0.1, 1.0, 10.0, 100.0)
Z_MAX_STEP = 10.0
MIN_EXTRUDE_C = 170
GCODE_EXT = ('.gcode', '.gco', '.g')
MAX_UPLOAD = 200 * 1024 * 1024
MAX_PARSE = 150 * 1024 * 1024
SPIRAL_SLOPE = 0.02                  # mm of rise per mm of travel: steeper is an entry ramp, not a vase wall
SPIRAL_BAND = 0.2                   # mm: vase-mode walls are grouped in bands this tall
MAX_FRAME = 4 * 1024 * 1024
FIXED_GCODE = {'fan_on': 'M106 S255', 'fan_off': 'M107', 'motors_off': 'M18'}
_lock = pb.CMD_LOCK               # shared with K8 power (printer_bridge.host_power)
_last = {'at': 0.0}


def commissioned():
    return os.environ.get('HEPH_ENDER_CONTROLS') == 'commissioned'


def armed():
    """Machine control is open: commissioned AND Rick's Lockout off (review 79). Every gate that lets G-code reach the
    printer, directly or through VulcanPrint's events and connect scripts, uses this, not commissioning alone."""
    from api import vulcan_lockout
    return commissioned() and not vulcan_lockout.engaged()


def _lock_fields():
    """For the page: 'commissioned' is the effective state (commissioned AND Rick's Lockout off, Rick 2026-12-15)."""
    from api import vulcan_lockout
    lv = vulcan_lockout.view()
    return {'commissioned': commissioned() and not lv['engaged'], 'commissionedEnv': commissioned(), 'lockout': lv}


def _open(method, path, body=None, headers=None, timeout=10):
    """Raw call to VulcanPrint with Rick's key. path is relative to the server root."""
    key = pb.api_key()
    if not key:
        raise ValueError('Unconfigured')
    hdrs = {'X-Api-Key': key}
    hdrs.update(headers or {})
    data = body
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode()
        hdrs['Content-Type'] = 'application/json'
    req = request.Request(pb.base_url() + '/' + path.lstrip('/'), data=data, headers=hdrs, method=method)
    return request.build_opener(request.ProxyHandler({}), pb.NoRedirect).open(req, timeout=timeout)


_budget = threading.local()        # per request: monotonic deadline after which no command is sent


class Late(Exception):
    pass


class Changed(Exception):
    pass


class NoReply(Exception):
    pass


def _job_now():
    t0, w0 = time.monotonic(), time.time()
    with _open('GET', 'api/job', timeout=5) as r:
        jd = json.loads(r.read(4_000_000) or b'{}')
    if isinstance(jd, dict):
        jd['_at'], jd['_wall'] = t0, w0  # when the read started (orders observations, dates the run start)
    return jd


def _st(jd):
    return jd.get('state') or ''


def api(method, path, body=None, timeout=10):
    dl = getattr(_budget, 'deadline', None)
    guard = None
    if method != 'GET' and dl is not None:
        guard = getattr(_budget, 'guard', None)
        if getattr(_budget, 'unlocked', False):     # review 92: Lockout is read again right before the write too
            g1 = guard
            guard = lambda jd, g1=g1: (g1(jd) if g1 is not None else True) and armed()   # review 94: Lockout read last
        if guard is not None:                # the state is read again right before every write
            try:
                ok = guard(_job_now())
            except Exception:
                ok = False
            if not ok:
                raise Changed()
        left = dl - time.monotonic()
        if left <= 0:
            raise Late()
        timeout = min(timeout, left + 4)     # the send and its reply finish before the page gives up at 20 s
    if method == 'GET' or dl is None:
        with _open(method, 'api/' + path, body, timeout=timeout) as r:
            raw = r.read(4_000_000)
        return json.loads(raw) if raw else {}
    if not _inflight.acquire(timeout=max(0.0, dl - time.monotonic())):
        raise Late()                         # an earlier write is still on the wire
    box = {}
    he = getattr(_budget, 'heat_epoch', None)    # thread-local: handed to the writer thread
    def work():
        try:
            box['raw'] = _write(method, path, body, timeout, dl, guard, he)
        except BaseException as e:           # noqa: BLE001 - handed back to the caller
            box['err'] = e
        finally:
            _inflight.release()
    t = threading.Thread(target=work, daemon=True, name='vulcan-write')
    t.start()
    t.join(max(0.0, dl + 4 - time.monotonic()))
    if t.is_alive() or time.monotonic() > dl + 4.5:
        raise NoReply()                      # it may have been sent; the page is told to check VULCAN
    if 'err' in box:
        raise box['err']
    raw = box.get('raw')
    return json.loads(raw) if raw else {}


_inflight = threading.Lock()        # held by the write on the wire, until its reply ends


def _write(method, path, body, timeout, dl, guard=None, heat_epoch=None):
    """One write to VulcanPrint. The connection is made first; if the budget ran out while connecting, nothing is
    sent (Late). Connect failures are URLError (not sent); failures after the request went out are raw OSError."""
    import http.client
    key = pb.api_key()
    if not key:
        raise ValueError('Unconfigured')
    u = parse.urlsplit(pb.base_url())
    hdrs = {'X-Api-Key': key}
    data = None
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode()
        hdrs['Content-Type'] = 'application/json'
    cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    conn = cls(u.hostname, u.port, timeout=timeout)
    try:
        try:
            conn.connect()
        except OSError as e:
            raise error.URLError(e)
        if time.monotonic() > dl:
            raise Late()
        if guard is not None:                # last state check, now that this write has the wire
            try:
                ok = guard(_job_now())
            except Exception:
                ok = False
            if not ok:
                raise Changed()
            if time.monotonic() > dl:
                raise Late()
        url = (u.path.rstrip('/') or '') + '/api/' + path
        try:
            conn.request(method, url, body=data, headers=hdrs)
            r = conn.getresponse()
            raw = r.read(4_000_000)
        except (OSError, http.client.HTTPException):
            raise NoReply()                  # it may have gone out: the page says so
        if r.status >= 300:                  # redirects are not followed
            raise error.HTTPError(pb.base_url() + url, r.status, r.reason, r.headers, io.BytesIO(raw))
        if heat_epoch is not None:           # review 98/101: only an accepted heat write outranks a cutoff's resend
            ep_, hs_ = heat_epoch
            for h_ in hs_:
                if ep_ > _heat_done_epoch[h_]:
                    _heat_done_epoch[h_] = ep_
        return raw
    finally:
        conn.close()


# ---------- reads ----------
_run = {'n': 0, 'active': False, 'pt': None, 'path': None, 'start': None}
_run_lock = threading.Lock()


def _observe(jd):
    """Count print runs. A run is new when a job appears after none, the file changes, or the print clock goes back.
    Reads are ordered by when they started (_at); a read older than the last one used is stale: it changes nothing
    and gets no run id (None), so nothing can act on it. The whole decision is taken under one lock. The run's start
    is estimated from when the read started (_wall), not when its answer arrived."""
    at = jd.get('_at') if type(jd.get('_at')) is float else None
    wall = jd.get('_wall') if type(jd.get('_wall')) is float else time.time()
    st = jd.get('state') or ''
    act = st.startswith(('Starting', 'Printing', 'Paused', 'Pausing', 'Resuming', 'Cancelling'))
    pt = (jd.get('progress') or {}).get('printTime')
    path = ((jd.get('job') or {}).get('file') or {}).get('path')
    num = (int, float)
    # While printing, read time minus print time is the run's start. A restart moves the start later even when its
    # clock has caught up with the last sample. (VulcanPrint has no run id; a restart inside 3 s of a sample taken in
    # the first 3 s of a run is the limit of what can be seen.)
    start = (wall - pt) if st.startswith('Printing') and type(pt) in num else None
    with _run_lock:
        if at is not None and at < _run.get('at', float('-inf')):
            return None
        if at is not None:
            _run['at'] = at
        if act and (not _run['active'] or path != _run['path']
                    or (type(pt) in num and type(_run['pt']) in num and pt < _run['pt'])
                    or (start is not None and _run['start'] is not None and start - _run['start'] > 3)
                    or (st.startswith('Printing') and _run.get('st', '').startswith(('Paused', 'Pausing', 'Resuming')))):
            _run['n'] += 1
        _run['st'] = st if act else ''
        if not act:
            keep = None
        elif start is not None:
            keep = start
        else:
            keep = _run['start']                         # paused: the run's start stays as last seen printing
        _run.update(active=act, pt=pt if act else None, path=path if act else None, start=keep)
        return _run['n']


def _run_id(n):
    if n is None:
        return None                     # a stale read: no id, nothing can act on it
    return '%s:%d' % (BOOT, n)          # a GUI restart starts a new counter; the boot tag keeps old ids from matching


def _job():
    try:
        return api('GET', 'job')
    except Exception:
        return {}


def live():
    with _gen_lock:
        gens = dict(_uploads)
    conn = (api('GET', 'connection').get('current') or {})
    t0, w0 = time.monotonic(), time.time()
    job = _job()
    if isinstance(job, dict) and job:
        job['_at'], job['_wall'] = t0, w0
    run_n = _run_id(_observe(job)) if job else None
    temps, flags, temp_at, fresh, point = {}, {}, None, False, None
    try:
        p, k8_now = _printer_k8('printer?exclude=sd&history=true&limit=12')   # review 96: the K8's clock, like the guards
        t = p.get('temperature') or {}
        h = t.get('history') or []
        # review 106: each heater's actual is its own newest fresh report (None when it has none); targets as read
        # review 109: the targets published with tempFresh are taken the same way (report first, a non-zero anywhere wins)
        temps = {k: dict(t.get(n) or {}, actual=_report_actual(h, n, k8_now) if k8_now is not None else None,
                         target=_target_of(_report_actual(h, n, k8_now, 'target') if k8_now is not None else None,
                                           (t.get(n) or {}).get('target'), _raw_target(h, n, k8_now)))
                 for k, n in (('tool', 'tool0'), ('bed', 'bed'))}
        rr = _real_rows(h)
        if k8_now is not None:                   # review 107: a report stamped after the K8's own now is never plotted
            rr = [x for x in rr if x['time'] <= k8_now + 1]
        temp_at = rr[-1]['time'] if rr else None
        if rr:
            last = rr[-1]
            point = [last['time'], (last.get('tool0') or {}).get('actual'), (last.get('tool0') or {}).get('target'),
                     (last.get('bed') or {}).get('actual'), (last.get('bed') or {}).get('target')]
        fresh = k8_now is not None and _temps_fresh(h, k8_now)
        flags = (p.get('state') or {}).get('flags') or {}
    except error.HTTPError as e:
        if e.code != 409:
            raise
    j, prog = job.get('job') or {}, job.get('progress') or {}
    f = j.get('file') or {}
    return {
        'connection': {'state': conn.get('state') or 'Unknown', 'port': conn.get('port'),
                       'baudrate': conn.get('baudrate'), 'profile': conn.get('printerProfile')},
        # review 95: with no job reading the state is Unknown (never the connection's Operational), unless the
        # printer itself says it is printing
        'state': (job.get('state') if job else None) or ('Printing' if flags.get('printing') else 'Unknown'),
        'flags': {k: bool(flags.get(k)) for k in ('operational', 'printing', 'paused', 'ready', 'error', 'starting', 'pausing',
                                                  'cancelling', 'resuming', 'finishing')},   # review 107: every busy flag
        'file': {'name': f.get('display') or f.get('name'), 'path': f.get('path'), 'origin': f.get('origin'),
                 'size': f.get('size'), 'date': f.get('date'),
                 'sig': _listing_sig(f.get('path')) if f.get('path') else None},   # review 108: the listing's identity, as Print checks
        'estimated': j.get('estimatedPrintTime'),
        'progress': {'completion': prog.get('completion'), 'filepos': prog.get('filepos'),
                     'printTime': prog.get('printTime'), 'printTimeLeft': prog.get('printTimeLeft')},
        'temps': temps, 'tempAt': temp_at if type(temp_at) in (int, float) else None, 'tempFresh': fresh,
        'tempPoint': point,
        **_lock_fields(), 'cutoff': _cutoff_now(temps), 'at': time.time(), 'run': run_n}


def _sig(f, analysis=False):
    """File version. VulcanPrint serves no hash, ETag or Last-Modified. The identity the page sends back with Load,
    Print and Delete is size and upload second (it must not change when VulcanPrint finishes analysing a new file);
    the viewer cache also folds in VulcanPrint's G-code analysis (dimensions, extents, filament, time)."""
    import hashlib
    parts = [f.get('size'), f.get('date'), f.get('hash')] + ([f.get('gcodeAnalysis')] if analysis else [])   # review 108: hash back (listing only)
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


_files_cache = {'at': 0.0, 'files': None}


def _listing_sig(path, ttl=5.0):
    """review 108: the selected file's identity from the file listing (the same entry _known() checks), so the job
    record (which has no hash) and the listing never give two identities. Listing re-read at most every ttl seconds."""
    if _files_cache['files'] is None or time.monotonic() - _files_cache['at'] > ttl:
        try:
            _files_cache['files'], _files_cache['at'] = _files(), time.monotonic()
        except Exception:
            return None
    return next((f['sig'] for f in _files_cache['files'] or [] if f['path'] == path), None)


def _files():
    out = []
    with _gen_lock:
        gens = dict(_uploads)                        # read first; see _sig
    listing = api('GET', 'files/local?recursive=true')
    stack = list(listing.get('files') or [])
    while stack:
        f = stack.pop()
        if f.get('type') == 'folder':
            stack.extend(f.get('children') or [])
        elif f.get('origin') == 'local' and str(f.get('path', '')).lower().endswith(GCODE_EXT):
            an = f.get('gcodeAnalysis') or {}
            out.append({'path': f['path'], 'name': f.get('display') or f.get('name'), 'size': f.get('size'),
                        'date': f.get('date'), 'sig': _sig(f) + '.%d' % gens.get(f['path'], 0), 'vsig': _sig(f, True), 'estimated': an.get('estimatedPrintTime'),
                        'last': ((f.get('prints') or {}).get('last') or {}).get('success')})
    out.sort(key=lambda f: f.get('date') or 0, reverse=True)
    return out


def _tl_bytes(x):
    """A timelapse's size in bytes from VulcanPrint's listing (0 included); None when only a formatted size is given."""
    for k in ('bytes', 'size'):
        v = x.get(k)
        if type(v) is int:
            return v
    return None


def setup():
    c = api('GET', 'connection')
    opts = c.get('options') or {}
    ports = [p for p in (opts.get('ports') or []) if not re.match(r'^/dev/ttyS\d+$', p)]   # hide the 32 phantom UARTs
    tl = {}
    try:
        t = api('GET', 'timelapse')
        cfg = t.get('config') or {}
        mem = _remembered_timelapse()
        # The saved mode comes from VulcanPrint's saved settings on the K8 (it can differ from the active mode when
        # the webcam snapshot or FFmpeg is not set up); unreadable: show the active mode only.
        k8_read = _k8_url() and cfg.get('type') in (None, 'off')
        inv = _inventory_quick() if k8_read else None     # never holds up the file list and connection choices
        saved = inv.get('timelapse_saved') if isinstance(inv, dict) else None
        pending = saved if saved in ('zchange', 'timed') else None
        sc = inv.get('timelapse_saved_cfg') if isinstance(inv, dict) else None
        if isinstance(sc, dict):            # active mode off: the saved file's settings, not Biggy's copy
            cfg = dict(cfg, **{k: v for k, v in sc.items() if k in ('fps', 'postRoll', 'interval')})
            mem = {}                        # nothing from Biggy's copy fills a gap: the K8 values carry defaults
        tl = {'type': pending or cfg.get('type'), 'pending': bool(pending), 'enabled': t.get('enabled') is not False,
              'fps': cfg.get('fps') or mem.get('fps') or 25, 'postRoll': cfg.get('postRoll', mem.get('postRoll', 0)),
              'interval': cfg.get('interval') or mem.get('interval') or 10,
              'files': [{'name': x.get('name'), 'size': _tl_bytes(x), 'date': x.get('date')}
                        for x in (t.get('files') or [])]}
        if k8_read and not isinstance(inv.get('timelapse_saved_cfg') if isinstance(inv, dict) else None, dict):
            # The saved settings are what Save starts from; unread, the form shows nothing to edit.
            tl.update(settingsKnown=False, fps=None, postRoll=None, interval=None)
    except Exception:
        tl = {'type': None, 'files': None}
    try:
        files = _files()
    except Exception:
        files = None
    return {'ports': ['AUTO'] + ports, 'baudrates': ['AUTO'] + [b for b in (opts.get('baudrates') or [])],
            'profiles': [{'id': p.get('id'), 'name': p.get('name')} for p in (opts.get('printerProfiles') or [])],
            'portPreference': opts.get('portPreference'), 'baudratePreference': opts.get('baudratePreference'),
            'profilePreference': opts.get('printerProfilePreference'), 'autoconnect': bool(opts.get('autoconnect')),
            'files': files, 'timelapse': tl, **_lock_fields(), 'settings': settings_view(),
            'server': {'address': pb.base_url(), 'key': bool(pb.api_key())}}


def history():
    t = (api('GET', 'printer?history=true&limit=600&exclude=sd,state').get('temperature') or {}).get('history') or []
    out = []
    for h in _real_rows(t):                          # target-change entries left out, by position not by second
        tool, bed = h.get('tool0') or {}, h.get('bed') or {}
        out.append([h['time'], tool.get('actual'), tool.get('target'), bed.get('actual'), bed.get('target')])
    return {'history': out, 'now': time.time()}


# ---------- GCode Viewer: parse the job file once, then answer by file position ----------
BOOT = os.urandom(4).hex()      # changes on every GUI restart; part of viewer tags and terminal answers
_tp = {'key': None, 'data': None}
_UPLOADS_FILE = os.path.expanduser('~/.config/biggy/vulcan-uploads.json')
_files_lock = threading.Lock()   # a version check and the file action it guards, and every upload, run one at a time


_ident = {'ok': True}


def _load_uploads():
    try:
        with open(_UPLOADS_FILE, encoding='utf-8') as fh:
            d = json.load(fh)
        if not isinstance(d, dict):
            raise ValueError
        if not all(isinstance(k, str) and type(v) is int and v >= 0 for k, v in d.items()):
            raise ValueError
        return dict(d)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError):
        _ident['ok'] = False                         # fail closed: identities cannot be trusted
        return {}


_uploads = _load_uploads()       # path -> uploads through VULCAN (in file identity and viewer key); kept across restarts


def _save_uploads():
    try:
        os.makedirs(os.path.dirname(_UPLOADS_FILE), exist_ok=True)
        tmp = _UPLOADS_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(_uploads, fh)
        os.replace(tmp, _UPLOADS_FILE)
        return True
    except OSError:
        return False
_tp_lock = threading.Lock()      # the viewer's parse cache
_gen_lock = threading.Lock()     # the upload generations (never held across network calls)
_num = re.compile(rb'([XYZEFIJRP])\s*([+-]?\d*\.?\d+)')   # review 104: P (extra arc turns) reaches _arc_pieces
MAX_MOVES = 6_000_000                # viewer memory bound: moves kept
MAX_FLOATS = 24_000_000              # and drawn coordinates kept (about 100 MB together)
_code = re.compile(rb'([GM])\s*0*(\d+)(?:\.(\d+))?')   # review 95: subcodes (G92.1) are their own codes
_LINE = re.compile(rb'[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+')


def _arc_pieces(code, vals, x, y, z, e, ox, oy, oz, absolute, e_rel, notes=None):
    """One move, or (review 97) a helical G2/G3 split into G1 chords of at most SPIRAL_BAND/2 rise each, with E shared
    out in proportion, expressed in the file's own modes (absolute/relative XYZ, absolute/relative E)."""
    import math
    turns = max(0, int(vals.get('P', 0) or 0)) if code in (b'G2', b'G3') else 0   # review 103: Marlin's P, extra full circles
    if turns > 400 and notes is not None:                # review 106: drawn with every turn, but too coarse to trust: said so
        notes['coarse'] = True
    if code not in (b'G2', b'G3') or ('Z' not in vals and not turns):
        return [(code, vals)]
    nx = vals['X'] + ox if (absolute and 'X' in vals) else (x if absolute else x + vals.get('X', 0.0))
    ny = vals['Y'] + oy if (absolute and 'Y' in vals) else (y if absolute else y + vals.get('Y', 0.0))
    nz = (vals['Z'] + oz if absolute else z + vals['Z']) if 'Z' in vals else z
    if abs(nz - z) < 1e-9 and not turns:
        return [(code, vals)]                            # review 99: any Z change is split (chord limit applies too)
    if 'I' in vals or 'J' in vals:
        c = (x + vals.get('I', 0.0), y + vals.get('J', 0.0))
    elif 'R' in vals and (nx, ny) != (x, y):
        c = _r_center(x, y, nx, ny, vals['R'], code == b'G2')
    else:
        c = None
    if c is None:
        return [(code, vals)]
    r = math.hypot(x - c[0], y - c[1])
    a0, a1 = math.atan2(y - c[1], x - c[0]), math.atan2(ny - c[1], nx - c[0])
    # review 98: sweep taken in the arc's own direction; an end at the start point is a full turn
    if math.hypot(nx - x, ny - y) < 1e-6:
        sw = -2 * math.pi if code == b'G2' else 2 * math.pi
    else:
        sw = (a1 - a0) % (2 * math.pi)                   # 0..2pi counter-clockwise
        if code == b'G2':
            sw -= 2 * math.pi                            # clockwise: -2pi..0
    sw += (-2 * math.pi if code == b'G2' else 2 * math.pi) * turns   # review 103: P more turns, Z and E spread over all of them
    # chords no longer than 7.5 degrees, and no Z step above SPIRAL_BAND/2 (a small tolerance for float division)
    n = max(2, int(math.ceil(abs(nz - z) / (SPIRAL_BAND / 2) - 1e-9)), int(math.ceil(abs(sw) / (math.pi / 24))))
    n = min(n, 4096 * (1 + turns), 20000)                # review 105: the chord list is bounded before it is built
    de = (vals['E'] if e_rel else vals['E'] - e) if 'E' in vals else None
    out, px, py, pz = [], x, y, z
    for k in range(1, n + 1):
        f = k / n
        qx, qy = (c[0] + r * math.cos(a0 + sw * f), c[1] + r * math.sin(a0 + sw * f)) if k < n else (nx, ny)
        qz = z + (nz - z) * f
        v = {'X': qx - ox, 'Y': qy - oy, 'Z': qz - oz} if absolute else {'X': qx - px, 'Y': qy - py, 'Z': qz - pz}
        if de is not None:
            v['E'] = de / n if e_rel else e + de * f
        out.append((b'G1', v))
        px, py, pz = qx, qy, qz
    return out


def _parse(blob, home=(0.0, 0.0, 0.0)):
    """Per layer: extrusion segments, travel moves, retraction points and a bounding box; plus every move's file
    offset and head position (for the eye). Marlin rules: G90/G91 set XYZ and E modes, M82/M83 then set E alone, G92
    shifts the logical origin, compact words (G1X10Y0E1) are valid. A planar layer starts when extrusion resumes at a
    new height after a non-extruding Z change; a spiral (vase) wall is grouped in SPIRAL_BAND bands. G2/G3 arcs (I/J or
    R form) are drawn as short chords."""
    offs, xs, ys, lay = array('q'), array('f'), array('f'), array('i')
    layers = []          # [z, first move index, segs, travel, retracts, [minx, miny, maxx, maxy]]
    box = [1e9, 1e9, -1e9, -1e9]
    x = y = z = e = 0.0
    retracted = 0.0                      # review 91: filament pulled back; pushing it back is recovery, not deposition
    ox = oy = oz = 0.0
    absolute, e_rel = True, False
    cur = None
    pending = array('f')                 # travel before the first extrusion, given to the first layer
    pending_r = array('f')               # retractions before the first extrusion, likewise
    spiral = []                          # per layer: a climbing extrusion was seen (vase wall)
    top = []                             # per layer: highest height an extrusion reached
    drawn = 0
    truncated = False
    arc_notes = {}                       # review 106: an arc too long to draw faithfully marks the preview partial
    pos = 0
    nxt_t, nxt_r = array('f'), array('f')  # travel and retractions at a new height, before that layer extrudes
    nxt_i = []                           # moves made at that height: their nozzle belongs to the same layer
    hold_s, hold_i, hold_z = array('f'), [], None   # an extruding descent not yet placed (see below)
    homed = set()
    fw_retracted = False                 # G10 done, G11 not yet
    # Lines and positions as VulcanPrint counts them (OctoPrint 2.0.3 PrintingGcodeFileInformation): the file is read
    # as UTF-8 with bad bytes replaced and no newline translation (LF, CR or CRLF end a line), and the position grows
    # by each line's UTF-8 length after that replacement; a byte-order mark counts at the start.
    for m in _LINE.finditer(blob):       # one line at a time
        line = m.group(0)
        if len(offs) >= MAX_MOVES or drawn >= MAX_FLOATS:
            truncated = True
            break
        size = len(line) if line.isascii() else len(line.decode('utf-8', 'replace').encode('utf-8'))
        start, pos = pos, pos + size
        if start == 0 and line.startswith(b'\xef\xbb\xbf'):
            line = line[3:]                  # UTF-8 byte-order mark: VulcanPrint strips it before printing
        s = line.split(b';', 1)[0].strip().upper()
        if s[:1] == b'N':                    # line number and checksum (N12 G1 X10*34)
            s = re.sub(rb'^N\s*-?\d+\s*', b'', s).split(b'*', 1)[0].strip()
        if not s:
            continue
        m = _code.match(s)
        if not m:
            continue
        code = m.group(1) + str(int(m.group(2))).encode() + (b'.' + m.group(3) if m.group(3) else b'')
        pass                                 # review 96: G92.9 sets the native position (handled below), not like G92
        rest = s[m.end():]
        if code in (b'G0', b'G1', b'G2', b'G3'):
            vals0 = dict((k.decode(), float(v)) for k, v in _num.findall(rest))
            # review 97: a helical arc (Z changes along it) is drawn as short chords, so a vase climb spreads over its bands
            pieces = _arc_pieces(code, vals0, x, y, z, e, ox, oy, oz, absolute, e_rel, arc_notes)
            arc_split = len(pieces) > 1        # review 99: chords of one helix are one climb, never a layer each
            for code, vals in pieces:
                if absolute:
                    nx = vals['X'] + ox if 'X' in vals else x
                    ny = vals['Y'] + oy if 'Y' in vals else y
                    nz = vals['Z'] + oz if 'Z' in vals else z
                else:
                    nx, ny, nz = x + vals.get('X', 0.0), y + vals.get('Y', 0.0), z + vals.get('Z', 0.0)
                extruding = retract = False
                rec_part = 0.0
                if 'E' in vals:
                    ne = e + vals['E'] if e_rel else vals['E']
                    d = ne - e
                    dep = d
                    if d < -(0.0 if arc_split else 1e-6):   # review 110: a split arc's small share of a retraction counts
                        retracted += -d
                    elif d > (0.0 if arc_split else 1e-6) and retracted > 0:   # review 109: the same threshold as deposition
                        rec = min(d, retracted)
                        retracted -= rec
                        dep = d - rec
                        rec_part = rec
                    # review 108: a chord of a split arc carries a share of the arc's E: any positive share extrudes
                    extruding = dep > (0.0 if arc_split else 1e-6) and (nx != x or ny != y or nz != z or code in (b'G2', b'G3'))   # a vertical pillar extrudes too (review 79)
                    retract = d < -(0.0 if arc_split else 1e-6)
                    e = ne
                if extruding and rec_part > 1e-6:
                    # review 92/93: a move that first pushes back what was retracted, then deposits: the recovery part
                    # (in proportion to the filament) is drawn as travel, only the rest as deposition; arcs split by angle
                    f = rec_part / d
                    arc_c = None
                    if code in (b'G2', b'G3'):
                        if 'I' in vals or 'J' in vals:
                            arc_c = (x + vals.get('I', 0.0), y + vals.get('J', 0.0))
                        elif 'R' in vals and (nx, ny) != (x, y):
                            arc_c = _r_center(x, y, nx, ny, vals['R'], code == b'G2')
                    if code in (b'G2', b'G3') and arc_c is None:
                        f = 0.0                              # an arc that cannot be drawn: left as it was
                    sz = z + (nz - z) * f
                    if cur is None:
                        tv = pending
                    elif not (layers[cur][0] - 1e-4 <= sz <= top[cur] + 1e-4):
                        tv = nxt_t
                    else:
                        tv = layers[cur][3]
                    if arc_c is not None and f > 0:
                        import math
                        cx_, cy_ = arc_c
                        r_ = math.hypot(x - cx_, y - cy_)
                        a0_, a1_ = math.atan2(y - cy_, x - cx_), math.atan2(ny - cy_, nx - cx_)
                        sw = a1_ - a0_
                        if code == b'G2' and sw >= 0:
                            sw -= 2 * math.pi
                        if code == b'G3' and sw <= 0:
                            sw += 2 * math.pi
                        t_ = a0_ + sw * f
                        sx, sy = cx_ + r_ * math.cos(t_), cy_ + r_ * math.sin(t_)
                        t0_ = len(tv)
                        _arc(tv, x, y, sx, sy, cx_, cy_, code == b'G2')
                        drawn += len(tv) - t0_
                        vals = dict(vals)
                        vals.pop('R', None)
                        vals['I'], vals['J'] = cx_ - sx, cy_ - sy      # the rest of the arc, from the split point
                        x, y, z = sx, sy, sz
                    elif f > 0:
                        sx, sy = x + (nx - x) * f, y + (ny - y) * f
                        if (sx, sy) != (x, y):
                            tv.extend((x, y, sx, sy))
                            drawn += 4
                        x, y, z = sx, sy, sz
                held_move = False
                if extruding:
                    if cur is None:
                        new = True
                    else:
                        lz = layers[cur][0]
                        climbing = abs(nz - z) > 1e-6           # this extruding move itself changes Z: spiral
                        if climbing:                            # vase walls rise a little per move; a big rise is a new pass
                            run = _path_len(code, vals, x, y, nx, ny)
                            steep = not arc_split and (run < 1e-6 or (nz - z) / run > SPIRAL_SLOPE)
                            back = nz < z - 1e-6 and lz - 1e-4 <= nz <= top[cur] + 1e-4   # down into this layer
                            if nz < z - 1e-6 and nz > top[cur] + 1e-4:
                                held_move = True     # down, but still above: decided by the next extrusion
                            new = not back and not held_move and (abs(nz - lz) >= SPIRAL_BAND or steep
                                                or not (lz - 1e-4 <= z <= top[cur] + 1e-4))   # lifted, then rose: new pass
                        else:                                   # a flat pass stays only within the heights reached
                            new = not (lz - 1e-4 <= nz <= top[cur] + 1e-4)
                        if not new and not (climbing and nz < z - 1e-6):
                            top[cur] = max(top[cur], nz)
                            if climbing:
                                spiral[cur] = True
                    prev_cur, new_made = cur, bool(new)
                    if new:
                        layers.append([nz, len(offs), array('f'), array('f'), array('f'), [1e9, 1e9, -1e9, -1e9]])
                        spiral.append(False)
                        top.append(nz)
                        cur = len(layers) - 1
                        if cur == 0:
                            layers[0][3].extend(pending)
                            layers[0][4].extend(pending_r)
                        else:
                            layers[cur][3].extend(nxt_t)
                            layers[cur][4].extend(nxt_r)
                        for k in nxt_i:
                            lay[k] = cur
                        del nxt_t[:]
                        del nxt_r[:]
                        del nxt_i[:]
                    if held_move and not new:    # keep this descending move aside, with its own segments
                        hseg = array('f')
                        rc = (_r_center(x, y, nx, ny, vals['R'], code == b'G2')
                              if code in (b'G2', b'G3') and 'R' in vals and (nx, ny) != (x, y) else None)
                        if code in (b'G2', b'G3') and ('I' in vals or 'J' in vals):
                            _arc(hseg, x, y, nx, ny, x + vals.get('I', 0.0), y + vals.get('J', 0.0), code == b'G2')
                        elif rc:
                            _arc(hseg, x, y, nx, ny, rc[0], rc[1], code == b'G2')
                        else:
                            hseg.extend((x, y, nx, ny))
                        hold_s.extend(hseg)
                        hold_z = nz
                        drawn += len(hseg)
                        x, y, z = nx, ny, nz
                        offs.append(start); xs.append(x); ys.append(y); lay.append(cur)
                        hold_i.append(len(lay) - 1)
                        continue
                    if hold_s:                   # the held descent: on the new pass at its height, else this layer
                        tgt = cur if (new_made and abs(layers[cur][0] - hold_z) <= 1e-4) else prev_cur
                        _add_segs(layers[tgt], hold_s)
                        for k in hold_i:
                            lay[k] = tgt
                        del hold_s[:]
                        del hold_i[:]
                    if nxt_t or nxt_r or nxt_i:  # Z-hop: travel at the lifted height belongs to this layer
                        layers[cur][3].extend(nxt_t)
                        layers[cur][4].extend(nxt_r)
                        for k in nxt_i:
                            lay[k] = cur
                        del nxt_t[:]
                        del nxt_r[:]
                        del nxt_i[:]
                    segs = layers[cur][2]
                    n0 = len(segs)
                    cw = code == b'G2'
                    if code in (b'G2', b'G3') and ('I' in vals or 'J' in vals):
                        _arc(segs, x, y, nx, ny, x + vals.get('I', 0.0), y + vals.get('J', 0.0), cw)
                    elif code in (b'G2', b'G3') and 'R' in vals and (nx, ny) != (x, y):
                        c = _r_center(x, y, nx, ny, vals['R'], cw)
                        if c:
                            _arc(segs, x, y, nx, ny, c[0], c[1], cw)
                        else:
                            segs.extend((x, y, nx, ny))
                    else:
                        segs.extend((x, y, nx, ny))
                    drawn += len(segs) - n0
                    lb = layers[cur][5]
                    for k in range(n0, len(segs), 2):
                        px, py = segs[k], segs[k + 1]
                        if px < lb[0]: lb[0] = px
                        if py < lb[1]: lb[1] = py
                        if px > lb[2]: lb[2] = px
                        if py > lb[3]: lb[3] = py
                elif nx != x or ny != y or code in (b'G2', b'G3'):
                    if cur is None:
                        travel = pending
                    elif not (layers[cur][0] - 1e-4 <= nz <= top[cur] + 1e-4):
                        travel = nxt_t                   # moved to a new height: shown with the layer printed there
                    else:
                        travel = layers[cur][3]
                    t0 = len(travel)
                    if code in (b'G2', b'G3') and ('I' in vals or 'J' in vals):
                        _arc(travel, x, y, nx, ny, x + vals.get('I', 0.0), y + vals.get('J', 0.0), code == b'G2')
                    elif code in (b'G2', b'G3') and 'R' in vals and _r_center(x, y, nx, ny, vals['R'], code == b'G2'):
                        c = _r_center(x, y, nx, ny, vals['R'], code == b'G2')
                        _arc(travel, x, y, nx, ny, c[0], c[1], code == b'G2')
                    else:
                        travel.extend((x, y, nx, ny))
                    drawn += len(travel) - t0
                if retract:
                    (pending_r if cur is None else nxt_r if (not (layers[cur][0] - 1e-4 <= nz <= top[cur] + 1e-4) and not extruding)
                     else layers[cur][4]).extend((nx, ny))
                    drawn += 2
                off_layer = (cur is not None and not extruding
                             and not (layers[cur][0] - 1e-4 <= nz <= top[cur] + 1e-4))
                if cur is not None and not extruding and not off_layer and (nxt_t or nxt_r or nxt_i):
                    layers[cur][3].extend(nxt_t)         # back at the layer height: the hop belonged to this layer
                    layers[cur][4].extend(nxt_r)
                    for k in nxt_i:
                        lay[k] = cur
                    del nxt_t[:]
                    del nxt_r[:]
                    del nxt_i[:]
                x, y, z = nx, ny, nz
                offs.append(start); xs.append(x); ys.append(y)
                lay.append(cur + 1 if off_layer else (cur if cur is not None else -1))
                if off_layer:
                    nxt_i.append(len(lay) - 1)
        elif code in (b'M18', b'M84') and b'S' not in rest:
            # review 86: steppers off: Marlin no longer trusts those axes, so a later G28 O homes them again
            named = [a for a in 'XYZE' if a.encode() in rest]   # review 87: E alone leaves XYZ trusted
            homed.difference_update([a for a in named if a != 'E'] if named else ['X', 'Y', 'Z'])
        elif code == b'G28':
            # Homing: homed axes go to the printer's home position (VULCAN settings; the Ender 5 Pro homes X/Y at
            # their maximum and Z at its minimum), and the G92 offsets are cleared.
            axes = [a for a in 'XYZ' if a.encode() in rest] or ['X', 'Y', 'Z']
            if b'O' in rest and {'X', 'Y', 'Z'} <= homed:   # G28 O: skipped only while all axes are trusted
                axes = []
            homed.update(axes)
            if 'X' in axes:
                x, ox = float(home[0]), 0.0
            if 'Y' in axes:
                y, oy = float(home[1]), 0.0
            if 'Z' in axes:
                z, oz = float(home[2]), 0.0
            offs.append(start); xs.append(x); ys.append(y); lay.append(cur if cur is not None else -1)
        elif code == b'G11':
            fw_retracted = False
        elif code == b'G10' and b'P' not in rest and b'L' not in rest and not fw_retracted:
            # Firmware retraction (G10 alone; G10 P/L sets offsets): marked where the nozzle is, like an E retraction.
            # Marlin ignores a second G10 until G11 recovers, so only the first is marked.
            fw_retracted = True
            (pending_r if cur is None else nxt_r if not (layers[cur][0] - 1e-4 <= z <= top[cur] + 1e-4)
             else layers[cur][4]).extend((x, y))
            drawn += 2
        elif code == b'G90':
            absolute, e_rel = True, False
        elif code == b'G91':
            absolute, e_rel = False, True
        elif code == b'M82':
            e_rel = False
        elif code == b'M83':
            e_rel = True
        elif code == b'G92.1':               # review 95: reset the workspace offsets (Marlin, CNC coordinate systems)
            ox = oy = oz = 0.0
        elif code == b'G92.9':               # review 96: native (machine) position set directly; offsets unchanged
            vals = dict((k.decode(), float(v)) for k, v in _num.findall(rest))
            if 'E' in vals:
                e = vals['E']
            if 'X' in vals:
                x = vals['X']
            if 'Y' in vals:
                y = vals['Y']
            if 'Z' in vals:
                z = vals['Z']
        elif code == b'G92':
            vals = dict((k.decode(), float(v)) for k, v in _num.findall(rest))
            if 'E' in vals:
                e = vals['E']
            if 'X' in vals:
                ox = x - vals['X']
            if 'Y' in vals:
                oy = y - vals['Y']
            if 'Z' in vals:
                oz = z - vals['Z']
    if cur is not None and hold_s:       # a held descent at the end of the file: this layer
        _add_segs(layers[cur], hold_s)
        for k in hold_i:
            lay[k] = cur
    if cur is not None and (nxt_t or nxt_r or nxt_i):   # parking or a final lift: shown on the last layer
        layers[cur][3].extend(nxt_t)
        layers[cur][4].extend(nxt_r)
        for k in nxt_i:
            lay[k] = cur
    for L in layers:
        lb = L[5]
        if lb[2] >= lb[0]:
            box = [min(box[0], lb[0]), min(box[1], lb[1]), max(box[2], lb[2]), max(box[3], lb[3])]
    return {'offs': offs, 'xs': xs, 'ys': ys, 'lay': lay, 'layers': layers, 'pending': pending, 'pending_r': pending_r,
            'truncated': truncated or bool(arc_notes.get('coarse')), 'end': pos,
            'box': [round(v, 2) for v in box] if box[2] >= box[0] else None}


def _r_center(x0, y0, x1, y1, r, clockwise):
    """Centre for the radius form (Marlin: negative R takes the long way round)."""
    import math
    dx, dy = x1 - x0, y1 - y0
    d = math.hypot(dx, dy)
    if d == 0 or abs(r) < d / 2 - 1e-6:
        return None
    h = math.sqrt(max(r * r - d * d / 4, 0.0))
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    ux, uy = -dy / d, dx / d                       # left of the chord
    side = 1 if clockwise else -1
    if r < 0:
        side = -side
    return mx - side * h * ux, my - side * h * uy


def _add_segs(layer, segs):
    """Add drawn segments to a layer and widen its bounding box."""
    layer[2].extend(segs)
    lb = layer[5]
    for k in range(0, len(segs), 2):
        px, py = segs[k], segs[k + 1]
        if px < lb[0]: lb[0] = px
        if py < lb[1]: lb[1] = py
        if px > lb[2]: lb[2] = px
        if py > lb[3]: lb[3] = py


def _path_len(code, vals, x, y, nx, ny):
    """XY length of a move; arcs by their swept length (a full circle has equal end points)."""
    if code in (b'G2', b'G3'):
        cw = code == b'G2'
        if 'I' in vals or 'J' in vals:
            c = (x + vals.get('I', 0.0), y + vals.get('J', 0.0))
        elif 'R' in vals and (nx, ny) != (x, y):
            c = _r_center(x, y, nx, ny, vals['R'], cw)
        else:
            c = None
        if c:
            r = math.hypot(x - c[0], y - c[1])
            sweep = math.atan2(ny - c[1], nx - c[0]) - math.atan2(y - c[1], x - c[0])
            if cw and sweep >= 0:
                sweep -= 2 * math.pi
            if not cw and sweep <= 0:
                sweep += 2 * math.pi
            return r * abs(sweep)
    return math.hypot(nx - x, ny - y)


def _arc(segs, x0, y0, x1, y1, cx, cy, clockwise):
    import math
    r = math.hypot(x0 - cx, y0 - cy)
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    sweep = a1 - a0
    if clockwise and sweep >= 0:
        sweep -= 2 * math.pi
    if not clockwise and sweep <= 0:
        sweep += 2 * math.pi
    n = max(2, min(64, int(abs(sweep) * max(r, 0.5) / 1.0)))      # about 1 mm chords, at most 64 per arc
    px, py = x0, y0
    for k in range(1, n + 1):
        t = a0 + sweep * k / n
        qx, qy = (cx + r * math.cos(t), cy + r * math.sin(t)) if k < n else (x1, y1)
        segs.extend((px, py, qx, qy))
        px, py = qx, qy


SEG_CAP = 60000                          # extrusion segments drawn per layer before thinning


def _sample(arr, per, cap):
    """Round to 0.1 mm and thin to at most cap items of size per for the page."""
    n = len(arr) // per
    step = max(1, -(-n // cap)) if cap else 1          # rounded up, so at most cap items
    out = []
    for k in range(0, n * per, per * step):
        out.extend(round(v, 1) for v in arr[k:k + per])
    return out


def toolpath(path, filepos, have=None, layer=None, prev=False, sig=None):
    known = {f['path']: f for f in (_files() or [])}
    if path not in known:
        return 400, {'error': 'That file is not on VulcanPrint.'}
    f = known[path]
    if sig is not None and sig != f['sig']:
        return 409, {'error': 'That file changed. Refresh.'}
    if (f.get('size') or 0) > MAX_PARSE:
        return 413, {'error': 'File too large for the viewer.'}
    pr = settings_load()['printer']
    home = (pr.get('homeX', 220), pr.get('homeY', 220), 0.0)
    key = '%s|%s|%s|%s|%s,%s' % (path, f['vsig'], f['sig'], BOOT, home[0], home[1])   # generation is inside sig
    with _tp_lock:
        if _tp['key'] != key:
            with _open('GET', 'downloads/files/local/' + parse.quote(path), timeout=60) as r:
                blob = r.read(MAX_PARSE + 1)
            if len(blob) > MAX_PARSE:
                return 413, {'error': 'File too large for the viewer.'}
            if type(f.get('size')) is int and len(blob) != f['size']:
                return 502, {'error': 'The file download was cut short. Try again.'}
            again = {g['path']: g for g in (_files() or [])}.get(path)
            if not again or again['vsig'] != f['vsig'] or again['sig'] != f['sig']:
                return 409, {'error': 'That file changed while loading. Refresh.'}
            _tp.update(key=key, data=_parse(blob, home))
        d = _tp['data']
    bed = settings_load()['printer']
    # VulcanPrint's file position is the byte after the last line sent, so the line in progress ends there.
    i = bisect.bisect_right(d['offs'], int(filepos or 0) - 1) - 1 if filepos else -1
    beyond = d.get('truncated') and filepos and int(filepos) > d.get('end', 0)
    head = [round(d['xs'][i], 2), round(d['ys'][i], 2)] if i >= 0 and not beyond else None
    if not d['layers']:                  # motion only: no extrusion layers, but moves and the nozzle still show
        out = {'layers': 0, 'index': 0, 'head': head, 'headLayer': None, 'key': key, 'sig': f['sig'],
               'partial': bool(d.get('truncated')), 'tag': key + ':m', 'box': None, 'lbox': None,
               'thinned': len(d['pending']) // 4 > 8000 or len(d['pending_r']) // 2 > 4000,
               'z': None, 'bed': [bed['bedX'], bed['bedY']]}
        if have != out['tag']:           # the page already has these moves: send the nozzle only (review 78)
            out.update(segs=[], travel=_sample(d['pending'], 4, 8000), retracts=_sample(d['pending_r'], 2, 4000))
        return 200, out
    li = layer if isinstance(layer, int) and 0 <= layer < len(d['layers']) else (max(0, d['lay'][i]) if i >= 0 else 0)
    z, _, segs, travel, retracts, lb = d['layers'][li]
    out = {'layers': len(d['layers']), 'index': li, 'z': round(z, 3), 'head': head,
           'headLayer': (max(0, d['lay'][i]) if i >= 0 and not beyond else None), 'key': key, 'sig': f['sig'],
           'partial': bool(d.get('truncated')), 'box': d['box'],
           'lbox': [round(v, 2) for v in lb] if lb[2] >= lb[0] else None, 'bed': [bed['bedX'], bed['bedY']]}
    tag = '%s:%d:%d' % (key, li, 1 if prev else 0)
    out['tag'] = tag
    # A layer denser than the page draws is thinned: say so on every reply, as with a file too large to parse whole.
    out['thinned'] = (len(segs) // 4 > SEG_CAP or len(travel) // 4 > 8000 or len(retracts) // 2 > 4000
                      or bool(prev and li > 0 and len(d['layers'][li - 1][2]) // 4 > 12000))
    if have != tag:
        out['segs'] = _sample(segs, 4, SEG_CAP)
        out['travel'] = _sample(travel, 4, 8000)
        out['retracts'] = _sample(retracts, 2, 4000)

        if prev and li > 0:
            out['prev'] = _sample(d['layers'][li - 1][2], 4, 12000)
    return 200, out


# ---------- VULCAN settings: ours, stored on Smedley (Rick 11:55: settings must not point at OctoPrint) ----------
SETTINGS_FILE = os.path.expanduser('~/.config/biggy/vulcan-settings.json')
SETTINGS_DEFAULTS = {
    'printer': {'name': 'VULCAN', 'bedX': 220, 'bedY': 220, 'bedZ': 300, 'nozzle': 0.4, 'homeX': 220, 'homeY': 220},
    'presets': [{'name': 'PLA', 'tool': 200, 'bed': 60}, {'name': 'PETG', 'tool': 235, 'bed': 80}],
    'webcam': {'flipH': False, 'flipV': False, 'rotate90': False, 'refreshMs': 700},
    'controls': {'jogStep': 10, 'extrude': 5},
    'viewer': {'sync': True, 'moves': False, 'retracts': False, 'prev': True, 'center': False, 'zoom': False,
               'bbox': False, 'lbox': False},
    'terminal': {'suppressTemps': True},
}
_SETTINGS_RULES = {
    ('printer', 'name'): ('str', 24), ('printer', 'bedX'): ('num', 50, 500), ('printer', 'bedY'): ('num', 50, 500),
    ('printer', 'bedZ'): ('num', 50, 600), ('printer', 'nozzle'): ('num', 0.1, 1.2),
    ('printer', 'homeX'): ('num', 0, 600), ('printer', 'homeY'): ('num', 0, 600),
    ('webcam', 'flipH'): ('bool',), ('webcam', 'flipV'): ('bool',), ('webcam', 'rotate90'): ('bool',),
    ('webcam', 'refreshMs'): ('num', 250, 5000), ('controls', 'jogStep'): ('step',), ('controls', 'extrude'): ('num', 1, 50),
    ('terminal', 'suppressTemps'): ('bool',),
}
for _k in SETTINGS_DEFAULTS['viewer']:
    _SETTINGS_RULES[('viewer', _k)] = ('bool',)


def settings_load():
    out = json.loads(json.dumps(SETTINGS_DEFAULTS))
    try:
        with open(SETTINGS_FILE, encoding='utf-8') as fh:
            saved = json.load(fh)
        ok, clean = settings_check(saved)
        if ok:
            out = clean
    except (OSError, ValueError):
        pass
    return out


def _deg(v):
    """A heater target in whole degrees, half up (as the page shows it)."""
    return int(math.floor(v + 0.5))


def _settings_version(raw):
    """The saved file's version: a hash of its bytes ('none' when there is no file)."""
    import hashlib
    return 'none' if raw is None else hashlib.sha256(raw).hexdigest()[:16]


def settings_view():
    """Rick's settings plus _ok and _ver, from ONE read of the file. _ok is True when no file is saved yet (the
    defaults are the settings) or when the file reads, validates and itself holds the jog step and extrude length;
    otherwise the values are defaults standing in. _ver identifies the file read, so a save from a form built on an
    older read is refused."""
    defaults = json.loads(json.dumps(SETTINGS_DEFAULTS))
    try:
        with open(SETTINGS_FILE, 'rb') as fh:
            mt = os.fstat(fh.fileno()).st_ctime_ns    # change time: forward on every write, copy or rename
            raw = fh.read(1_000_000)
    except FileNotFoundError:
        return dict(defaults, _ok=True, _ver=_settings_version(None), _ctime=0)
    except OSError:
        return dict(defaults, _ok=False, _ver='unreadable', _ctime=0)
    ver = _settings_version(raw)
    try:
        saved = json.loads(raw.decode('utf-8'))
    except ValueError:
        return dict(defaults, _ok=False, _ver=ver, _ctime=mt)
    ok, clean = settings_check(saved)
    if not ok:
        return dict(defaults, _ok=False, _ver=ver, _ctime=mt)
    ctl = saved.get('controls')
    mine = isinstance(ctl, dict) and 'jogStep' in ctl and 'extrude' in ctl
    return dict(clean, _ok=mine, _ver=ver, _ctime=mt)


def settings_check(new):
    """Every field typed and in range, unknown keys dropped. Returns (ok, settings or error)."""
    if not isinstance(new, dict):
        return False, 'Settings must be an object.'
    out = json.loads(json.dumps(SETTINGS_DEFAULTS))
    for (sec, key), rule in _SETTINGS_RULES.items():
        if not isinstance(new.get(sec), dict) or key not in new[sec]:
            continue
        v = new[sec][key]
        kind = rule[0]
        if kind == 'bool' and v not in (True, False):
            return False, '%s.%s must be on or off.' % (sec, key)
        if kind == 'num' and (type(v) not in (int, float) or not rule[1] <= v <= rule[2]):
            return False, '%s.%s must be %s to %s.' % (sec, key, rule[1], rule[2])
        if kind == 'str' and (not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9 _.-]{1,%d}' % rule[1], v)):
            return False, '%s.%s: letters, numbers, space . _ - only.' % (sec, key)
        if kind == 'step' and (type(v) not in (int, float) or v not in JOG_STEPS):     # True == 1 in Python
            return False, 'Jog step must be 0.1, 1, 10 or 100.'
        out[sec][key] = v
    if 'presets' in new:
        ps = new['presets']
        if not isinstance(ps, list) or len(ps) > 8:
            return False, 'Up to 8 presets.'
        clean = []
        for pr in ps:
            if (not isinstance(pr, dict) or not isinstance(pr.get('name'), str)
                    or not re.fullmatch(r'[A-Za-z0-9 _.-]{1,16}', pr['name'])
                    or type(pr.get('tool')) not in (int, float) or not 0 <= pr['tool'] <= LIMITS['tool'] or 0 < pr['tool'] < 1
                    or type(pr.get('bed')) not in (int, float) or not 0 <= pr['bed'] <= LIMITS['bed'] or 0 < pr['bed'] < 1):
                return False, 'Each preset needs a name, nozzle 0-%d and bed 0-%d.' % (LIMITS['tool'], LIMITS['bed'])
            clean.append({'name': pr['name'], 'tool': _deg(pr['tool']), 'bed': _deg(pr['bed'])})
        out['presets'] = clean
    return True, out


_SETTINGS_LOCK = threading.Lock()


def settings_save(new, from_defaults=False, basis=None):
    ok, res = settings_check(new)
    if not ok:
        return 400, {'error': res}
    with _SETTINGS_LOCK:
        cur = settings_view()
        # The form must have been built from the file as it is now: no newer save, and no recovered file
        # replaced by a form of stand-in defaults.
        if basis != cur['_ver'] or (from_defaults and cur['_ver'] != 'none' and cur['_ok'] is True):
            return 409, {'error': 'Settings changed since this pane opened. Close and reopen Settings; nothing was saved.'}
        return _settings_write(res)


def _settings_write(res):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    tmp = SETTINGS_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(res, fh, indent=1)
    os.replace(tmp, SETTINGS_FILE)
    return 200, {'accepted': True, 'settings': settings_view()}   # now Rick's own saved settings, new version


# ---------- Terminal: VulcanPrint's push socket, read through a small built-in WebSocket client ----------
class _Term:
    def __init__(self):
        self.lines, self.seq, self.lock, self.alive, self.running, self.seen = [], 0, threading.Lock(), False, False, 0.0

    def ensure(self):
        with self.lock:
            self.seen = time.time()
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True, name='vulcan-terminal').start()

    def add(self, text):
        with self.lock:
            self.seq += 1
            self.lines.append((self.seq, text[:300]))
            del self.lines[:-400]

    def since(self, n):
        if _gcode_events_cached():          # opening or closing the link fires ClientOpened/ClientClosed
            try:
                api('GET', 'version')
            except Exception:                # not answering: say the link is down, not that G-code is set
                return {'seq': self.seq, 'boot': BOOT, 'lines': [], 'connected': False}
            return {'seq': self.seq, 'boot': BOOT, 'lines': [], 'connected': False,
                    'locked': 'VulcanPrint sends G-code on events. The terminal is off while any G-code event is set.'}
        self.ensure()
        with self.lock:
            return {'seq': self.seq, 'boot': '%s.%d' % (BOOT, getattr(self, 'sess', 0)),
                    'lines': [[s, t] for s, t in self.lines if s > n], 'connected': self.alive}

    def _run(self):
        import hashlib
        sock = None
        upgraded = closed = False        # review 92: a close frame only on an open WebSocket, and only once
        close_code = 1001                # review 93: 1001 for a normal end; protocol or data errors say so (RFC 6455 7.4.1)
        try:
            u = parse.urlsplit(pb.base_url())
            if u.scheme not in ('http', 'https'):
                raise OSError('unsupported VulcanPrint address')
            if _gcode_events():                          # fresh check: passive login fires UserLoggedIn
                raise OSError('G-code events set')
            who = api('POST', 'login', {'passive': True})
            port = u.port or (443 if u.scheme == 'https' else 80)
            sock = socket.create_connection((u.hostname, port), timeout=3)
            if _gcode_events():                          # and again right before the upgrade: it fires ClientOpened
                raise OSError('G-code events set')
            sock.settimeout(5)
            self.last_data = time.time()
            if u.scheme == 'https':
                import ssl
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
            k = base64.b64encode(os.urandom(16)).decode()
            path = (u.path.rstrip('/') or '') + '/sockjs/websocket'
            sock.sendall(('GET %s HTTP/1.1\r\nHost: %s:%s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                          'Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n' % (path, u.hostname, port, k)).encode())
            hdr = b''
            while b'\r\n\r\n' not in hdr:
                chunk = self._recv(sock)                 # also stops when no page is watching
                hdr += chunk
                if len(hdr.split(b'\r\n\r\n', 1)[0]) > 16384:   # review 82: checked after the bytes are added
                    raise OSError('bad handshake')
            head, buf = hdr.split(b'\r\n\r\n', 1)
            want = base64.b64encode(hashlib.sha1((k + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
            lines = head.split(b'\r\n')
            fields = {}
            for line in lines[1:]:
                name, _, value = line.partition(b':')
                key = name.strip().lower()
                if key in (b'sec-websocket-accept', b'upgrade', b'sec-websocket-extensions', b'sec-websocket-protocol') and key in fields:
                    raise OSError('handshake not accepted')   # review 99: these may appear only once (RFC 6455 11.3)
                if key == b'connection' and key in fields:   # review 100: repeated list fields combine (RFC 9110 5.2)
                    fields[key] = fields[key] + b', ' + value.strip()
                    continue
                fields[key] = value.strip()
            status = lines[0].split(b' ', 2)
            if (len(status) < 2 or status[1] != b'101' or fields.get(b'upgrade', b'').lower() != b'websocket'
                    or b'upgrade' not in [t.strip().lower() for t in fields.get(b'connection', b'').split(b',')]
                    or fields.get(b'sec-websocket-accept') != want
                    # review 94: none offered, so a server that selects an extension or subprotocol fails the handshake
                    or fields.get(b'sec-websocket-extensions') or fields.get(b'sec-websocket-protocol')):
                raise OSError('handshake not accepted')
            upgraded = True
            if not who.get('name') or not who.get('session'):
                raise OSError('login refused')
            self._send(sock, json.dumps({'auth': '%s:%s' % (who.get('name'), who.get('session'))}))
            self.alive = False                           # set when VulcanPrint's first message arrives
            with self.lock:
                self.lines, self.sess = [], getattr(self, 'sess', 0) + 1
            sock.settimeout(5)
            frag, inmsg, msg_op = [], False, 1     # review 95: parts kept in a list, joined once at the end
            fraglen = 0
            while time.time() - self.seen < 90:          # stop once no page has asked for the terminal for 90 s
                while len(buf) < 2:
                    buf += self._recv(sock)
                b1, b2 = buf[0], buf[1]
                if b1 & 0x70 or b2 & 0x80:                 # reserved bits, or a masked frame from the server
                    raise OSError('bad frame bits')
                n, i = b2 & 0x7f, 2
                if n == 126:
                    while len(buf) < 4: buf += self._recv(sock)
                    n, i = struct.unpack('>H', buf[2:4])[0], 4
                    if n < 126:                      # review 90: RFC 6455 5.2, the minimal length encoding only
                        raise OSError('non-minimal frame length')
                elif n == 127:
                    while len(buf) < 10: buf += self._recv(sock)
                    n, i = struct.unpack('>Q', buf[2:10])[0], 10
                    if n < 65536 or n >> 63:
                        raise OSError('non-minimal frame length')
                op, fin = b1 & 0x0f, bool(b1 & 0x80)
                if op >= 8:
                    if n > 125 or not fin or op not in (8, 9, 10):
                        raise OSError('bad control frame')
                elif op not in (0, 1, 2) or (op == 0) != inmsg:
                    raise OSError('bad frame order')
                elif n > MAX_FRAME or fraglen + n > MAX_FRAME:
                    raise OSError('frame too large')
                while len(buf) < i + n:
                    buf += self._recv(sock)
                payload, buf = buf[i:i + n], buf[i + n:]
                if op == 8:
                    if len(payload) == 1:
                        raise OSError('bad close frame')
                    if len(payload) >= 2:                   # review 87: only a valid code is echoed; a bad reason fails
                        code = struct.unpack('>H', payload[:2])[0]
                        try:
                            payload[2:].decode('utf-8')
                        except UnicodeDecodeError:
                            raise OSError('bad close reason')
                        if not (code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011, 1012, 1013, 1014) or 3000 <= code <= 4999):
                            raise OSError('bad close code')
                    self._send(sock, payload[:2], 8)        # close reply
                    closed = True
                    break
                if op == 9:
                    self._send(sock, payload, 10)
                    continue
                if op == 10:
                    continue
                if op in (1, 2):
                    msg_op = op                             # review 87: a continuation keeps its message's opcode
                if op in (0, 1, 2):
                    frag.append(payload)
                    fraglen += len(payload)
                    if len(frag) > 1024:             # review 96: the parts are bounded too, not only their bytes
                        raise OSError('frame too large')
                    if not fin:
                        inmsg = True
                        continue
                    payload, frag, inmsg = b''.join(frag), [], False
                    fraglen = 0
                    if msg_op == 1:
                        try:
                            payload.decode('utf-8')
                        except UnicodeDecodeError:   # review 86: RFC 6455 8.1, invalid UTF-8 text fails the connection
                            raise OSError('invalid UTF-8 from VulcanPrint')
                    else:
                        continue                     # binary: VulcanPrint's terminal sends text only
                    try:
                        msg = json.loads(payload)
                    except ValueError:
                        continue
                    if isinstance(msg, dict) and 'reauthRequired' in msg:
                        raise OSError('reauth required')
                    if isinstance(msg, dict) and ('current' in msg or 'history' in msg):
                        self.last_data = time.time()
                    if isinstance(msg, dict) and not self.alive and ('current' in msg or 'history' in msg):
                        self.alive = True
                        self.add('— connected to VulcanPrint terminal —')
                    for kind in ('current', 'history'):
                        for line in ((msg.get(kind) or {}).get('logs') or []) if isinstance(msg, dict) else []:
                            self.add(str(line))
        except Exception as e:  # noqa: BLE001 - shown in the terminal, then retried on the next poll
            why = str(e)
            close_code = (1007 if why in ('invalid UTF-8 from VulcanPrint', 'bad close reason') else
                          1009 if why == 'frame too large' else
                          1002 if why in ('bad frame bits', 'non-minimal frame length', 'bad control frame', 'bad frame order',
                                          'bad close frame', 'bad close code') else
                          1003 if isinstance(e, ValueError) else 1001)
            self.add('— terminal link down: %s —' % type(e).__name__)
        finally:
            self.alive = False
            try:                          # review 91: a normal end says goodbye with a close frame (1001 going away)
                if sock and upgraded and not closed:
                    self._send(sock, struct.pack('>H', close_code), 8)
            except Exception:
                pass
            try:
                sock and sock.close()
            except OSError:
                pass
            with self.lock:
                self.running = False

    def _recv(self, sock):
        while True:
            last = getattr(self, 'last_data', time.time())
            if time.time() - self.seen >= 90:            # no page watching: stop even in the middle of a frame
                raise OSError('idle')
            if time.time() - last >= 30:                 # no terminal data for 30 s (pings do not count): reconnect
                raise OSError('stalled')
            try:
                d = sock.recv(65536)
            except socket.timeout:
                continue
            if not d:
                raise OSError('closed')
            return d

    @staticmethod
    def _send(sock, data, op=1):
        data = data.encode() if isinstance(data, str) else data
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n))
        sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


TERM = _Term()


# ---------- writes ----------
TEMP_MAX_AGE = 7                    # s: an older nozzle reading is not trusted (VulcanPrint polls every 2-5 s)
TEMP_WINDOW = 16                    # s: three reports at the slowest 5 s polling span 10 s


def _real_rows(hist):
    rows = sorted((h for h in (hist or []) if isinstance(h, dict) and type(h.get('time')) in (int, float)),
                  key=lambda h: h['time'])
    tg = lambda h: ((h.get('tool0') or {}).get('target'), (h.get('bed') or {}).get('target'))
    return [h for prev, h in zip(rows, rows[1:]) if tg(h) == tg(prev)]


def _report_times(hist):
    """Times of real temperature reports. VulcanPrint also writes a history entry whenever a heater target changes,
    carrying the last reading forward; such an entry shows a target different from the entry before it, so it is
    dropped (and the first entry, which has nothing to compare with)."""
    rows = sorted((h for h in (hist or []) if isinstance(h, dict) and type(h.get('time')) in (int, float)),
                  key=lambda h: h['time'])
    tg = lambda h: ((h.get('tool0') or {}).get('target'), (h.get('bed') or {}).get('target'))
    return [h['time'] for prev, h in zip(rows, rows[1:]) if tg(h) == tg(prev)]


def _report_rows(hist):
    """The real temperature reports (target-change entries dropped, as _report_times)."""
    rows = sorted((h for h in (hist or []) if isinstance(h, dict) and type(h.get('time')) in (int, float)),
                  key=lambda h: h['time'])
    tg = lambda h: ((h.get('tool0') or {}).get('target'), (h.get('bed') or {}).get('target'))
    return [h for prev, h in zip(rows, rows[1:]) if tg(h) == tg(prev)]


def _rows_on_clock(t):
    """review 107: the real reports of a _readings() answer up to the K8's own now (+1 s); all of them if the K8 gave
    no clock (such an answer is never fresh)."""
    rows = _report_rows(t.get('history'))
    now = t.get('_k8_now')
    return rows if now is None else [x for x in rows if x['time'] <= now + 1]


def _raw_target(hist, key, now=None):
    """Final check: the target in the newest history row of any kind (a target-change row included), up to the K8's
    own now; None if that row has no numeric target."""
    # final check 2: the newest row that carries a numeric target for THIS heater (a later row for the other heater
    # does not hide it), and rows stamped after the K8's now count too: here they can only block a confirmation
    rows = sorted((x for x in (hist or []) if isinstance(x, dict) and type(x.get('time')) in (int, float)
                   and type((x.get(key) or {}).get('target')) in (int, float) and type((x.get(key) or {}).get('target')) is not bool),
                  key=lambda x: x['time'])
    if not rows:
        return None
    if now is None:
        return rows[-1][key]['target']
    # final check 3: the newest on-clock row and every future-stamped row are read; any non-zero among them wins
    on = [x for x in rows if x['time'] <= now + 1]
    cands = ([on[-1]] if on else []) + [x for x in rows if x['time'] > now + 1]
    hot = [x[key]['target'] for x in cands if x[key]['target'] != 0]
    return hot[-1] if hot else cands[-1][key]['target']


def _target_of(rt, top, raw=None):
    """review 109: one heater target from the newest fresh report (rt) and the response's own (top): a non-zero value in
    either is the target; 0 only when the report says 0 and the response does not say otherwise; else None."""
    num = lambda v: type(v) in (int, float)
    if num(raw) and raw != 0:                # final check: the newest row of any kind setting it on wins
        return raw
    if num(rt) and rt != 0:
        return rt
    if num(top) and top != 0:
        return top
    return rt if num(rt) else None


def _report_actual(hist, key, now=None, field='actual'):
    """review 105: a heater's reading from the newest real report, never the cached top-level value (None if that
    report does not carry it). review 106: with now (the K8's clock), only reports inside the freshness window count,
    so a report stamped in the future (clock stepped back) is never the one read."""
    rows = _report_rows(hist)
    if now is not None:
        rows = [x for x in rows if x['time'] <= now + 1 and now - x['time'] <= TEMP_WINDOW]
    v = (rows[-1].get(key) or {}).get(field) if rows else None
    return v if type(v) in (int, float) else None


def _temps_fresh(hist, now=None):
    """The printer is still reporting: three real reports in the last TEMP_WINDOW seconds spanning at least 3.5 s,
    the newest within TEMP_MAX_AGE. now: the printer's own clock when known (review 88), else Smedley's."""
    now = time.time() if now is None else now
    recent = [x for x in _report_times(hist) if now - x <= TEMP_WINDOW and x <= now + 1]
    return len(recent) >= 3 and recent[-1] - recent[0] >= 3.5 and now - recent[-1] <= TEMP_MAX_AGE


def _printer_k8(path):
    """A GET of VulcanPrint with the K8's own clock (its HTTP Date), so freshness is judged on the printer's time
    (review 95, as the cutoff does since review 88). Returns (json, k8_now or None)."""
    with _open('GET', 'api/' + path, timeout=5) as r:
        d = json.loads(r.read(4_000_000) or b'{}')
        k8_now = _k8_clock(r)             # review 88: the K8's own clock, so skew cannot fool freshness
    return d, k8_now


def _temp_actual():
    """The nozzle reading, only if VulcanPrint's latest sample is recent (its readings stop when reporting stalls)."""
    try:
        d, k8_now = _printer_k8('printer?exclude=sd,state&history=true&limit=12')
        t = d.get('temperature') or {}
        if k8_now is None or not _temps_fresh(t.get('history'), k8_now):
            return None
        return _report_actual(t.get('history'), 'tool0', k8_now)   # review 105/106: the nozzle's own newest fresh report
    except Exception:
        return None


_TL_FILE = os.path.expanduser('~/.config/biggy/vulcan-timelapse.json')


def _remember_timelapse(cfg):
    keep = dict(_remembered_timelapse())
    keep.update({k: cfg[k] for k in ('fps', 'postRoll', 'interval', 'retractionZHop', 'minDelay', 'renderAfterPrint')
                 if k in cfg and cfg[k] is not None})
    if 'savedType' in cfg:                       # the mode last saved through VULCAN
        keep['savedType'] = cfg['savedType']
    if keep:
        try:
            with open(_TL_FILE, 'w', encoding='utf-8') as fh:
                json.dump(keep, fh)
        except OSError:
            pass


def _remembered_timelapse():
    try:
        with open(_TL_FILE, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


HELLO_OK = ('M110 N0', 'M110', '')


def _plugins_ok():
    """Only reviewed add-ons are installed on the K8 (any other one, enabled or not, hidden or not, could add G-code
    to connect or disconnect through a hook). Read on the K8; unknown = not ok."""
    return _k8_url() and _addons_reviewed(_k8_inventory()) and _loaded_addons_reviewed()


def _connection_scripts(live=True):
    """True when VulcanPrint has G-code that runs on connect or disconnect (or when it cannot be read)."""
    try:
        settings = api('GET', 'settings')
    except Exception:
        return True
    if not _plugins_ok():
        return True
    sc = ((settings.get('plugins') or {}).get('serial_connector') or {})
    hello = sc.get('helloCommand', (settings.get('serial') or {}).get('helloCommand'))
    if not isinstance(hello, str) or hello.strip().upper() not in HELLO_OK:   # the handshake line is G-code too
        return True
    gcode = (settings.get('scripts') or {}).get('gcode') if isinstance(settings.get('scripts'), dict) else None
    if not isinstance(gcode, dict):        # redacted or missing: cannot prove there are none
        return True
    for k in ('afterPrinterConnected', 'beforePrinterDisconnected'):
        v = gcode.get(k, '')                 # absent: none configured
        if v is None or str(v).strip():      # null: redacted for this key, so it cannot be proven empty
            return True
    return _gcode_events(settings, live)


_ev_cache = {'at': 0.0, 'v': True}


def _gcode_events_cached():
    if time.monotonic() - _ev_cache['at'] > 10:
        _ev_cache.update(at=time.monotonic(), v=_gcode_events())
    return _ev_cache['v']


def _events_config(settings):
    ev = (settings.get('system') or {}).get('events') if isinstance(settings, dict) else None
    if not isinstance(ev, dict):
        return True
    enabled = ev.get('enabled', True)                   # missing: OctoPrint's default
    subs = ev.get('subscriptions', [])
    if enabled not in (True, False):                    # null: redacted, cannot be proven off
        return True
    if enabled is False:
        return False
    if not isinstance(subs, list):
        return True
    for s in subs:
        if not isinstance(s, dict):
            return True
        if s.get('enabled', True) is not False:      # G-code or a system command: either can drive the printer
            return True
    return False


K8_INVENTORY = r"""
import json, os, subprocess
from importlib.metadata import entry_points
out = {"active": subprocess.run(["systemctl", "is-active", "octoprint"], capture_output=True, text=True).stdout.strip()}
try:
    import yaml
    d = yaml.safe_load(open("/run/vulcan/config-at-start.yaml"))
    out["loaded_ok"] = isinstance(d, dict) and bool(d)
    e = d.get("events", {}) if isinstance(d, dict) else None
    out["events"] = e if isinstance(e, dict) else None     # None: present but not a mapping (null) = unknown
    sysd = d.get("system") if isinstance(d, dict) else None
    out["legacy"] = bool(isinstance(e, dict) and set(e) - {"enabled", "subscriptions"}) or (isinstance(sysd, dict) and "events" in sysd)
except Exception:
    out["loaded_ok"] = False
try:
    out["addons"] = sorted(set(x.name for x in entry_points(group="octoprint.plugin")))
except Exception:
    out["addons"] = None
def plugin_dir(cfg):
    f = (cfg or {}).get("folder") if isinstance(cfg, dict) else None
    v = f.get("plugins") if isinstance(f, dict) else None
    if v is None or v == "":
        return os.path.expanduser("~/.octoprint/plugins")
    if not isinstance(v, str) or not os.path.isabs(v):
        raise ValueError("relative plugin folder")        # VulcanPrint uses the path as written (no ~ expansion)
    return v
def scripts_dir_ok(cfg):
    f = (cfg or {}).get("folder") if isinstance(cfg, dict) else None
    v = f.get("scripts") if isinstance(f, dict) else None
    return v is None or v == "" or (isinstance(v, str) and os.path.isabs(v))
def hidden(cfg):
    pm = ((cfg or {}).get("plugins") or {}).get("pluginmanager") if isinstance(cfg, dict) else None
    h = pm.get("hidden") if isinstance(pm, dict) else None
    return bool(h)
dirs = {os.path.expanduser("~/.octoprint/plugins")}          # OctoPrint's fallback folder is always looked at
try:
    snap = yaml.safe_load(open("/run/vulcan/config-at-start.yaml"))
    saved = yaml.safe_load(open(os.path.expanduser("~/.octoprint/config.yaml")))
    dirs.add(plugin_dir(snap))
    dirs.add(plugin_dir(saved))
    out["hidden"] = hidden(snap) or hidden(saved)
    out["scripts_ok"] = scripts_dir_ok(snap) and scripts_dir_ok(saved)
except Exception:
    out["loaded_ok"] = False
    out["hidden"] = True
    out["scripts_ok"] = False
    saved = None
try:                                                         # the timelapse mode VulcanPrint has saved
    w = saved.get("webcam") if isinstance(saved, dict) else None
    tlc = w.get("timelapse") if isinstance(w, dict) else None
    out["timelapse_saved"] = ((tlc.get("type") or "off") if isinstance(tlc, dict) else "off") if isinstance(saved, dict) else None
    sc = {}                                                  # its saved recording settings (VulcanPrint defaults)
    if isinstance(saved, dict):
        tld = tlc if isinstance(tlc, dict) else {}
        opt = tld.get("options") if isinstance(tld.get("options"), dict) else {}
        # OctoPrint's own defaults where the file omits a value (fps 25, post-roll 0, interval 10, render always)
        sc = {"fps": tld.get("fps", 25), "postRoll": tld.get("postRoll", 0),
              "renderAfterPrint": tld.get("renderAfterPrint", "always"), "interval": opt.get("interval", 10)}
        for key in ("retractionZHop", "minDelay"):
            if key in opt:
                sc[key] = opt[key]
        sc = {k2: v2 for k2, v2 in sc.items() if v2 is not None}
    out["timelapse_saved_cfg"] = sc if isinstance(saved, dict) else None
except Exception:
    out["timelapse_saved"] = None
    out["timelapse_saved_cfg"] = None
files = set()
try:
    for pd in dirs:
        if os.path.isdir(pd):
            files |= set(n for n in os.listdir(pd) if n != "__pycache__")
    out["files"] = sorted(files)
except Exception:
    out["files"] = None
print(json.dumps(out))
"""
ADDONS_REVIEWED = ('file_check', 'firmware_check', 'pi_support', 'vulcanorb')   # installed packages, reviewed
PLUGIN_FILES_REVIEWED = ('vulcanprint_brand',)                                   # ~/.octoprint/plugins, reviewed


def _k8_inventory():
    """What the K8 has, read on the K8: service state, the configuration VulcanPrint started with (its loaded event
    subscriptions) and every installed add-on plugin, enabled, hidden or pending alike. None when unreadable."""
    import subprocess
    try:
        r = subprocess.run(['/usr/bin/ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=4', '-o', 'StrictHostKeyChecking=yes',
                            '-o', 'UserKnownHostsFile=' + pb.KNOWN_HOSTS, pb.HOST, '/home/flabouy/OctoPrint/venv/bin/python -'],
                           input=K8_INVENTORY, capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return None
        inv = json.loads(r.stdout.strip())
        return inv if isinstance(inv, dict) else None
    except Exception:
        return None


_INV_CACHE = {'at': 0.0, 'v': None, 'th': None, 'gen': 0}
_INV_LOCK = threading.Lock()


def _inventory_forget():
    """After a change on the K8 (a timelapse save): drop the cached inventory, and any read already in flight."""
    with _INV_LOCK:
        _INV_CACHE.update(at=0.0, v=None, th=None, gen=_INV_CACHE.get('gen', 0) + 1)


def _inventory_quick(wait=3.0, fresh=30.0):
    """The K8 inventory for display: a result under 30 s old, else a new read waited on for at most 3 s. The read
    keeps going in the background and its answer serves the next setup. None when not known in time."""
    with _INV_LOCK:
        if _INV_CACHE['v'] is not None and time.monotonic() - _INV_CACHE['at'] < fresh:
            return _INV_CACHE['v']
        th = _INV_CACHE['th']
        if th is None or not th.is_alive():
            gen = _INV_CACHE.get('gen', 0)
            def run():
                v = _k8_inventory()
                with _INV_LOCK:
                    if _INV_CACHE.get('gen', 0) == gen:      # nothing changed on the K8 since this read began
                        _INV_CACHE.update(v=v, at=time.monotonic())
            th = threading.Thread(target=run, daemon=True)
            _INV_CACHE['th'] = th
            th.start()
    th.join(wait)
    with _INV_LOCK:
        v = _INV_CACHE['v']
        return v if v is not None and time.monotonic() - _INV_CACHE['at'] < fresh else None


def _addons_reviewed(inv):
    return (isinstance(inv, dict) and isinstance(inv.get('addons'), list) and isinstance(inv.get('files'), list)
            and inv.get('hidden') is False                       # hidden plugins can drop out of every list
            and inv.get('scripts_ok') is True                    # a relative scripts folder: VulcanPrint resolves it
            and set(inv['addons']) <= set(ADDONS_REVIEWED) and set(inv['files']) <= set(PLUGIN_FILES_REVIEWED))


LOADED_ADDONS_REVIEWED = ('vulcanprint_brand', 'vulcanorb')


def _loaded_addons_reviewed():
    """The running VulcanPrint's own plugin list (loaded add-ons, including ones pending removal whose files are
    already gone) holds only bundled plugins and the reviewed add-ons. Unknown = not ok."""
    try:
        with _open('GET', 'plugin/pluginmanager/plugins', timeout=8) as r:
            plugins = json.loads(r.read(4_000_000)).get('plugins')
        return isinstance(plugins, list) and all(
            isinstance(p, dict) and (p.get('bundled') is True or p.get('key') in LOADED_ADDONS_REVIEWED) for p in plugins)
    except Exception:
        return False


def _k8_url():
    u = parse.urlsplit(pb.base_url())
    return (u.scheme, u.hostname, u.port or 80, u.path.rstrip('/')) == ('http', pb.HOST.split('@', 1)[1], 5000, '')


def _port_answers():
    """Something answers on VulcanPrint's address. Only a refused connection proves nothing listens there; any HTTP
    response (error or malformed) or a timeout after connecting counts as an answer."""
    try:
        with _open('GET', 'api/version', timeout=3) as r:
            r.read(1000)
        return True
    except error.HTTPError:
        return True
    except error.URLError as e:
        return not isinstance(getattr(e, 'reason', None), ConnectionRefusedError)
    except Exception:
        return True


def _loaded_events():
    """True when the running VulcanPrint may act on events (a loaded subscription, or an unreviewed add-on that can
    handle events), or when that cannot be read. A stopped service runs nothing."""
    if not _k8_url():
        return True                                  # not the K8's VulcanPrint service: unknown
    inv = _k8_inventory()
    if inv is None:
        return True
    if inv.get('active') in ('inactive', 'failed'):
        return _port_answers()                      # the unit is stopped: anything answering is unknown
    if inv.get('active') != 'active' or not inv.get('loaded_ok') or not _addons_reviewed(inv):
        return True
    if not _loaded_addons_reviewed():
        return True
    ev = inv.get('events')
    if not isinstance(ev, dict) or inv.get('legacy') is not False:
        return True                                  # null, or legacy triggers VulcanPrint migrated at start
    return _events_config({'system': {'events': {'enabled': ev.get('enabled', True),
                                                 'subscriptions': ev.get('subscriptions', [])}}})


def _gcode_events(settings=None, live=True):
    """True when a VulcanPrint event subscription can send G-code (Connected, Upload, ...), or when unknown:
    the saved settings (what the next start loads) or, with live, what the running VulcanPrint loaded."""
    try:
        settings = settings if settings is not None else api('GET', 'settings')
    except Exception:
        return True
    return _events_config(settings) or (live and _loaded_events())


def _known(path, sig=None):
    """The file exists and is still the version the page named (sig)."""
    return _ident['ok'] and isinstance(sig, str) and any(f['path'] == path and f['sig'] == sig for f in (_files() or []))


def _files_action(deadline, idle_needed, action):
    """Wait for the files lock within the time budget, re-read the job state under it, then act."""
    if not _files_lock.acquire(timeout=max(0.0, min(10.0, deadline - time.monotonic()))):
        return 409, {'error': 'A file upload is running. Try again when it finishes.'}
    try:
        try:
            state = api('GET', 'job').get('state') or ''
        except Exception:
            return 503, {'error': 'VulcanPrint state unknown. Nothing was sent.'}
        if not idle_needed(state):
            return 409, {'error': 'VULCAN is %s. Nothing was sent.' % (state.lower() or 'in an unknown state')}
        def state_ok():
            try:
                st = api('GET', 'job').get('state') or ''
            except Exception:
                return False
            return idle_needed(st)
        res = action(state_ok)
        if res:
            return res
        return None
    finally:
        _files_lock.release()


# ---------- heater cutoff (Rick 2026-12-15 06:14: "Heater cutoff is a safety issue so it should always be allowed and
# then verified after a period of time") ----------
CUTOFF_CONFIRM_S = 8               # targets read back as 0 within this (a real report after the send)
CUTOFF_VERIFY_S = 90               # then each heater's reading must be falling (or already cool) this long after
CUTOFF_COOL_C = 45
_HKEY = {'tool': 'tool0', 'bed': 'bed'}
_HNAME = {'tool': 'nozzle', 'bed': 'bed'}
# one record per heater (review 80: a second cutoff must not erase the first heater's pending check)
_cutoff = {}                       # heater -> {at, start, targetsZero, cooling, checked}
_cutoff_lock = threading.Lock()
# review 81: a cutoff voids any heating write still in progress. Heating writes check the epoch and send under
# a cutoff bumps the epoch first, waits out only a write already on the wire, then sends 0 (review 89).
_cutoff_epoch = [0]


class CutoffCame(Exception):
    pass


_heat_done_epoch = {'tool': -1, 'bed': -1}   # per heater: newest epoch whose heat write went out (review 98/99)


def _gcode_heaters(cmd):
    """review 100: the heaters a terminal command can set. M104/M109 the nozzle, M140/M190 the bed, M303 either; a
    query (M105) or a move sets none; a line that is not a plain G/M/T code (a macro, an @command) counts as both."""
    c = cmd if isinstance(cmd, dict) else {}
    lines = [str(x) for x in (c.get('commands') if isinstance(c.get('commands'), list) else [])]
    if c.get('command'):
        lines.append(str(c['command']))
    hs = set()
    for ln in lines:
        t = ln.split(';', 1)[0].strip().upper()
        if not t:
            continue
        m = re.match(r'^(?:N\d+\s*)?([GMT])0*(\d+)(?![\d.])', t)   # review 101: G1X10 is G1
        if not m:
            return ('tool', 'bed')
        if m.group(1) != 'M':
            continue
        n = int(m.group(2))
        if n in (104, 109):
            hs.add('tool')
        elif n in (140, 190):
            hs.add('bed')
        elif n == 303:
            hs.update(('tool', 'bed'))
    return tuple(sorted(hs))


def _heat_write(epoch, path, cmd):
    """review 89: no lock held through the state checks; the epoch is checked now and again by the write guard right
    before the bytes go out. A cutoff waits out only a write already on the wire (_inflight)."""
    if _cutoff_epoch[0] != epoch:
        raise CutoffCame()
    g0 = getattr(_budget, 'guard', None)
    # review 90: the epoch is checked last, after the guard's own lookups, on the wire (_write holds _inflight)
    _budget.guard = lambda jd: (g0(jd) if g0 else True) and _cutoff_epoch[0] == epoch
    # review 98/99: _write marks it sent, per heater, once every check has passed
    p_ = str(path)
    hs_ = (('tool',) if p_ == 'printer/tool' else ('bed',) if p_ == 'printer/bed' else
           _gcode_heaters(cmd) if p_ == 'printer/command' else
           ('tool', 'bed') if (p_.startswith('files/') and (cmd or {}).get('print')) else
           # review 109: Resume (and start/restart) run the print's own script, which can heat either heater
           ('tool', 'bed') if (p_.endswith('job') and ((cmd or {}).get('action') == 'resume' or (cmd or {}).get('command') in ('start', 'restart'))) else ())
    _budget.heat_epoch = (epoch, hs_) if hs_ else None   # connect/pause/etc. set no heater, so they never stand a retry down
    try:
        api('POST', path, cmd)
    except Changed:
        if _cutoff_epoch[0] != epoch:
            raise CutoffCame()
        raise
    finally:
        _budget.guard = g0
        _budget.heat_epoch = None


def _pause_script():
    """True when VulcanPrint has G-code to run on pause (or it cannot be read)."""
    try:
        g = ((api('GET', 'settings').get('scripts') or {}).get('gcode'))
    except Exception:
        return True
    if not isinstance(g, dict):
        return True
    v = g.get('afterPrintPaused', '')
    return v is None or bool(str(v).strip())


_OFF_LINE = re.compile(r'^(?:N\d+\s*)?M0*(104|109|140|190)(?![\d.])(?:\s*T0)?\s*S\s*0*(?:\.0*)?(?![\d.])(?:\s*T0)?\s*(?:\*\d+)?$', re.I)


def _off_heaters(body):
    """Final check: a terminal line that does nothing but set heater targets to 0 (M104/M109 S0 nozzle, M140/M190
    S0 bed) is a heater cutoff, with the cutoff's own handling. Returns the heaters, or ()."""
    cmd = body.get('command') if body.get('op') == 'gcode' else None
    if not isinstance(cmd, str):
        return ()
    m = _OFF_LINE.match(cmd.split(';', 1)[0].strip())
    return (('tool',) if m.group(1) in ('104', '109') else ('bed',)) if m else ()


def _is_cutoff(body):
    zero = lambda v: type(v) in (int, float) and v == 0          # final check: 0.0 is off too; JSON true/false never
    op = body.get('op')
    if op == 'temps':
        return zero(body.get('tool')) and zero(body.get('bed'))
    if op == 'temp':
        return body.get('heater') in LIMITS and zero(body.get('value'))
    return bool(_off_heaters(body))


_last_cutoff = [0.0]                 # final check 2: when the latest heater cutoff began
_K8_OFF = {'at': 0.0, 'off': None}     # final check: the K8's clock offset, measured over SSH


def _k8_offset_refresh():
    """VulcanPrint sends no HTTP Date header, so its clock is read over the same pinned SSH link as K8 power: the K8's
    own `date`, taken at the midpoint of a fast round trip. Runs only where HEPH_K8_CLOCK_SSH=1 (the GUI's LaunchAgent),
    never in tests."""
    import subprocess
    from api import printer_bridge as pb
    while True:
        try:
            t0 = time.time()
            out = subprocess.run(['/usr/bin/ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=3', '-o', 'StrictHostKeyChecking=yes',
                                  '-o', 'UserKnownHostsFile=' + pb.KNOWN_HOSTS, pb.HOST, 'date +%s.%N'],
                                 capture_output=True, text=True, timeout=8)
            t1 = time.time()
            k = float(out.stdout.strip())
            if out.returncode == 0 and t1 - t0 < 2.0:
                _K8_OFF.update(at=time.monotonic(), off=k - (t0 + t1) / 2)
        except Exception:
            pass
        time.sleep(300)


if os.environ.get('HEPH_K8_CLOCK_SSH') == '1':
    threading.Thread(target=_k8_offset_refresh, daemon=True, name='vulcan-k8-clock').start()


def _k8_clock(r):
    """The K8's now: its HTTP Date when it sends one (+0.5 s for the whole-second header), else Smedley's clock plus the
    SSH-measured offset (at most 15 min old); None when neither is known (then nothing is fresh, review 96)."""
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(r.headers.get('Date')).timestamp() + 0.5
    except Exception:
        pass
    if _K8_OFF['off'] is not None and time.monotonic() - _K8_OFF['at'] < 900:
        return time.time() + _K8_OFF['off']
    return None


def _readings():
    """(temperatures, fresh): fresh only when VulcanPrint is still reporting (review 80: no cached proof)."""
    with _open('GET', 'api/printer?exclude=sd,state&history=true&limit=12', timeout=5) as r:
        t = (json.loads(r.read(4_000_000) or b'{}').get('temperature') or {})
        k8_now = _k8_clock(r)             # review 88: the K8's own clock, so skew cannot fool freshness
    t['_k8_now'] = k8_now                 # review 106: per-heater readings are taken on the same clock
    return t, (k8_now is not None and _temps_fresh(t.get('history'), k8_now))   # review 96: no K8 date, not fresh


def _stop_print_heating():
    """Final check 2: a print that is running (Printing, Resuming, Starting) would set heaters again from its own file, so a
    cutoff or a Lockout pauses it. VulcanPrint runs pause G-code (its script or a G-code event) that could reheat or
    move the head, so when either is set nothing is sent and Rick is told to cancel. Returns what to say."""
    jst = ((api('GET', 'job') or {}).get('state') or '')
    if not jst.startswith(('Printing', 'Resuming', 'Starting')):
        return []
    if _pause_script() or _gcode_events():
        return ['a print is still running and VulcanPrint runs G-code when it pauses: cancel it now']
    with _open('POST', 'api/job', {'command': 'pause', 'action': 'pause'}, timeout=5) as r:
        r.read(10000)
    return ['the print was paused so its file cannot heat again']


def heater_cutoff(body):
    """Set the heater targets to 0 with no gate (commissioning, Lockout, job state, events, the command lock or the
    0.3 s spacing): turning a heater off cannot heat or move anything. Sent directly, not through the write budget. The
    targets are read back to confirm, and each heater's readings are checked falling CUTOFF_VERIFY_S later."""
    heaters = ['tool', 'bed'] if body.get('op') == 'temps' else list(_off_heaters(body)) if body.get('op') == 'gcode' else [body['heater']]
    _cutoff_epoch[0] += 1                # any heating write not yet sent is now void
    _last_cutoff[0] = time.time()        # final check 2: known at once, before any read (a request asked before it is void)
    stamp = time.time()                  # review 84: the record's stamp; a later cutoff of the same heater is never overwritten
    with _cutoff_lock:                    # final check 3: on disk, unsent, before the first read, so a restart sends it
        for h in heaters:
            if (_cutoff.get(h) or {}).get('at', 0) <= stamp:
                _cutoff[h] = {'at': stamp, 'targetsZero': None, 'cooling': None, 'checked': 0.0, 'sent': False, 'start': None}
        _save_cutoff()
    sent, notes, failed = [], [], []
    try:
        start, fresh0 = _readings()
        base_rows = _report_rows(start.get('history'))
        base_t = base_rows[-1]['time'] if base_rows else None   # review 87: the printer's own clock, never Smedley's
        if not fresh0:
            start = {}                   # a stale baseline proves nothing (review 81)
    except Exception:
        start, base_t = {}, None
    post_at = {}                         # review 86: each heater's own send time, taken under the heat lock
    late = not _inflight.acquire(timeout=3)   # review 89: wait out only a write already on the wire, never its state checks
    if not late:
        _inflight.release()
    else:
        # review 97: a write still holding the wire after 3 s may yet go out after this cutoff: once it lets go, the
        # same OFF is sent again, so the last word is always 0
        ep_cut = _cutoff_epoch[0]

        def _note(hs, outcome):
            with _cutoff_lock:
                for h2 in hs:
                    if (_cutoff.get(h2) or {}).get('at') == stamp:
                        _cutoff[h2]['resend'] = outcome
                _save_cutoff()

        def _resend(hs=list(heaters)):
            # review 98: the resend holds the wire for its own OFF writes, stands down if a heat command was accepted
            # after this cutoff (the newer command wins), and its outcome is recorded either way
            if not _inflight.acquire(timeout=40):
                _note(hs, 'timeout: the earlier write never let go of the wire')
                return
            try:
                # review 99: decided per heater: a newer heat write or a newer cutoff of THAT heater stands its retry down
                skip = [h2 for h2 in hs if _heat_done_epoch[h2] >= ep_cut or (_cutoff.get(h2) or {}).get('at', 0) > stamp]
                if skip:
                    _note(skip, 'not needed: a newer command for this heater came after the cutoff')
                hs = [h2 for h2 in hs if h2 not in skip]
                bad = []
                for h2 in hs:
                    p2, c2 = (('api/printer/tool', {'command': 'target', 'targets': {'tool0': 0}}) if h2 == 'tool'
                              else ('api/printer/bed', {'command': 'target', 'target': 0}))
                    try:
                        with _open('POST', p2, c2, timeout=5) as r2:
                            r2.read(10000)
                    except Exception:
                        bad.append(h2)
                _note([h2 for h2 in hs if h2 not in bad], 'sent again after the late write')
                if bad:
                    _note(bad, 'FAILED: the second OFF did not go out')
            finally:
                _inflight.release()
        threading.Thread(target=_resend, daemon=True, name='vulcan-cutoff-resend').start()
    with _cutoff_lock:                    # review 92 + final check 2: every heater of this cutoff is on disk, unsent, before
        for h in heaters:                 # the first OFF goes out, so a restart in between sends all of them again
            if (_cutoff.get(h) or {}).get('at', 0) <= stamp:
                _cutoff[h] = {'at': stamp, 'targetsZero': None, 'cooling': None, 'checked': 0.0, 'sent': False,
                              'start': _report_actual(start.get('history'), _HKEY[h], start.get('_k8_now'))}
        _save_cutoff()
    try:
      for h in heaters:
        path, cmd = (('api/printer/tool', {'command': 'target', 'targets': {'tool0': 0}}) if h == 'tool'
                     else ('api/printer/bed', {'command': 'target', 'target': 0}))
        post_at[h] = time.time()
        try:
            with _open('POST', path, cmd, timeout=5) as r:
                r.read(10000)
            sent.append(h)
            with _cutoff_lock:            # final check: a restart after this point does not send it again
                if (_cutoff.get(h) or {}).get('at') == stamp:
                    _cutoff[h]['sent'] = True
                    _save_cutoff()
        except error.HTTPError as e:
            failed.append(h)
            notes.append('%s refused (%d%s)' % (_HNAME[h], e.code, ', printer not connected' if e.code == 409 else ''))
        except Exception:                 # review 90: no reply is not a refusal: it may have gone through, so it is
            sent.append(h)                # confirmed and verified like a sent one, and said as uncertain
            notes.append('%s: no answer to the send, it may have gone through' % _HNAME[h])
    finally:
        pass
    # final check: a running print would set the heater again from its own file, so the cutoff pauses it too. A pause
    # script that moves the head runs only while VULCAN is armed; otherwise the print is left for Rick, and said so.
    pnotes = []                          # said with the result; never turns a cutoff that read back as 0 into a failure
    if sent:
        try:
            pnotes += _stop_print_heating()
            if any('paused' in x for x in pnotes):     # final check 3: the file may have set a heater between OFF and pause
                for h in sent:
                    p3, c3 = (('api/printer/tool', {'command': 'target', 'targets': {'tool0': 0}}) if h == 'tool'
                              else ('api/printer/bed', {'command': 'target', 'target': 0}))
                    with _open('POST', p3, c3, timeout=5) as r3:
                        r3.read(10000)
        except Exception:
            pnotes.append('the print state could not be read: check that nothing is printing')
    try:                                  # review 88: the newest report once both offs are out; confirmation needs a newer one
        t0, _f0 = _readings()
        rows0 = _rows_on_clock(t0)               # review 107: on the K8's clock
        # review 108: a read without the K8's clock gives no baseline (the first clocked read becomes it)
        base_t = rows0[-1]['time'] if rows0 and t0.get('_k8_now') is not None else None   # review 89
    except Exception:
        base_t = None                     # no post-send baseline: the first confirmation read becomes it
    now0 = stamp
    with _cutoff_lock:                    # review 88: the check is recorded before confirmation, so a restart keeps it
        for h in sent:
            if (_cutoff.get(h) or {}).get('at', 0) <= stamp:
                kept = {k: v for k, v in (_cutoff.get(h) or {}).items() if k == 'resend'}   # review 100: never erase a retry outcome
                _cutoff[h] = dict({'at': now0, 'targetsZero': None, 'cooling': None, 'checked': 0.0,
                                   'start': _report_actual(start.get('history'), _HKEY[h], start.get('_k8_now'))}, **kept)
        for h in failed:                  # review 89: a failed heater is saved too, before confirmation
            if (_cutoff.get(h) or {}).get('at', 0) <= stamp:
                kept = {k: v for k, v in (_cutoff.get(h) or {}).items() if k == 'resend'}
                _cutoff[h] = dict({'at': now0, 'targetsZero': False, 'cooling': False, 'checked': time.time(), 'start': None, 'failed': True, 'sent': False}, **kept)
        persisted = _save_cutoff()
    confirmed, per = None, {}
    sent_at = max([post_at[h] for h in sent] or [stamp])   # review 83/84/86: a report after the last heater's send
    end = time.monotonic() + CUTOFF_CONFIRM_S
    while sent and time.monotonic() < end:
        try:
            t, fresh = _readings()
            # review 82/83: cached zeros or a target-change entry confirm nothing; a real report after the send does
            rows = _rows_on_clock(t)              # review 107: a future-stamped row is never the baseline or a report
            after = [h for h in rows if base_t is None or h['time'] > base_t]
            if base_t is None:            # review 88: no baseline: the first read becomes it, a later report confirms
                base_t = rows[-1]['time'] if rows and t.get('_k8_now') is not None else None   # review 108: a clocked read only
                after = []
            # review 91: per heater, and the response's current target must be 0 too (a newer target change wins)
            zero = lambda v: type(v) in (int, float) and v == 0          # review 110: JSON false is not a reading of 0
            raw = lambda h: _raw_target(t.get('history'), _HKEY[h], t.get('_k8_now'))   # final check: a newer target change
            per = {h: bool(fresh) and bool(after) and zero((after[-1].get(_HKEY[h]) or {}).get('target'))
                   and zero((t.get(_HKEY[h]) or {}).get('target')) and (raw(h) is None or zero(raw(h))) for h in sent}
            confirmed = all(per.values()) if per else False
        except Exception:
            pass
        if confirmed:
            break
        time.sleep(1.0)
    now = stamp
    mine = []
    with _cutoff_lock:
        newer = lambda h: (_cutoff.get(h) or {}).get('at', 0) > stamp   # a later cutoff of this heater owns its record
        for h in sent:
            if not newer(h):
                kept = {k: v for k, v in (_cutoff.get(h) or {}).items() if k == 'resend' and (_cutoff.get(h) or {}).get('at') == now}
                _cutoff[h] = {'at': now, 'targetsZero': bool(per.get(h)), 'cooling': None, 'checked': 0.0, 'sent': bool(per.get(h)),   # final check 3
                              'start': _report_actual(start.get('history'), _HKEY[h], start.get('_k8_now')), **kept}   # review 99: a retry outcome stays
                mine.append(h)
        for h in failed:                 # a heater that did not take the cutoff is a known failure, not left out (review 81)
            if not newer(h):
                kept = {k: v for k, v in (_cutoff.get(h) or {}).items() if k == 'resend' and (_cutoff.get(h) or {}).get('at') == now}
                _cutoff[h] = {'at': now, 'targetsZero': False, 'cooling': False, 'checked': time.time(), 'start': None, 'failed': True, 'sent': False, **kept}
        _save_cutoff()
    if mine:
        threading.Thread(target=_verify_cooling, args=(mine, now), daemon=True, name='vulcan-cutoff').start()
    names = ' and '.join(_HNAME[h] for h in sent)
    plural = len(sent) != 1
    if not sent:
        return 502, {'error': 'Heaters: ' + '; '.join(notes) + '.'}
    if not confirmed:                    # review 80: a target that did not read back as 0 is not a success
        left = ' and '.join(_HNAME[h] for h in sent if not per.get(h)) or names   # review 91: which heater did not read back
        return 502, {'error': '%s off was sent, but the %s target did not read back as 0 on a fresh reading. Check VULCAN now.%s'
                     % (names.capitalize(), left, (' ' + '; '.join(notes) + '.') if notes else ''),
                     'cutoff': cutoff_view()}
    if notes:                            # one heater did not take it: that is a failure, said plainly
        return 502, {'error': 'Heaters: ' + '; '.join(notes) + '. %s off: read back as 0.' % names.capitalize(), 'cutoff': cutoff_view()}
    return 200, {'accepted': True, 'cutoff': cutoff_view(),
                 'note': '%s heater%s off: target%s read back as 0. Cooling is checked in %d s.%s' % (
                     names.capitalize(), 's' if plural else '', 's' if plural else '', CUTOFF_VERIFY_S,
                     '' if persisted else ' (The cooling check could not be saved, so a GUI restart would lose it.)')
                 + ''.join(' %s%s.' % (x[0].upper(), x[1:]) for x in pnotes)}


CUTOFF_FILE = os.path.expanduser('~/.config/biggy/vulcan-cutoff.json')


def _save_cutoff():
    """review 87: the records and their pending checks outlive a GUI restart. Caller holds _cutoff_lock.
    Returns False when the record could not be written (review 88: the receipt says so)."""
    try:
        os.makedirs(os.path.dirname(CUTOFF_FILE), exist_ok=True)
        tmp = CUTOFF_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(_cutoff, fh)
        os.replace(tmp, CUTOFF_FILE)
        return True
    except OSError:
        return False


def _resume_cutoffs():
    """At start: load the records; a check still pending runs when its 90 s are up (at once if already past)."""
    try:
        with open(CUTOFF_FILE, encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return
    if not isinstance(d, dict):
        return
    with _cutoff_lock:
        for h, r in d.items():
            if h in ('tool', 'bed') and isinstance(r, dict) and type(r.get('at')) in (int, float):
                _cutoff[h] = r
    # final check: an OFF recorded but never sent (the process stopped in between) is sent now; cutoff is always allowed
    unsent = [h for h, r in list(_cutoff.items()) if r.get('sent') is False and (not r.get('checked') or r.get('failed'))]
    for h in unsent:
        threading.Thread(target=heater_cutoff, args=({'op': 'temp', 'heater': h, 'value': 0, 'confirm': True},),
                         daemon=True, name='vulcan-cutoff-resend').start()
    by_stamp = {}
    for h, r in list(_cutoff.items()):
        if h in unsent:
            continue
        if not r.get('checked'):
            by_stamp.setdefault(r['at'], []).append(h)
    for stamp, hs in by_stamp.items():
        delay = max(0.0, stamp + CUTOFF_VERIFY_S - time.time())
        threading.Thread(target=_verify_cooling, args=(hs, stamp, delay), daemon=True, name='vulcan-cutoff-resume').start()


_verifier_gen = [0]                      # bumped to retire verifier threads (tests); a retired one writes nothing


def _verify_cooling(heaters, stamp, delay=None):
    gen = _verifier_gen[0]
    time.sleep(CUTOFF_VERIFY_S if delay is None else delay)
    if gen != _verifier_gen[0]:
        return
    try:
        t, fresh = _readings()
    except Exception:
        t, fresh = None, False
    with _cutoff_lock:
        for h in heaters:
            rec = _cutoff.get(h)
            if not rec or rec['at'] != stamp:      # a later cutoff of this heater has its own check
                continue
            ok = None                              # None: not verified (no fresh reading), never "not cooling"
            if isinstance(t, dict) and fresh:
                # review 104: this heater's own fresh reports, never the printer-wide flag over a cached reading
                now = _report_actual(t.get('history'), _HKEY[h], t.get('_k8_now'))   # review 106: fresh, on the K8's clock
                rt = _report_actual(t.get('history'), _HKEY[h], t.get('_k8_now'), 'target')   # review 108: the same report's target
                top = (t.get(_HKEY[h]) or {}).get('target')
                tgt = _target_of(rt, top, _raw_target(t.get('history'), _HKEY[h], t.get('_k8_now')))   # review 109 + final check
                was = rec['start']
                if type(tgt) in (int, float) and tgt != 0:
                    ok = False                     # its target is no longer 0
                elif type(now) in (int, float) and tgt in (0, 0.0):
                    if now <= CUTOFF_COOL_C or (type(was) in (int, float) and now < was):   # review 90: below the baseline
                        ok = True
                    elif type(was) in (int, float):
                        ok = False
                    # no fresh baseline and still hot: unverified (None)
                # review 97: no target in the reading is incomplete telemetry: unverified (None), never a failure
            elif isinstance(t, dict):                  # review 110: stale reports, but VulcanPrint says the heater is set on
                top = (t.get(_HKEY[h]) or {}).get('target')
                if type(top) in (int, float) and top != 0:
                    ok = False
            rec.update(cooling=ok, checked=time.time())
        _save_cutoff()


def _cutoff_now(temps):
    """Final check 3: the cutoff record as it stands against this live reading: a heater set on again since is not
    'cooling' (the record is kept; only this answer says superseded)."""
    cv = cutoff_view()
    if not cv:
        return cv
    on = [h for h in cv.get('heaters') or [] if type(((temps or {}).get(h) or {}).get('target')) in (int, float)
          and ((temps or {}).get(h) or {}).get('target') != 0]
    if on:
        cv = dict(cv, cooling=False if cv.get('cooling') is not None else None, superseded=on)
    return cv


def cutoff_view():
    """All heaters' latest cutoffs together: cooling True only when every one verified cooling; False if any did not
    cool; None while any is pending or could not be read."""
    with _cutoff_lock:
        if not _cutoff:
            return None
        recs = dict(_cutoff)
        pending = [h for h, r in recs.items() if not r['checked']]
        values = [r['cooling'] for r in recs.values()]
        failed = sorted(h for h, r in recs.items() if r['checked'] and r['cooling'] is False)
        cooling = False if failed else (None if pending else (True if values and all(v is True for v in values) else None))
        done = [r['checked'] for r in recs.values() if r['checked']]
        # a known failure is never hidden behind another heater's pending check (review 81)
        return {'at': max(r['at'] for r in recs.values()), 'heaters': sorted(recs), 'atBy': {h: r['at'] for h, r in recs.items()},
                'targetsZero': all(r['targetsZero'] for r in recs.values()),
                'cooling': cooling, 'pending': sorted(pending), 'failed': failed,
                'unverified': sorted(h for h, r in recs.items() if r['checked'] and r['cooling'] is None),
                'checked': max(done) if (failed or not pending) and done else 0.0, 'verifyAfter': CUTOFF_VERIFY_S}


def run(body, deadline=None):
    try:
        return _run_op(body, deadline)
    finally:
        _budget.guard = None                 # a guard belongs to one request
        _budget.unlocked = False


def _run_op(body, deadline=None):
    deadline = deadline or (time.monotonic() + 15)  # the page gives up at 20 s; nothing is sent after 15 s
    op = body.get('op')
    epoch0 = body.get('_epoch') if type(body.get('_epoch')) is int else _cutoff_epoch[0]   # a cutoff after arrival voids its heating writes
    if op == 'settings':                 # ours, stored on Smedley; no printer involved
        return settings_save(body.get('settings'), body.get('fromDefaults') is True, body.get('basis'))
    if _is_cutoff(body):                 # heaters off: a safety action, always allowed (Rick 06:14), then verified
        return heater_cutoff(body)
    if op == 'lockout':                  # Rick's Lockout: on needs nothing, off needs his PIN; no printer involved
        from api import vulcan_lockout
        if body.get('engage') is True:
            return vulcan_lockout.set_engaged(True)
        if body.get('engage') is False:
            return vulcan_lockout.set_engaged(False, body.get('pin'), arrived=body.get('_arrived'))
        return 400, {'error': 'Invalid request.'}
    try:
        job = api('GET', 'job').get('state') or ''
    except Exception:            # fail closed: no state, no command (GPT review 2026-12-14)
        return 503, {'error': 'VulcanPrint state unknown. Nothing was sent.'}
    busy = not is_idle(job)
    busy_msg = 'VULCAN is %s. That waits until the job ends.' % job.lower()
    job_stop = commissioned() and op == 'job' and body.get('action') == 'cancel'   # review 81/82: cancel always; pause keeps the event gate
    if not armed() and not job_stop and _gcode_events():
        return 403, {'error': 'VulcanPrint sends G-code on events; VULCAN actions are locked until commissioned.'}
    if op == 'print':
        _budget.guard = lambda jd: _st(jd) == 'Operational'
    elif op in ('feedrate', 'flowrate'):
        want = body.get('job')                               # None: asked while idle; else the job the page saw
        def same_rate_job(jd):
            st = _st(jd)
            if want is None:
                return is_idle(st)                           # asked while idle: still idle
            if not isinstance(want, dict) or st not in ('Printing', 'Printing from SD', 'Paused', 'Pausing', 'Resuming'):
                return False
            f2 = ((jd.get('job') or {}).get('file') or {})
            return ([f2.get('origin'), f2.get('path'), f2.get('date')] == [want.get('origin'), want.get('path'), want.get('date')]
                    and isinstance(want.get('run'), str) and _run_id(_observe(jd)) == want.get('run'))
        _budget.guard = same_rate_job
    elif op != 'job':
        _budget.guard = lambda jd: is_idle(_st(jd))
    if op in ('connect', 'disconnect'):
        _budget.guard = lambda jd: is_idle(_st(_job_now())) and (armed() or not _connection_scripts(live=True))   # review 95/96: Lockout last; loaded events too
    if op in ('connect', 'disconnect') and not armed() and _connection_scripts():
        return 403, {'error': 'VulcanPrint runs G-code on connect/disconnect; locked until commissioned.'}
    if op == 'connect':
        if busy:
            return 409, {'error': busy_msg}
        opts = (api('GET', 'connection').get('options') or {})
        port, baud, prof = body.get('port', 'AUTO'), body.get('baudrate', 'AUTO'), body.get('profile')
        if port != 'AUTO' and port not in (opts.get('ports') or []):
            return 400, {'error': 'Unknown port.'}
        if baud != 'AUTO' and baud not in (opts.get('baudrates') or []):
            return 400, {'error': 'Unknown baud rate.'}
        if prof not in [p.get('id') for p in (opts.get('printerProfiles') or [])]:
            return 400, {'error': 'Unknown printer profile.'}
        cmd = {'command': 'connect', 'printerProfile': prof, 'save': body.get('save') is True,
               'autoconnect': body.get('autoconnect') is True}
        # AUTO is sent explicitly (port "AUTO", baud rate 0): left out, VulcanPrint would reuse its saved preference.
        cmd['port'] = port
        cmd['baudrate'] = 0 if baud == 'AUTO' else baud
        try:                              # review 91: a connect queued before Cool down is void (its script could heat)
            _heat_write(epoch0, 'connection', cmd)
        except CutoffCame:
            return 409, {'error': 'A heater cutoff came in. Nothing was sent.'}
        return 200, {'accepted': True}
    if op == 'disconnect':
        if busy:
            return 409, {'error': busy_msg}
        try:
            _heat_write(epoch0, 'connection', {'command': 'disconnect'})
        except CutoffCame:
            return 409, {'error': 'A heater cutoff came in. Nothing was sent.'}
        return 200, {'accepted': True}
    if op in ('select', 'delete'):
        path = body.get('path')
        if busy:
            return 409, {'error': busy_msg}
        _budget.guard = lambda jd: (_known(path, body.get('sig')) and is_idle(_st(_job_now()))
                                    and _cutoff_epoch[0] == epoch0   # review 93: a cutoff since arrival voids it (events can heat)
                                    and (armed() or not _gcode_events()))   # review 95: Lockout read last
        sent = []
        def act(state_ok):
            if not isinstance(path, str) or not _known(path, body.get('sig')):
                return 409, {'error': 'That file changed or is gone. Refresh the list.'}
            if not state_ok():
                return 409, {'error': 'VULCAN state changed. Nothing was sent.'}
            if time.monotonic() > deadline:
                return 409, {'error': 'Took too long. Nothing was sent.'}
            if op == 'select':
                api('POST', 'files/local/' + parse.quote(path), {'command': 'select', 'print': False})
            else:
                api('DELETE', 'files/local/' + parse.quote(path))
            sent.append(1)
        res = _files_action(deadline, is_idle, act)
        return (200, {'accepted': True}) if sent else res
    if op == 'timelapse_config':
        # The page shows and sends every setting (mode, frame rate, post-roll, interval), so saving never falls back
        # to VulcanPrint's defaults for something Rick did not see.
        kind, fps, post, interval = body.get('type'), body.get('fps'), body.get('postRoll'), body.get('interval')
        if kind not in ('off', 'zchange', 'timed'):
            return 400, {'error': 'Invalid timelapse mode.'}
        if type(fps) is not int or not 1 <= fps <= 60 or type(post) is not int or not 0 <= post <= 120 \
                or type(interval) is not int or not 1 <= interval <= 600:
            return 400, {'error': 'Frame rate 1-60, post-roll 0-120 s, interval 1-600 s.'}
        if busy:
            return 409, {'error': busy_msg}
        tlinfo = api('GET', 'timelapse')
        if kind != 'off' and tlinfo.get('enabled') is False:
            return 409, {'error': 'Timelapse capture is switched off in VulcanPrint. Nothing was saved.'}
        current = dict((tlinfo.get('config') or {}))
        if current.get('type') not in (None, 'off'):
            _remember_timelapse(current)
        cfg = dict(_remembered_timelapse())                       # last full settings seen, incl. render policy
        if current.get('type') in (None, 'off'):
            inv = _k8_inventory() if _k8_url() else None                                 # VulcanPrint's saved settings replace Biggy's copy
            sc = inv.get('timelapse_saved_cfg') if isinstance(inv, dict) else None
            if not isinstance(sc, dict):
                return 409, {'error': "VulcanPrint's saved timelapse settings could not be read. Nothing was saved."}
            cfg = dict(sc)
        cfg.update({k: v for k, v in current.items() if v is not None})
        cfg.update(type=kind, fps=fps, postRoll=post, save=True)
        if kind == 'timed':
            cfg['interval'] = interval
        _inventory_forget()                                       # the saved settings are about to change
        try:
            got = api('POST', 'timelapse', cfg)
        finally:
            _inventory_forget()
        eff = ((got or {}).get('config') or {}).get('type') if isinstance(got, dict) else None
        _remember_timelapse(dict(cfg, interval=interval))
        if eff != kind:                                  # VulcanPrint saved it but will not record yet
            return 200, {'accepted': True, 'note': 'Saved, but VulcanPrint is not recording (%s active). '
                                                   'Set up its webcam snapshot and FFmpeg; it starts then.' % (eff or 'unknown')}
        return 200, {'accepted': True}
    if op == 'timelapse_delete':
        name = body.get('name')
        names = [f['name'] for f in (setup()['timelapse'].get('files') or [])]
        if name not in names:
            return 400, {'error': 'Unknown timelapse.'}
        api('DELETE', 'timelapse/' + parse.quote(name))
        return 200, {'accepted': True}
    machine = ('print', 'job', 'temp', 'temps', 'home', 'jog', 'extrude', 'fan', 'motors_off', 'feedrate', 'flowrate', 'gcode')
    if op not in machine:
        return 400, {'error': 'Invalid request.'}
    if not commissioned():
        return 403, {'error': 'Machine controls are not commissioned.'}
    from api import vulcan_lockout
    if vulcan_lockout.engaged() and not (op == 'job' and body.get('action') in ('pause', 'cancel')):
        return 403, {'error': 'VULCAN is locked out. Only pause and cancel work until Rick enables it.'}
    _budget.unlocked = not (op == 'job' and body.get('action') in ('pause', 'cancel'))   # review 92
    if op == 'job':
        action = body.get('action')
        t0, w0 = time.monotonic(), time.time()
        jd = api('GET', 'job')
        if isinstance(jd, dict):
            jd['_at'], jd['_wall'] = t0, w0
        run_n = _run_id(_observe(jd))
        if not isinstance(body.get('run'), str) or body.get('run') != run_n:
            return 409, {'error': 'The job changed. Check VULCAN before trying again.'}
        jf = ((jd.get('job') or {}).get('file') or {})
        ident = [jf.get('origin'), jf.get('path'), jf.get('date')]
        if not jf.get('origin') or not jf.get('path') or ident != [body.get('origin'), body.get('path'), body.get('date')]:
            return 409, {'error': 'The job changed. Check VULCAN before trying again.'}
        # Same file printed again: the run is the same only if its print time has moved on by no more than the time
        # since the page saw it. A new run restarts the clock and fails this.
        seen_pt, seen_at = body.get('printTime'), body.get('seenAt')
        cur_pt = (jd.get('progress') or {}).get('printTime')
        if type(seen_pt) not in (int, float) or type(seen_at) not in (int, float) or type(cur_pt) not in (int, float):
            return 409, {'error': 'Job timing unknown. Refresh before trying again.'}
        elapsed = time.time() - seen_at
        if not (0 <= elapsed <= 30) or not (0 <= cur_pt - seen_pt <= elapsed + 5):
            return 409, {'error': 'The job changed or the view is stale. Check VULCAN before trying again.'}
        rule = {'Printing': ('pause', 'cancel'), 'Printing from SD': ('pause', 'cancel'), 'Paused': ('resume', 'cancel')}
        now_st = _st(jd)
        if action not in rule.get(now_st, ()):
            return 409, {'error': 'Not available while VULCAN is %s.' % (now_st.lower() or 'unknown')}
        if action == 'pause' and not armed() and _pause_script():
            # review 80: locked out, Pause may not run VulcanPrint's pause G-code (it can park the head). Cancel stays
            # allowed: it is the stop, like the heater cutoff.
            return 403, {'error': 'VulcanPrint runs G-code when a print pauses; Pause is locked out. Cancel still works.'}
        def same_job(j2):                    # read again right before sending
            f2 = ((j2.get('job') or {}).get('file') or {})
            ok = (action in rule.get(_st(j2), ()) and _run_id(_observe(j2)) == run_n
                  and [f2.get('origin'), f2.get('path'), f2.get('date')] == ident)
            if ok and action == 'pause':     # review 94: its G-code gate (script, events) read again at send, last
                ok = armed() or (not _pause_script() and not _gcode_events())
            return ok
        _budget.guard = same_job
        try:
            if action in ('resume', 'pause'):   # review 88/92: behind a cutoff both are void (their scripts can reheat)
                _heat_write(epoch0, 'job', {'command': 'pause', 'action': action})
            else:
                api('POST', 'job', {'command': 'cancel'})
        except CutoffCame:
            return 409, {'error': 'A heater cutoff came in. %s was not sent.' % action.capitalize()}
        return 200, {'accepted': True}
    if op in ('feedrate', 'flowrate'):
        if job not in ('Printing', 'Printing from SD', 'Paused', 'Pausing', 'Resuming') and not is_idle(job):
            return 409, {'error': 'Not available while VULCAN is %s.' % (job.lower() or 'in an unknown state')}
        factor = body.get('factor')
        lo, hi = (50, 200) if op == 'feedrate' else (75, 125)
        if 'job' not in body:                        # the page must say: asked during a job, or while idle
            return 400, {'error': 'Reload VULCAN: this page is out of date.'}
        if type(factor) is not int or not lo <= factor <= hi:
            return 400, {'error': '%s must be %d to %d %%.' % ('Feed rate' if op == 'feedrate' else 'Flow rate', lo, hi)}
        if op == 'feedrate':
            api('POST', 'printer/printhead', {'command': 'feedrate', 'factor': factor})
        else:
            api('POST', 'printer/tool', {'command': 'flowrate', 'factor': factor})
        return 200, {'accepted': True}
    if busy:
        return 409, {'error': busy_msg}
    if op == 'print':
        path = body.get('path')
        if job != 'Operational':
            return 409, {'error': 'VULCAN is not ready to print.'}
        _budget.guard = lambda jd: (_known(path, body.get('sig')) and _st(_job_now()) == 'Operational'
                                    and (armed() or not _gcode_events()))   # review 95: Lockout read last
        sent = []
        def act(state_ok):
            if not isinstance(path, str) or body.get('origin', 'local') != 'local' or not _known(path, body.get('sig')):
                return 409, {'error': 'That file changed or is not in VulcanPrint local storage. Refresh the list.'}
            if not state_ok():
                return 409, {'error': 'VULCAN state changed. Nothing was sent.'}
            if time.monotonic() > deadline:
                return 409, {'error': 'Took too long. Nothing was sent.'}
            try:
                _heat_write(epoch0, 'files/local/' + parse.quote(path), {'command': 'select', 'print': True})   # review 87: void after a cutoff
            except CutoffCame:            # review 88: said, never a 500
                return 409, {'error': 'A heater cutoff came in. The print was not started.'}
            sent.append(1)
        res = _files_action(deadline, lambda st: st == 'Operational', act)
        return (200, {'accepted': True}) if sent else res
    if op == 'temps':                    # both heaters in one request (presets, cool down)
        tool, bedv = body.get('tool'), body.get('bed')
        if (type(tool) not in (int, float) or not 0 <= tool <= LIMITS['tool'] or 0 < tool < 1
                or type(bedv) not in (int, float) or not 0 <= bedv <= LIMITS['bed'] or 0 < bedv < 1):
            return 400, {'error': 'Temperature out of range.'}
        sent, notes, bad = 0, [], False
        epoch = epoch0
        for name, path, body in (('nozzle', 'printer/tool', {'command': 'target', 'targets': {'tool0': _deg(tool)}}),
                                 ('bed', 'printer/bed', {'command': 'target', 'target': _deg(bedv)})):
            try:
                _heat_write(epoch, path, body)
                sent += 1
                notes.append(name + ': set')
                continue
            except CutoffCame:
                notes.append(name + ': a heater cutoff came in, not sent')
            except Late:
                notes.append(name + ': too late, not sent')
            except Changed:
                notes.append(name + ': VULCAN state changed, not sent')
            except error.HTTPError as e:
                notes.append(name + ': refused (%d)' % e.code)
            except error.URLError:            # urllib wraps failures while connecting and sending
                notes.append(name + ': VulcanPrint not reached, not sent')
            except NoReply:
                notes.append(name + ': no answer in time, may have been sent; check the target')
            except Exception:                 # sent, but the reply failed: it may or may not have been taken
                notes.append(name + ': sent, no reply; check the target')
            bad = True
        if not bad:
            return 200, {'accepted': True}
        return (409 if not sent and all('not sent' in n for n in notes) else 502), \
            {'error': 'Heaters: ' + '; '.join(notes) + '.'}
    if op == 'temp':
        heater, value = body.get('heater'), body.get('value')
        if heater not in LIMITS or type(value) not in (int, float) or not 0 <= value <= LIMITS[heater] \
                or 0 < value < 1:                              # a positive target must not round to off
            return 400, {'error': 'Temperature out of range.'}
        try:
            if heater == 'tool':
                _heat_write(epoch0, 'printer/tool', {'command': 'target', 'targets': {'tool0': _deg(value)}})
            else:
                _heat_write(epoch0, 'printer/bed', {'command': 'target', 'target': _deg(value)})
        except CutoffCame:
            return 409, {'error': 'A heater cutoff came in. Nothing was sent.'}
        return 200, {'accepted': True}
    if op == 'home':
        axes = body.get('axes')
        if not isinstance(axes, list) or not axes or any(a not in ('x', 'y', 'z') for a in axes) or len(set(axes)) != len(axes):
            return 400, {'error': 'Invalid axes.'}
        api('POST', 'printer/printhead', {'command': 'home', 'axes': axes})
        return 200, {'accepted': True}
    if op == 'jog':
        axis, dist = body.get('axis'), body.get('distance')
        if axis not in ('x', 'y', 'z') or type(dist) not in (int, float) or abs(dist) not in JOG_STEPS:
            return 400, {'error': 'Invalid move.'}
        if axis == 'z' and abs(dist) > Z_MAX_STEP:
            return 400, {'error': 'Z steps stop at 10 mm.'}
        api('POST', 'printer/printhead', {'command': 'jog', axis: dist})
        return 200, {'accepted': True}
    if op == 'extrude':
        def hot_and_idle(jd):
            # One /api/printer read gives the state and the nozzle together. Marlin itself refuses cold extrusion
            # (EXTRUDE_MINTEMP, its own live sensor); this is Biggy's second check. The job state the guard was
            # handed must agree: both reads idle, or nothing is sent.
            if not isinstance(jd, dict) or not isinstance(jd.get('state'), str) or not is_idle(jd['state']):
                return False
            try:
                p, k8_now = _printer_k8('printer?exclude=sd&history=true&limit=12')
            except Exception:
                return False
            t = p.get('temperature') or {}
            t2 = _report_actual(t.get('history'), 'tool0', k8_now)   # review 105/106: the nozzle's own newest fresh report
            st = ((p.get('state') or {}).get('text')) or ''
            return (is_idle(st) and k8_now is not None and _temps_fresh(t.get('history'), k8_now) and type(t2) in (int, float)
                    and math.isfinite(t2) and t2 >= MIN_EXTRUDE_C)
        _budget.guard = hot_and_idle
        amount = body.get('amount')
        if type(amount) not in (int, float) or not 1 <= abs(amount) <= 50:
            return 400, {'error': 'Extrude 1 to 50 mm.'}
        t = _temp_actual()
        import math
        if type(t) not in (int, float) or not math.isfinite(t) or t < MIN_EXTRUDE_C:
            return 409, {'error': 'Nozzle must be at %d C or hotter.' % MIN_EXTRUDE_C}
        api('POST', 'printer/tool', {'command': 'extrude', 'amount': amount})
        return 200, {'accepted': True}
    if op == 'fan':
        on = body.get('on')
        if on not in (True, False):
            return 400, {'error': 'Invalid request.'}
        api('POST', 'printer/command', {'commands': [FIXED_GCODE['fan_on' if on else 'fan_off']]})
        return 200, {'accepted': True}
    if op == 'motors_off':
        api('POST', 'printer/command', {'commands': [FIXED_GCODE['motors_off']]})
        return 200, {'accepted': True}
    if _gcode_events():              # op == 'gcode': the Terminal tab
        return 403, {'error': 'VulcanPrint sends G-code on events. The terminal is off while any G-code event is set.'}
    cmd = body.get('command')
    if not isinstance(cmd, str) or not cmd.strip() or len(cmd) > 96 or re.search(r'[\r\n\x00-\x1f]', cmd):
        return 400, {'error': 'One command line, at most 96 characters.'}
    try:                                 # review 84: a terminal line waiting behind a cutoff is void like any heating write
        _heat_write(epoch0, 'printer/command', {'commands': [cmd.strip()]})
    except CutoffCame:
        return 409, {'error': 'A heater cutoff came in. Nothing was sent.'}
    return 200, {'accepted': True}


def upload(handler, parsed, respond):
    handler.close_connection = True          # a refusal leaves the body unread; never reuse this connection
    if not _files_lock.acquire(timeout=10):
        return respond(handler, {'error': 'Another file operation is running. Try again.'}, status=409)
    try:
        return _upload(handler, parsed, respond)
    finally:
        _files_lock.release()


def _upload(handler, parsed, respond):
    q = parse.parse_qs(parsed.query)
    name = (q.get('name') or [''])[0]
    stem = name.split('.', 1)[0].upper()
    if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,120}', name) or not name.lower().endswith(GCODE_EXT)
            or stem in ('CON', 'PRN', 'AUX', 'NUL', 'CLOCK$', 'CONIN$', 'CONOUT$') or re.fullmatch(r'(COM|LPT)[0-9¹²³]', stem)):
        return respond(handler, {'error': 'G-code files only (.gcode, .gco, .g); name with letters, numbers, _ . - (no spaces).'}, status=400)
    if not _ident['ok']:
        return respond(handler, {'error': 'File identity record on Smedley is unreadable. Nothing was uploaded.'}, status=503)
    n = int(handler.headers.get('Content-Length', '0'))
    if not 1 <= n <= MAX_UPLOAD:
        return respond(handler, {'error': 'File must be under 200 MB.'}, status=413)
    try:
        job = api('GET', 'job')
    except Exception:
        return respond(handler, {'error': 'VulcanPrint state unknown. Nothing was uploaded.'}, status=503)
    state = job.get('state') or ''
    jfile = ((job.get('job') or {}).get('file') or {})
    active = jfile.get('path') if jfile.get('origin') in (None, 'local') else '::sd::'
    if not is_idle(state) and (not active or active == name):
        return respond(handler, {'error': 'That file may be in use by the current job.'}, status=409)
    # VULCAN never replaces a file: a path keeps one version for its life, so Load, Print and Delete always act on the
    # file the page showed. Replacing means Delete, then Upload.
    try:
        if any(f['path'] == name for f in (_files() or [])):
            return respond(handler, {'error': 'A file named %s is already on VulcanPrint. Delete it first.' % name}, status=409)
    except Exception:
        return respond(handler, {'error': 'VulcanPrint file list unavailable. Nothing was uploaded.'}, status=503)
    if _gcode_events():                      # last check before sending: an upload fires the Upload event
        return respond(handler, {'error': 'VulcanPrint sends G-code on events. Uploads are off while any G-code event is set.'}, status=403)
    with _gen_lock:                                  # advance and save the identity first, so a lost reply cannot leave it behind
        _uploads[name] = _uploads.get(name, 0) + 1
        if not _save_uploads():
            return respond(handler, {'error': 'Could not record the upload on Smedley. Nothing was uploaded.'}, status=503)
    data = _Body(handler.rfile, n)                   # streamed from the browser to VulcanPrint, never held whole
    bound = '----vulcan' + os.urandom(8).hex()
    head = ('--%s\r\nContent-Disposition: form-data; name="noOverwrite"\r\n\r\ntrue\r\n'
            '--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n' % (bound, bound, name)).encode()
    tail = ('\r\n--%s--\r\n' % bound).encode()
    body = _Parts(head, data, tail)                  # streamed: no second full-size copy of the file
    try:
        with _open('POST', 'api/files/local', body, {'Content-Type': 'multipart/form-data; boundary=' + bound,
                                                     'Content-Length': str(len(body))}, timeout=180) as r:
            raw = r.read(100000)
        try:
            stored = ((json.loads(raw or b'{}').get('files') or {}).get('local') or {}).get('path')
        except ValueError:
            stored = None
    except error.HTTPError as e:
        if e.code == 409:                    # review 87: a name taken meanwhile is not a file in use
            try:
                names = {f.get('path') for f in (api('GET', 'files/local?recursive=true').get('files') or [])}
            except Exception:
                names = set()
            if name in names:
                return respond(handler, {'error': 'VulcanPrint already has a file named %s (just added). Pick another name.' % name}, status=409)
        msg = {409: 'VulcanPrint refused: that file is in use.', 413: 'VulcanPrint refused: file too large.',
               415: 'VulcanPrint refused: not a printable file.'}.get(e.code, 'VulcanPrint refused the upload (%d).' % e.code)
        return respond(handler, {'error': msg}, status=e.code if e.code in (409, 413, 415) else 502)
    except _ShortBody:
        return respond(handler, {'error': 'Upload incomplete. Nothing was stored.'}, status=400)
    except error.URLError as e:
        if isinstance(getattr(e, 'reason', None), _ShortBody):
            return respond(handler, {'error': 'Upload incomplete. Nothing was stored.'}, status=400)
        return respond(handler, {'error': 'No answer from VulcanPrint; the upload may have finished. Check the file list.'}, status=502)
    except (OSError, __import__('http.client').client.HTTPException):   # reset, timeout or a cut-off reply
        return respond(handler, {'error': 'No answer from VulcanPrint; the upload may have finished. Check the file list.'}, status=502)
    if not isinstance(stored, str) or not stored:
        return respond(handler, {'error': 'VulcanPrint did not confirm where it stored the file. Refresh the list.'}, status=502)
    if stored != name:                               # should not happen with the allowed names; fail closed if it does
        with _gen_lock:
            _uploads[stored] = _uploads.get(stored, 0) + 1
            if not _save_uploads():
                _ident['ok'] = False
                return respond(handler, {'error': 'Stored as %s, but Smedley could not record it. File actions stay locked.' % stored}, status=503)
    return respond(handler, {'accepted': True, 'name': stored})


class _ShortBody(OSError):
    pass


class _Body:
    """Exactly n bytes from the request; a short body aborts the upstream request so nothing is stored."""
    def __init__(self, f, n):
        self.f, self.left, self.n = f, n, n

    def __len__(self):
        return self.n

    def read(self, size=-1):
        if self.left <= 0:
            return b''
        want = self.left if size < 0 else min(size, self.left)
        chunk = self.f.read(want)
        if not chunk:
            raise _ShortBody('short body')
        self.left -= len(chunk)
        return chunk


class _Parts:
    """File-like view over multipart pieces (bytes or readers), so urllib streams them without joining."""
    def __init__(self, *parts):
        self.parts, self.i, self.off = parts, 0, 0

    def __len__(self):
        return sum(len(p) for p in self.parts)

    def read(self, size=-1):
        out = []
        while self.i < len(self.parts) and (size < 0 or size > 0):
            p = self.parts[self.i]
            if isinstance(p, bytes):
                take = len(p) - self.off if size < 0 else min(size, len(p) - self.off)
                out.append(p[self.off:self.off + take])
                self.off += take
                done = self.off >= len(p)
            else:
                chunk = p.read(262144 if size < 0 else min(size, 262144))
                take = len(chunk)
                out.append(chunk)
                done = p.left <= 0
            if size > 0:
                size -= take
            if done:
                self.i, self.off = self.i + 1, 0
            if size < 0 and not isinstance(p, bytes) and not done:
                break                            # stream in chunks
        return b''.join(out)


def _stream(handler, path, ctype, name=None, size=None):
    """Forward a VulcanPrint download. With a length from VulcanPrint it streams; a short body cuts the connection so
    the browser sees it fail. Without a length the whole body is first copied to a temporary file (memory, then disk),
    so a read error becomes a 502 before anything is sent and a complete download always carries its length."""
    import tempfile
    with _open('GET', path, timeout=60) as r:
        n = r.headers.get('Content-Length') or ''
        want = int(n) if n.isdigit() else None
        if want is not None and type(size) is int and want != size:
            raise OSError('download size differs from the listed size')   # nothing sent: the caller answers with an error
        spool = None
        if want is None:
            spool = tempfile.SpooledTemporaryFile(max_size=8_000_000)
            try:
                while True:
                    chunk = r.read(262144)
                    if not chunk:
                        break
                    spool.write(chunk)
            except Exception:
                spool.close()
                raise                                # nothing sent yet: the caller answers with an error
            want = spool.tell()
            if type(size) is int and want != size:   # ended early (or grew): not the file VulcanPrint listed
                spool.close()
                raise OSError('download incomplete')
            spool.seek(0)
        handler.send_response(200)
        handler.send_header('Content-Type', ctype)
        handler.send_header('Content-Length', str(want))
        if name:
            handler.send_header('Content-Disposition', 'attachment; filename="%s"' % re.sub(r'[^A-Za-z0-9 _.()-]', '_', name)[:120])
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        src = spool if spool is not None else r
        sent = 0
        try:
            while True:
                chunk = src.read(262144)
                if not chunk:
                    break
                handler.wfile.write(chunk)
                sent += len(chunk)
            if sent != want:
                handler.close_connection = True      # ended early: cut the connection so the browser sees it fail
        except Exception:                            # headers are out: cut the connection, the browser sees it fail
            handler.close_connection = True
        finally:
            if spool is not None:
                spool.close()
    return True


def camera(handler):
    try:
        opener = request.build_opener(request.ProxyHandler({}), pb.NoRedirect)
        with opener.open(CAMERA_URL, timeout=4) as r:
            data = r.read(4_000_001)
        if len(data) > 4_000_000 or not data.startswith(b'\xff\xd8') or not data.rstrip(b'\x00').endswith(b'\xff\xd9'):
            raise ValueError
        handler.send_response(200)
        handler.send_header('Content-Type', 'image/jpeg')
        handler.send_header('Content-Length', str(len(data)))
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        handler.wfile.write(data)
    except Exception:
        handler.send_response(503)
        handler.send_header('Content-Type', 'text/plain')
        handler.send_header('Cache-Control', 'no-store')
        handler.send_header('Content-Length', '18')
        handler.end_headers()
        handler.wfile.write(b'camera unavailable')
    return True


def handle(handler, parsed, method, respond):
    try:
        if method == 'GET':
            q = parse.parse_qs(parsed.query)
            part = (q.get('part') or ['live'])[0]
            if part == 'live':
                try:
                    return respond(handler, live())
                except Exception as e:         # review 89: the local cutoff and Lockout records are still Rick's to see
                    return respond(handler, {'error': 'VulcanPrint not reached: %s' % str(e)[:80], 'cutoff': cutoff_view(),
                                             **_lock_fields()}, status=502)
            if part == 'setup':
                return respond(handler, setup())
            if part == 'history':
                return respond(handler, history())
            if part == 'terminal':
                return respond(handler, TERM.since(int((q.get('since') or ['0'])[0] or 0)))
            if part == 'toolpath':
                lay = (q.get('layer') or [''])[0]
                status, payload = toolpath((q.get('path') or [''])[0], int(float((q.get('pos') or ['0'])[0] or 0)),
                                           (q.get('have') or [''])[0] or None, int(lay) if lay.isdigit() else None,
                                           (q.get('prev') or ['0'])[0] == '1', (q.get('sig') or [None])[0])
                return respond(handler, payload, status=status)
            if part == 'settings':
                return respond(handler, settings_view())
            if part == 'timelapse_file':
                name = (q.get('name') or [''])[0]
                listed = {f['name']: f.get('size') for f in (setup()['timelapse'].get('files') or [])}
                if name not in listed:
                    return respond(handler, {'error': 'Unknown timelapse.'}, status=404)
                return _stream(handler, 'downloads/timelapse/' + parse.quote(name), 'video/mp4', name, listed[name])
            return respond(handler, {'error': 'Unknown part.'}, status=404)
        if parsed.path.endswith('/upload'):
            return upload(handler, parsed, respond)
        deadline = time.monotonic() + 15           # from arrival, before the body is read; the page gives up at 20 s
        arrival_epoch = _cutoff_epoch[0]           # review 83: before the body arrives, so a cutoff during it still voids it
        arrival_wall = time.time()
        size = int(handler.headers.get('Content-Length', '0'))
        if not 1 <= size <= 8192 or handler.headers.get_content_type() != 'application/json':
            return respond(handler, {'error': 'Invalid request.'}, status=400)
        body = json.loads(handler.rfile.read(size))
        if not isinstance(body, dict) or body.get('confirm') is not True:
            return respond(handler, {'error': 'Invalid request.'}, status=400)
        if _is_cutoff(body):           # review 80: neither the command lock nor the 0.3 s spacing holds a cutoff back
            status, payload = heater_cutoff(body)
            return respond(handler, payload, status=status)
        if body.get('op') == 'lockout' and body.get('engage') is True:
            # review 93: locking out is a safety action like the cutoff: never behind the command lock or the spacing.
            # A write already in flight re-reads Lockout on the wire (review 92) and is not sent.
            from api import vulcan_lockout
            got = _inflight.acquire(timeout=10)   # final check: the write on the wire ends first; every later one re-reads Lockout
            try:
                status, payload = vulcan_lockout.set_engaged(True)
            finally:
                if got:
                    _inflight.release()
            if status == 200 and isinstance(payload, dict):
                says = []
                if not got:                      # final check 2: never a plain success while a command may still land
                    says.append('a command was still being answered and may still take effect: check VULCAN')
                try:
                    says += _stop_print_heating()
                except Exception:
                    says.append('the print state could not be read: check that nothing is printing')
                if says:
                    payload = dict(payload, note='Locked out. ' + ''.join('%s%s. ' % (x[0].upper(), x[1:]) for x in says).strip())
            return respond(handler, payload, status=status)
        # final check: a voice request that began before a later heater cutoff is void (its status read can outlast it)
        asked = body.pop('_asked', None)
        if type(asked) in (int, float) and max([r.get('at', 0) for r in list(_cutoff.values())] + [_last_cutoff[0]]) > asked:
            return respond(handler, {'error': 'A heater cutoff came after this request. Nothing was sent.'}, status=409)
        body.pop('_epoch', None)
        body['_epoch'] = arrival_epoch     # review 82/83: taken on arrival, so a cutoff while this arrives or waits voids it
        body['_arrived'] = arrival_wall    # review 94: an Enable older than the latest Lockout is void
        if not _lock.acquire(timeout=max(0.0, min(10.0, deadline - time.monotonic()))):
            return respond(handler, {'error': 'Another command is running. Try again.'}, status=409)
        try:
            if time.monotonic() - _last['at'] < 0.3:
                return respond(handler, {'error': 'Too fast. Try again.'}, status=429)
            _last['at'] = time.monotonic()
            _budget.deadline = deadline
            try:
                status, payload = run(body, deadline)
            except Late:
                status, payload = 409, {'error': 'Took too long. Anything not yet sent was not sent; check VULCAN.'}
            except Changed:
                status, payload = 409, {'error': 'VULCAN state changed. Anything not yet sent was not sent.'}
            except NoReply:
                status, payload = 502, {'error': 'VulcanPrint did not answer in time; the command may have gone out. Check VULCAN.'}
            finally:
                _budget.deadline = None
                _budget.guard = None
        finally:
            _lock.release()
        return respond(handler, payload, status=status)
    except error.HTTPError as e:
        msg = {409: 'VULCAN is not connected.', 403: 'VulcanPrint refused the key.'}.get(e.code, 'VulcanPrint refused the command.')
        return respond(handler, {'error': msg}, status=409 if e.code == 409 else 502)
    except (error.URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return respond(handler, {'error': 'VulcanPrint unavailable.'}, status=503)

