"""Owner-filesystem-only readiness control; cannot accept email or approvals."""
import fcntl
import json
import os
from pathlib import Path
import socket
import stat
import threading


class WarmControl:
    def __init__(self,root,detector):
        self.path=Path(root)/'warm.sock';self.detector=detector;self.stop=threading.Event();self.warm_lock=threading.Lock()
        self.lockfd=os.open(Path(root)/'warm.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            info=os.fstat(self.lockfd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:raise ValueError('Private readiness lock required')
            fcntl.flock(self.lockfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if self.path.exists() or self.path.is_symlink():
                info=self.path.lstat()
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.getuid():raise ValueError('Unsafe readiness socket')
                self.path.unlink()
            self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
            self.socket.bind(str(self.path));self.inode=self.path.stat().st_ino;self.path.chmod(0o600)
            self.socket.listen(1);self.socket.settimeout(.5)
        except Exception:
            if hasattr(self,"socket"):self.socket.close()
            os.close(self.lockfd);raise
        self.thread=threading.Thread(target=self.serve,daemon=True);self.thread.start()
        self.preload=threading.Thread(target=self.warm,daemon=True);self.preload.start()

    def warm(self):
        with self.warm_lock:
            if self.stop.is_set():return {'ready':False,'reason':'detector_stopped'}
            try:self.detector.warm();return {'ready':True,'mode':'local-review-only','external_export':False}
            except Exception:return {'ready':False,'reason':'detector_busy_or_unavailable'}

    def serve(self):
        while not self.stop.is_set():
            try:conn,_=self.socket.accept()
            except socket.timeout:continue
            except OSError:break
            with conn:
                try:
                    conn.settimeout(2)
                    if conn.recv(16)!=b'warm\n':result={'ready':False,'reason':'unsupported_readiness_command'}
                    else:result=self.warm()
                    conn.sendall((json.dumps(result)+'\n').encode())
                except OSError:pass

    def close(self):
        self.stop.set();self.socket.close();self.detector.close()
        self.thread.join(timeout=3);self.preload.join(timeout=3)
        try:
            if self.path.lstat().st_ino==self.inode:self.path.unlink()
        except FileNotFoundError:pass
        os.close(self.lockfd)
