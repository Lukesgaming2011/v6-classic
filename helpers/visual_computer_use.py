"""
helpers/visual_computer_use.py - Visible Computer-Use Engine (ChatGPT Codex / Operator Style) for Gemma V6.

Provides:
1. Smooth, human-like visible cursor gliding (cubic Bezier + minimum-jerk easing at ~75 FPS)
   so the user can watch the AI move the mouse across the screen in real time.
2. Transparent, click-through, always-on-top Windows HUD overlay + animated click ripples
   showing what action Gemma V6 is performing and where it is clicking.
3. Native Win32 Unicode character-by-character live typing (zero PowerShell subprocess lag,
   never breaks on special symbols like {}, (), +, ^, %, ~).
4. Instant Human Takeover / Safety Interrupt: if the user physically tugs the mouse away
   or presses ESC during an action, the AI immediately yields control.
"""

import ctypes
import ctypes.wintypes
import math
import os
import queue
import threading
import time
from typing import Optional, Tuple, List, Dict, Any

# Win32 Constants
INPUT_Mouse = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800

VK_ESCAPE = 0x1B

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

# Virtual Key Code Table for native shortcuts & keys
VK_MAP = {
    "backspace": 0x08, "bksp": 0x08,
    "tab": 0x09,
    "enter": 0x0D, "return": 0x0D,
    "shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
    "ctrl": 0x11, "control": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
    "alt": 0x12, "menu": 0x12, "lalt": 0xA4, "ralt": 0xA5,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "spacebar": 0x20,
    "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "ins": 0x2D,
    "delete": 0x2E, "del": 0x2E,
    "win": 0x5B, "lwin": 0x5B, "super": 0x5B, "meta": 0x5B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
    "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
    "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "plus": 0xBB, "equal": 0xBB, "=": 0xBB, "+": 0xBB,
    "minus": 0xBD, "-": 0xBD,
    "comma": 0xBC, ",": 0xBC,
    "period": 0xBE, ".": 0xBE,
    "slash": 0xBF, "/": 0xBF,
    "backslash": 0xDC, "\\": 0xDC,
    "semicolon": 0xBA, ";": 0xBA,
    "quote": 0xDE, "'": 0xDE,
    "lbracket": 0xDB, "[": 0xDB,
    "rbracket": 0xDD, "]": 0xDD,
    "backtick": 0xC0, "`": 0xC0,
}
for _ch in "0123456789":
    VK_MAP[_ch] = ord(_ch)
for _ch in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_ch] = ord(_ch.upper())


class UserTakeoverInterrupted(RuntimeError):
    """Raised when the user moves the physical mouse away or presses ESC during AI desktop control."""


# Win32 SendInput structures for reliable Unicode typing
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.wintypes.DWORD),
        ("wParamL", ctypes.wintypes.WORD),
        ("wParamH", ctypes.wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def get_cursor_pos() -> Tuple[int, int]:
    """Returns the current (x, y) screen coordinates of the mouse cursor."""
    pt = ctypes.wintypes.POINT()
    try:
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)
    except Exception:
        return 0, 0


def _set_cursor_pos(x: int, y: int) -> None:
    """Sets the current (x, y) screen coordinates of the mouse cursor."""
    try:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
    except Exception:
        pass


def is_escape_pressed() -> bool:
    """Returns True if the user is currently holding down the ESC key."""
    if os.environ.get("V6_DISABLE_VISUAL_OVERLAY") == "1":
        return False
    try:
        state = ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE)
        return bool(state & 0x8000)
    except Exception:
        return False


class _VisualOverlayDaemon:
    """
    Lightweight, click-through, transparent on-screen HUD & click-ripple overlay.
    Runs in a dedicated daemon thread and stays completely hidden (0% CPU/GPU) when idle.
    """

    def __init__(self):
        self._cmd_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._disabled = False

    def _ensure_started(self):
        if self._disabled or os.environ.get("V6_DISABLE_VISUAL_OVERLAY") == "1":
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run_tk_loop, daemon=True, name="VisualComputerUseHUD")
            self._thread.start()

    def show_status(self, text: str, target_pos: Optional[Tuple[int, int]] = None, hold_sec: float = 1.6):
        if self._disabled or os.environ.get("V6_DISABLE_VISUAL_OVERLAY") == "1":
            return
        self._ensure_started()
        self._cmd_queue.put({
            "type": "status",
            "text": text,
            "target_pos": target_pos,
            "hold_sec": hold_sec,
        })

    def show_click_ripple(self, x: int, y: int, color: str = "#00F5D4", label: str = "", click_type: str = "left"):
        if self._disabled or os.environ.get("V6_DISABLE_VISUAL_OVERLAY") == "1":
            return
        if color == "#00F5D4" and click_type == "right":
            color = "#F59E0B"
        elif color == "#00F5D4" and click_type in ("double", "middle"):
            color = "#38BDF8"
        self._ensure_started()
        self._cmd_queue.put({
            "type": "ripple",
            "x": int(x),
            "y": int(y),
            "color": color,
            "label": label,
        })

    def hide(self):
        if self._disabled or os.environ.get("V6_DISABLE_VISUAL_OVERLAY") == "1":
            return
        self._cmd_queue.put({"type": "hide"})

    def _make_click_through(self, hwnd: int):
        try:
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        except Exception:
            pass

    def _run_tk_loop(self):
        try:
            import tkinter as tk
        except Exception:
            self._disabled = True
            return

        try:
            root = tk.Tk()
            root.withdraw()
            transparent_key = "#010203"
            root.configure(bg=transparent_key)
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.attributes("-transparentcolor", transparent_key)

            # Virtual screen bounds across monitors
            user32 = ctypes.windll.user32
            vx = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
            vy = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
            vw = user32.GetSystemMetrics(78) or user32.GetSystemMetrics(0)
            vh = user32.GetSystemMetrics(79) or user32.GetSystemMetrics(1)
            primary_w = user32.GetSystemMetrics(0) or 1920

            root.geometry(f"{vw}x{vh}+{vx}+{vy}")
            canvas = tk.Canvas(root, width=vw, height=vh, bg=transparent_key, highlightthickness=0, bd=0)
            canvas.pack(fill="both", expand=True)

            root.update_idletasks()
            hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
            self._make_click_through(hwnd)

            state = {
                "visible": False,
                "hide_at": 0.0,
                "status_text": "",
                "target_pos": None,
                "ripples": [],  # list of {"x", "y", "r", "max_r", "color"}
            }

            def _redraw():
                canvas.delete("all")
                now = time.perf_counter()

                # Draw HUD Pill at top-center of primary screen
                if state["status_text"] and now < state["hide_at"]:
                    hud_x = (primary_w // 2) - vx
                    hud_y = 36 - vy
                    pill_w = min(740, max(360, len(state["status_text"]) * 8 + 110))
                    x1, y1 = hud_x - pill_w // 2, hud_y - 22
                    x2, y2 = hud_x + pill_w // 2, hud_y + 22

                    # Outer glow border + dark pill body
                    canvas.create_rectangle(x1 - 2, y1 - 2, x2 + 2, y2 + 2, fill="#00F5D4", outline="#00F5D4", width=2)
                    canvas.create_rectangle(x1, y1, x2, y2, fill="#0F172A", outline="#1E293B", width=1)

                    # Status indicator dot + text
                    canvas.create_oval(x1 + 14, hud_y - 6, x1 + 26, hud_y + 6, fill="#00F5D4", outline="")
                    canvas.create_text(
                        hud_x + 8,
                        hud_y - 4,
                        text=f"GEMMA V6  •  {state['status_text'][:72]}",
                        fill="#F8FAFC",
                        font=("Segoe UI Semibold", 10, "bold"),
                    )
                    canvas.create_text(
                        hud_x + 8,
                        hud_y + 11,
                        text="Move mouse or press ESC to take over",
                        fill="#94A3B8",
                        font=("Segoe UI", 8),
                    )

                # Draw target reticle if active
                if state["target_pos"] and now < state["hide_at"]:
                    tx, ty = state["target_pos"]
                    cx_c, cy_c = tx - vx, ty - vy
                    canvas.create_oval(cx_c - 14, cy_c - 14, cx_c + 14, cy_c + 14, outline="#38BDF8", width=2)
                    canvas.create_oval(cx_c - 4, cy_c - 4, cx_c + 4, cy_c + 4, fill="#00F5D4", outline="")

                # Draw active click ripples
                remaining_ripples = []
                for rp in state["ripples"]:
                    rx, ry = rp["x"] - vx, rp["y"] - vy
                    r = rp["r"]
                    canvas.create_oval(rx - r, ry - r, rx + r, ry + r, outline=rp["color"], width=3)
                    rp["r"] += 4.5
                    if rp["r"] <= rp["max_r"]:
                        remaining_ripples.append(rp)
                state["ripples"] = remaining_ripples

            def _tick():
                updated = False
                while True:
                    try:
                        cmd = self._cmd_queue.get_nowait()
                    except queue.Empty:
                        break
                    ctype = cmd.get("type")
                    if ctype == "status":
                        state["status_text"] = cmd.get("text", "")
                        state["target_pos"] = cmd.get("target_pos")
                        state["hide_at"] = time.perf_counter() + float(cmd.get("hold_sec", 1.6))
                        updated = True
                    elif ctype == "ripple":
                        if cmd.get("label"):
                            state["status_text"] = cmd["label"]
                        state["target_pos"] = (cmd["x"], cmd["y"])
                        state["hide_at"] = max(state["hide_at"], time.perf_counter() + 1.1)
                        state["ripples"].append({
                            "x": cmd["x"],
                            "y": cmd["y"],
                            "r": 6.0,
                            "max_r": 42.0,
                            "color": cmd.get("color", "#00F5D4"),
                        })
                        updated = True
                    elif ctype == "hide":
                        state["hide_at"] = 0.0
                        state["target_pos"] = None
                        state["ripples"].clear()
                        updated = True

                now = time.perf_counter()
                should_show = (now < state["hide_at"]) or bool(state["ripples"])
                if should_show:
                    if not state["visible"]:
                        root.deiconify()
                        root.lift()
                        self._make_click_through(hwnd)
                        state["visible"] = True
                    _redraw()
                    root.after(25, _tick)
                else:
                    if state["visible"]:
                        canvas.delete("all")
                        root.withdraw()
                        state["visible"] = False
                        state["status_text"] = ""
                        state["target_pos"] = None
                    root.after(80, _tick)

            root.after(50, _tick)
            root.mainloop()
        except Exception:
            self._disabled = True


overlay = _VisualOverlayDaemon()


def _minimum_jerk_ease(t: float) -> float:
    """Quintic minimum-jerk trajectory easing: 10t^3 - 15t^4 + 6t^5 (human-like acceleration & deceleration)."""
    return t * t * t * (10.0 + t * (-15.0 + 6.0 * t))


def smooth_move_mouse(
    target_x: int,
    target_y: int,
    duration: Optional[float] = None,
    label: str = "",
    allow_takeover: bool = True,
) -> Tuple[int, int]:
    """
    Visibly glides the mouse cursor along a smooth human-like Bezier arc to (target_x, target_y).
    Raises UserTakeoverInterrupted if the user physically pulls the mouse away or presses ESC.
    """
    target_x, target_y = int(target_x), int(target_y)
    fast_test = os.environ.get("V6_FAST_TEST_MOUSE") == "1"

    start_x, start_y = get_cursor_pos()
    dist = math.hypot(target_x - start_x, target_y - start_y)

    if dist < 4:
        _set_cursor_pos(target_x, target_y)
        return target_x, target_y

    if duration is None:
        # Scale glide duration naturally with distance (between 0.18s and 0.48s)
        duration = min(0.48, max(0.18, 0.14 + (dist / 2800.0) * 0.34))

    hud_msg = label or f"Moving cursor to ({target_x}, {target_y})"
    overlay.show_status(hud_msg, target_pos=(target_x, target_y), hold_sec=duration + 1.0)

    # Subtle perpendicular arc control point for organic human cursor motion
    dx = target_x - start_x
    dy = target_y - start_y
    arc_scale = min(38.0, dist * 0.08)
    perp_x = -dy / dist if dist > 0 else 0.0
    perp_y = dx / dist if dist > 0 else 0.0
    ctrl_x = (start_x + target_x) * 0.5 + perp_x * arc_scale
    ctrl_y = (start_y + target_y) * 0.5 + perp_y * arc_scale

    steps = max(12, int(duration * 75))
    step_dt = 0.0 if fast_test else (duration / steps)
    last_placed_x, last_placed_y = start_x, start_y

    for i in range(1, steps + 1):
        if allow_takeover:
            if is_escape_pressed():
                overlay.show_status("✋ Paused — User pressed ESC to take over", hold_sec=1.4)
                raise UserTakeoverInterrupted("User pressed ESC during mouse movement.")
            cur_actual_x, cur_actual_y = get_cursor_pos()
            if math.hypot(cur_actual_x - last_placed_x, cur_actual_y - last_placed_y) > 55:
                overlay.show_status("✋ Paused — User moved mouse to take over", hold_sec=1.4)
                raise UserTakeoverInterrupted("User physically moved the mouse to take over control.")

        u = _minimum_jerk_ease(i / steps)
        inv = 1.0 - u
        bx = int((inv * inv * start_x) + (2.0 * inv * u * ctrl_x) + (u * u * target_x))
        by = int((inv * inv * start_y) + (2.0 * inv * u * ctrl_y) + (u * u * target_y))
        _set_cursor_pos(bx, by)
        last_placed_x, last_placed_y = bx, by
        if step_dt > 0:
            time.sleep(step_dt)

    _set_cursor_pos(target_x, target_y)
    return target_x, target_y


def visual_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    click_type: str = "left",
    label: str = "",
    duration: Optional[float] = None,
) -> Tuple[int, int]:
    """
    Smoothly moves the mouse to (x, y) (or current position if None), displays an animated
    click ripple on screen, and performs a left, right, middle, or double click.
    """
    user32 = ctypes.windll.user32
    if x is None or y is None:
        x, y = get_cursor_pos()
    else:
        x, y = int(x), int(y)
        move_lbl = f"Moving to {label} ({x}, {y})" if label else f"Moving cursor to ({x}, {y})"
        smooth_move_mouse(x, y, duration=duration, label=move_lbl)

    ctype = (click_type or "left").strip().lower()
    action_lbl = f"{ctype.capitalize()}-clicking {label or f'at ({x}, {y})'}"
    ripple_color = "#00F5D4" if ctype == "left" else ("#F59E0B" if ctype == "right" else "#38BDF8")
    overlay.show_click_ripple(x, y, color=ripple_color, label=action_lbl)
    time.sleep(0.04)

    if ctype == "right":
        user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        time.sleep(0.04)
        user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    elif ctype == "middle":
        user32.mouse_event(MOUSEEVENTF_MIDDLEDOWN, 0, 0, 0, 0)
        time.sleep(0.04)
        user32.mouse_event(MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0)
    elif ctype == "double":
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.06)
        overlay.show_click_ripple(x, y, color="#38BDF8", label=action_lbl)
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    else:
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.04)
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    return x, y


def visual_drag(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    duration: float = 0.45,
    label: str = "",
) -> None:
    """Smoothly moves to (start_x, start_y), presses left button, visibly drags to (end_x, end_y), and releases."""
    user32 = ctypes.windll.user32
    smooth_move_mouse(start_x, start_y, label=f"Moving to drag start ({start_x}, {start_y})")
    overlay.show_click_ripple(start_x, start_y, color="#38BDF8", label=label or f"Dragging to ({end_x}, {end_y})")
    time.sleep(0.06)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.06)
    try:
        smooth_move_mouse(end_x, end_y, duration=duration, label=label or f"Dragging to ({end_x}, {end_y})")
        overlay.show_click_ripple(end_x, end_y, color="#00F5D4", label=f"Dropped at ({end_x}, {end_y})")
    finally:
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def visual_scroll(clicks: int = -5, label: str = "") -> None:
    """Visibly scrolls the mouse wheel (negative = down, positive = up) with smooth ticks."""
    user32 = ctypes.windll.user32
    direction = "down" if clicks < 0 else "up"
    cx, cy = get_cursor_pos()
    overlay.show_status(label or f"Scrolling {direction} at ({cx}, {cy})", target_pos=(cx, cy), hold_sec=0.9)
    ticks = max(1, min(12, abs(int(clicks))))
    delta_per_tick = 120 if clicks > 0 else -120
    for _ in range(ticks):
        if is_escape_pressed():
            raise UserTakeoverInterrupted("User pressed ESC during scroll.")
        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta_per_tick, 0)
        time.sleep(0.025)


def _send_unicode_char(ch: str) -> None:
    """Sends a single Unicode character via native Win32 SendInput."""
    user32 = ctypes.windll.user32
    if ch == "\n":
        user32.keybd_event(0x0D, 0, 0, 0)
        time.sleep(0.01)
        user32.keybd_event(0x0D, 0, KEYEVENTF_KEYUP, 0)
        return
    if ch == "\t":
        user32.keybd_event(0x09, 0, 0, 0)
        time.sleep(0.01)
        user32.keybd_event(0x09, 0, KEYEVENTF_KEYUP, 0)
        return

    code = ord(ch)
    inputs = (INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
    sent = user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(INPUT))
    if not sent:
        # Fallback if SendInput is blocked by UIPI
        vk = user32.VkKeyScanW(code)
        if vk != -1:
            vk_code = vk & 0xFF
            shift = (vk >> 8) & 1
            if shift:
                user32.keybd_event(0x10, 0, 0, 0)
            user32.keybd_event(vk_code, 0, 0, 0)
            user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
            if shift:
                user32.keybd_event(0x10, 0, KEYEVENTF_KEYUP, 0)


def visual_type_text(
    text: str,
    press_enter: bool = False,
    clear_first: bool = False,
    char_delay: Optional[float] = None,
) -> str:
    """
    Types text character-by-character into the focused window using native Win32 SendInput
    so the user can visibly watch the typing happen live on screen.
    """
    if not text:
        return ""

    if clear_first:
        visual_press_key("ctrl+a")
        time.sleep(0.04)
        visual_press_key("backspace")
        time.sleep(0.04)

    preview = text.replace("\n", "↵")[:48]
    overlay.show_status(f"Typing: \"{preview}\"", hold_sec=max(1.2, min(4.0, len(text) * 0.025 + 0.8)))

    if char_delay is None:
        if os.environ.get("V6_FAST_TEST_MOUSE") == "1":
            char_delay = 0.0
        elif len(text) <= 40:
            char_delay = 0.018
        elif len(text) <= 160:
            char_delay = 0.008
        else:
            char_delay = 0.003

    for ch in text:
        if is_escape_pressed():
            overlay.show_status("✋ Paused — User pressed ESC during typing", hold_sec=1.4)
            raise UserTakeoverInterrupted("User pressed ESC during live typing.")
        if ch == "\r":
            continue
        _send_unicode_char(ch)
        if char_delay > 0:
            time.sleep(char_delay)

    if press_enter:
        time.sleep(0.04)
        visual_press_key("enter")

    return text


def visual_press_key(combo: str) -> bool:
    """
    Presses a single key or key combination (e.g. 'ctrl+l', 'ctrl+shift+t', 'alt+f4', 'win+d', 'enter')
    using native Win32 keybd_event with zero PowerShell subprocess overhead.
    """
    if not combo:
        return False

    clean = combo.strip().lower()
    overlay.show_status(f"Pressing key: {combo.strip()}", hold_sec=1.0)

    parts = [p.strip() for p in clean.split("+") if p.strip()]
    vks = []
    for p in parts:
        vk = VK_MAP.get(p)
        if vk is None and len(p) == 1:
            vk = ord(p.upper())
        if vk is not None:
            vks.append(vk)

    if not vks:
        return False

    user32 = ctypes.windll.user32
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.015)
    time.sleep(0.025)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.01)
    return True
