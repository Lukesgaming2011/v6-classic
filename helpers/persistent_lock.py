"""Reentrant process/thread lock for the small shared personal-memory files."""
import os
from pathlib import Path
import threading
import time


class PersistentLock:
    def __init__(self,path):self.path=path;self.thread=threading.RLock();self.local=threading.local()
    def __enter__(self):
        self.thread.acquire()
        if getattr(self.local,'depth',0):self.local.depth+=1;return self
        try:
            path=Path(self.path() if callable(self.path) else self.path);path.parent.mkdir(parents=True,exist_ok=True)
            handle=path.open('a+b');handle.seek(0,2)
            if not handle.tell():handle.write(b'0');handle.flush()
            deadline=time.monotonic()+15
            while True:
                try:
                    handle.seek(0)
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic()>deadline:handle.close();raise TimeoutError('Personal memory is busy. Try again shortly.')
                    time.sleep(.025)
            self.local.handle=handle;self.local.depth=1;return self
        except BaseException:self.thread.release();raise
    def __exit__(self,*args):
        try:
            self.local.depth-=1
            if self.local.depth:return
            handle=self.local.handle;handle.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_UN)
            handle.close()
        finally:self.thread.release()
