"""
helpers/subsonic_api.py - Navidrome/Subsonic API helper for Gemma AI.
Reads the user's Supersonic config and credentials to access the
Navidrome server directly via the OpenSubsonic/Subsonic REST API.

Provides:
  - get_starred_songs()  : the user's favorited/starred songs
  - get_starred_albums() : the user's favorited/starred albums
  - get_playlists()      : the user's playlists
  - get_playlist_songs() : Songs in a specific playlist
  - save_play_queue()    : Push a list of song IDs to Supersonic's play queue
  - search_songs()       : Search by title/artist
"""

import os
import sys
import hashlib
import ctypes
import ctypes.wintypes as wt
import urllib.request
import urllib.parse
import json
import random
import time
import threading

# ---- Constants ----
_CONFIG_PATH = os.path.join(os.environ.get("APPDATA", ""), "Supersonic", "config.toml")
_CRED_TARGET_PREFIX = "supersonic:"
_CACHE_LOCK = threading.Lock()
_STARRED_CACHE = None
_STARRED_CACHE_TIME = 0
_CACHE_TTL = 120  # seconds - refresh starred cache every 2 minutes


# ---- Read Supersonic config ----
def _parse_config():
    """Parse the Supersonic config.toml to get server URL, username, and server ID."""
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            content = f.read()

        hostname, username, server_id = "", "", ""
        in_servers = False
        for line in content.splitlines():
            stripped = line.strip()
            if stripped == "[[Servers]]":
                in_servers = True
            elif stripped.startswith("[") and stripped != "[[Servers]]":
                in_servers = False
            if in_servers:
                if stripped.startswith("Hostname"):
                    hostname = stripped.split("=", 1)[1].strip().strip("'\"")
                elif stripped.startswith("Username"):
                    username = stripped.split("=", 1)[1].strip().strip("'\"")
                elif stripped.startswith("ID"):
                    server_id = stripped.split("=", 1)[1].strip().strip("'\"")
        return hostname.rstrip("/"), username, server_id
    except Exception:
        return "", "", ""


# ---- Read password from Windows Credential Manager ----
def _read_credential(server_id: str) -> str:
    """Read the Supersonic password from Windows Credential Manager."""
    try:
        CRED_TYPE_GENERIC = 1

        class CREDENTIAL_ATTRIBUTE(ctypes.Structure):
            _fields_ = [
                ("Keyword", wt.LPWSTR),
                ("Flags", wt.DWORD),
                ("ValueSize", wt.DWORD),
                ("Value", ctypes.POINTER(wt.BYTE)),
            ]

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [
                ("Flags", wt.DWORD),
                ("Type", wt.DWORD),
                ("TargetName", wt.LPWSTR),
                ("Comment", wt.LPWSTR),
                ("LastWritten", wt.FILETIME),
                ("CredentialBlobSize", wt.DWORD),
                ("CredentialBlob", ctypes.POINTER(wt.BYTE)),
                ("Persist", wt.DWORD),
                ("AttributeCount", wt.DWORD),
                ("Attributes", ctypes.POINTER(CREDENTIAL_ATTRIBUTE)),
                ("TargetAlias", wt.LPWSTR),
                ("UserName", wt.LPWSTR),
            ]

        advapi32 = ctypes.windll.advapi32
        cred_ptr = ctypes.POINTER(CREDENTIAL)()
        target = f"supersonic:{server_id}"
        ok = advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(cred_ptr))
        if ok:
            cred = cred_ptr.contents
            raw = bytes(cred.CredentialBlob[: cred.CredentialBlobSize])
            advapi32.CredFree(cred_ptr)
            # Try UTF-8 first (Supersonic stores as UTF-8 bytes)
            try:
                return raw.decode("utf-8")
            except Exception:
                return raw.decode("utf-16-le", errors="replace")
    except Exception:
        pass
    return ""


# ---- Build auth params ----
def _auth_params(username: str, password: str) -> dict:
    """Generate Subsonic token-based auth params."""
    salt = "supersonic_ai"
    token = hashlib.md5((password + salt).encode()).hexdigest()
    return {
        "u": username,
        "t": token,
        "s": salt,
        "v": "1.16.1",
        "c": "supersonic",
        "f": "json",
    }


# ---- HTTP helper ----
def _api_get(server: str, endpoint: str, extra_params: dict = None) -> dict:
    """Make an authenticated GET request to the Subsonic API."""
    hostname, username, server_id = _parse_config()
    password = _read_credential(server_id)
    params = _auth_params(username, password)
    if extra_params:
        params.update(extra_params)
    qs = urllib.parse.urlencode(params, doseq=True)
    url = f"{hostname}/rest/{endpoint}?{qs}"
    try:
        resp = urllib.request.urlopen(url, timeout=8)
        data = json.loads(resp.read())
        return data.get("subsonic-response", {})
    except Exception as e:
        return {"status": "error", "error": str(e)}


# ---- Public API ----

def get_cover_art(cover_id):
    """Read a small raster cover using existing configured authentication only."""
    try:
        hostname,username,server_id=_parse_config()
        params=_auth_params(username,_read_credential(server_id));params.update(id=str(cover_id),size=320)
        url=hostname+'/rest/getCoverArt?'+urllib.parse.urlencode(params)
        with urllib.request.urlopen(url,timeout=4) as response:raw=response.read(524289)
        if len(raw)>524288:return None
        import io
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as image:image.verify()
        from helpers.now_playing import artwork_uri
        return artwork_uri(raw)
    except Exception:return None


def get_starred_songs(force_refresh: bool = False) -> list:
    """
    Returns a list of the user's starred/favorited songs.
    Each entry is a dict with: id, title, artist, album, duration, coverArt
    Results are cached for 2 minutes.
    """
    global _STARRED_CACHE, _STARRED_CACHE_TIME
    with _CACHE_LOCK:
        now = time.time()
        if not force_refresh and _STARRED_CACHE is not None and (now - _STARRED_CACHE_TIME) < _CACHE_TTL:
            return list(_STARRED_CACHE)

        resp = _api_get("", "getStarred2")
        if resp.get("status") != "ok":
            return []

        songs = resp.get("starred2", {}).get("song", [])
        _STARRED_CACHE = [
            {
                "id": s.get("id", ""),
                "title": s.get("title", "Unknown"),
                "artist": s.get("artist", "Unknown Artist"),
                "album": s.get("album", ""),
                "duration": s.get("duration", 0),
                "coverArt": s.get("coverArt", ""),
                "track": s.get("track", 0),
                "year": s.get("year", 0),
                "starred": s.get("starred", ""),
            }
            for s in songs
        ]
        _STARRED_CACHE_TIME = now
        return list(_STARRED_CACHE)


def get_starred_albums() -> list:
    """Returns the user's starred albums."""
    resp = _api_get("", "getStarred2")
    if resp.get("status") != "ok":
        return []
    return resp.get("starred2", {}).get("album", [])


def get_playlists() -> list:
    """Returns the user's playlists from Navidrome."""
    resp = _api_get("", "getPlaylists")
    if resp.get("status") != "ok":
        return []
    return resp.get("playlists", {}).get("playlist", [])


def get_playlist_songs(playlist_id: str) -> list:
    """Returns the songs in a specific playlist."""
    resp = _api_get("", "getPlaylist", {"id": playlist_id})
    if resp.get("status") != "ok":
        return []
    entries = resp.get("playlist", {}).get("entry", [])
    return [
        {
            "id": s.get("id", ""),
            "title": s.get("title", "Unknown"),
            "artist": s.get("artist", "Unknown Artist"),
            "album": s.get("album", ""),
        }
        for s in entries
    ]


def get_random_songs() -> list:
    """Select server tracks for playback in the desktop app."""
    resp = _api_get("", "getRandomSongs", {"size": 30})
    return resp.get("randomSongs", {}).get("song", []) if resp.get("status") == "ok" else []


def search_songs(query: str, limit: int = 20) -> list:
    """Search Navidrome for songs matching query."""
    resp = _api_get("", "search3", {"query": query, "songCount": limit, "albumCount": 0, "artistCount": 0})
    if resp.get("status") != "ok":
        return []
    return resp.get("searchResult3", {}).get("song", [])


def save_play_queue(song_ids: list, current_index: int = 0, position_ms: int = 0) -> bool:
    """
    Push a list of song IDs to Supersonic's server-side play queue.
    Supersonic reads this on startup and after sync.
    
    Also writes to saved_queue.json directly for immediate pickup.
    Returns True on success.
    """
    if not song_ids:
        return False

    _, _, server_id = _parse_config()

    # 1. Try Subsonic savePlayQueue API
    params = {"id": song_ids, "current": song_ids[current_index], "position": position_ms}
    # urllib doesn't handle list params well — build manually
    hostname, username, server_id2 = _parse_config()
    password = _read_credential(server_id2)
    auth = _auth_params(username, password)
    
    parts = []
    for k, v in auth.items():
        parts.append(f"{urllib.parse.quote(k)}={urllib.parse.quote(str(v))}")
    for sid in song_ids:
        parts.append(f"id={urllib.parse.quote(str(sid))}")
    parts.append(f"current={urllib.parse.quote(str(song_ids[current_index]))}")
    parts.append(f"position={position_ms}")
    url = f"{hostname}/rest/savePlayQueue?{'&'.join(parts)}"

    try:
        resp = urllib.request.urlopen(url, timeout=8)
        data = json.loads(resp.read())
        api_ok = data.get("subsonic-response", {}).get("status") == "ok"
    except Exception:
        api_ok = False

    # 2. Also write saved_queue.json directly for instant pickup
    queue_file = os.path.join(os.environ.get("APPDATA", ""), "Supersonic", "saved_queue.json")
    try:
        queue_data = {
            "serverID": server_id,
            "trackIDs": song_ids,
            "trackIndex": current_index,
            "timePos": 0.0,
        }
        with open(queue_file, "w", encoding="utf-8") as f:
            json.dump(queue_data, f)
    except Exception:
        pass

    return api_ok


def format_song_list(songs: list, max_display: int = 10) -> str:
    """Format a list of songs for display."""
    lines = []
    for i, s in enumerate(songs[:max_display]):
        lines.append(f"  {i+1}. {s['title']} - {s['artist']}")
    if len(songs) > max_display:
        lines.append(f"  ... and {len(songs) - max_display} more")
    return "\n".join(lines)
