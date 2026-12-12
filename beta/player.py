"""Local media references and acknowledged commands for the workspace player."""
import asyncio
import hashlib
from pathlib import Path
import sqlite3
import time
import uuid
from contextlib import contextmanager

AUDIO={'.mp3','.wav','.m4a','.aac','.flac','.ogg','.opus','.wma'}
VIDEO={'.mp4','.webm','.m4v','.mov','.mkv','.avi'}


class Library:
    def __init__(self,root):
        self.root=Path(root)/'player';self.files=self.root/'files';self.files.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'library.sqlite3'
        with self.db() as db:db.execute('CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY,path TEXT UNIQUE,title TEXT,kind TEXT,size INTEGER)')
    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=15)
        try:
            with db:yield db
        finally:db.close()
    def add(self,path,title=None):
        path=Path(path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() not in AUDIO|VIDEO:raise ValueError('Choose a supported audio or video file')
        key=hashlib.sha256(str(path).casefold().encode()).hexdigest()[:24]
        with self.db() as db:db.execute('INSERT OR REPLACE INTO tracks VALUES(?,?,?,?,?)',(key,str(path),title or path.stem,'audio' if path.suffix.lower() in AUDIO else 'video',path.stat().st_size))
        return key
    def items(self):
        with self.db() as db:rows=db.execute('SELECT id,title,kind,size,path FROM tracks ORDER BY title COLLATE NOCASE').fetchall()
        return [dict(id=r[0],title=r[1],kind=r[2],size=r[3],available=Path(r[4]).is_file(),url='/api/player/files/'+r[0]) for r in rows]
    def file(self,key):
        with self.db() as db:row=db.execute('SELECT path FROM tracks WHERE id=?',(key,)).fetchone()
        if not row or not Path(row[0]).is_file():raise KeyError('Media file is unavailable; reconnect its folder or add it again')
        return Path(row[0])
    def scan(self,folder,recursive=False):
        folder=Path(folder).expanduser().resolve()
        if not folder.is_dir():raise ValueError('Choose an existing local media folder')
        count=0;skipped=0
        import os
        for current,dirs,files in os.walk(folder,followlinks=False):
            dirs[:]=[d for d in dirs if not (Path(current)/d).is_symlink() and not (Path(current)/d).is_junction()]
            for name in files:
                path=Path(current)/name
                if path.suffix.lower() not in AUDIO|VIDEO:continue
                if not path.resolve().is_relative_to(folder):skipped+=1;continue
                try:self.add(path);count+=1
                except OSError:skipped+=1
                if count>=2000:return dict(added=count,skipped=skipped,limited=True)
            if not recursive:break
        return dict(added=count,skipped=skipped,limited=False)


class PlayerCommands:
    def __init__(self):self.client=None;self.seen=0;self.pending={};self.state={'playing':False,'title':None}
    def claim(self,client):self.client=client;self.seen=time.monotonic()
    def events(self,client):
        if not self.client or time.monotonic()-self.seen>8:self.claim(client)
        if self.client!=client:return dict(controller=False,commands=[])
        self.seen=time.monotonic()
        return dict(controller=True,commands=[dict(id=k,**v['command']) for k,v in self.pending.items() if v['client']==client and not v['future'].done()])
    def acknowledge(self,client,key,state,error=None):
        item=self.pending.get(key)
        if not item or item['client']!=client or self.client!=client:return False
        action=item['command']['action']
        if not error and action=='play' and (not state.get('playing') or (item['command'].get('track_id') and state.get('track_id')!=item['command']['track_id'])):error='The player did not report the requested item playing'
        if not error and action in ('pause','stop') and state.get('playing') is not False:error='The player did not report that playback stopped'
        self.state=state
        if not item['future'].done():item['future'].set_result(dict(status='error' if error else 'success',verified=not bool(error),state=state,error=error))
        return True
    async def command(self,command):
        if not self.client or time.monotonic()-self.seen>8:return dict(status='error',verified=False,error='Open the Media player in the V6 workspace first')
        if len(self.pending)>=8:return dict(status='error',verified=False,error='The player is busy; wait for the current command')
        key=uuid.uuid4().hex;future=asyncio.get_running_loop().create_future()
        self.pending[key]=dict(command=command,client=self.client,future=future)
        try:return await asyncio.wait_for(future,8)
        except asyncio.TimeoutError:return dict(status='error',verified=False,error='The workspace did not acknowledge playback; no success was verified')
        finally:self.pending.pop(key,None)
