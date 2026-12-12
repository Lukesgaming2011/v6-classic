"""
helpers/desktop_awareness.py - Real-Time Environmental & Desktop Awareness Engine for Gemma V6.

Captures active foreground window/application context, comprehensive hardware telemetry,
media playback (Spotify, Supersonic, YouTube, VLC), disk metrics, and ambient context.
"""

import os
import sys
import time
import json
import shutil
import ctypes
import ctypes.wintypes
import datetime
import psutil

# Cache for hardware telemetry (updated at most once every 30 seconds by default)
_TELEMETRY_CACHE = {
    "timestamp": 0,
    "gpu_name": "NVIDIA GPU",
    "gpu_temp_c": None,
    "gpu_mem_used_mb": 0,
    "gpu_mem_total_mb": 0,
    "gpu_util_pct": 0,
    "cpu_percent": 0.0,
    "ram_percent": 0.0,
    "ram_used_gb": 0.0,
    "ram_total_gb": 0.0,
    "disk_c_free_gb": 0.0,
    "active_transcodes": 0
}

import threading as _awareness_threading

_FOCUS_LOCK = _awareness_threading.RLock()
_PID_NAME_CACHE = {}  # pid -> (proc_name, timestamp)
_LAST_EXTERNAL_WINDOW = {"title": "", "process": "", "pid": 0, "timestamp": 0.0}
_RECENT_WINDOWS = []  # most recent first: [{"title": str, "process": str, "pid": int, "timestamp": float}]
_FOCUS_TRACKER_RUNNING = False
_FOCUS_TRACKER_THREAD = None

_TERMINAL_PROCESSES = {
    "windowsterminal.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "conhost.exe",
    "openconsole.exe",
    "python.exe",
    "pythonw.exe",
    "mintty.exe",
    "alacritty.exe",
    "wezterm-gui.exe",
}

_IGNORED_WINDOW_TITLES = {
    "",
    "program manager",
    "windows input experience",
    "microsoft text input application",
    "task switching",
    "search",
}


def _resolve_process_name(pid_val: int) -> str:
    """Resolves a PID to its executable name with lightweight in-memory caching."""
    if not pid_val:
        return ""
    now = time.time()
    with _FOCUS_LOCK:
        cached = _PID_NAME_CACHE.get(pid_val)
        if cached and (now - cached[1]) < 120.0:
            return cached[0]
    proc_name = ""
    try:
        proc = psutil.Process(pid_val)
        proc_name = proc.name()
    except Exception:
        proc_name = ""
    with _FOCUS_LOCK:
        if len(_PID_NAME_CACHE) > 256:
            _PID_NAME_CACHE.clear()
        _PID_NAME_CACHE[pid_val] = (proc_name, now)
    return proc_name


def _is_terminal_or_self_window(win_info: dict) -> bool:
    """Returns True if the window belongs to the V6 terminal/console host rather than an external user app."""
    if not isinstance(win_info, dict):
        return True
    proc = (win_info.get("process") or "").strip().lower()
    title = (win_info.get("title") or "").strip().lower()
    if not title and not proc:
        return True
    if title in _IGNORED_WINDOW_TITLES:
        return True
    if proc in _TERMINAL_PROCESSES:
        return True
    if "gemma 4 multimodel" in title or "gemma v6" in title or "select windows powershell" in title:
        return True
    return False


def record_window_observation(win_info: dict) -> None:
    """Records a foreground window observation, preserving the last non-terminal user window across Alt-Tabs."""
    if not isinstance(win_info, dict):
        return
    title = (win_info.get("title") or "").strip()
    proc = (win_info.get("process") or "").strip()
    pid = int(win_info.get("pid") or 0)
    if not title and not proc:
        return
    if _is_terminal_or_self_window(win_info):
        return

    now = time.time()
    entry = {"title": title, "process": proc, "pid": pid, "timestamp": now}
    with _FOCUS_LOCK:
        _LAST_EXTERNAL_WINDOW.update(entry)
        key = (title.lower(), proc.lower())
        _RECENT_WINDOWS[:] = [
            w for w in _RECENT_WINDOWS
            if (w.get("title", "").lower(), w.get("process", "").lower()) != key
        ]
        _RECENT_WINDOWS.insert(0, dict(entry))
        if len(_RECENT_WINDOWS) > 6:
            del _RECENT_WINDOWS[6:]


def _find_top_external_window() -> dict:
    """
    Fast Win32 Z-order scan (<0.2ms) to find the topmost visible non-terminal user window
    when the user is currently focused on the V6 terminal and no prior focus history exists yet.
    """
    try:
        user32 = ctypes.windll.user32
        found = {}
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

        def _enum_cb(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title or title.lower() in _IGNORED_WINDOW_TITLES:
                return True
            pid = ctypes.wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc_name = _resolve_process_name(pid.value if pid.value else 0)
            candidate = {"title": title, "process": proc_name, "pid": pid.value if pid.value else 0}
            if _is_terminal_or_self_window(candidate):
                return True
            found.update(candidate)
            return False  # Stop at highest Z-order external window

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        if found:
            record_window_observation(found)
            return found
    except Exception:
        pass
    return {"title": "", "process": "", "pid": 0}


def get_last_external_window_info() -> dict:
    """
    Returns the most recent non-terminal user application window (even if the user
    just Alt-Tabbed into the V6 terminal to ask 'what am I doing?').
    """
    with _FOCUS_LOCK:
        if _LAST_EXTERNAL_WINDOW.get("title") or _LAST_EXTERNAL_WINDOW.get("process"):
            return dict(_LAST_EXTERNAL_WINDOW)
    return _find_top_external_window()


def get_recent_activity_trail(max_items: int = 4) -> list:
    """Returns up to `max_items` recent distinct external user windows."""
    with _FOCUS_LOCK:
        return [dict(w) for w in _RECENT_WINDOWS[:max_items]]


def get_active_window_info() -> dict:
    """
    Returns information about the user's currently focused foreground desktop window.
    Uses native Win32 user32 APIs for sub-millisecond execution with zero subprocess overhead.
    """
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {"title": "", "process": "", "pid": 0}

        # Window Title
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
        else:
            title = ""

        # Process ID & Name
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = pid.value if pid.value else 0
        proc_name = _resolve_process_name(pid_val)

        info = {
            "title": title,
            "process": proc_name,
            "pid": pid_val
        }
        record_window_observation(info)
        return info
    except Exception:
        return {"title": "", "process": "", "pid": 0}


def start_focus_tracker(interval_sec: float = 1.5) -> None:
    """
    Starts a lightweight background daemon thread that samples the active Win32 foreground
    window every `interval_sec` seconds (<0.05ms C syscall overhead, zero subprocesses/disk I/O)
    so V6 always knows what the user was doing right before switching to the V6 terminal.
    """
    global _FOCUS_TRACKER_RUNNING, _FOCUS_TRACKER_THREAD
    with _FOCUS_LOCK:
        if _FOCUS_TRACKER_RUNNING and _FOCUS_TRACKER_THREAD is not None and _FOCUS_TRACKER_THREAD.is_alive():
            return
        _FOCUS_TRACKER_RUNNING = True

    def _tracker_loop():
        # Seed with top external window on startup
        try:
            win = get_active_window_info()
            if _is_terminal_or_self_window(win):
                _find_top_external_window()
        except Exception:
            pass
        while _FOCUS_TRACKER_RUNNING:
            try:
                get_active_window_info()
            except Exception:
                pass
            time.sleep(interval_sec)

    _FOCUS_TRACKER_THREAD = _awareness_threading.Thread(
        target=_tracker_loop,
        daemon=True,
        name="DesktopFocusTracker"
    )
    _FOCUS_TRACKER_THREAD.start()


def stop_focus_tracker() -> None:
    """Stops the background focus tracker thread."""
    global _FOCUS_TRACKER_RUNNING
    _FOCUS_TRACKER_RUNNING = False


def get_ambient_hardware_summary(cache_ttl_sec: float = 30.0) -> dict:
    """
    Gathers GPU name, temperature, VRAM usage, CPU utilization, RAM usage,
    and C: drive storage metrics with caching.
    """
    now = time.time()
    if now - _TELEMETRY_CACHE["timestamp"] < cache_ttl_sec and _TELEMETRY_CACHE["gpu_temp_c"] is not None:
        return _TELEMETRY_CACHE

    gpu_name = _TELEMETRY_CACHE.get("gpu_name", "NVIDIA GPU")
    gpu_temp = None
    gpu_used = 0
    gpu_total = 0
    gpu_util = 0

    # 1. NVIDIA Telemetry Query with fast timeout
    try:
        import subprocess
        cmd = [
            "nvidia-smi",
            "--query-gpu=name,temperature.gpu,memory.used,memory.total,utilization.gpu",
            "--format=csv,noheader,nounits"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=0.6)
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 5:
                gpu_name = parts[0]
                gpu_temp = parts[1]
                gpu_used = int(parts[2])
                gpu_total = int(parts[3])
                gpu_util = int(parts[4])
    except Exception:
        # Fallback to cached hardware autodetect info
        try:
            from helpers import hardware_autodetect
            ginfo = hardware_autodetect.get_gpu_hardware_info()
            if ginfo.get("gpu_detected"):
                gpu_name = ginfo.get("name", gpu_name)
                gpu_total = ginfo.get("total_vram_mb", gpu_total)
        except Exception:
            pass

    # 2. CPU & RAM Metrics (Instantaneous C syscalls)
    try:
        cpu_pct = round(psutil.cpu_percent(interval=None), 1)
    except Exception:
        cpu_pct = 0.0

    try:
        vmem = psutil.virtual_memory()
        ram_pct = round(vmem.percent, 1)
        ram_used = round(vmem.used / (1024 ** 3), 1)
        ram_total = round(vmem.total / (1024 ** 3), 1)
    except Exception:
        ram_pct = 0.0
        ram_used = 0.0
        ram_total = 0.0

    # 3. Disk Metrics
    try:
        disk_c = shutil.disk_usage("C:\\")
        disk_free = round(disk_c.free / (1024 ** 3), 1)
    except Exception:
        disk_free = 0.0

    # 4. Transcode Process Check (cached 120s to avoid frequent process table scans)
    transcode_count = _TELEMETRY_CACHE.get("active_transcodes", 0)
    if now - _TELEMETRY_CACHE.get("transcode_timestamp", 0) > 120.0:
        try:
            target_procs = {"handbrake.exe", "handbrakecli.exe", "ffmpeg.exe", "makemkvcon.exe", "makemkvcon64.exe"}
            counted = 0
            for p in psutil.process_iter(['name']):
                try:
                    if (p.info.get('name') or "").lower() in target_procs:
                        counted += 1
                except Exception:
                    pass
            transcode_count = counted
            _TELEMETRY_CACHE["transcode_timestamp"] = now
        except Exception:
            pass

    _TELEMETRY_CACHE["timestamp"] = now
    _TELEMETRY_CACHE["gpu_name"] = gpu_name
    _TELEMETRY_CACHE["gpu_temp_c"] = gpu_temp
    _TELEMETRY_CACHE["gpu_mem_used_mb"] = gpu_used
    _TELEMETRY_CACHE["gpu_mem_total_mb"] = gpu_total
    _TELEMETRY_CACHE["gpu_util_pct"] = gpu_util
    _TELEMETRY_CACHE["cpu_percent"] = cpu_pct
    _TELEMETRY_CACHE["ram_percent"] = ram_pct
    _TELEMETRY_CACHE["ram_used_gb"] = ram_used
    _TELEMETRY_CACHE["ram_total_gb"] = ram_total
    _TELEMETRY_CACHE["disk_c_free_gb"] = disk_free
    _TELEMETRY_CACHE["active_transcodes"] = transcode_count

    return _TELEMETRY_CACHE

def get_media_playback_summary() -> dict:
    """
    Captures live media playback status (Spotify, Supersonic, YouTube, VLC, etc.)
    and master volume levels.
    """
    media_info = {
        "active": False,
        "title": "",
        "artist": "",
        "status": "Stopped",
        "app": "",
        "volume": 0,
        "muted": False
    }

    # Volume status
    try:
        from helpers import volume_controller
        vol_data = volume_controller.get_volume()
        if vol_data.get("success"):
            media_info["volume"] = vol_data.get("volume", 0)
            media_info["muted"] = vol_data.get("muted", False)
    except Exception:
        pass

    # Media status via SMTC
    try:
        from helpers import supersonic_controller
        media = supersonic_controller.get_media_status()
        if media.get("active") and media.get("title"):
            media_info["active"] = True
            media_info["title"] = media.get("title", "")
            media_info["artist"] = media.get("artist", "")
            media_info["status"] = media.get("status", "Playing")
            media_info["app"] = media.get("app", "Media Player")
    except Exception:
        pass

    return media_info

def get_executive_briefing_data() -> dict:
    """Returns a full dictionary of all real-time situational data points."""
    now_dt = datetime.datetime.now()
    hw = get_ambient_hardware_summary()
    win = get_active_window_info()
    ext_win = get_last_external_window_info()
    media = get_media_playback_summary()

    return {
        "date_str": now_dt.strftime("%A, %B %d, %Y"),
        "time_str": now_dt.strftime("%I:%M:%S %p"),
        "hardware": hw,
        "window": win,
        "active_user_window": ext_win,
        "recent_windows": get_recent_activity_trail(4),
        "media": media
    }


def _format_window_label(win: dict) -> str:
    if not isinstance(win, dict):
        return ""
    title = (win.get("title") or "").strip()
    proc = (win.get("process") or "").strip()
    if title:
        app_label = f" ({proc})" if proc and proc.lower() not in title.lower() else ""
        return f"{title[:75]}{app_label}"
    return proc


def get_live_focus_context(win: dict = None) -> str:
    """
    Builds the sub-millisecond live foreground & external user activity context string
    without invoking any subprocesses or blocking I/O.
    """
    focus_parts = []
    if win is None:
        win = get_active_window_info()

    fg_label = _format_window_label(win)
    if fg_label:
        focus_parts.append(f"Active Focus: [{fg_label}]")

    ext_win = get_last_external_window_info()
    ext_label = _format_window_label(ext_win)
    if ext_label and ext_label != fg_label:
        focus_parts.append(f"Active User App: [{ext_label}]")

    recent = get_recent_activity_trail(max_items=3)
    trail_labels = []
    for r in recent:
        lbl = _format_window_label(r)
        if lbl and lbl not in (fg_label, ext_label) and lbl not in trail_labels:
            trail_labels.append(lbl)
    if trail_labels:
        focus_parts.append(f"Recent Activity: [{'; '.join(trail_labels)}]")

    return " | ".join(focus_parts)


def get_awareness_context_line() -> str:
    """
    Constructs a rich environmental context segment for injection into Gemma's turn prefix.
    """
    parts = []

    # 1. Active Window & Recent User Activity Context
    focus_ctx = get_live_focus_context()
    if focus_ctx:
        parts.append(focus_ctx)

    # Display geometry only: screen pixels are captured on explicit inspection.
    try:
        from helpers.monitor_capture import get_monitors
        displays = get_monitors()
        parts.append("Displays: " + "; ".join(
            f"monitor {m['id']} {'primary ' if m['primary'] else ''}{m['width']}x{m['height']} "
            f"at ({m['bounds'][0]}, {m['bounds'][1]})" for m in displays))
    except (OSError, AttributeError, RuntimeError):
        pass

    # 2. Hardware Telemetry Context
    hw = get_ambient_hardware_summary()
    hw_details = []
    if hw.get("gpu_temp_c"):
        hw_details.append(f"GPU {hw['gpu_temp_c']}°C")
    if hw.get("gpu_mem_used_mb") and hw.get("gpu_mem_total_mb"):
        hw_details.append(f"VRAM {hw['gpu_mem_used_mb']/1024:.1f}/{hw['gpu_mem_total_mb']/1024:.1f}GB")
    if hw.get("cpu_percent") is not None:
        hw_details.append(f"CPU {hw['cpu_percent']}%")
    if hw.get("ram_percent") is not None:
        hw_details.append(f"RAM {hw['ram_percent']}%")
    if hw.get("disk_c_free_gb"):
        hw_details.append(f"C: {hw['disk_c_free_gb']}GB Free")

    if hw_details:
        parts.append(f"Hardware: [{', '.join(hw_details)}]")

    # 3. Media & Audio Context
    media = get_media_playback_summary()
    vol_str = f"Master Vol: {media['volume']}%"
    if media.get("muted"):
        vol_str += " (Muted)"
    parts.append(vol_str)

    if media.get("active") and media.get("title"):
        artist_str = f" by {media['artist']}" if media.get("artist") else ""
        parts.append(f"Now Playing: [{media['title']}{artist_str} ({media['status']})]")

    if not parts:
        return ""

    return " | " + " | ".join(parts)


# Ordinary conversation uses recent telemetry without waiting on music/status I/O.
_AWARENESS_CACHE = {"text": "", "time": 0.0, "refreshing": False}
_AWARENESS_LOCK = _awareness_threading.Lock()

def get_cached_awareness_context_line(max_age_seconds=30.0):
    now = time.time()
    with _AWARENESS_LOCK:
        text = _AWARENESS_CACHE["text"]
        age = now - _AWARENESS_CACHE["time"]
        if not _AWARENESS_CACHE["refreshing"] and age >= max_age_seconds:
            _AWARENESS_CACHE["refreshing"] = True
            def refresh():
                try:
                    fresh = get_awareness_context_line()
                    with _AWARENESS_LOCK:
                        _AWARENESS_CACHE.update(text=fresh, time=time.time())
                finally:
                    with _AWARENESS_LOCK:
                        _AWARENESS_CACHE["refreshing"] = False
            _awareness_threading.Thread(target=refresh, daemon=True, name="AwarenessRefresh").start()
    if text:
        # Always keep the leading focus/activity segment fresh in real time (<0.1ms)
        live_focus = get_live_focus_context()
        if live_focus and " | Displays:" in text:
            tail = text[text.index(" | Displays:"):]
            return f"[Ambient snapshot, sampled {int(age)}s ago]  | {live_focus}{tail}"
        return f"[Ambient snapshot, sampled {int(age)}s ago] {text}"
    live_focus = get_live_focus_context()
    return f" | {live_focus}" if live_focus else ""
