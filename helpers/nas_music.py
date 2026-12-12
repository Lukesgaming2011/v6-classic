"""Passive, cached NAS lookup. Never report absence after a partial scan."""
import os
from pathlib import Path
import re
import threading
import time
import unicodedata

from helpers.model_context import runtime_config


def normalize(value):
    return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',str(value)).casefold()))


class NasMusic:
    def __init__(self,root=None):
        self.root=Path(root).expanduser() if root else None
        self.lock=threading.Lock();self.rows=[];self.checked=0;self.scanning=False;self.error='Not checked yet'

    def scan(self):
        rows=[];errors=[]
        try:
            if self.root is None or not self.root.is_dir():raise OSError('NAS music folder is unavailable')
            def failed(exc):errors.append(True)
            for folder,dirs,files in os.walk(self.root,onerror=failed):
                for filename in files:
                    path=Path(folder)/filename
                    if path.suffix.lower() in {'.mp3','.flac','.m4a','.ogg','.opus','.wav','.wma','.aac','.aiff','.alac'}:
                        rows.append((path,normalize(path.stem),normalize(str(path.parent.relative_to(self.root)))))
            error='Some NAS folders could not be checked' if errors else ''
        except OSError:error='NAS music folder is unavailable'
        with self.lock:self.rows=rows;self.checked=time.monotonic();self.error=error;self.scanning=False

    def lookup(self,title,artist):
        if not title or not artist:return dict(state='unknown',label='Song title and artist needed')
        if self.root is None:return dict(state='unavailable',label='Configure paths.nas_music_dir for NAS music lookup')
        with self.lock:
            if not self.scanning and time.monotonic()-self.checked>300:
                self.scanning=True;threading.Thread(target=self.scan,daemon=True).start()
            rows=list(self.rows);scanning=self.scanning;error=self.error
        target=normalize(title);performer=normalize(artist)
        for path,stem,parent in rows:
            # Narrow filenames before reading tags over SMB. Exact tags decide a match.
            if target not in stem and target not in parent:continue
            try:
                from mutagen import File
                audio=File(path,easy=True)
                titles=(audio or {}).get('title',[]);artists=(audio or {}).get('artist',[])
                matched=any(normalize(t)==target for t in titles) and any(normalize(a)==performer for a in artists)
                # Untagged files require an exact title and exact artist directory.
                fallback=not titles and stem==target and performer in [normalize(p) for p in path.parent.parts]
                if (matched or fallback) and path.is_file():return dict(state='found',label='Already on NAS',path=str(path))
            except (OSError,ValueError):continue
        if scanning:return dict(state='checking',label='Checking NAS library…')
        if error:return dict(state='unavailable',label=error)
        return dict(state='not_found',label='No confirmed match on NAS')


library=NasMusic(runtime_config(Path(__file__).resolve().parents[1]).get('paths', {}).get('nas_music_dir'))
