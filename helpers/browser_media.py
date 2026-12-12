"""Passively identify Spotify and YouTube web sessions."""
import re
import threading
import time
from urllib.parse import urlparse
from helpers.media_video_source import recognize

_cache={};_pending=set();_lock=threading.Lock()


def cache_key(session):
    return (session['id'],session.get('source'),session.get('title'),session.get('artist'),session.get('album'))


def spotify_match(session,elements):
    def title(value):return ' '.join(re.sub(r'\s+-\s+Spotify.*$','',str(value),flags=re.I).casefold().split())
    def spotify_url(value):
        value=str(value or '')
        parsed=urlparse(value if '://' in value else 'https://'+value)
        return parsed.hostname=='open.spotify.com' and not parsed.username and not parsed.password
    target=title(session.get('title',''))
    documents=[e for e in elements if e.get('ControlType')=='Document' and not e.get('IsOffscreen') and target and
               (title(e.get('Name',''))==target or title(e.get('Name','')).startswith(target+' • '))]
    if not documents:return False
    if any(spotify_url(e.get('Value')) for e in documents):return True
    return any(e.get('ControlType')=='Edit' and ('address' in str(e.get('Name','')).lower() or e.get('AutomationId')=='addressEditBox') and spotify_url(e.get('Value')) for e in elements)


def inspect(session):
    try:
        from helpers.ui_automation import inspect_window_elements
        elements=inspect_window_elements(session['title'],max_depth=16,max_elements=450,timeout=3,url_browser=session['source'])
        provider=None
        if spotify_match(session,elements):provider='spotify_web'
        elif recognize(session,elements,include_music=False):provider='youtube_video'
    except Exception:provider=None
    with _lock:
        if len(_cache)>64:_cache.clear()
        key=cache_key(session)
        _cache[key]=(time.monotonic()+(600 if provider=='spotify_web' else 15),provider);_pending.discard(key)


def enrich(snapshot):
    result=dict(snapshot);result['sessions']=[]
    for original in snapshot.get('sessions',[]):
        session=dict(original)
        if session.get('source') in ('Chrome','Edge','Firefox'):
            key=cache_key(session)
            with _lock:
                cached=_cache.get(key)
                if (not cached or cached[0]<time.monotonic()) and key not in _pending:
                    _pending.add(key);threading.Thread(target=inspect,args=(dict(session),),daemon=True).start()
            if cached and cached[1]=='spotify_web' and cached[0]>time.monotonic():
                session.update(browser_source=session['source'],source='Spotify',kind='music',provider='spotify_web')
            elif cached and cached[1]=='youtube_video':
                session['provider']='youtube_video'
        result['sessions'].append(session)
    return result
