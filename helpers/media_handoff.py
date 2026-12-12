"""Start the exact same-account Symfonium song in the desktop NAS player."""
import math
import subprocess
import threading
import time
from helpers import phone_media, supersonic_app, supersonic_queue
from helpers.media_worker_client import request
from helpers.phone_mirror import connected as usb_connected

_lock=threading.Lock()


def phone_song(expected):
    # Use a fresh server record, never a fuzzy title search or client-supplied ID.
    observed=phone_media.reported_status('No unambiguous Symfonium song is reported by Navidrome.')
    if observed.get('status')!='reported' or not observed.get('active') or not observed.get('song_id'):
        raise ValueError('Navidrome is not reporting one current Symfonium song. Refresh and try again.')
    if any(str(expected.get('expected_'+field,'')).casefold()!=str(observed.get(field,'')).casefold() for field in ('title','artist')):
        raise ValueError('The phone song changed. Refresh and try again.')
    return observed


def desktop_song(song):
    try:track=supersonic_app.current_track() or {}
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):return None
    if str(track.get('ID',''))!=song['song_id']:return None
    state=request('now_playing')
    return next((s for s in state.get('sessions',[]) if s.get('source')=='Supersonic' and
                 s.get('title','').casefold()==song['title'].casefold() and
                 s.get('artist','').casefold()==song['artist'].casefold() and s.get('playing')),None)


def finish_handoff(song,session,position_verified=True):
    # The PC song must already be observed playing. Pausing is explicit and
    # guarded by a fresh Android title/artist read; never send a play/pause toggle.
    paused=False
    if usb_connected():
        try:result=phone_media.execute(dict(action='pause',expected_title=song['title'],expected_artist=song['artist']))
        except (ValueError,OSError,RuntimeError):result={}
        paused=bool(result.get('verified'))
    complete=paused and position_verified
    note='Playing on PC. Phone paused.' if paused else 'Playing on PC. Phone pause unverified; connect by USB to pause it.'
    if not position_verified:note+=' Phone position unavailable; started from the beginning.'
    return dict(status='success' if complete else 'partial',verified=complete,playback_verified=True,
                phone_paused=paused,position_verified=position_verified,app_id=session['app_id'],
                title=song['title'],artist=song['artist'],position=session.get('position',0),note=note)


def execute(args):
    if not _lock.acquire(blocking=False):
        return dict(status='error',verified=False,error='PC playback is already starting.')
    started=False
    try:
        if not str(args.get('expected_title','')).strip():raise ValueError('Inspect phone playback first and provide expected_title and expected_artist.')
        song=phone_song(args)
        supersonic_app.ensure_running()
        # Supersonic may expose its pipe before
        # its CLI responder is ready. Retry only this read, never a play/seek.
        for attempt in range(3):
            try:supersonic_app.current_track();break
            except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
                # Supersonic also returns an error when its queue is empty.
                # That must not prevent loading the requested song. Only the
                # post-play observation below can establish actual playback.
                if attempt==2:break
                time.sleep(.5)
        # Opening the desktop app can take seconds; recheck the source afterwards.
        fresh=phone_song(args)
        if fresh['song_id']!=song['song_id']:raise ValueError('The phone song changed. Refresh and try again.')
        song=fresh
        supersonic_queue.play(song['song_id'],song.get('album_id'))
        started=True
        session=None
        for _ in range(12):
            time.sleep(.5)
            session=desktop_song(song)
            if session:break
        if not session:raise ValueError('The requested song has not been observed playing in Supersonic. Check the PC player before retrying.')
        # Fetch the reported position again after app/stream startup.
        fresh=phone_song(args)
        if fresh['song_id']!=song['song_id']:raise ValueError('Phone playback changed while starting the PC song. Its position was not copied.')
        if not fresh.get('position_observed'):
            return finish_handoff(song,session,False)
        position=float(fresh['position'])
        if not math.isfinite(position) or position<0:raise ValueError('Navidrome returned an invalid playback position.')
        target=min(position,max(0,float(fresh.get('duration') or position)-.5))
        # Recheck exact native track ID immediately before seeking.
        if not desktop_song(song):raise ValueError('PC playback changed before seeking. Refresh and try again.')
        supersonic_app.command('-seek-to',str(round(target,2)))
        sent=time.monotonic()
        for _ in range(10):
            time.sleep(.5)
            session=desktop_song(song)
            if session and abs(float(session.get('position',0))-(target+time.monotonic()-sent))<3:
                return finish_handoff(song,session)
        raise ValueError('The song started on this PC, but the requested position was not verified. Phone playback was left unchanged.')
    except Exception as exc:
        # Provider errors may contain credential-bearing URLs. Only our own
        # validation messages are shown; never leak raw network/CLI failures.
        error=str(exc) if type(exc) is ValueError else 'PC playback could not be verified. Check Supersonic before retrying.'
        return dict(status='error',verified=False,playback_requested=started,error=error)
    finally:_lock.release()
