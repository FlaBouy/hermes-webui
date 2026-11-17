"""Private durable gate-session fence around existing application auth primitives."""
import contextlib
import hashlib
import hmac
import json
import os
import sqlite3
import stat
import time
from .approval_store import Denied,canonical,hashed


class OwnerSessions:
    def __init__(self,path,key,auth,*,owner,context,clock=time.time):
        self.path=path;self.key=key;self.auth=auth;self.owner=owner;self.context=context;self.clock=clock
        if not owner or len(key)!=32:raise Denied('Gate owner unavailable')
        if not path.exists():
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
            with self.db() as c:
                c.executescript('CREATE TABLE sessions(id TEXT PRIMARY KEY,body TEXT NOT NULL,mac TEXT NOT NULL);CREATE TABLE attempts(id INTEGER PRIMARY KEY,owner TEXT NOT NULL,at REAL NOT NULL);PRAGMA user_version=1;')
        info=path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid!=os.getuid() or info.st_nlink!=1:raise Denied('Private session state required')
        with self.db() as c:
            if c.execute('PRAGMA user_version').fetchone()[0]!=1:raise Denied('Session schema unavailable')
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=2,isolation_level=None);c.execute('PRAGMA synchronous=FULL')
        try:yield c
        finally:c.close()
    def mac(self,body):return hmac.new(self.key,canonical(body).encode(),hashlib.sha256).hexdigest()
    def reserve_attempt(self):
        # Atomic process-independent reservation before any password verification.
        now=self.clock()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                if c.execute('SELECT count(*) FROM attempts WHERE owner=? AND at>?',(self.owner,now-60)).fetchone()[0]>=5:raise Denied('Owner verification temporarily limited')
                c.execute('INSERT INTO attempts(owner,at)VALUES(?,?)',(self.owner,now));c.execute('COMMIT')
            except BaseException:c.execute('ROLLBACK');raise
    def login(self,password,*,qualify=None):
        if not isinstance(password,str) or not 1<=len(password)<=1024:raise Denied('Owner verification required')
        self.reserve_attempt()
        try:verified=self.auth.verify_password(password)
        except Exception:raise Denied('Owner verification unavailable') from None
        finally:password=None
        if verified is not True:raise Denied('Owner verification refused')
        if qualify is not None:qualify()
        context=self.context();now=self.clock()
        cookie=self.auth.create_session(auth_type='password',username=self.owner,bound_profile='biggy')
        body={'session':hashed(cookie),'owner':self.owner,'context':context,'created':now,'expires':now+900,'auth_generation':self.mac({'verifier':self.auth.get_password_hash()})}
        with self.db() as c:c.execute('INSERT INTO sessions VALUES(?,?,?)',(body['session'],canonical(body),self.mac(body)))
        return cookie
    def get_session_info(self,cookie):
        if not isinstance(cookie,str) or not cookie:return None
        info=self.auth.get_session_info(cookie)
        if not info or info.get('auth_type')!='password' or info.get('username')!=self.owner or info.get('bound_profile')!='biggy':return None
        with self.db() as c:row=c.execute('SELECT body,mac FROM sessions WHERE id=?',(hashed(cookie),)).fetchone()
        if not row:return None
        body=json.loads(row[0]);now=self.clock()
        if not hmac.compare_digest(row[1],self.mac(body)) or body['session']!=hashed(cookie) or body['owner']!=self.owner or not body['created']<=now<body['expires'] or body['context']!=self.context() or body['auth_generation']!=self.mac({'verifier':self.auth.get_password_hash()}):return None
        return info
    def verify_csrf_token(self,cookie,csrf):return bool(self.get_session_info(cookie) and self.auth.verify_csrf_token(cookie,csrf))
    def csrf_token_for_session(self,cookie):
        if not self.get_session_info(cookie):raise Denied('Gate sign-in required')
        return self.auth.csrf_token_for_session(cookie)
    def verify_password(self,password):
        self.reserve_attempt()
        return self.auth.verify_password(password)
    # FreshOwnerApproval additionally uses its existing process-local limiter.
    def _check_login_rate(self,key):return True
    def _record_login_attempt(self,key):return None
    def logout(self,cookie):
        with self.db() as c:c.execute('DELETE FROM sessions WHERE id=?',(hashed(cookie),))
        self.auth.invalidate_session(cookie)
