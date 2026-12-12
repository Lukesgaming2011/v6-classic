"""
tools/get_lyrics.py - Full Lyrics Tool for AI Assistant.
Fetches complete, accurate lyrics for any song. If no song is provided,
automatically looks up the currently playing track in Supersonic.
"""

import os
import sys

# Ensure parent directory is in sys.path
script_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(script_dir)
if parent_dir not in sys.path:
    sys.path.append(parent_dir)

from helpers import lyrics_fetcher

name = "get_lyrics"
description = (
    "Fetches the complete, unabridged lyrics for a song. "
    "If no track is specified, automatically fetches the lyrics for the song currently playing "
    "in Supersonic or the desktop media player. Use this whenever the user asks for lyrics, "
    "words to a song, or what a song is saying."
)
arguments = """\
  track: Optional song title (leave blank to use the currently playing song).
  artist: Optional artist name.
"""

def execute(args: dict) -> str:
    track = args.get("track", "")
    artist = args.get("artist", "")
    
    res = lyrics_fetcher.fetch_lyrics(track=track, artist=artist)
    if not res.get("success"):
        return f"Error: {res.get('error', 'Lyrics not found.')}"
        
    title = res.get("title", "Unknown Track")
    art = res.get("artist", "Unknown Artist")
    album_str = f" (Album: {res['album']})" if res.get("album") else ""
    lyrics = res.get("lyrics", "")
    
    return (
        f"=== Full Lyrics for '{title}' by {art}{album_str} ===\n\n"
        f"{lyrics}"
    )
