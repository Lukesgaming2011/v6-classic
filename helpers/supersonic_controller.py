"""
helpers/supersonic_controller.py - Native Windows SMTC Media Controller for Supersonic.
Provides isolated playback control (play, pause, next/skip, prev, status) over
Supersonic desktop music client using Windows System Media Transport Controls (SMTC)
and Win32 media key fallbacks.
"""

import asyncio
import ctypes
import time

# Win32 Media Keys fallback
VK_MEDIA_NEXT_TRACK = 0xB0  # 176
VK_MEDIA_PREV_TRACK = 0xB1  # 177
VK_MEDIA_STOP       = 0xB2  # 178
VK_MEDIA_PLAY_PAUSE = 0xB3  # 179
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP       = 0x0002

_CURRENT_PLAYBACK_SPEED = 1.0

def _send_media_key(vk_code: int):
    """Sends a global Windows media key event as hardware-level fallback."""
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
        user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False

async def _get_supersonic_session():
    """Locates the active Supersonic SMTC session if present."""
    try:
        import winrt.windows.media.control as wmc
        manager = await wmc.GlobalSystemMediaTransportControlsSessionManager.request_async()
        if not manager:
            return None
        
        # 1. Look for Supersonic specifically in all active sessions
        sessions = manager.get_sessions()
        for s in sessions:
            app_id = (s.source_app_user_model_id or "").lower()
            if "supersonic" in app_id:
                return s
                
        # 2. Fall back to current default media session if Supersonic isn't distinguished
        curr = manager.get_current_session()
        if curr and "supersonic" in (curr.source_app_user_model_id or "").lower():
            return curr
        return None
    except Exception:
        return None

async def _async_get_status():
    session = await _get_supersonic_session()
    if not session:
        return {"active": False, "status": "Inactive", "title": "", "artist": "", "album": ""}
        
    try:
        info = session.get_playback_info()
        props = await session.try_get_media_properties_async()
        
        # Playback status: 0=Closed, 1=Opened, 2=Changing, 3=Stopped, 4=Playing, 5=Paused
        status_code = int(info.playback_status)
        status_map = {4: "Playing", 5: "Paused", 3: "Stopped", 0: "Closed", 1: "Opened"}
        status_str = status_map.get(status_code, "Unknown")
        
        title = getattr(props, "title", "") or ""
        artist = getattr(props, "artist", "") or ""
        album = getattr(props, "album_title", "") or ""
        rate = getattr(info, "playback_rate", None)
        current_speed = float(rate) if rate is not None else _CURRENT_PLAYBACK_SPEED
        app_id = (session.source_app_user_model_id or "Media Player") if hasattr(session, "source_app_user_model_id") else "Media Player"

        return {
            "active": True,
            "app": app_id,
            "status": status_str,
            "title": title,
            "artist": artist,
            "album": album,
            "playback_speed": current_speed
        }
    except Exception as err:
        return {"active": False, "error": str(err), "title": "", "artist": "", "playback_speed": 1.0}

async def _async_control(action: str, value=None):
    global _CURRENT_PLAYBACK_SPEED
    action = action.lower().strip()
    session = await _get_supersonic_session()
    
    # Fast path if session is directly available
    if session:
        try:
            if action in ("play", "resume"):
                ok = await session.try_play_async()
                status = await _async_get_status()
                return f"Supersonic Play/Resume: {'Success' if ok else 'Sent'} | Current Track: '{status.get('title')}' by {status.get('artist')}"
                
            elif action == "pause":
                ok = await session.try_pause_async()
                status = await _async_get_status()
                return f"Supersonic Paused: {'Success' if ok else 'Sent'} | Track: '{status.get('title')}' by {status.get('artist')}"
                
            elif action in ("toggle", "play_pause"):
                ok = await session.try_toggle_play_pause_async()
                await asyncio.sleep(0.1)
                status = await _async_get_status()
                return f"Supersonic Play/Pause Toggled | Status: {status.get('status')} - '{status.get('title')}' by {status.get('artist')}"
                
            elif action in ("next", "skip"):
                ok = await session.try_skip_next_async()
                await asyncio.sleep(0.25)
                status = await _async_get_status()
                return f"Supersonic Skipped to Next Track: {'Success' if ok else 'Sent'} | Now Playing: '{status.get('title')}' by {status.get('artist')}"
                
            elif action in ("prev", "previous"):
                ok = await session.try_skip_previous_async()
                await asyncio.sleep(0.25)
                status = await _async_get_status()
                return f"Supersonic Skipped to Previous Track: {'Success' if ok else 'Sent'} | Now Playing: '{status.get('title')}' by {status.get('artist')}"
                
            elif action == "stop":
                ok = await session.try_stop_async()
                return f"Supersonic Playback Stopped: {'Success' if ok else 'Sent'}"
                
            elif action in ("restart", "replay", "rewind", "start_over", "seek_start"):
                ok = False
                try:
                    ok = await session.try_change_playback_position_async(0)
                except Exception:
                    pass
                if not ok:
                    ok = await session.try_skip_previous_async()
                await session.try_play_async()
                await asyncio.sleep(0.15)
                status = await _async_get_status()
                return f"Supersonic Restarted Track: '{status.get('title')}' by {status.get('artist')} (Restarted from 0:00)"

            elif action in ("speed_up", "faster", "fast_forward"):
                delta = float(value) if value is not None else 0.25
                target_speed = min(3.0, round(_CURRENT_PLAYBACK_SPEED + delta, 2))
                ok = await session.try_change_playback_rate_async(target_speed)
                if ok:
                    _CURRENT_PLAYBACK_SPEED = target_speed
                status = await _async_get_status()
                return f"Supersonic Playback Speed: {target_speed:.2f}x | Track: '{status.get('title')}' by {status.get('artist')}"

            elif action in ("slow_down", "slower", "slow"):
                delta = float(value) if value is not None else 0.25
                target_speed = max(0.25, round(_CURRENT_PLAYBACK_SPEED - delta, 2))
                ok = await session.try_change_playback_rate_async(target_speed)
                if ok:
                    _CURRENT_PLAYBACK_SPEED = target_speed
                status = await _async_get_status()
                return f"Supersonic Playback Speed: {target_speed:.2f}x | Track: '{status.get('title')}' by {status.get('artist')}"

            elif action in ("speed", "rate", "playback_speed", "set_speed"):
                if value is not None:
                    try:
                        target_speed = min(3.0, max(0.25, float(value)))
                    except ValueError:
                        target_speed = 1.0
                else:
                    target_speed = 1.0
                ok = await session.try_change_playback_rate_async(target_speed)
                if ok:
                    _CURRENT_PLAYBACK_SPEED = target_speed
                status = await _async_get_status()
                return f"Supersonic Playback Speed Set to {target_speed:.2f}x | Track: '{status.get('title')}' by {status.get('artist')}"

            elif action in ("reset_speed", "normal_speed", "default_speed"):
                target_speed = 1.0
                ok = await session.try_change_playback_rate_async(1.0)
                if ok:
                    _CURRENT_PLAYBACK_SPEED = 1.0
                status = await _async_get_status()
                return f"Supersonic Playback Speed Reset to 1.00x Normal | Track: '{status.get('title')}' by {status.get('artist')}"
        except Exception:
            pass
            
    # Fail closed: a global media key can control a different player.
    return "Error: Supersonic did not accept the action or has no dedicated media session."


def get_media_status() -> dict:
    """Query cached status through a crash-isolated native worker."""
    from helpers.media_worker_client import request
    return request('status')

def execute_action(action: str, value=None) -> str:
    """Execute once in the worker; never retry an uncertain completed action."""
    from helpers.media_worker_client import request
    return request(str(action).lower().strip(),value)
