"""
tools/control_supersonic.py - Direct Control Tool for Supersonic Desktop Music Player.
Allows the AI assistant to control Supersonic (Subsonic/Navidrome library):
skipping tracks (next/skip), returning to previous track (prev), playing, pausing,
toggling playback, and inspecting what song and artist is currently playing.
"""

import os
import sys

# Append V6 parent folder to sys.path
script_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(script_dir)
if parent_dir not in sys.path:
    sys.path.append(parent_dir)

from helpers import supersonic_controller

name = "control_supersonic"
description = (
    "Directly controls the Supersonic desktop music player on the user's PC. "
    "Use this whenever the user asks to speed up, slow down, adjust playback speed/tempo, "
    "skip/next, go to previous, pause, play, resume, or check what song is currently playing in Supersonic."
)
arguments = """\
  action: The playback action to perform. Options:
    next        - Skip to the next track
    skip        - Alias for next (skip track)
    prev        - Go back to the previous track
    play        - Play or resume playback
    pause       - Pause music playback
    toggle      - Toggle between play and pause
    stop        - Stop playback
    restart     - Restart the currently playing track from the beginning (0:00)
    speed_up    - Speed up playback speed/tempo (optional 'value': delta e.g. 0.25)
    slow_down   - Slow down playback speed/tempo (optional 'value': delta e.g. 0.25)
    speed       - Set exact playback speed/rate (requires 'value': e.g. 1.25, 1.5, 0.75, 2.0)
    reset_speed - Reset playback speed back to 1.0x normal
    volume_up   - Increase volume (optional 'value': e.g. 20 for +20%)
    volume_down - Decrease volume (optional 'value': e.g. 20 for -20%)
    volume      - Set volume (requires 'value': 0-100)
    mute        - Toggle mute
    status      - Query currently playing song, artist, album, and status
  value: Optional speed multiplier (e.g. 1.25, 1.5, 0.75) or volume level/percentage.
"""

def execute(args: dict) -> str:
    action = args.get("action", "").strip().lower()
    value = args.get("value")
    if action in ("play", "resume", "pause", "stop", "next", "skip", "prev", "previous", "restart"):
        from tools import play_music
        return play_music.execute(args)
    if not action:
        action = "status"
        
    if action in ("status", "info", "current", "now_playing"):
        status = supersonic_controller.get_media_status()
        if not status.get("active"):
            return "Supersonic is not currently running or has no active media session."
        album_str = f" (Album: {status['album']})" if status.get("album") else ""
        speed_val = status.get("playback_speed", 1.0)
        speed_str = f" [Speed: {speed_val:.2f}x]" if speed_val != 1.0 else ""
        return (
            f"Supersonic Player Status: {status.get('status', 'Unknown')}{speed_str} | "
            f"Track: '{status.get('title', 'Unknown')}' by {status.get('artist', 'Unknown Artist')}{album_str}"
        )

    if action in ("volume_up", "vol_up"):
        from helpers import volume_controller
        delta = volume_controller.parse_volume_value(value) or 10
        res = volume_controller.change_volume(abs(delta))
        return res.get("message", f"Volume increased by {delta}%.")
        
    if action in ("volume_down", "vol_down"):
        from helpers import volume_controller
        delta = volume_controller.parse_volume_value(value) or 10
        res = volume_controller.change_volume(-abs(delta))
        return res.get("message", f"Volume decreased by {abs(delta)}%.")

    if action in ("volume_set", "volume", "set_volume"):
        from helpers import volume_controller
        level = volume_controller.parse_volume_value(value)
        if level is None:
            return "Error: 'value' (0-100) is required for volume."
        res = volume_controller.set_volume(level)
        return res.get("message", f"Volume set to {level}%.")

    if action in ("mute", "unmute", "volume_mute"):
        from helpers import volume_controller
        res = volume_controller.toggle_mute()
        return res.get("message", "Toggled audio mute.")

    return supersonic_controller.execute_action(action, value)
