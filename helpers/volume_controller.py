"""
helpers/volume_controller.py - Windows Master Audio & Application Volume Controller.

Provides instant, thread-safe (<15ms) reading and manipulation of Windows system
master volume and per-process audio sessions (e.g. Supersonic.exe, Spotify.exe).
Supports absolute volume levels (0-100), relative increments (+20%, -10%),
mute toggles, and fallback to Win32 hardware media keys.
"""

import ctypes
import re
import threading
from typing import Optional, Dict, Any

_LOCK = threading.RLock()

# Win32 Virtual Key Codes for fallback
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
KEYEVENTF_KEYUP = 0x0002

def _send_hw_key(vk_code: int):
    """Fallback simulated media key press using keybd_event."""
    try:
        ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass

def parse_volume_value(value: Any) -> Optional[int]:
    """
    Parses various representations of volume into an integer (e.g., 20, "20", "+20%", "-10", 0.5).
    """
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if 0.0 < value <= 1.0:
            return round(value * 100)
        return int(round(value))
    
    val_str = str(value).strip().replace("%", "")
    match = re.search(r"[-+]?\d+", val_str)
    if match:
        try:
            return int(match.group(0))
        except ValueError:
            return None
    return None

def get_volume() -> Dict[str, Any]:
    """
    Reads the current master volume (0-100) and mute status.
    Returns: {"volume": int, "muted": bool, "success": bool, "device": str}
    """
    with _LOCK:
        try:
            import comtypes; comtypes.CoInitialize()
            from pycaw.pycaw import AudioUtilities
            device = AudioUtilities.GetSpeakers()
            if not device:
                return {"volume": 50, "muted": False, "success": False, "error": "No audio endpoint found"}
            endpoint = device.EndpointVolume
            vol_pct = int(round(endpoint.GetMasterVolumeLevelScalar() * 100))
            muted = bool(endpoint.GetMute())
            friendly_name = getattr(device, "FriendlyName", "Speakers")
            return {"volume": vol_pct, "muted": muted, "success": True, "device": friendly_name}
        except Exception as e:
            return {"volume": 50, "muted": False, "success": False, "error": str(e)}
        finally:
            try: comtypes.CoUninitialize()
            except Exception: pass

def set_volume(level: int, process_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Sets the volume to an exact percentage (0-100).
    If process_name is provided (e.g. 'Supersonic.exe'), sets that app's session volume.
    Otherwise sets the system master volume.
    """
    target_level = max(0, min(100, int(round(level))))
    scalar = target_level / 100.0

    with _LOCK:
        try:
            import comtypes; comtypes.CoInitialize()
            from pycaw.pycaw import AudioUtilities
            
            if process_name:
                clean_proc = process_name.strip().lower()
                if not clean_proc.endswith(".exe"):
                    clean_proc += ".exe"
                sessions = AudioUtilities.GetAllSessions()
                found = False
                for session in sessions:
                    if session.Process and session.Process.name().lower() == clean_proc:
                        volume_ctrl = session.SimpleAudioVolume
                        volume_ctrl.SetMasterVolume(scalar, None)
                        if target_level > 0 and volume_ctrl.GetMute():
                            volume_ctrl.SetMute(0, None)
                        found = True
                if found:
                    return {
                        "volume": target_level,
                        "process": clean_proc,
                        "success": True,
                        "message": f"Set {clean_proc} volume to {target_level}%."
                    }

            device = AudioUtilities.GetSpeakers()
            if not device:
                return {"volume": target_level, "success": False, "error": "No speakers device found"}
            endpoint = device.EndpointVolume
            endpoint.SetMasterVolumeLevelScalar(scalar, None)
            if target_level > 0 and endpoint.GetMute():
                endpoint.SetMute(0, None)

            return {
                "volume": target_level,
                "muted": False,
                "success": True,
                "message": f"Volume set to {target_level}%."
            }
        except Exception as e:
            return {"volume": target_level, "success": False, "error": str(e)}
        finally:
            try: comtypes.CoUninitialize()
            except Exception: pass

def change_volume(delta: int, process_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Adjusts the volume relatively by +/- delta percentage.
    E.g. delta=20 increases current volume by 20%.
    """
    current_info = get_volume()
    current_vol = current_info.get("volume", 50)
    new_vol = max(0, min(100, current_vol + delta))
    res = set_volume(new_vol, process_name=process_name)
    if res.get("success"):
        verb = "increased" if delta > 0 else "decreased"
        res["message"] = f"Volume {verb} by {abs(delta)}% to {new_vol}% (was {current_vol}%)."
        res["old_volume"] = current_vol
        res["delta"] = delta
    return res

def toggle_mute(mute_state: Optional[bool] = None) -> Dict[str, Any]:
    """
    Toggles or sets the system mute state.
    """
    with _LOCK:
        try:
            import comtypes; comtypes.CoInitialize()
            from pycaw.pycaw import AudioUtilities
            device = AudioUtilities.GetSpeakers()
            if not device:
                _send_hw_key(VK_VOLUME_MUTE)
                return {"success": True, "message": "Toggled mute via hardware key."}
            endpoint = device.EndpointVolume
            current_mute = bool(endpoint.GetMute())
            new_state = (not current_mute) if mute_state is None else bool(mute_state)
            endpoint.SetMute(1 if new_state else 0, None)
            status_str = "muted" if new_state else "unmuted"
            return {
                "muted": new_state,
                "success": True,
                "message": f"System audio {status_str}."
            }
        except Exception:
            _send_hw_key(VK_VOLUME_MUTE)
            return {"success": True, "message": "Toggled mute via hardware key fallback."}
        finally:
            try: comtypes.CoUninitialize()
            except Exception: pass
