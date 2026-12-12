"""Match observed Spotify metadata to an explicitly labelled YouTube audio source."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata


def words(value):
    value=unicodedata.normalize('NFKD',str(value)).encode('ascii','ignore').decode().casefold()
    return set(re.findall(r'[a-z0-9]+',value))-{'the','and','official','audio','video','music','lyrics','topic'}


def choose(session,entries):
    title=str(session.get('title','')).strip();artist=str(session.get('artist','')).strip()
    if not title or not artist:return None
    target=words(title);musician=words(artist);duration=float(session.get('duration') or 0);scored=[]
    versions={'live','remix','cover','karaoke','instrumental','acoustic','slowed','sped'}
    from helpers.media_video_source import youtube_id
    for entry in entries:
        if not isinstance(entry,dict):continue
        key=entry.get('id','')
        if youtube_id('https://youtu.be/'+key)!=key:continue
        candidate=words(entry.get('title',''));owner=words(entry.get('uploader') or entry.get('channel') or '')
        if not target<=candidate or not musician<=(candidate|owner):continue
        if (candidate & versions)-(target & versions):continue
        length=float(entry.get('duration') or 0)
        if duration and (not length or abs(length-duration)>max(12,duration*.05)):continue
        score=(10 if musician<=owner else 0)+(4 if 'topic' in str(entry.get('channel',entry.get('uploader',''))).casefold() else 0)+(5 if candidate==target else 0)-abs(length-duration)/100 if duration else len(target&candidate)
        scored.append((score,entry))
    scored.sort(key=lambda pair:pair[0],reverse=True)
    if not scored or len(scored)>1 and abs(scored[0][0]-scored[1][0])<.01:return None
    entry=scored[0][1]
    return dict(video_id=entry['id'],url='https://www.youtube.com/watch?v='+entry['id'],title=title,track_title=title,
                artist=artist,album=str(session.get('album','')),duration=duration,kind='audio',
                provider='YouTube audio match for Spotify',source_title=entry.get('title',''),source_channel=entry.get('channel') or entry.get('uploader') or '')


def resolve(session):
    payload={k:session.get(k) for k in ('title','artist','album','duration')}
    script=Path(__file__).resolve().parents[1]/'scripts/spotify_match_worker.py'
    result=subprocess.run([sys.executable,str(script),json.dumps(payload)],capture_output=True,text=True,encoding='utf-8',timeout=30,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:return None
    try:return json.loads(result.stdout)
    except ValueError:return None
