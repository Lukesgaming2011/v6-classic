"""Start an exact song with its album queue when Navidrome identifies it."""
from helpers import subsonic_api, supersonic_app
import json
import os
from pathlib import Path
import threading
import time
import tomllib

_advance_lock=threading.Lock()


def queue_file():return Path(os.environ.get('APPDATA',''))/'Supersonic/saved_queue.json'


def shuffle_enabled():
    try:return bool(tomllib.loads(queue_file().with_name('config.toml').read_text(encoding='utf-8')).get('Playback',{}).get('Shuffle',True))
    except (OSError,ValueError):return True


def play(song_id,album_id=None):
    songs=[]
    if album_id:
        try:
            album=subsonic_api._api_get('','getAlbum',{'id':album_id}).get('album',{})
            if str(album.get('id',''))==str(album_id):songs=album.get('song',[])
        except Exception:pass
    ids=[str(song.get('id','')) for song in songs]
    if not shuffle_enabled() and len(ids)>1 and all(ids) and ids.count(str(song_id))==1:
        # Supersonic passes first-track directly to its zero-based PlayTrackAt.
        # Select by the exact server ID's position, never the tagged track number.
        supersonic_app.command('-play-album-by-id','-first-track',str(ids.index(str(song_id))),track_id=album_id)
        return dict(kind='album',count=len(ids))
    supersonic_app.command('-play-track-by-id',track_id=song_id)
    return dict(kind='song',count=1)


def advance_single(action,value,result,observe):
    """If native Skip has no next item, continue an exact single-song handoff."""
    before=result.get('state',{})
    if result.get('verified') or action not in ('next','previous') or before.get('source')!='Supersonic' or before.get('id')!=value.get('session_id'):return result
    if not _advance_lock.acquire(blocking=False):return result
    try:
        track=supersonic_app.current_track() or {};key=str(track.get('ID',''))
        if track.get('Name')!=before.get('title') or not key:return result
        path=queue_file()
        if path.stat().st_size>2*1024*1024:return result
        queue=json.loads(path.read_text(encoding='utf-8'))
        if queue.get('trackIDs')!=[key] or queue.get('serverID')!=subsonic_api._parse_config()[2]:return result
        album_id=track.get('AlbumID')
        if not album_id:return result
        album=subsonic_api._api_get('','getAlbum',{'id':album_id}).get('album',{})
        songs=album.get('song',[]) if str(album.get('id',''))==str(album_id) else []
        ids=[str(s.get('id','')) for s in songs]
        if ids.count(key)!=1:return result
        index=ids.index(key)+(1 if action=='next' else -1)
        if not 0<=index<len(songs):return result
        target=songs[index]
        if not target.get('id') or str(target['id'])==key:return result
        # A user or another client may change tracks during the NAS read.
        if (supersonic_app.current_track() or {}).get('ID')!=key:return result
        supersonic_app.command('-play-track-by-id',track_id=target['id'])
        for _ in range(10):
            time.sleep(.35)
            native=supersonic_app.current_track() or {}
            if str(native.get('ID',''))!=str(target['id']):continue
            sessions=observe('now_playing').get('sessions',[])
            after=next((s for s in sessions if s.get('source')=='Supersonic' and s.get('playing') and
                        s.get('title')==target.get('title') and s.get('artist')==target.get('artist')),None)
            if after:return dict(status='success',verified=True,state=after)
        return dict(status='error',verified=False,error='Album skip was requested, but the new song was not verified. Check Supersonic before retrying.')
    except Exception:return result
    finally:_advance_lock.release()
