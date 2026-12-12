"""
helpers/lyrics_fetcher.py - Real-Time Song Lyrics Fetcher.

Fetches complete, unabridged lyrics for songs. If no track or artist is specified,
it automatically inspects the currently playing song in Supersonic or the desktop
media player via SMTC.
"""

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Dict, Any, Optional

def clean_title_for_search(title: str) -> str:
    """Removes '(Slowed)', '(Remix)', '[Official Video]', etc. for cleaner search."""
    if not title:
        return ""
    cleaned = re.sub(r"[\(\[][^\)\]]*(?:slowed|reverb|remix|official|video|audio|lyrics|hd|4k|feat|ft\.)[^\)\]]*[\)\]]", "", title, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or title.strip()

def get_current_playing_track() -> Dict[str, str]:
    """Inspects Supersonic or local media player for what is currently playing."""
    try:
        from helpers import supersonic_controller
        status = supersonic_controller.get_media_status()
        if status.get("active") and status.get("title"):
            return {
                "title": status.get("title", ""),
                "artist": status.get("artist", ""),
                "album": status.get("album", "")
            }
    except Exception:
        pass

    try:
        from tools import play_music
        curr = play_music._state.get("current")
        if curr:
            base = os.path.splitext(os.path.basename(curr))[0]
            parts = base.split(" - ", 1)
            if len(parts) == 2:
                return {"artist": parts[0].strip(), "title": parts[1].strip(), "album": ""}
            return {"title": base.strip(), "artist": "", "album": ""}
    except Exception:
        pass

    return {"title": "", "artist": "", "album": ""}

def fetch_lyrics(track: Optional[str] = None, artist: Optional[str] = None) -> Dict[str, Any]:
    """
    Fetches the full unabridged lyrics for a track.
    If track is None/empty, inspects currently playing song automatically.
    """
    current_meta = {}
    if not track or not str(track).strip():
        current_meta = get_current_playing_track()
        track = current_meta.get("title")
        if not artist:
            artist = current_meta.get("artist")

    if not track or not str(track).strip():
        return {
            "success": False,
            "error": "No song title provided and no music currently playing.",
            "lyrics": "",
            "title": "",
            "artist": ""
        }

    clean_track = clean_title_for_search(str(track))
    clean_artist = str(artist).strip() if artist else ""

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    # 1. Try LrcLib exact GET
    if clean_artist:
        try:
            params = urllib.parse.urlencode({"track_name": clean_track, "artist_name": clean_artist})
            req = urllib.request.Request(f"https://lrclib.net/api/get?{params}", headers=headers)
            with urllib.request.urlopen(req, timeout=4) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    plain = data.get("plainLyrics")
                    if plain:
                        return {
                            "success": True,
                            "title": data.get("trackName") or clean_track,
                            "artist": data.get("artistName") or clean_artist,
                            "album": data.get("albumName") or "",
                            "lyrics": plain.strip(),
                            "source": "LrcLib"
                        }
        except Exception:
            pass

    # 2. Try LrcLib Search Endpoint
    try:
        search_query = f"{clean_artist} {clean_track}".strip()
        params = urllib.parse.urlencode({"q": search_query})
        req = urllib.request.Request(f"https://lrclib.net/api/search?{params}", headers=headers)
        with urllib.request.urlopen(req, timeout=4) as resp:
            if resp.status == 200:
                results = json.loads(resp.read().decode("utf-8"))
                for item in results:
                    plain = item.get("plainLyrics")
                    if plain:
                        return {
                            "success": True,
                            "title": item.get("name") or clean_track,
                            "artist": item.get("artistName") or clean_artist,
                            "album": item.get("albumName") or "",
                            "lyrics": plain.strip(),
                            "source": "LrcLib (Search)"
                        }
    except Exception:
        pass

    # 3. Fallback: Search without artist if artist was noisy or missing
    if clean_artist:
        try:
            params = urllib.parse.urlencode({"q": clean_track})
            req = urllib.request.Request(f"https://lrclib.net/api/search?{params}", headers=headers)
            with urllib.request.urlopen(req, timeout=4) as resp:
                if resp.status == 200:
                    results = json.loads(resp.read().decode("utf-8"))
                    for item in results:
                        plain = item.get("plainLyrics")
                        if plain:
                            return {
                                "success": True,
                                "title": item.get("name") or clean_track,
                                "artist": item.get("artistName") or "",
                                "album": item.get("albumName") or "",
                                "lyrics": plain.strip(),
                                "source": "LrcLib (Fuzzy)"
                            }
        except Exception:
            pass

    return {
        "success": False,
        "title": track,
        "artist": artist or "",
        "error": f"Could not find lyrics online for '{clean_track}' by '{clean_artist}'.",
        "lyrics": ""
    }
