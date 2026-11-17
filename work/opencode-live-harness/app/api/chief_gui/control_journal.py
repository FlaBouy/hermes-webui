"""Finite owner recovery commands; no runtime, provider, or browser import effects."""
import contextlib,copy,fcntl,json,os,stat,tempfile,time,uuid
from pathlib import Path
ACTIONS={'reconnect','reload_extension'}
OUTCOMES={'reconnect_probed','created_inactive','reload_requested','blocked','uncertain'}
class Journal:
    def __init__(self,path,now_ms=lambda:int(time.time()*1000)):
        self.path=Path(path);self.now_ms=now_ms
    @contextlib.contextmanager
    def locked(self):
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if self.path.parent.is_symlink():raise RuntimeError('Control directory unavailable')
        fd=os.open(str(self.path)+'.lock',os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
        try:
            os.fchmod(fd,0o600);fcntl.flock(fd,fcntl.LOCK_EX);yield
        finally:os.close(fd)
    def _read(self):
        try:
            fd=os.open(self.path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
        except FileNotFoundError:return {'schema':'chief.control-journal.v1','commands':[]}
        with os.fdopen(fd,'rb') as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size>262144:raise RuntimeError('Control journal unavailable')
            value=json.loads(f.read(262145))
        if not isinstance(value,dict) or value.get('schema')!='chief.control-journal.v1' or not isinstance(value.get('commands'),list) or len(value['commands'])>32:raise RuntimeError('Control journal unavailable')
        for row in value['commands']:
            if not isinstance(row,dict) or row.get('schema')!='chief.control-command.v1' or row.get('action') not in ACTIONS or row.get('phase') not in {'queued','claimed','done','blocked','uncertain','expired'} or type(row.get('expires_at_ms'))is not int:raise RuntimeError('Control journal unavailable')
        return value
    def _save(self,value):
        fd,tmp=tempfile.mkstemp(prefix='.chief-control-',dir=self.path.parent)
        try:
            with os.fdopen(fd,'w') as f:json.dump(value,f);f.flush();os.fsync(f.fileno())
            os.chmod(tmp,0o600);os.replace(tmp,self.path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    def active(self):
        with self.locked():return any(x['phase'] in ('claimed','uncertain') or x['phase']=='queued' and self.now_ms()<=x['expires_at_ms'] for x in self._read()['commands'])
    def enqueue(self,rid,action):
        if action not in ACTIONS or not isinstance(rid,str) or str(uuid.UUID(rid))!=rid:raise ValueError('Invalid fixed recovery command')
        with self.locked():
            value=self._read();rows=value['commands']
            for row in rows:
                if row['phase']=='queued' and self.now_ms()>row['expires_at_ms']:row['phase']='expired'
            old=next((x for x in rows if x.get('request_id')==rid),None)
            if old:
                if old['action']!=action:raise ValueError('Recovery identity changed')
                return copy.deepcopy(old)
            if any(x['phase'] in ('queued','claimed','uncertain') for x in rows):raise RuntimeError('Recovery remains pending or uncertain; no replay')
            if len(rows)>=32:raise RuntimeError('Recovery journal capacity reached')
            row={'schema':'chief.control-command.v1','request_id':rid,'action':action,'phase':'queued','issued_at_ms':self.now_ms(),'expires_at_ms':self.now_ms()+60000}
            rows.append(row);self._save(value);return copy.deepcopy(row)
    def claim(self,browser_binding,boot_id=None):
        if not isinstance(browser_binding,str) or len(browser_binding)!=64:raise ValueError('Invalid browser binding')
        with self.locked():
            value=self._read();row=next((x for x in value['commands'] if x['phase']=='queued'),None)
            if row is None:return None
            if self.now_ms()>row['expires_at_ms']:
                row['phase']='expired';self._save(value);return None
            row.update(phase='claimed',browser_binding=browser_binding,claimed_boot_id=boot_id,claimed_at_ms=self.now_ms())
            self._save(value) # Durable once fence BEFORE browser receives command.
            return copy.deepcopy(row)
    def result(self,rid,outcome,browser_binding,boot_id):
        if outcome not in OUTCOMES or not isinstance(boot_id,str) or not boot_id:raise ValueError('Invalid recovery outcome or boot')
        with self.locked():
            value=self._read();row=next((x for x in value['commands'] if x.get('request_id')==rid),None)
            if row is None or row['phase']!='claimed' or row.get('browser_binding')!=browser_binding or row.get('claimed_boot_id')!=boot_id:raise ValueError('Recovery receipt binding changed')
            allowed={'reconnect':{'reconnect_probed','created_inactive','blocked','uncertain'},'reload_extension':{'reload_requested','blocked','uncertain'}}
            if outcome not in allowed[row['action']]:raise ValueError('Recovery result action changed')
            row.update(phase='claimed' if outcome=='reload_requested' else 'blocked' if outcome=='blocked' else 'uncertain' if outcome=='uncertain' else 'done',outcome=outcome,result_at_ms=self.now_ms());self._save(value);return copy.deepcopy(row)

    def acknowledge_boot(self,browser_binding,boot_id):
        with self.locked():
            value=self._read();changed=False
            for row in value['commands']:
                if row['phase']=='claimed' and row.get('outcome')=='reload_requested' and row.get('browser_binding')==browser_binding and row.get('claimed_boot_id') and row['claimed_boot_id']!=boot_id:
                    row.update(phase='done',boot_acknowledged_at_ms=self.now_ms(),acknowledged_boot_id=boot_id);changed=True
            if changed:self._save(value)

    def latest(self):
        with self.locked():
            rows=self._read()['commands'];return copy.deepcopy(rows[-1]) if rows else None
