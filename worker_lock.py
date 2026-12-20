"""Exclusive runner lock with an explicit lease for its child helpers."""
import json
import os
import secrets
from pathlib import Path

ENV='TIKTOK_OPS_WORKER_LEASE'

class Handle:
    def __init__(self, file=None, lease_path=None, token=None):
        self.file,self.lease_path,self.token=file,lease_path,token
    def close(self):
        if self.file:
            try:
                if self.lease_path.exists() and json.loads(self.lease_path.read_text())['token']==self.token:
                    self.lease_path.unlink()
            finally:
                self.file.close()
                self.file=None

def acquire(path, allow_parent=False):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    lease=path.with_suffix('.lease.json')
    file=path.open('a+')
    file.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        file.close()
        if allow_parent and os.environ.get(ENV):
            try:
                if secrets.compare_digest(json.loads(lease.read_text())['token'],os.environ[ENV]):
                    return Handle()
            except (OSError,ValueError,KeyError): pass
        return None
    token=secrets.token_hex(24)
    try:
        lease.write_text(json.dumps({'pid':os.getpid(),'token':token}),encoding='utf-8')
    except Exception:
        file.close()
        raise
    return Handle(file,lease,token)
