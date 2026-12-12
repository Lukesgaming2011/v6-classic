"""Find timed lyrics for a verified recording in Subsonic or Supersonic's cache."""

from hashlib import md5
import json
from math import isfinite
import os
from pathlib import Path
import subprocess

from . import subsonic_api
from .phone_media_details import matches


def normalized_lines(rows, start_key, text_key, *, scale=1, offset=0):
    if not isinstance(rows, list):
        return []
    lines = []
    for row in rows[:1000]:
        if not isinstance(row, dict):
            continue
        start, text = row.get(start_key), row.get(text_key)
        if type(start) in (int, float) and isfinite(start) and isinstance(text, str):
            lines.append({'start': max(0, start * scale + offset), 'text': text.strip()[:500]})
    return sorted(lines, key=lambda line: line['start']) if any(line['text'] for line in lines) else []


def timed_lines(response):
    for entry in (response.get('lyricsList') or {}).get('structuredLyrics') or []:
        if entry.get('synced') is not True or entry.get('kind', 'main') != 'main':
            continue
        offset = entry.get('offset', 0)
        if type(offset) not in (int, float) or not isfinite(offset):
            offset = 0
        lines = normalized_lines(entry.get('line'), 'start', 'value', offset=offset)
        if lines:
            return lines
    return []


def supersonic_track(session):
    from .supersonic_app import current_track

    try:
        track = current_track(start_if_needed=False) or {}
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return {}
    if not isinstance(track, dict):
        return {}
    artists = track.get('Artists') or []
    if not isinstance(artists, list) or not all(isinstance(artist, str) for artist in artists):
        return {}
    if any(matches(session, {'title': track.get('Name'), 'artist': artist, 'album': track.get('Album')})
           for artist in [*artists, ', '.join(artists)]):
        return track
    return {}


def supersonic_cached_lines(track, duration):
    directory = os.environ.get('LOCALAPPDATA')
    nanos = track.get('Duration')
    artists = track.get('Artists')
    if not directory or not artists or type(nanos) is not int or nanos <= 0:
        return []
    seconds = nanos // 1_000_000_000
    if duration and abs(seconds - duration) > 3:
        return []
    # Supersonic keys its LRCLIB cache by title, first artist, album and whole seconds.
    signature = f"{track['Name']};{artists[0]};{track.get('Album') or ''};{seconds}"
    filename = md5(signature.encode('utf-8'), usedforsecurity=False).hexdigest() + '.txt'
    try:
        path = Path(directory) / 'supersonic' / 'lrclib' / filename
        with path.open('rb') as file:
            raw = file.read(1_048_577)
        data = json.loads(raw) if len(raw) <= 1_048_576 else None
    except (OSError, ValueError):
        return []
    if isinstance(data, dict) and data.get('synced') is True:
        return normalized_lines(data.get('lines'), 'Start', 'Text', scale=1000)
    return []


def recording_id(session, track):
    if session.get('song_id'):
        return session['song_id']
    if track.get('ID'):
        return track['ID']
    _, username, _ = subsonic_api._parse_config()
    playing = subsonic_api._api_get('', 'getNowPlaying').get('nowPlaying', {}).get('entry', [])
    live_ids = {row['id'] for row in playing if row.get('id') and username
                and str(row.get('username', '')).casefold() == username.casefold()
                and matches(session, row)}
    if len(live_ids) == 1:
        return next(iter(live_ids))
    duration = session.get('duration') or 0
    rows = [row for row in subsonic_api.search_songs(session['title'], limit=30)
            if row.get('id') and matches(session, row)]
    if duration:
        rows = [row for row in rows if not row.get('duration') or abs(float(row['duration']) - duration) <= 3]
    ids = {row['id'] for row in rows}
    return next(iter(ids)) if len(ids) == 1 else None


def lookup(session):
    if not session.get('title') or not session.get('artist'):
        return []
    track = supersonic_track(session) if session.get('source') == 'Supersonic' else {}
    song_id = recording_id(session, track)
    lines = timed_lines(subsonic_api._api_get('', 'getLyricsBySongId', {'id': song_id})) if song_id else []
    return lines or supersonic_cached_lines(track, session.get('duration'))
