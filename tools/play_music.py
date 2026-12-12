"""Music playback belongs to the Supersonic desktop app."""
import random
from helpers import subsonic_api, supersonic_app, supersonic_controller, favorites_queue

name = "play_music"
description = (
    "Opens Supersonic and plays music through that desktop app. Never plays terminal audio. "
    "Use for song/artist requests, random music, favorites, pause, resume, next, previous, stop and status."
)
arguments = """action: play, shuffle_playlist, play_newest_favorite, pause, resume, stop, next, skip, prev, restart, volume, status, list, check_favorites,
  speed, speed_up, slow_down, reset_speed.
    target: Song/artist search, favorites, or blank to start all starred songs in Supersonic's queue.
  value: Volume 0-100 or playback speed.
  Generic music/favorites requests load a shuffled favorites playlist for automatic next-song playback.
  Use resume to continue the existing queue. Song searches select one matching track in Supersonic.
  For an explicit request to start a shuffled playlist, use shuffle_playlist with its exact name or favorites. This starts a new queue.
"""
# Compatibility for the older lyrics helper; playback is never stored locally.
_state = {"current": None}


def execute(args):
    action = str(args.get("action", "status")).strip().lower()
    target = str(args.get("target", "")).strip()
    value = args.get("value")
    try:
        if action == "shuffle_playlist":
            if not target:
                return "Error: Specify a playlist name or favorites."
            if target.casefold() in ("favorites", "favourites", "my favorites", "my favourites", "starred", "liked songs"):
                playlist_id, count = favorites_queue.sync_playlist()
                label = f"favorites ({count} songs)"
            else:
                matches = [item for item in subsonic_api.get_playlists()
                           if str(item.get("name", "")).strip().casefold() == target.casefold() and item.get("id")]
                if len(matches) != 1:
                    return f"Error: Navidrome did not return exactly one playlist named '{target}'."
                playlist_id = matches[0]["id"]
                label = matches[0]["name"]
            supersonic_app.command("-shuffle", "-play-playlist-by-id", track_id=playlist_id, show=True)
            return f"Requested shuffled playback of {label} in Supersonic."
        if action == "play_newest_favorite":
            from datetime import datetime
            dated=[]
            for song in subsonic_api.get_starred_songs(force_refresh=True):
                try:
                    timestamp=datetime.fromisoformat(song.get('starred','').replace('Z','+00:00'))
                except (ValueError,AttributeError):
                    continue
                if song.get('id') and timestamp.tzinfo:
                    dated.append((timestamp,song))
            if not dated:
                return "Error: Navidrome did not provide any dated favorites to choose from."
            song=max(dated,key=lambda entry:entry[0])[1]
            supersonic_app.ensure_running()
            supersonic_app.command("-play-track-by-id",track_id=song['id'],show=True)
            return f"Playback requested in Supersonic: '{song['title']}' by {song['artist']} (most recently favorited)."
        if action in ("check_favorites", "in_favorites", "is_favorited", "is_starred", "list"):
            songs = (subsonic_api.search_songs(target) if action == "list" and target
                     else subsonic_api.get_starred_songs())
            if target and action != "list":
                songs = [s for s in songs if target.lower() in (s.get("title", "") + " " + s.get("artist", "")).lower()]
            if not songs: return "No matching songs found, or Navidrome is unavailable."
            return subsonic_api.format_song_list(songs)
        if action == "play":
            supersonic_app.ensure_running()
            generic = target.lower() in ("", "music", "some music", "random", "supersonic", "another song", "anything", "something")
            if generic or "favorite" in target.lower() or "favourite" in target.lower() or target.lower() in ("starred", "liked"):
                playlist_id, count = favorites_queue.sync_playlist()
                supersonic_app.command("-shuffle", "-play-playlist-by-id", track_id=playlist_id, show=True)
                return f"Favorites playlist playback requested in Supersonic ({count} songs, shuffled)."
            songs = subsonic_api.search_songs(target, limit=30)
            if not songs: return "Error: No matching music found, or Navidrome is unavailable. Supersonic is open."
            song = random.choice(songs)
            if not song.get("id"): return "Error: Selected song has no server ID."
            supersonic_app.command("-play-track-by-id", track_id=song["id"], show=True)
            return f"Playback requested in Supersonic: '{song.get('title', 'Unknown')}' by {song.get('artist', 'Unknown')}."
        flags = {"pause": "-pause", "resume": "-play", "stop": "-stop", "next": "-next",
                 "skip": "-next", "prev": "-previous", "previous": "-previous"}
        if action in flags:
            supersonic_app.command(flags[action])
            return f"Supersonic: {action} requested."
        if action in ("restart", "replay", "rewind"):
            supersonic_app.command("-seek-to", "0")
            supersonic_app.command("-play")
            return "Restart requested in Supersonic."
        if action in ("volume", "volume_set"):
            level = int(value)
            if not 0 <= level <= 100: return "Error: Volume must be between 0 and 100."
            supersonic_app.command("-volume", str(level))
            return f"Supersonic volume requested: {level}%."
        if action in ("status", "info", "now_playing"):
            track = supersonic_app.current_track()
            return "Supersonic current track: " + str(track) if track else "Supersonic has no current track."
        if action in ("speed", "speed_up", "slow_down", "reset_speed"):
            supersonic_app.ensure_running()
            return supersonic_controller.execute_action(action, value)
        return f"Error: Unknown music action '{action}'."
    except Exception as exc:
        return f"Error: Supersonic playback unavailable: {exc}"
