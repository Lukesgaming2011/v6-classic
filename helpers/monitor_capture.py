"""Monitor topology and full-resolution per-monitor images, captured on request."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import re
from contextlib import contextmanager


@contextmanager
def dpi_aware():
    # Use physical coordinates across displays with different scaling factors.
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    setter = getattr(user32, "SetThreadDpiAwarenessContext", None)
    previous = None
    if setter is not None:
        setter.argtypes = [ctypes.c_void_p]; setter.restype = ctypes.c_void_p
        previous = setter(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    try:
        yield
    finally:
        if previous: setter(previous)


def get_monitors():
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                         callback_type, wintypes.LPARAM]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL
    monitors = []
    def collect(handle, dc, rect, data):
        info = MonitorInfo(); info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.rcMonitor
            monitors.append({"bounds": [r.left, r.top, r.right, r.bottom],
                             "primary": bool(info.dwFlags & 1)})
        return True
    callback = callback_type(collect)
    with dpi_aware():
        if not user32.EnumDisplayMonitors(None, None, callback, 0):
            raise ctypes.WinError(ctypes.get_last_error())
    if not monitors: raise RuntimeError("No displays found")
    monitors.sort(key=lambda m: (not m["primary"], m["bounds"][0], m["bounds"][1]))
    for index, monitor in enumerate(monitors, 1):
        monitor["id"] = index
        left, top, right, bottom = monitor["bounds"]
        monitor.update(width=right-left, height=bottom-top)
    return monitors


def select_monitors(monitors, target):
    text = str(target or "all").lower().strip()
    if text in ("all", "all monitors", "all screens", "desktop", "full", "screen"):
        return monitors
    if text == "primary": return [m for m in monitors if m["primary"]]
    descriptor = re.fullmatch(r"(?:the )?(left|leftmost|right|rightmost|smaller|smallest|larger|largest)(?: (?:monitor|screen|display))?", text)
    if descriptor:
        if not monitors: raise ValueError("No displays found")
        choice = descriptor[1]
        if choice in ("left", "leftmost", "right", "rightmost"):
            metric = lambda m: m["bounds"][0] + m["bounds"][2]
        else:
            # Pixel area is available reliably; physical panel inches are not.
            metric = lambda m: (m["bounds"][2]-m["bounds"][0]) * (m["bounds"][3]-m["bounds"][1])
        pick = max if choice in ("right", "rightmost", "larger", "largest") else min
        value = pick(metric(m) for m in monitors)
        selected = [m for m in monitors if metric(m) == value]
        if len(selected) != 1:
            raise ValueError(f"'{text}' is ambiguous; specify monitor N")
        return selected
    match = re.fullmatch(r"(?:monitor|screen|display)\s*(\d+)|([0-9]+)", text)
    if not match: raise ValueError("Use all, primary, monitor N, left/right monitor, or smaller/larger monitor")
    selected = [m for m in monitors if m["id"] == int(match[1] or match[2])]
    if not selected: raise ValueError(f"Monitor {match[1] or match[2]} is not connected")
    return selected


def capture_monitors(output_dir, target="all"):
    from PIL import ImageGrab
    monitors = select_monitors(get_monitors(), target)
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    result = []
    import time
    for monitor in monitors:
        path = Path(output_dir) / f"monitor_{monitor['id']}_{time.time_ns()}.png"
        with dpi_aware():
            image = ImageGrab.grab(bbox=tuple(monitor["bounds"]), all_screens=True)
        image.save(path)
        result.append(dict(monitor, path=str(path.resolve())))
    return result


def load_tool_media(result, loader):
    """Handle every attachment marker, preserving monitor order and labels."""
    items = []
    def replace(match):
        path = match[1].strip()
        loaded = loader(path)
        if isinstance(loaded, list): items.extend(item for item in loaded if isinstance(item, dict))
        elif isinstance(loaded, dict): items.append(loaded)
        else: return f"[Media unavailable: {Path(path).name}]"
        return f"[Media attachment: {Path(path).name}]"
    clean = re.sub(r"__LOAD_MEDIA_SUCCESS__:([^\r\n]+)", replace, str(result))
    return clean, items
