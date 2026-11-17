"""Profile-local office tasks. Independent of chat todos and fleet worker boards."""
import calendar
import hashlib
import stat
from urllib.parse import parse_qs, quote
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class Conflict(ValueError):
    pass


class DailyNotSubmitted(ValueError):
    pass


def zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
        raise ValueError('Choose a valid timezone') from exc


def clean(value):
    if not isinstance(value, dict):
        raise ValueError('Task must be an object')
    row = {}
    for key, limit in [('title', 240), ('notes', 5000), ('project', 120), ('waiting_on', 120), ('source', 1000)]:
        v = value.get(key, '')
        if not isinstance(v, str) or len(v) > limit:
            raise ValueError(f'Invalid {key}')
        row[key] = v.strip()
    review_id = value.get('review_project_id', '')
    if not isinstance(review_id, str) or (review_id and not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', review_id)):
        raise ValueError('Invalid review project reference')
    row['review_project_id'] = review_id
    if not row['title']:
        raise ValueError('A task needs a title')
    for key, options, default in [('status', ('open', 'waiting', 'done', 'archived'), 'open'), ('priority', ('high', 'normal', 'low'), 'normal'), ('recurrence', ('none', 'daily', 'weekdays', 'weekly', 'monthly'), 'none')]:
        row[key] = value.get(key, default)
        if row[key] not in options:
            raise ValueError(f'Invalid {key}')
    row['timezone'] = value.get('timezone', 'America/Chicago')
    zone(row['timezone'])
    row['due'] = value.get('due', '')
    if not isinstance(row['due'], str):
        raise ValueError('Invalid due date')
    if row['due']:
        if date.fromisoformat(row['due']).isoformat() != row['due']:
            raise ValueError('Invalid due date')
    if row['recurrence'] != 'none' and not row['due']:
        raise ValueError('Recurring tasks need a first due date')
    row['estimate'] = value.get('estimate', 30)
    if type(row['estimate']) is not int or not 5 <= row['estimate'] <= 480:
        raise ValueError('Estimated work must be 5–480 minutes')
    return row


def next_due(row, today):
    current = date.fromisoformat(row['due'])
    anchor = row.get('recurrence_day', current.day)
    while True:
        if row['recurrence'] == 'monthly':
            year, month = current.year + current.month // 12, current.month % 12 + 1
            current = date(year, month, min(anchor, calendar.monthrange(year, month)[1]))
        else:
            current += timedelta(days=7 if row['recurrence'] == 'weekly' else 1)
            if row['recurrence'] == 'weekdays':
                while current.weekday() >= 5:
                    current += timedelta(days=1)
        if current > today:
            return current.isoformat()


class Planner:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, payload TEXT NOT NULL, parent TEXT UNIQUE)')
        db.execute('CREATE TABLE IF NOT EXISTS history (seq INTEGER PRIMARY KEY, task_id TEXT, at TEXT, action TEXT)')
        return db

    def snapshot(self):
        with closing(self.connect()) as db:
            rows = [json.loads(r[0]) for r in db.execute('SELECT payload FROM tasks ORDER BY id')]
        return {'schema': 'office-planner-v1', 'tasks': rows, 'server_time': datetime.now(timezone.utc).isoformat()}

    def act(self, request, now=None):
        if not isinstance(request, dict):
            raise ValueError('Invalid request')
        now = now or datetime.now(timezone.utc)
        stamp = now.isoformat()
        action = request.get('action')
        if action not in ('create', 'update', 'complete', 'reopen', 'archive', 'snooze', 'unsnooze'):
            raise ValueError('Unknown planner action')
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            return self._act_in_transaction(db, request, now)

    def _act_in_transaction(self, db, request, now=None):
        if not isinstance(request, dict):
            raise ValueError('Invalid request')
        now = now or datetime.now(timezone.utc)
        stamp = now.isoformat()
        action = request.get('action')
        if action not in ('create', 'update', 'complete', 'reopen', 'archive', 'snooze', 'unsnooze'):
            raise ValueError('Unknown planner action')
        old = None
        if action != 'create':
            found = db.execute('SELECT payload FROM tasks WHERE id=?', (str(request.get('id', '')),)).fetchone()
            if not found:
                raise ValueError('Task not found')
            old = json.loads(found[0])
            if request.get('version') != old['version']:
                raise Conflict('This task changed on another screen. Refresh and try again.')
            if old['status'] == 'archived':
                raise ValueError('Archived tasks cannot be changed')
        if action in ('create', 'update'):
            row = clean(request.get('task'))
            if row['status'] in ('done', 'archived'):
                raise ValueError('Use the Complete or Archive action')
            if old and old['status'] == 'done':
                raise ValueError('Reopen this task before editing')
            row.update(id=old['id'] if old else uuid.uuid4().hex, created=old['created'] if old else stamp,
                       snoozed_until=old.get('snoozed_until') if old else None)
            row['recurrence_day'] = (old.get('recurrence_day') if old and old['due'] == row['due'] else None) or (date.fromisoformat(row['due']).day if row['due'] else 1)
        else:
            row = dict(old)
            if action == 'complete':
                if row['status'] == 'done':
                    raise Conflict('Task is already complete')
                row.update(status='done', completed=stamp, snoozed_until=None)
                if row['recurrence'] != 'none':
                    today = now.astimezone(zone(row['timezone'])).date()
                    child = {**row, 'id': uuid.uuid4().hex, 'due': next_due(row, today), 'status': 'open', 'created': stamp, 'updated': stamp, 'version': 1}
                    child.pop('completed', None)
                    db.execute('INSERT INTO tasks VALUES (?,?,?)', (child['id'], json.dumps(child), row['id']))
            elif action == 'reopen':
                if row['recurrence'] != 'none' and row['status'] == 'done':
                    raise ValueError('The next recurring task already exists; edit that occurrence instead')
                row.update(status='open', snoozed_until=None)
                row.pop('completed', None)
            elif action == 'archive':
                row['status'] = 'archived'
            elif action == 'snooze':
                minutes = request.get('minutes')
                if type(minutes) is not int or not 1 <= minutes <= 43200 or row['status'] == 'done':
                    raise ValueError('Invalid snooze duration')
                row['snoozed_until'] = (now + timedelta(minutes=minutes)).isoformat()
            elif action == 'unsnooze':
                row['snoozed_until'] = None
        row.update(updated=stamp, version=old['version']+1 if old else 1)
        if old:
            db.execute('UPDATE tasks SET payload=? WHERE id=?', (json.dumps(row), row['id']))
        else:
            db.execute('INSERT INTO tasks VALUES (?,?,NULL)', (row['id'], json.dumps(row)))
        db.execute('INSERT INTO history(task_id,at,action) VALUES (?,?,?)', (row['id'], stamp, action))
        return {'task': row}


def store():
    root = Path(os.environ.get('HERMES_WEBUI_STATE_DIR', str(Path.home()/'.hermes/webui-state')))
    return Planner(root/'office-planner/tasks.sqlite')


def handle_get(handler, parsed):
    if parsed.path != '/api/biggy/pa/planner':
        return False
    from api.helpers import j
    try:
        if len(parsed.query or '')>4096:raise ValueError('Invalid Office query')
        query=parse_qs(parsed.query or '',keep_blank_values=True,max_num_fields=5)
    except ValueError:return j(handler,{'error':'Invalid Office query'},status=400)
    if 'rolodex' in query:
        # Rolodex (Google Contacts, read-only) lives in the Planner below Today's calendar.
        if not set(query)<={'rolodex','rolodex_refresh'} or any(len(value)!=1 for value in query.values()):
            return j(handler,{'error':'Invalid Office query'},status=400)
        from api import pa_rolodex
        return j(handler,pa_rolodex.search(query['rolodex'][0],refresh=query.get('rolodex_refresh')==['1']),extra_headers={'Cache-Control':'no-store'})
    if set(query)&{'daily_date','operation_id','payload_hash','binding_id','store_identity'}:
        try:
            if any(len(value)!=1 for value in query.values()):raise ValueError('Invalid Office query')
            if set(query)=={'daily_date'}:return j(handler,daily_snapshot(query['daily_date'][0]))
            if set(query)=={'operation_id','payload_hash','binding_id','store_identity'}:return j(handler,daily_check(*(query[key][0] for key in ('operation_id','payload_hash','binding_id','store_identity'))))
            raise ValueError('Invalid Office query')
        except Conflict as exc:return j(handler,{'error':str(exc)},status=409)
        except (ValueError,TypeError,KeyError,sqlite3.Error,OSError):return j(handler,{'error':'Office tasks are unavailable; refresh before continuing'},status=503)
    return j(handler, store().snapshot())


def handle_post(handler, parsed):
    # Parent router already checked authentication and CSRF.
    from api.helpers import j
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 < length <= 16384:
            raise ValueError('Invalid request size')
        body = json.loads(handler.rfile.read(length))
        result = daily_act(body) if isinstance(body,dict) and body.get('schema')=='daily-office-action-v1' else store().act(body)
        return j(handler, result)
    except DailyNotSubmitted as exc:
        digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
        return j(handler,{'schema':'biggy.daily.office-receipt.v1','state':'not_submitted','effect_started':False,'operation_id':body.get('operation_id'),'payload_hash':digest,'binding_id':body['expected'].get('binding_id') if isinstance(body.get('expected'),dict) else None,'error':str(exc)})
    except Conflict as exc:
        return j(handler, {'error': str(exc)}, status=409)
    except (ValueError, TypeError) as exc:
        return j(handler, {'error': str(exc)}, status=400)


# Daily Office commands opt into correlated, atomic local receipts. Legacy callers
# continue using Planner.snapshot/act with their original request/response shapes.
_DAILY_TABLE = 'daily_office_operations'


def _daily_context():
    from api.profiles import get_active_hermes_home
    from api.pa_planner_passive_cache import _safe_path
    planner = store()
    path = planner.path.absolute()
    _safe_path(path)
    home = str(Path(get_active_hermes_home()).resolve())
    binding = hashlib.sha256(json.dumps([home, str(path)], separators=(',', ':')).encode()).hexdigest()
    return planner, path, binding


def _daily_identity(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 'absent'
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 64*1024*1024:
        raise ValueError('Office task store is unavailable')
    return hashlib.sha256(repr((info.st_dev, info.st_ino)).encode()).hexdigest()


def _daily_read_connection(path):
    from api.pa_planner_passive_cache import _schema
    for suffix in ('-wal', '-shm', '-journal'):
        if os.path.lexists(str(path)+suffix):
            raise ValueError('Office tasks are busy; refresh shortly')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:header=os.read(fd,100)
    finally:os.close(fd)
    if len(header)<100 or header[:16]!=b'SQLite format 3\x00' or header[18:20]!=b'\x01\x01':raise ValueError('Office task store journal is unavailable')
    db = sqlite3.connect('file:'+quote(str(path))+'?mode=ro', uri=True, timeout=3)
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        if not _schema(db):
            raise ValueError('Office task store schema is unavailable')
        if db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]:
            raise ValueError('Office task store schema is unavailable')
        def readonly_action(action,arg1,arg2,dbname,trigger):
            if action==sqlite3.SQLITE_PRAGMA:return sqlite3.SQLITE_OK if arg1=='table_info' and arg2 in ('tasks','history',_DAILY_TABLE) else sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK if action in (sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_TRANSACTION) else sqlite3.SQLITE_DENY
        db.set_authorizer(readonly_action)
        return db
    except Exception:
        db.close()
        raise


def _daily_bound(path, binding, identity):
    _, current, current_binding = _daily_context()
    if current != path or current_binding != binding or _daily_identity(path) != identity:
        raise Conflict('Office task profile or store changed; refresh before continuing')


def _daily_task_row(row):
    if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', row['id']) or type(row.get('version')) is not int or row['version'] < 1:
        raise ValueError('Office task record is unavailable')
    clean(row)
    for field in ('created', 'updated'):
        stamp = datetime.fromisoformat(row[field])
        if stamp.tzinfo is None:
            raise ValueError('Office task record is unavailable')
    if row.get('snoozed_until'):
        stamp = datetime.fromisoformat(row['snoozed_until'])
        if stamp.tzinfo is None:
            raise ValueError('Office task record is unavailable')
    return row


def daily_snapshot(day, now=None):
    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
        raise ValueError('Choose a valid Daily date')
    now = now or datetime.now(timezone.utc)
    _, path, binding = _daily_context()
    identity = _daily_identity(path)
    rows = []
    if identity != 'absent':
        with closing(_daily_read_connection(path)) as db:
            raw = db.execute('SELECT id,payload FROM tasks ORDER BY id LIMIT 5001').fetchall()
            if len(raw) > 5000:
                raise ValueError('Office task source limit reached')
            for ident, payload in raw:
                row = _daily_task_row(json.loads(payload))
                if row['id'] != ident:
                    raise ValueError('Office task identity is unavailable')
                if row['due'] != day or row['status'] == 'archived':
                    continue
                snoozed = row.get('snoozed_until') and datetime.fromisoformat(row['snoozed_until']) > now
                if row['status'] in ('open', 'waiting') and not snoozed or row['status'] == 'done':
                    rows.append(row)
    _daily_bound(path, binding, identity)
    rows.sort(key=lambda row: ({'high':0,'normal':1,'low':2}[row['priority']], row['created'], row['id']))
    return {'schema':'biggy.daily.office.v1','binding_id':binding,'store_identity':identity,'date':day,
            'state':'uninitialized' if identity == 'absent' else 'ready','complete':True,'tasks':rows,'checked_at':now.isoformat()}


def _daily_request(request):
    if not isinstance(request, dict) or set(request) != {'schema','operation_id','expected','command'} or request.get('schema') != 'daily-office-action-v1':
        raise ValueError('Invalid Daily Office request')
    if not isinstance(request.get('operation_id'),str):raise ValueError('Invalid Office operation identity')
    operation = str(uuid.UUID(request['operation_id']))
    if operation != request['operation_id']:
        raise ValueError('Invalid Office operation identity')
    expected = request['expected']
    if not isinstance(expected, dict) or set(expected) != {'binding_id','store_identity'} or any(not isinstance(value,str) or not 0<len(value)<=128 for value in expected.values()):
        raise ValueError('Office source identity is required')
    command = request['command']
    if not isinstance(command, dict) or command.get('action') not in ('create','complete'):
        raise ValueError('Invalid Daily Office action')
    if command['action'] == 'create':
        if set(command) != {'action','task'}:
            raise ValueError('Invalid Office task entry')
        row = clean(command['task'])
        if row['status'] not in ('open','waiting'):
            raise ValueError('Create an active Office task')
    elif set(command) != {'action','id','version'} or not isinstance(command['id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',command['id']) or type(command['version']) is not int or command['version']<1:
        raise ValueError('Office task version is required')
    digest = hashlib.sha256(json.dumps(request,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    return operation, expected, command, digest


def _daily_operations_schema(db):
    found = db.execute('SELECT type FROM sqlite_master WHERE name=?',(_DAILY_TABLE,)).fetchone()
    if found is None:
        return False
    if found != ('table',) or [(row[1],row[2].upper(),row[5]) for row in db.execute('PRAGMA table_info(daily_office_operations)')] != [('operation_id','TEXT',1),('payload_hash','TEXT',0),('store_identity','TEXT',0),('receipt','TEXT',0)]:
        raise ValueError('Office operation history is unavailable')
    return True


def _daily_retained(db, operation, digest, identity, binding):
    if not _daily_operations_schema(db):
        return None
    found = db.execute('SELECT payload_hash,store_identity,receipt FROM daily_office_operations WHERE operation_id=?',(operation,)).fetchone()
    if not found:
        return None
    if found[0] != digest or found[1] != identity:
        raise Conflict('This Office operation belongs to a different request or store')
    receipt = json.loads(found[2])
    if receipt.get('schema')!='biggy.daily.office-receipt.v1' or receipt.get('state') not in ('saved','reserved') or receipt.get('binding_id') != binding or receipt.get('operation_id') != operation or receipt.get('payload_hash') != digest:
        raise Conflict('Office operation history could not be verified')
    return receipt


def daily_check(operation, digest, binding, identity):
    if not isinstance(operation,str) or str(uuid.UUID(operation)) != operation or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest):
        raise ValueError('Invalid Office operation check')
    _, path, current_binding = _daily_context()
    current_identity = _daily_identity(path)
    if current_binding != binding:
        raise Conflict('Office profile changed; return to the original profile to check this operation')
    receipt = None
    if current_identity != 'absent':
        with closing(_daily_read_connection(path)) as db:
            receipt = _daily_retained(db,operation,digest,current_identity,binding)
    _daily_bound(path,binding,current_identity)
    if receipt:
        if receipt.get('state')=='reserved':return {**receipt,'state':'not_found','reserved':True,'actual_store_identity':current_identity,'store_identity':identity}
        return receipt
    if identity != current_identity:
        raise Conflict('Office task store changed; this operation cannot be retried here')
    return {'schema':'biggy.daily.office-receipt.v1','state':'not_found','operation_id':operation,'payload_hash':digest,'binding_id':binding,'store_identity':current_identity}


def daily_act(request, now=None):
    try:operation, expected, command, digest = _daily_request(request)
    except (ValueError,TypeError,KeyError,AttributeError) as exc:raise DailyNotSubmitted('Check the Office task fields before saving') from exc
    planner, path, binding = _daily_context()
    before = _daily_identity(path)
    if expected['binding_id'] != binding:
        raise Conflict('Office profile changed; nothing was submitted')
    reservation = None
    if before != 'absent':
        with closing(_daily_read_connection(path)) as db:
            reservation = _daily_retained(db,operation,digest,before,binding)
        if reservation and reservation.get('state')=='saved':
            _daily_bound(path,binding,before)
            return reservation
    if expected['store_identity'] != before and not reservation:
        raise Conflict('Office task store changed; nothing was submitted')
    if before == 'absent' and command['action'] != 'create':
        raise ValueError('Office task is unavailable')
    _daily_bound(path,binding,before)
    path.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(path,timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        identity = _daily_identity(path)
        if before != 'absent' and identity != before:
            raise Conflict('Office store changed; nothing was submitted')
        if before == 'absent':
            initialized=db.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            if initialized:
                reservation=_daily_retained(db,operation,digest,identity,binding)
                if not reservation:raise Conflict('Office store was initialized elsewhere; refresh before creating a task')
                if reservation.get('state')=='saved':
                    _daily_bound(path,binding,identity)
                    return reservation
            else:
                db.execute('CREATE TABLE tasks (id TEXT PRIMARY KEY, payload TEXT NOT NULL, parent TEXT UNIQUE)')
                db.execute('CREATE TABLE history (seq INTEGER PRIMARY KEY, task_id TEXT, at TEXT, action TEXT)')
                db.execute('CREATE TABLE daily_office_operations (operation_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,store_identity TEXT NOT NULL,receipt TEXT NOT NULL)')
                reservation={'schema':'biggy.daily.office-receipt.v1','state':'reserved','operation_id':operation,'payload_hash':digest,'binding_id':binding,'store_identity':identity}
                db.execute('INSERT INTO daily_office_operations VALUES (?,?,?,?)',(operation,digest,identity,json.dumps(reservation)))
                _daily_bound(path,binding,identity)
                db.commit()
                db.execute('BEGIN IMMEDIATE')
        receipt = _daily_retained(db,operation,digest,identity,binding)
        if receipt and receipt.get('state')=='saved':
            _daily_bound(path,binding,identity)
            return receipt
        db.execute('CREATE TABLE IF NOT EXISTS daily_office_operations (operation_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,store_identity TEXT NOT NULL,receipt TEXT NOT NULL)')
        try:result = planner._act_in_transaction(db,command,now)
        except (ValueError,TypeError) as exc:raise DailyNotSubmitted(str(exc)) from exc
        receipt = {'schema':'biggy.daily.office-receipt.v1','state':'saved','operation_id':operation,'payload_hash':digest,'binding_id':binding,'store_identity':identity,'task':result['task']}
        db.execute('INSERT OR REPLACE INTO daily_office_operations VALUES (?,?,?,?)',(operation,digest,identity,json.dumps(receipt)))
        _daily_bound(path,binding,identity)
    return receipt
