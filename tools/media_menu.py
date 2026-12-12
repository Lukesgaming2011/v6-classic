"""The AI and UI share native playback, download and NAS operations."""
import json
import math
import os
import re
import urllib.request
from urllib.parse import urlparse,quote
from pathlib import Path

name='media_menu'
description='Access the same media capabilities as the sidebar: current desktop playback sessions, play/pause/next/previous/seek, phone Symfonium playback, phone_mirror via bundled scrcpy when USB-connected, play_on_pc to start the exact reported phone song near its position in Supersonic (automatically pauses the USB-connected phone only after PC playback is verified; disconnected phone pause is unavailable), verified NAS song lookup, Spotify matching YouTube MP3 downloads, YouTube video downloads, download folder, and transcode job progress/cancel. Never claim playback or downloads completed from a request alone.'
arguments='action: status, play, pause, next, previous, seek, phone, phone_mirror, play_on_pc, library, download_source, download, download_status, cancel_download, download_settings, transcodes, cancel_transcode. session_id: exact current desktop session ID (required for control/download). position: seconds. expected_title/expected_artist: freshly inspected phone song, required for play_on_pc. mirror_action: status/start/stop. phone_action: status/play/pause/stop/next/previous/seek/volume/start. title/artist/album/media_type: phone start or NAS lookup. value: phone volume 0-100. job_id: job status/cancel. folder: optional new download folder.'
arguments+=' For the current queue use action shuffle (shuffle: true or false) or repeat (repeat: off, one, or all). Inspect status first and use the exact session_id. If Supersonic is selected, it only supports starting a fresh shuffled playlist through play_music action shuffle_playlist. Repeat must be changed in Supersonic itself.'


def playback_mode_intent(text):
    command = ' '.join(text.casefold().strip().rstrip('.!?').split())
    command = re.sub(r'^please ', '', command)
    if command in ('shuffle', 'shuffle on', 'turn shuffle on', 'enable shuffle', 'shuffle the current queue'):
        return {'action': 'shuffle', 'shuffle': True}
    if command in ('shuffle off', 'turn shuffle off', 'disable shuffle'):
        return {'action': 'shuffle', 'shuffle': False}
    repeat = {
        'repeat this song': 'one', 'repeat this track': 'one', 'repeat one': 'one',
        'repeat the playlist': 'all', 'repeat the queue': 'all', 'repeat all': 'all',
        'repeat off': 'off', 'turn repeat off': 'off', 'disable repeat': 'off',
    }.get(command)
    return {'action': 'repeat', 'repeat': repeat} if repeat else None


def set_playback_mode(request, options, source=None, session_id=None):
    snapshot = request('now_playing')
    sessions = snapshot.get('sessions', [])
    session = next((item for item in sessions if item['id'] == session_id), None)
    if session is None and not session_id and not source:
        session = next((item for item in sessions if item['id'] == snapshot.get('current')), None)
    if not session:
        return False, 'No matching desktop playback session was found.'
    action = options['action']
    if not session.get('controls', {}).get(action):
        label = session.get('source') or 'This player'
        message = f'{label} does not expose {action} for the current queue.'
        if label == 'Supersonic' and action == 'shuffle':
            message += ' You can ask me to start a named playlist or your favorites shuffled.'
        elif label == 'Supersonic':
            message += ' Set repeat in Supersonic.'
        return False, message
    result = request('session_control', {**options, 'session_id': session['id']})
    if not result.get('verified'):
        return False, result.get('error') or 'The player did not confirm the change.'
    setting = ('on' if options['shuffle'] else 'off') if action == 'shuffle' else options['repeat']
    return True, f"{action.title()} is set to {setting} in {session.get('source') or 'the selected player'}."


def playback_control_intent(text):
    command=re.sub(r'^(?:please |(?:can|could|would) you )+', '',text.casefold().strip().rstrip('.!?'))
    return {
        'pause it':'pause','pause the music':'pause','pause playback':'pause',
        'resume it':'play','resume the music':'play','resume playback':'play',
        'skip this track':'next','skip this song':'next','skip it':'next',
        'next track':'next','next song':'next','previous track':'previous','previous song':'previous',
    }.get(command)


def verify_playback_control(request,action,source,session_id,expected_title=None):
    if source=='phone:symfonium':
        from helpers.phone_media import execute
        payload={'action':action}
        if expected_title:payload['expected_title']=expected_title
        result=execute(payload)
    else:
        if not session_id:return False,'Select a player in the media menu first.'
        payload={'action':action,'session_id':session_id}
        if expected_title:payload['expected_title']=expected_title
        result=request('session_control',payload)
    if not result.get('verified'):
        return False,result.get('error') or result.get('note') or 'I couldn’t confirm the playback change.'
    observed=result.get('state')
    title=(observed if isinstance(observed,dict) else result.get('observed') or {}).get('title')
    if action in ('next','previous') and title:return True,f'Now playing “{title}”.'
    return True,{'pause':'Playback paused.','play':'Playback resumed.',
                 'next':'Skipped to the next track.','previous':'Moved back in the queue.'}[action]


def workspace(path,payload=None):
    url=os.environ.get('V6_PLAYER_URL','');token=os.environ.get('V6_PLAYER_TOKEN','')
    if urlparse(url).scheme!='http' or urlparse(url).hostname not in ('127.0.0.1','localhost','::1') or len(token)<32:
        raise ValueError('Open the V6 workspace to use media downloads and job controls.')
    request=urllib.request.Request(url+path,data=json.dumps(payload).encode() if payload is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request,timeout=45) as response:return response.read().decode()


def execute(args):
    try:
        from helpers.media_worker_client import request
        from helpers.nas_music import library
        root=Path(__file__).resolve().parents[1]
        action=args.get('action','status')
        if action=='phone':
            from helpers.phone_media import execute as phone
            result=phone(dict(args,action=args.get('phone_action','status')))
            for record in (result,result.get('observed',{})):
                if 'artwork' in record:record['artwork_available']=bool(record.pop('artwork'))
            return json.dumps(result)
        if action=='phone_mirror':return workspace('/api/media/phone-mirror',None if args.get('mirror_action')=='status' else {'action':args.get('mirror_action','start')})
        if action=='play_on_pc':return workspace('/api/media/play-on-pc',{k:args.get(k,'') for k in ('expected_title','expected_artist')})
        if action=='library':return json.dumps(library.lookup(args.get('title',''),args.get('artist','')))
        if action=='status':
            from helpers.browser_media import enrich
            return json.dumps(enrich(request('now_playing')))
        if action in ('play','pause','next','previous','seek','shuffle','repeat'):
            session_id=args.get('session_id')
            if not isinstance(session_id,str) or not 1<=len(session_id)<=100 or not session_id.strip():
                raise ValueError('Inspect status and provide the exact session_id as a string.')
            position=args.get('position',0)
            if action=='seek' and (type(position) not in (int,float) or not 0<=position<=864000 or not math.isfinite(position)):
                raise ValueError('Provide a numeric position in seconds between 0 and 864000.')
            if action=='shuffle' and type(args.get('shuffle')) is not bool:raise ValueError('Provide shuffle as true or false.')
            if action=='repeat' and args.get('repeat') not in ('off','one','all'):raise ValueError('Choose repeat off, one, or all.')
            return json.dumps(request('session_control',dict(action=action,session_id=session_id,position=position,shuffle=args.get('shuffle'),repeat=args.get('repeat'))))
        if action in ('transcodes','cancel_transcode'):
            return workspace('/api/transcodes/'+quote(str(args['job_id']),safe='')+'/cancel',{}) if action=='cancel_transcode' else workspace('/api/transcodes')
        if action=='download_settings':return workspace('/api/media/download-settings',{'folder':args['folder']} if 'folder' in args else None)
        if action in ('download_status', 'cancel_download'):
            path = '/api/now-playing/download/' + quote(str(args['job_id']),safe='')
            return workspace(path + '/cancel', {}) if action=='cancel_download' else workspace(path)
        if action in ('download_source','download'):
            if not args.get('session_id'):raise ValueError('Inspect status and provide session_id.')
            if action=='download_source':
                return workspace('/api/now-playing/video?session_id='+quote(str(args['session_id']),safe=''))
            reply = workspace('/api/now-playing/download', {'session_id': args['session_id']})
            job = json.loads(reply)
            if job.get('started'):
                from helpers.task_runtime import follow_background_job
                path = '/api/now-playing/download/' + quote(job['id'], safe='')
                follow_background_job('Media download', lambda: json.loads(workspace(path))['state'],
                                      lambda: workspace(path + '/cancel', {}),
                                      ('queued', 'downloading', 'processing', 'stopping'))
            return reply
        raise ValueError('Unknown media menu action')
    except Exception as exc:return json.dumps(dict(status='error',verified=False,error=str(exc)))
