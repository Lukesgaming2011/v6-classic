"""Symfonium's documented broadcast API over an already-authorized ADB connection."""
import re
import shlex
import time
import math

PACKAGE='app.symfonik.music.player'
RECEIVER=PACKAGE+'/app.symfonium.remote.api.ApiReceiver'


def adb(args):
    from tools.control_phone import _run_adb
    code,text,_=_run_adb(args,timeout=8)
    if code:
        if 'timed out' in text.lower():raise ValueError('The phone command timed out. Playback may have changed; refresh its status before retrying.')
        raise ValueError('Android connection unavailable. Connect and authorize your phone through USB or paired wireless ADB.')
    return text


def device():
    lines=adb(['devices']).splitlines()
    devices=[line.split()[0] for line in lines if re.match(r'^\S+\s+device$',line.strip())]
    if len(devices)!=1:raise ValueError('Connect exactly one authorized Android phone for Symfonium playback.')
    return devices[0]


def parse_status(text,uptime=None):
    # Read only the Symfonium session, never expose other apps' dumpsys metadata.
    blocks=re.split(r'(?m)(?=^[ \t]*(?:Session #\d+:|\S+\s+\S+\s+\(userId=))',text)
    block=next((b for b in blocks if re.search(r'package='+re.escape(PACKAGE)+r'\b',b)),None)
    if not block:return dict(connected=True,active=False,playing=False,title='',artist='')
    state=re.search(r'(?:PlaybackState\s*\{|state=PlaybackState\s*\{).*?state=(?:[A-Z_]+\()?([0-9]+)\)?',block,re.S)
    metadata=re.search(r'description=(.*)',block)
    fields=metadata.group(1).split(', ') if metadata else []
    pos=re.search(r'position=(\d+)',block)
    actions=re.search(r'actions=(\d+)',block)
    updated=re.search(r'updated=(\d+)',block);speed=re.search(r'speed=([\d.]+)',block)
    playing=bool(state and state.group(1)=='3')
    position=int(pos.group(1))/1000 if pos else 0
    if playing and uptime is not None and updated and pos:
        position+=max(0,float(uptime)-int(updated.group(1))/1000)*(float(speed.group(1)) if speed else 1)
    return dict(connected=True,active=bool(state),playing=bool(state and state.group(1)=='3'),
                title=fields[0].strip() if fields else '',artist=fields[1].strip() if len(fields)>1 else '',album=fields[2].strip() if len(fields)>2 else '',
                position=position,seekable=bool(actions and int(actions.group(1))&256),position_observed=bool(pos))


def status(serial=None):
    serial=serial or device()
    if not adb(['-s',serial,'shell','pm','path',PACKAGE]).startswith('package:'):
        raise ValueError('Symfonium is not installed on the connected phone.')
    raw=adb(['-s',serial,'shell','dumpsys','media_session'])
    try:uptime=float(adb(['-s',serial,'shell','cat','/proc/uptime']).split()[0])
    except (ValueError,IndexError):uptime=None
    observed=parse_status(raw,uptime)
    from helpers.phone_mirror import connected as usb_connected
    observed['usb_connected']=usb_connected()
    if observed.get('active'):
        from helpers.phone_media_details import lookup
        observed.update(lookup(observed))
        if observed.get('duration'):observed['position']=min(observed['position'],observed['duration'])
    return observed


def snapshot():
    observed=execute({'action':'status'})
    if observed.get('status') not in ('success','reported'):return {'error':'Phone playback status unavailable'}
    sessions=[dict(observed,id='phone:symfonium',app_id='phone:symfonium',source='Phone · Symfonium',kind='music',status=(str(observed.get('playback_state','unknown')).capitalize()+' (reported by Navidrome; phone control disconnected)') if observed.get('metadata_only') else 'Playing' if observed['playing'] else 'Paused')] if observed.get('active') else []
    return dict(sessions=sessions,current='phone:symfonium' if sessions else None)


def reported_status(connection_error):
    """Navidrome's same-account feed is metadata evidence, never a control channel."""
    try:
        from helpers import subsonic_api
        username=subsonic_api._parse_config()[1]
        response=subsonic_api._api_get('','getNowPlaying')
        rows=[r for r in response.get('nowPlaying',{}).get('entry',[]) if
              str(r.get('username','')).casefold()==username.casefold() and
              str(r.get('playerName','')).casefold()=='symfonium' and
              (r.get('state') in ('playing','paused','starting') or 0<=float(r.get('minutesAgo',999))<=max(2,float(r.get('duration',0))/60+1))]
        if len(rows)!=1:return dict(status='error',verified=False,error=connection_error)
        row=rows[0]
        state=str(row.get('state','')).lower()
        milliseconds=row.get('positionMs')
        known=isinstance(milliseconds,(int,float)) and not isinstance(milliseconds,bool) and math.isfinite(milliseconds) and milliseconds>=0
        duration=float(row.get('duration') or 0)
        position=float(milliseconds)/1000 if known else 0
        if duration>0:position=min(position,duration)
        rate=float(row.get('playbackRate') or 1)
        if not math.isfinite(rate) or not 0<rate<=8:rate=1
        result=dict(status='reported',verified=False,connected=False,active=state!='stopped',playing=state=='playing',metadata_only=True,
                    song_id=str(row.get('id') or '')[:200],
                    album_id=str(row.get('albumId') or '')[:200],
                    title=str(row.get('title',''))[:350],artist=str(row.get('artist',''))[:200],album=str(row.get('album',''))[:200],
                    duration=duration,position=position,position_observed=known,playback_state=state if state in ('playing','paused','starting','stopped') else 'unknown',
                    playback_rate=rate,reported_minutes_ago=float(row.get('minutesAgo',0)),
                    note='Navidrome-reported playback metadata. Playback controls require the phone connection.')
        if row.get('coverArt'):
            from helpers.phone_media_details import cover_art
            artwork=cover_art(row['coverArt'])
            if artwork:result['artwork']=artwork
        return result
    except Exception:return dict(status='error',verified=False,error=connection_error)


def execute(args):
    action=str(args.get('action','status')).lower()
    try:
        serial=device()
        before=status(serial)
        if action=='status':return dict(status='success',verified=True,**before)
        if action=='pause' and any('expected_'+field in args and str(args['expected_'+field]).casefold()!=str(before.get(field,'')).casefold() for field in ('title','artist')):
            raise ValueError('The phone song changed before pausing. Its playback was left unchanged.')
        if action in ('play','next','previous') and args.get('expected_title') and args['expected_title']!=before.get('title'):
            raise ValueError('The selected phone track changed. Check the player and try again.')
        if action=='seek':
            if not before.get('seekable'):raise ValueError('Symfonium is not exposing seeking for this item.')
            if any(args.get('expected_'+field) and str(args['expected_'+field])!=before.get(field) for field in ('title','artist')):
                raise ValueError('The phone track changed. Refresh before scrubbing.')
        if action=='start':
            kind=args.get('media_type','song');title=str(args.get('title','')).strip()
            if kind not in ('song','album','artist','playlist') or not title:raise ValueError('Provide title and media_type song, album, artist or playlist.')
            command=['am','broadcast','--async','--receiver-foreground','-n',RECEIVER,'-a','app.symfonium.api.MEDIA_START','--es','MEDIA_TYPE',kind,'--es','NAME',title]
            for field in ('artist','album'):
                if args.get(field):command+=['--es',field.upper(),str(args[field])]
        else:
            if action not in ('play','pause','stop','next','previous','seek','volume'):raise ValueError('Unknown phone playback action.')
            # Some installed Symfonium versions interpret absolute seek as a
            # percentage. Relative seek has explicit seconds; anchor to the
            # freshly observed phone position, then verify the absolute target.
            command=['am','broadcast','--async','--receiver-foreground','-n',RECEIVER,'-a','app.symfonium.api.MEDIA_COMMAND','--es','COMMAND','seek_relative' if action=='seek' else action]
            if action in ('seek','volume'):
                value=int(args.get('position',args.get('value',0)))
                if value<0 or value>(100 if action=='volume' else 864000):raise ValueError('Playback value is out of range.')
                if action=='seek' and before.get('duration') and value>before['duration']:raise ValueError('Seek position exceeds the current track duration.')
                wire_value=round(value-before.get('position',0)) if action=='seek' else value
                command+=['--ei','INT_PARAMETER',str(wire_value)]
        reply=adb(['-s',serial,'shell',shlex.join(command)])
        if 'exception' in reply.lower() or 'permission denial' in reply.lower():raise ValueError('Android denied the Symfonium command.')
        observed=before;verified=False
        for _ in range(6):
            time.sleep(.35);observed=status(serial)
            verified=(action=='play' and observed['playing'] or action in ('pause','stop') and observed['active'] and not observed['playing'] or
                      action in ('next','previous') and bool(observed['title']) and observed['title']!=before['title'] or
                      action=='seek' and observed.get('title')==before.get('title') and observed.get('artist')==before.get('artist') and abs(observed.get('position',0)-value)<3 or
                      action=='start' and observed['playing'] and observed['title'].casefold()==title.casefold() and
                      all(not args.get(field) or observed.get(field,'').casefold()==str(args[field]).casefold() for field in ('artist','album')))
            if action=='pause' and any('expected_'+field in args and str(args['expected_'+field]).casefold()!=str(observed.get(field,'')).casefold() for field in ('title','artist')):verified=False
            if verified:break
        return dict(status='success' if verified else 'requested',verified=bool(verified),observed=observed,
                    note='Playback change observed.' if verified else 'Command sent; the requested change could not be confirmed from Android media status.')
    except (ValueError,OSError) as exc:
        if action=='status':return reported_status(str(exc))
        return dict(status='error',verified=False,error=str(exc))
