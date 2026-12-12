"""Read and target Windows media sessions without global media-key fallbacks."""
import asyncio
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib
import base64
import time

_ARTWORK_CACHE={}
_ARTWORK_TRACK={}
_ARTWORK_LIMIT=2*1024*1024
_ARTWORK_STREAM_LIMIT=8*1024*1024
REPEAT_MODES=('off','one','all')


@dataclass
class ArtworkTrack:
    key:tuple
    since:float
    preceding:tuple=(None,'','')
    visible:tuple=(None,'','')


def artwork_uri(data):
    """Accept bounded raster images only; never expose a player-provided URL."""
    if not data or len(data)>_ARTWORK_LIMIT:return None
    mime=('image/png' if data.startswith(b'\x89PNG\r\n\x1a\n') else
          'image/jpeg' if data.startswith(b'\xff\xd8\xff') else
          'image/gif' if data[:6] in (b'GIF87a',b'GIF89a') else
          'image/webp' if data[:4]==b'RIFF' and data[8:12]==b'WEBP' else None)
    return 'data:'+mime+';base64,'+base64.b64encode(data).decode('ascii') if mime else None


async def read_artwork(reference):
    from winrt.windows.storage.streams import DataReader
    stream=reader=None
    try:
        stream=await reference.open_read_async();size=int(stream.size)
        if not 0<size<=_ARTWORK_STREAM_LIMIT:return None
        reader=DataReader(stream)
        loaded=await reader.load_async(size)
        if loaded!=size:return None
        data=bytearray(size);reader.read_bytes(data)
        return artwork_uri(bytes(data)) if size<=_ARTWORK_LIMIT else await asyncio.to_thread(resize_artwork,bytes(data))
    finally:
        if reader is not None:reader.close()
        if stream is not None:stream.close()


def resize_artwork(data):
    from io import BytesIO
    from PIL import Image

    with Image.open(BytesIO(data),formats=['PNG','JPEG','GIF','WEBP']) as image:
        if image.width*image.height>32_000_000:return None
        image.thumbnail((512,512))
        output=BytesIO()
        image.convert('RGB').save(output,format='JPEG',quality=88)
    return artwork_uri(output.getvalue())


async def session_artwork(props,key,*,track_changed_at=None,reject=None):
    now=time.monotonic();cached=_ARTWORK_CACHE.get(key)
    if cached and cached[0]>now:return cached[1]
    reference=getattr(props,'thumbnail',None);uri=None
    if reference is not None:
        try:uri=await asyncio.wait_for(read_artwork(reference),timeout=.7)
        except Exception:pass  # Missing artwork must not break playback/status.
    if len(_ARTWORK_CACHE)>=16:_ARTWORK_CACHE.pop(next(iter(_ARTWORK_CACHE)))
    # Some players publish the new title before replacing the thumbnail.
    # Recheck early observations rather than caching the previous cover.
    settling=track_changed_at is not None and now-track_changed_at<18
    if reject and uri==reject:uri=None
    _ARTWORK_CACHE[key]=(now+(1 if settling else 12 if uri else 2),uri)
    return uri


def seconds(value):
    try:return max(0,float(value.total_seconds()))
    except (AttributeError,ValueError,TypeError):return 0


async def session_state(session,include_artwork=False):
    props=await session.try_get_media_properties_async();info=session.get_playback_info()
    app=str(session.source_app_user_model_id or 'Media player');title=str(props.title or '')
    key=hashlib.sha256((app+'\n'+title).encode()).hexdigest()[:24]
    status={4:'Playing',5:'Paused',3:'Stopped',0:'Closed',1:'Opened'}.get(int(info.playback_status),'Changing')
    source='Supersonic' if 'supersonic' in app.lower() else 'Spotify' if 'spotify' in app.lower() else 'Chrome' if 'chrome' in app.lower() else 'Edge' if 'msedge' in app.lower() else 'Firefox' if 'firefox' in app.lower() else app
    kind='music' if source in ('Supersonic','Spotify') else 'media'
    try:
        # Windows.Media.MediaPlaybackType: Music=1, Video=2; Unknown stays unspecified.
        # https://learn.microsoft.com/uwp/api/windows.media.mediaplaybacktype
        kind={1:'music',2:'video'}.get(int(props.playback_type),kind)
    except Exception:pass  # Optional type metadata must not hide an otherwise valid session.
    result=dict(id=key,app_id=app,source=source,title=title,artist=str(props.artist or ''),album=str(props.album_title or ''),status=status,playing=status=='Playing',kind=kind,position=0,duration=0)
    if include_artwork:
        art_key=(app,title,result['artist'],result['album'])
        track=_ARTWORK_TRACK.get(app)
        if track is None or track.key!=art_key:
            if track is None and len(_ARTWORK_TRACK)>=32:_ARTWORK_TRACK.pop(next(iter(_ARTWORK_TRACK)))
            preceding=(track.visible if track.visible[0] else track.preceding) if track else (None,'','')
            track=_ARTWORK_TRACK[app]=ArtworkTrack(art_key,time.monotonic(),preceding)
            _ARTWORK_CACHE.pop(art_key,None)
        old_art,old_album,old_artist=track.preceding
        same_album=bool(old_album and old_artist and old_album==result['album'] and old_artist==result['artist'])
        different_albums=bool(old_album and result['album'] and old_album!=result['album'])
        reject=old_art if different_albums or (not same_album and time.monotonic()-track.since<4) else None
        artwork=await session_artwork(props,art_key,track_changed_at=track.since,reject=reject)
        if artwork:track.visible=(artwork,result['album'],result['artist'])
        result['artwork']=artwork or track.visible[0] or (old_art if same_album else None)
    controls=info.controls
    result['controls']={name:bool(getattr(controls,attr,False)) for name,attr in dict(play='is_play_enabled',pause='is_pause_enabled',next='is_next_enabled',previous='is_previous_enabled',seek='is_playback_position_enabled').items()}
    shuffle=getattr(info,'is_shuffle_active',None)
    result['shuffle']=shuffle if type(shuffle) is bool else None
    result['controls']['shuffle']=bool(getattr(controls,'is_shuffle_enabled',False)) and result['shuffle'] is not None
    try:
        repeat=int(info.auto_repeat_mode)
        result['repeat']=REPEAT_MODES[repeat] if 0<=repeat<len(REPEAT_MODES) else None
    except (AttributeError,TypeError,ValueError,ImportError):
        result['repeat']=None
    result['controls']['repeat']=bool(getattr(controls,'is_repeat_enabled',False)) and result['repeat'] is not None
    try:
        timeline=session.get_timeline_properties();start=seconds(timeline.start_time)
        result['duration']=max(0,seconds(timeline.end_time)-start);position=max(0,seconds(timeline.position)-start)
        if result['playing']:
            last=timeline.last_updated_time
            if last.tzinfo and last.year>=2020:position+=max(0,(datetime.now(timezone.utc)-last).total_seconds())
        result['position']=min(position,result['duration']) if result['duration'] else position
    except Exception:pass
    return result


async def snapshot(manager=None):
    if manager is None:
        import winrt.windows.media.control as wmc
        manager=await wmc.GlobalSystemMediaTransportControlsSessionManager.request_async()
    current=manager.get_current_session();current_app=current.source_app_user_model_id if current else None
    sessions=[]
    for session in manager.get_sessions():
        try:
            state=await session_state(session,include_artwork=True)
            if state['title'] and state['status'] not in ('Closed','Stopped'):sessions.append(state)
        except Exception:continue
    sessions.sort(key=lambda s:(not s['playing'],s['app_id']!=current_app,s['source']))
    return dict(active=bool(sessions),sessions=sessions,current=sessions[0]['id'] if sessions else None)


async def control(action,value,manager=None):
    if manager is None:
        import winrt.windows.media.control as wmc
        manager=await wmc.GlobalSystemMediaTransportControlsSessionManager.request_async()
    value=value or {};key=value.get('session_id');target=None;before=None
    if not key:
        state=await snapshot(manager);key=state['current']
    for session in manager.get_sessions():
        try:
            state=await session_state(session)
            if state['id']==key:target=session;before=state;break
        except Exception:continue
    if target is None:return dict(status='error',verified=False,error='That media session changed or closed. Refresh Now playing and try again.')
    if value.get('expected_title') and before['title']!=value['expected_title']:
        return dict(status='error',verified=False,error='The selected track changed. Check the player and try again.')
    if not before['controls'].get(action):return dict(status='error',verified=False,error='This player does not expose that control to Windows.')
    methods=dict(play='try_play_async',pause='try_pause_async',next='try_skip_next_async',previous='try_skip_previous_async')
    if action=='seek':
        timeline=target.get_timeline_properties();position=max(0,min(float(value.get('position',0)),before['duration']))
        ok=await target.try_change_playback_position_async(int((seconds(timeline.start_time)+position)*10_000_000))
    elif action=='shuffle':
        requested=value.get('shuffle')
        if type(requested) is not bool:return dict(status='error',verified=False,error='Choose whether shuffle should be on or off.')
        ok=before['shuffle']==requested or await target.try_change_shuffle_active_async(requested)
    elif action=='repeat':
        requested=value.get('repeat')
        if requested not in REPEAT_MODES:return dict(status='error',verified=False,error='Choose repeat off, one track, or the whole queue.')
        from winrt.windows.media import MediaPlaybackAutoRepeatMode
        ok=before['repeat']==requested or await target.try_change_auto_repeat_mode_async(MediaPlaybackAutoRepeatMode(REPEAT_MODES.index(requested)))
    else:ok=await getattr(target,methods[action])()
    if not ok:return dict(status='error',verified=False,error='The selected player did not accept the command.')
    # Loading a NAS song and publishing Windows metadata can take seconds.
    # Observe repeatedly after one command; never skip again just to verify it.
    for _ in range(16 if action in ('next','previous') else 6 if action in ('shuffle','repeat') else 1):
        await asyncio.sleep(.2 if action in ('next','previous') else .15)
        after=await session_state(target)
        verified=(after.get(action)==requested if action in ('shuffle','repeat') else
                  after['playing'] if action=='play' else not after['playing'] if action=='pause' else
                  after['id']!=before['id'] or action=='previous' and before['position']>3 and after['position']<2 if action in ('next','previous') else
                  abs(after['position']-position)<3)
        if verified:break
    reason='No different track was observed. The queue may contain only one song or be at its end.' if action=='next' else 'The command was accepted, but the requested change was not yet observed.'
    return dict(status='success' if verified else 'error',verified=bool(verified),state=after,error=None if verified else reason)
