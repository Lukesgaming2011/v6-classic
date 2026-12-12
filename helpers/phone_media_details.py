"""Match Android's observed track to Navidrome duration and bounded cover art."""
import threading
import time
import unicodedata
import re

_cache={};_covers={};_pending=set();_lock=threading.Lock()


def cover_art(cover_id):
    if not cover_id:return None
    cover_id=str(cover_id)
    with _lock:
        cached=_covers.get(cover_id)
        if cached and cached[0]>time.monotonic():return cached[1]
    from helpers.subsonic_api import get_cover_art
    artwork=get_cover_art(cover_id)
    with _lock:
        if len(_covers)>=40:_covers.clear()
        _covers[cover_id]=(time.monotonic()+(600 if artwork else 15),artwork)
    return artwork


def key(value):return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',str(value)).casefold()))


def matches(observed,song):
    return bool(key(observed.get('title'))) and key(observed.get('title'))==key(song.get('title')) and key(observed.get('artist'))==key(song.get('artist')) and (not observed.get('album') or key(observed['album'])==key(song.get('album')))


def track_key(observed,player_name):
    return (player_name,*(key(observed.get(field,'')) for field in ('title','artist','album')))


def lookup(observed,player_name='symfonium'):
    ident=track_key(observed,player_name)
    if not all(ident[1:3]):return {}
    with _lock:
        cached=_cache.get(ident)
        if cached and cached[0]>time.monotonic():return dict(cached[1])
    result={}
    try:
        from helpers import subsonic_api as api
        username=api._parse_config()[1]
        response=api._api_get('','getNowPlaying')
        rows=[r for r in response.get('nowPlaying',{}).get('entry',[]) if str(r.get('username','')).casefold()==username.casefold() and str(r.get('playerName','')).casefold()==player_name and matches(observed,r)]
        if not rows or (player_name=='supersonic' and not any(r.get('coverArt') for r in rows)):
            rows=[r for r in api.search_songs(observed['title'],limit=30) if matches(observed,r)]
        # Duplicate catalog copies must agree on duration and album artwork.
        identities={(float(r.get('duration') or 0),str(r.get('coverArt') or '')) for r in rows}
        if len(identities)==1:
            duration,cover=identities.pop()
            if 0<duration<=864000:result['duration']=duration
            if cover:
                artwork=cover_art(cover)
                if artwork:result['artwork']=artwork
    except Exception:pass  # NAS problems must not hide live Android playback.
    with _lock:
        if len(_cache)>40:_cache.clear()
        ready=result.get('artwork') or (player_name=='symfonium' and result)
        _cache[ident]=(time.monotonic()+(600 if ready else 15),dict(result))
    return result


def desktop_cover(session):
    """Return a cached exact Supersonic match without blocking playback polling."""
    if session.get('source')!='Supersonic' or session.get('artwork'):
        return session.get('artwork')
    player_name='supersonic'
    ident=track_key(session,player_name)
    if not all(ident[1:3]):return None

    def refresh(observed):
        try:lookup(observed,player_name)
        finally:
            with _lock:_pending.discard(ident)

    with _lock:
        cached=_cache.get(ident)
        if cached and cached[0]>time.monotonic():return cached[1].get('artwork')
        if ident not in _pending and len(_pending)<2:
            _pending.add(ident)
            threading.Thread(target=refresh,args=(dict(session),),daemon=True).start()
    return None
