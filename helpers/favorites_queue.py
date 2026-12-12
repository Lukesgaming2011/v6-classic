"""Mirror starred songs into an app-loadable playlist, without editing stars."""
import threading
from helpers import subsonic_api

NAME = "V6 Favorites"
MARKER = "Managed by V6: synced from starred songs for continuous playback."
_lock = threading.Lock()


def sync_playlist():
    with _lock:
        songs = subsonic_api.get_starred_songs()
        ids = list(dict.fromkeys(str(s["id"]) for s in songs if s.get("id")))
        if not ids:
            raise RuntimeError("No favorites found, or Navidrome is unavailable. The existing queue was kept.")
        _, username, _ = subsonic_api._parse_config()
        response = subsonic_api._api_get("", "getPlaylists")
        if response.get("status") != "ok":
            raise RuntimeError("Cannot read playlists from Navidrome. The existing queue was kept.")
        owned = [p for p in response.get("playlists", {}).get("playlist", [])
                 if p.get("name") == NAME and p.get("comment") == MARKER
                 and p.get("owner") == username]
        if len(owned) > 1:
            raise RuntimeError("Multiple V6-managed favorites playlists found; cannot choose safely.")
        playlist_id = owned[0].get("id") if owned else None
        if playlist_id:
            current = subsonic_api._api_get("", "getPlaylist", {"id": playlist_id})
            if current.get("status") != "ok":
                raise RuntimeError("Cannot read the V6 favorites playlist. The existing queue was kept.")
            existing = [str(s.get("id")) for s in current.get("playlist", {}).get("entry", [])]
            if existing == ids: return playlist_id, len(ids)
        params = {"songId": ids}
        params.update({"playlistId": playlist_id} if playlist_id else {"name": NAME})
        result = subsonic_api._api_get("", "createPlaylist", params)
        if result.get("status") != "ok":
            raise RuntimeError("Navidrome could not sync the favorites playlist. The existing queue was kept.")
        playlist_id = result.get("playlist", {}).get("id") or playlist_id
        if not playlist_id: raise RuntimeError("Navidrome returned no playlist ID.")
        marked = subsonic_api._api_get("", "updatePlaylist", {
            "playlistId": playlist_id, "comment": MARKER, "public": "false"})
        if marked.get("status") != "ok":
            raise RuntimeError("Favorites playlist created, but its ownership marker could not be saved.")
        return playlist_id, len(ids)
