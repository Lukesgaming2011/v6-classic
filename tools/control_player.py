"""Control the media player inside the V6 workspace, with UI acknowledgements."""
import json
import os
from urllib.parse import urlparse
import urllib.request

name='control_player'
description='Inspect and control the currently playing Windows media session, including Supersonic or a browser video, shown in V6 Now playing.'
arguments='''action: status, play (resume), pause, next, previous, seek
session_id: Optional session ID from status; omitted selects the current playing Windows session.
value: Seek position in seconds.
This controls an existing media session, not a local file library. To choose new music use play_music; to open a YouTube video use control_desktop play_youtube_video.'''


def execute(args):
    url=os.environ.get('V6_PLAYER_URL','');token=os.environ.get('V6_PLAYER_TOKEN','')
    if urlparse(url).scheme!='http' or urlparse(url).hostname not in ('127.0.0.1','localhost','::1') or len(token)<32:
        return json.dumps(dict(status='error',verified=False,error='Now playing is available through the V6 workspace. Open V6 first.'))
    try:
        action=args.get('action','status');payload=json.dumps(dict(action=action,session_id=args.get('session_id'),position=args.get('value',0))).encode()
        path='/api/now-playing' if action=='status' else '/api/now-playing/control'
        request=urllib.request.Request(url+path,data=None if action=='status' else payload,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request,timeout=12) as response:return response.read().decode()
    except Exception as exc:return json.dumps(dict(status='error',verified=False,error='The workspace player could not acknowledge the command: '+str(exc)))
