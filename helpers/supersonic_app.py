"""Use Supersonic's own CLI/IPC; never dispatch global playback keys."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time

_launch_lock = threading.Lock()

def executable():
    candidates = [os.environ.get("V6_SUPERSONIC_EXE", ""),
                  str(Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Supersonic/Supersonic.exe"),
                  str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Supersonic/Supersonic.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file(): return candidate
    raise RuntimeError("Supersonic executable not found. Set V6_SUPERSONIC_EXE to its path.")

def _ready():
    import re
    import win32api
    display_name = win32api.GetUserNameEx(3)
    pipe = "supersonic" + re.sub(r"[^a-zA-Z0-9]+", "", display_name)
    return pipe in os.listdir("\\\\.\\pipe\\")

def ensure_running():
    with _launch_lock:
        if _ready(): return
        subprocess.Popen([executable()], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if _ready(): return
            time.sleep(.15)
        raise RuntimeError("Supersonic opened but its control interface is not ready. Check the app.")

def command(*flags, track_id=None, show=False, start_if_needed=True):
    if start_if_needed:ensure_running()
    elif not _ready():return ''
    # Supersonic handles one CLI action per invocation: -show would mask -play.
    if show: command("-show")
    args = [executable()] + list(flags)
    # Piped stdin makes Supersonic read track IDs from stdin, not flag values.
    from helpers.command_timing import mark
    mark("player_send")
    try:
        result = subprocess.run(args, input=str(track_id) if track_id is not None else "",
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    finally:
        mark("player_return")
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or "Supersonic rejected the command.").strip()[:500])
    return result.stdout.strip()

def current_track(*, start_if_needed=True):
    text = command("-current-track", start_if_needed=start_if_needed)
    return json.loads(text) if text else None
