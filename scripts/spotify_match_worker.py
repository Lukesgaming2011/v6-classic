"""Metadata-only search. No Spotify credentials, recording, or audio download."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from helpers.spotify_match import choose

if __name__=='__main__':
    try:
        import yt_dlp
        session=json.loads(sys.argv[1]);query=str(session['artist'])+' '+str(session['title'])+' official audio'
        with yt_dlp.YoutubeDL(dict(quiet=True,no_warnings=True,skip_download=True,extract_flat='in_playlist',socket_timeout=12,retries=1)) as ydl:
            data=ydl.extract_info('ytsearch5:'+query,download=False)
        print(json.dumps(choose(session,data.get('entries',[]))));
    except Exception:print('null')
