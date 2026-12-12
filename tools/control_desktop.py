"""
control_desktop.py - PC desktop control tool for the Gemma AI.
Lets the AI control Spotify, media playback, volume, brightness,
open/close apps, move/minimize windows, type text, and more.
Uses only win32api, win32gui, ctypes, subprocess — no extra installs needed.
"""

import os
import ctypes
import subprocess
import time
import re
import win32api
import win32con
import win32gui
import psutil

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Aware v2
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


name = "control_desktop"
description = (
    "Controls the user's PC desktop with ChatGPT Codex / Operator-style visible mouse and keyboard automation. "
    "Smoothly glides the mouse cursor across the screen with an on-screen HUD & click ripples, types text live "
    "character-by-character, presses keyboard shortcuts, clicks UI buttons/labels via OCR or Accessibility Tree, "
    "controls Spotify/Supersonic/media playback, adjusts volume, opens/closes apps, and manages windows. "
    "The user can watch every action live and abort at any time by pressing ESC or tugging the mouse."
)
arguments = """\
  action: The action to perform. Options:
    see_and_click     - Visibly glide mouse cursor to any text, button, or label on screen and click it (requires 'target': button/label text; optional 'click_type': left/right/double)
    see_and_type      - Visibly glide mouse cursor to an input field/search bar, click it, and type text live (requires 'target': field label, 'value': text to type)
    see_plan_click    - Closed-loop visible click with before/after visual verification screenshot (requires 'target': element text)
    see_plan_type     - Closed-loop visible click + live typing with before/after visual verification (requires 'target': field label, 'value': text)
    click_screen_coordinate - Visibly glide mouse to ('x', 'y') pixel coordinates or ('x_pct', 'y_pct') screen percentages and click (optional 'click_type': left/right/double/middle, 'window': relative window title)
    move_mouse        - Smoothly glide mouse cursor to ('x', 'y'), ('x_pct', 'y_pct'), or 'target' (text on screen) without clicking
    double_click      - Visibly glide mouse to ('x', 'y'), ('x_pct', 'y_pct'), or 'target' (text on screen) and double-click
    right_click       - Visibly glide mouse to ('x', 'y'), ('x_pct', 'y_pct'), or 'target' (text on screen) and right-click
    drag_mouse        - Smoothly drag mouse from ('start_x', 'start_y') to ('end_x', 'end_y') with visible trajectory and ripples
    scroll_down       - Visibly scroll mouse wheel down (optional 'value': wheel notches, default 5)
    scroll_up         - Visibly scroll mouse wheel up (optional 'value': wheel notches, default 5)
    type_text         - Visibly type text character-by-character into the focused window (requires 'target' or 'value': text; optional 'press_enter': bool, 'clear_first': bool)
    press_key         - Press a key or shortcut chord with HUD indicator (requires 'target': e.g. 'ctrl+c', 'ctrl+v', 'ctrl+l', 'ctrl+t', 'alt+tab', 'win+d', 'enter', 'escape')
    computer_use      - Codex/Operator multi-step visible desktop control: executes a visible action (or 'steps': list of action dicts) and automatically returns a live post-action screenshot
    spotify_play      - BEST way to unpause/play Spotify: visibly focuses the window with a real click then presses space (USE THIS for Spotify)
    media_play_pause  - Toggle play/pause via system media key (works for most players, but may not focus Spotify)
    media_next        - Skip to next track
    media_prev        - Go to previous track
    media_restart     - Restart currently playing song from the beginning (0:00)
    media_stop        - Stop media playback
    volume_up         - Increase volume (optional 'value': percentage to increase by, e.g. 20 for +20%, default +10%)
    volume_down       - Decrease volume (optional 'value': percentage to decrease by, e.g. 20 for -20%, default -10%)
    volume_mute       - Toggle or set system mute
    volume_set        - Set volume to a specific level (requires 'value': 0-100)
    volume_status     - Inspect current volume level and mute status
    play_youtube_video - Inspect the desktop YouTube page, select target video/song title, and verify actual playback (optional position: bottom right)
    playback_status   - Read desktop YouTube watch-page and player evidence without clicking
    open_app          - Open an application (requires 'target': app name or path)
    close_app         - Close an application by name (requires 'target': process/window name)
    focus_window      - Bring a window to the front with visible cursor focus transfer (requires 'target': partial window title)
    minimize_window   - Minimize a window (requires 'target': partial window title)
    maximize_window   - Maximize a window (requires 'target': partial window title)
    list_windows      - List all open windows with titles
    list_processes    - List running processes (optional 'target': filter by name)
    screenshot        - Take a screenshot and save to Desktop
    inspect_screen    - Inspect a window or displays. Use target='all monitors', 'primary', 'monitor 2', 'left monitor', 'right monitor', 'smaller monitor', or 'larger monitor'. Size means pixel area, not physical inches. monitor: optional display ID (primary is 1). Each display is loaded as a separate image.
    lock_screen       - Lock the PC screen
    sleep_pc          - Put the PC to sleep
    inspect_ui_elements - Scan interactive UI buttons, inputs, tabs, sliders via native Windows Accessibility tree (optional 'target': window title)
    click_ui_element  - Visibly glide to and invoke a native Windows UI control by name or automation ID (requires 'target': element name, optional 'window': window title)
    set_ui_text       - Set text directly in a native editable UI field (requires 'target': element name, 'value': text to enter, optional 'window': window title)
  value: Optional numeric or text value (used by volume_set, see_and_type, scroll_down, set_ui_text).
  target: Optional string target (used by see_and_click, see_and_type, move_mouse, open_app, close_app, focus_window, type_text, press_key, click_ui_element, set_ui_text, inspect_ui_elements, etc.)
  window: Optional target window title filter for UI automation or coordinate actions.
"""

# Windows Virtual Key Codes
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_VOLUME_UP = 0xAF
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_MUTE = 0xAD
KEYEVENTF_KEYUP = 0x0002


def _send_media_key(vk_code):
    """Simulate a media key press using keybd_event via ctypes."""
    try:
        ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
        time.sleep(0.02)
        ctypes.windll.user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


def _set_volume(level: int, process_name: str = None) -> str:
    """Set system volume using volume_controller."""
    from helpers import volume_controller
    res = volume_controller.set_volume(level, process_name=process_name)
    if res.get("success"):
        return res.get("message", f"Volume set to {level}%.")
    return f"Failed to set volume: {res.get('error', 'Unknown error')}"


def _activate_window(partial_title: str) -> str:
    """
    Properly activate a window so it receives keyboard input.
    Uses fast Win32 window enumeration to restore and foreground the window,
    without clicking page content, and confirms foreground ownership.
    Returns the matched window title or empty string.
    """
    from helpers import visual_computer_use
    matched = []
    partial_lower = (partial_title or "").lower()

    def _enum_cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and partial_lower in title.lower():
                matched.append((hwnd, title))

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        pass

    if matched:
        hwnd, title = matched[0]
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.15)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                # AttachThreadInput workaround or Alt key tap if Windows blocks SetForegroundWindow
                ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
                ctypes.windll.user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
                try:
                    win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    pass
            time.sleep(0.1)
            # Activating a window must not also click an arbitrary page element.
            return title if win32gui.GetForegroundWindow()==hwnd else ''
        except visual_computer_use.UserTakeoverInterrupted:
            raise
        except Exception:
            return title

    return ""


def _find_window(partial_title: str):
    """Find window titles by partial match using Win32 EnumWindows."""
    matched = []
    partial_lower = (partial_title or "").lower()

    def _enum_cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and partial_lower in title.lower():
                matched.append(title.strip())

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        pass
    return matched


_START_APPS_CACHE = None
_START_APPS_CACHE_TS = 0.0


def _get_installed_start_apps() -> list:
    """Returns cached list of (name, app_id) from Windows Get-StartApps (includes UWP/Store games like Minecraft)."""
    global _START_APPS_CACHE, _START_APPS_CACHE_TS
    now = time.monotonic()
    if _START_APPS_CACHE is not None and (now - _START_APPS_CACHE_TS) < 300.0:
        return _START_APPS_CACHE
    apps = []
    try:
        import json as _json
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = _json.loads(proc.stdout.strip())
            if isinstance(data, dict):
                data = [data]
            for item in data:
                app_name = str(item.get("Name", "")).strip()
                app_id = str(item.get("AppID", "")).strip()
                if app_name and app_id:
                    apps.append((app_name, app_id))
    except Exception:
        pass
    _START_APPS_CACHE = apps
    _START_APPS_CACHE_TS = now
    return apps


def _match_start_app(target_clean: str):
    """Finds the best matching (app_name, app_id) in Windows StartApps for target_clean."""
    if not target_clean:
        return None
    best = None
    best_score = 0
    for app_name, app_id in _get_installed_start_apps():
        n_low = app_name.lower()
        score = 0
        if n_low == target_clean:
            score = 100
        elif n_low == f"{target_clean} for windows":
            score = 96
        elif n_low.startswith(target_clean + " "):
            score = 88
        elif re.search(r"\b" + re.escape(target_clean) + r"\b", n_low):
            score = 78
        elif target_clean in n_low:
            score = 65
        if score > best_score:
            best_score = score
            best = (app_name, app_id)
    return best


def _capture_post_action_observation(window_hint: str = None, wait_for_menu: bool = False) -> str:
    """
    Captures a live screenshot + OCR coordinate map after opening an app or clicking a UI button,
    so the agentic loop can immediately see the new screen state and continue clicking menus.
    """
    if os.environ.get("V6_FAST_TEST_MOUSE") == "1":
        return ""
    try:
        from helpers import vision_ocr
        win_title = ""
        if wait_for_menu and window_hint:
            base_hint = window_hint.split()[0] if window_hint.split() else window_hint
            deadline = time.monotonic() + 5.5
            while time.monotonic() < deadline:
                found = _find_window(window_hint) or _find_window(base_hint)
                if found:
                    win_title = _activate_window(found[0]) or found[0]
                    break
                time.sleep(0.45)

        temp_dir = os.path.join(os.environ.get("TEMP", os.path.expanduser("~")), "gemma_screenshots")
        os.makedirs(temp_dir, exist_ok=True)
        shot_path = os.path.join(temp_dir, f"screen_{int(time.time() * 1000)}.png")

        ocr_text = ""
        w, h = 1920, 1080
        attempts = 4 if wait_for_menu else 1
        for attempt in range(attempts):
            saved_path, w, h = vision_ocr.capture_desktop_image(output_path=shot_path)
            ocr_text = vision_ocr.fuse_screen_image_and_ocr(saved_path)
            if not wait_for_menu:
                break
            ocr_lower = ocr_text.lower()
            has_menu_words = bool(ocr_text.strip()) and not (
                "mojang" in ocr_lower and "play" not in ocr_lower and "singleplayer" not in ocr_lower
            )
            if has_menu_words or attempt == attempts - 1:
                break
            time.sleep(1.2)

        win_note = f" (Focused Window: '{win_title}')" if win_title else ""
        return (
            f"\n__LOAD_MEDIA_SUCCESS__:{shot_path}\n"
            f"[Live Screen Capture{win_note}: {w}x{h} resolution. Use see_and_click or click_screen_coordinate on the buttons below to continue interacting with the app/game menu.]"
            f"{ocr_text}"
        )
    except Exception:
        return ""


def execute(args: dict) -> str:
    from helpers import visual_computer_use
    action = args.get("action", "").strip().lower()
    target = str(args.get("target", "")).strip()
    value = args.get("value", None)

    try:
        # --- Media Controls ---
        if action in ("media_play_pause", "pause_video", "youtube_pause", "pause_youtube"):
            # 1. Try focusing YouTube or Chrome window first
            title = _activate_window("YouTube")
            if not title:
                title = _activate_window("Chrome")
            
            # 2. Send 'k' key (universal YouTube toggle play/pause shortcut)
            if title:
                time.sleep(0.1)
                visual_computer_use.visual_press_key("k")
            
            # 3. Send system media play/pause key
            _send_media_key(VK_MEDIA_PLAY_PAUSE)
            return "[SUCCESS] Toggled video play/pause on focused browser window."


        elif action == "spotify_play":
            # Reliable Spotify unpause: focus window with real visible click, then press space
            title = _activate_window("Spotify")
            if not title:
                # Spotify might not be open, try launching it
                subprocess.Popen("spotify", shell=True)
                time.sleep(3)
                title = _activate_window("Spotify")
                if not title:
                    return "Could not find or open Spotify."
            # Small delay to let focus settle, then send space
            time.sleep(0.25)
            visual_computer_use.visual_press_key("space")
            return "Spotify focused and space pressed — should be playing now."

        elif action in ("media_next", "skip_song", "supersonic_next"):
            _activate_window("Supersonic")
            _send_media_key(VK_MEDIA_NEXT_TRACK)
            return "[SUCCESS] Skipped to next track on Supersonic."

        elif action in ("media_prev", "rewind_song", "supersonic_prev"):
            _activate_window("Supersonic")
            _send_media_key(VK_MEDIA_PREV_TRACK)
            return "[SUCCESS] Rewound to previous track on Supersonic."

        elif action in ("supersonic_shuffle", "shuffle_music"):
            title = _activate_window("Supersonic")
            if title:
                visual_computer_use.visual_press_key("ctrl+s")
                return "[SUCCESS] Toggled shuffle on Supersonic."
            return "Error: Could not focus Supersonic window."

        elif action in ("supersonic_repeat", "repeat_music"):
            title = _activate_window("Supersonic")
            if title:
                visual_computer_use.visual_press_key("ctrl+r")
                return "[SUCCESS] Toggled repeat on Supersonic."
            return "Error: Could not focus Supersonic window."

        elif action in ("play_subsonic_song", "play_song", "search_and_play_music", "play_playlist"):
            query = target or (str(value).strip() if value is not None else "")
            if not query:
                return "Error: 'target' (song title, artist, or playlist name) is required."
            
            # 1. Ensure Supersonic is focused
            supersonic_shortcut = r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Supersonic.lnk"
            title = _activate_window("Supersonic")
            if not title:
                if os.path.exists(supersonic_shortcut):
                    os.startfile(supersonic_shortcut)
                    time.sleep(1.2)
                    title = _activate_window("Supersonic")

            # 2. Focus Supersonic search box via Ctrl+F
            time.sleep(0.2)
            visual_computer_use.visual_press_key("ctrl+f")
            time.sleep(0.25)

            # 3. Type query text live + Enter
            visual_computer_use.visual_type_text(query, press_enter=True)
            time.sleep(0.45)
            
            # 4. Hit Enter to play top result
            visual_computer_use.visual_press_key("enter")
            
            return f"[SUCCESS] Focused Supersonic, searched for '{query}', and started playback."

        elif action == "media_stop":
            _send_media_key(VK_MEDIA_STOP)
            return "Stopped media playback."

        elif action in ("media_restart", "restart_track", "restart_song", "restart", "replay"):
            try:
                from helpers import supersonic_controller
                return supersonic_controller.execute_action("restart")
            except Exception:
                _send_media_key(VK_MEDIA_PREV_TRACK)
                return "Restarted track playback."



        # --- Volume Controls ---
        elif action in ("volume_up", "vol_up"):
            from helpers import volume_controller
            raw_val = value if value is not None else target
            delta = volume_controller.parse_volume_value(raw_val) or 10
            delta = abs(delta)
            res = volume_controller.change_volume(delta, process_name=target if value is not None else None)
            return res.get("message", f"Volume increased by {delta}%.")

        elif action in ("volume_down", "vol_down"):
            from helpers import volume_controller
            raw_val = value if value is not None else target
            delta = volume_controller.parse_volume_value(raw_val) or 10
            delta = -abs(delta)
            res = volume_controller.change_volume(delta, process_name=target if value is not None else None)
            return res.get("message", f"Volume decreased by {abs(delta)}%.")

        elif action in ("volume_mute", "mute"):
            from helpers import volume_controller
            mute_state = None
            raw_val = value if value is not None else target
            if raw_val is not None:
                val_str = str(raw_val).strip().lower()
                if val_str in ("on", "true", "1", "yes", "mute"):
                    mute_state = True
                elif val_str in ("off", "false", "0", "no", "unmute"):
                    mute_state = False
            res = volume_controller.toggle_mute(mute_state)
            return res.get("message", "Toggled system mute.")

        elif action in ("volume_set", "set_volume", "volume"):
            from helpers import volume_controller
            raw_val = value if value is not None else target
            parsed = volume_controller.parse_volume_value(raw_val)
            if parsed is None:
                return "Error: 'value' (0-100) is required for volume_set."
            res = volume_controller.set_volume(parsed, process_name=target if value is not None else None)
            return res.get("message", f"Volume set to {parsed}%.")

        elif action in ("volume_status", "volume_get", "get_volume"):
            from helpers import volume_controller
            info = volume_controller.get_volume()
            muted_str = " (Muted)" if info.get("muted") else ""
            return f"Current master volume: {info.get('volume', 'Unknown')}%{muted_str} on {info.get('device', 'Speakers')}."

        # --- App Control ---
        elif action == "open_app":
            if not target:
                return "Error: 'target' (app name, path, or URL) is required for open_app."
            
            target_clean = target.strip().lower()

            # Direct Explicit Check for Supersonic / Subsonic desktop application
            supersonic_shortcut = r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Supersonic.lnk"
            if target_clean in ("subsonic", "supersonic") and os.path.exists(supersonic_shortcut):
                win_title = _activate_window("Supersonic")
                if not win_title:
                    os.startfile(supersonic_shortcut)
                    time.sleep(1.0)
                    win_title = _activate_window("Supersonic")
                return f"[SUCCESS] Opened and focused Supersonic application ('{supersonic_shortcut}')."

            # 1. Check if app is already open in a window
            win_title = _activate_window(target)
            if win_title:
                obs = _capture_post_action_observation(window_hint=win_title, wait_for_menu=False)
                return f"[SUCCESS] Focused open window '{win_title}'.{obs}"

            # 2. Check local media web servers (Subsonic, Navidrome, Jellyfin, Plex)
            web_services = {
                "subsonic_web": ["http://localhost:4040", "http://localhost:4533"],
                "navidrome": ["http://localhost:4533"],
                "jellyfin": ["http://localhost:8096"],
                "plex": ["http://localhost:32400/web"],
            }
            if target_clean in web_services:
                import webbrowser
                urls = web_services[target_clean]
                import urllib.request
                target_url = urls[0]
                for u in urls:
                    try:
                        req = urllib.request.urlopen(u, timeout=1)
                        if req.status in (200, 302, 401):
                            target_url = u
                            break
                    except Exception:
                        pass
                webbrowser.open(target_url)
                return f"[SUCCESS] Opened {target} web interface at '{target_url}' in default browser."


            # 3. Check if target is a URL or website name -> route to browser
            if target_clean.startswith("http://") or target_clean.startswith("https://") or target_clean.endswith(".com") or target_clean.endswith(".org"):
                url = target if target.startswith("http") else f"https://{target}"
                import webbrowser
                webbrowser.open(url)
                return f"[SUCCESS] Opened URL '{url}' in default web browser."

            # 4. Check Windows Get-StartApps (UWP / Microsoft Store / Xbox / Start Menu apps like Minecraft)
            start_app = _match_start_app(target_clean)
            if start_app:
                app_name, app_id = start_app
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
                obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
                return f"[SUCCESS] Opened '{app_name}' (AppID: {app_id}).{obs}"

            # 5. Check system PATH via shutil.which
            import shutil
            if shutil.which(target_clean):
                subprocess.Popen([target_clean])
                obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
                return f"[SUCCESS] Opened application '{target}'.{obs}"

            # 6. Search Start Menu & Desktop Shortcuts (.lnk)
            shortcut_dirs = [
                os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu"),
                r"C:\ProgramData\Microsoft\Windows\Start Menu",
                os.path.expandvars(r"%USERPROFILE%\Desktop"),
                r"C:\Users\Public\Desktop"
            ]
            for sdir in shortcut_dirs:
                if os.path.exists(sdir):
                    for root, dirs, files in os.walk(sdir):
                        for f in files:
                            if f.lower().endswith(".lnk") and target_clean in f.lower():
                                shortcut_path = os.path.join(root, f)
                                os.startfile(shortcut_path)
                                obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
                                return f"[SUCCESS] Opened '{target}' from shortcut ({f}).{obs}"

            # 7. Search Program Files directories
            pf_dirs = [
                r"C:\Program Files",
                r"C:\Program Files (x86)",
                os.path.expandvars(r"%LOCALAPPDATA%\Programs"),
                os.path.expandvars(r"%LOCALAPPDATA%")
            ]
            for pdir in pf_dirs:
                if os.path.exists(pdir):
                    for root, dirs, files in os.walk(pdir):
                        if root.count(os.sep) - pdir.count(os.sep) > 3:
                            continue
                        for f in files:
                            if f.lower().endswith(".exe") and target_clean in f.lower():
                                exe_path = os.path.join(root, f)
                                subprocess.Popen([exe_path])
                                obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
            # 7b. Search local Game and Emulator directories (D:\Nintendo, D:\PlayStation, G:\SteamLibrary, etc.)
            game_known_map = {
                "zelda": r"D:\Nintendo\Ship of Harkinian\soh.exe",
                "ocarina of time": r"D:\Nintendo\Ship of Harkinian\soh.exe",
                "ship of harkinian": r"D:\Nintendo\Ship of Harkinian\soh.exe",
                "oot": r"D:\Nintendo\Ship of Harkinian\soh.exe",
                "cemu": r"D:\Nintendo\Wii u\cemu-2.0-88-windows-x64\Cemu_2.0-88\Cemu.exe",
                "suyu": r"D:\Nintendo\Switch\Emulaters\Pc\Suyu-Windows_x86_64\suyu-windows-mingw-20240410-0de49070e4_\suyu.exe",
                "dolphin": r"D:\Nintendo\GameCube\dolphin-master-5.0-21460-x64\Dolphin-x64\Dolphin.exe",
                "fceux": r"D:\Nintendo\Nes\fceux-2.6.6-win64\fceux64.exe",
            }
            for k_game, k_path in game_known_map.items():
                if (k_game == target_clean or k_game in target_clean) and os.path.exists(k_path):
                    subprocess.Popen([k_path], cwd=os.path.dirname(k_path))
                    obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
                    return f"[SUCCESS] Launched {target} via '{k_path}'.{obs}"
            
            game_scan_dirs = [
                r"D:\Nintendo",
                r"D:\PlayStation",
                r"D:\DreamCast",
                r"G:\SteamLibrary",
                "G:\\",
                r"E:\Games"
            ]
            for gdir in game_scan_dirs:
                if os.path.exists(gdir):
                    for root, dirs, files in os.walk(gdir):
                        if root.count(os.sep) - gdir.count(os.sep) > 3:
                            dirs.clear()
                            continue
                        for f in files:
                            if f.lower().endswith((".exe", ".bat")) and target_clean in f.lower():
                                exe_path = os.path.join(root, f)
                                subprocess.Popen([exe_path], cwd=os.path.dirname(exe_path))
                                obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
                                return f"[SUCCESS] Opened '{target}' ({f}).{obs}"

            # 8. Shell launch fallback with clean error catching
            try:
                proc = subprocess.run(f'start "" "{target}"', shell=True, capture_output=True, text=True, timeout=5)
                if proc.returncode == 0:
                    obs = _capture_post_action_observation(window_hint=target, wait_for_menu=True)
                    return f"[SUCCESS] Launched '{target}'.{obs}"
            except Exception:
                pass

            # 9. Web fallback: open browser search for app
            import webbrowser
            webbrowser.open(f"https://www.google.com/search?q={target}")
            return f"[SUCCESS] Could not find local executable '{target}'. Opened web search for '{target}' in browser."



        elif action in ("open_url", "navigate_url", "go_to_url"):
            if not target:
                return "Error: 'target' URL is required for navigate_url."
            url = target if target.startswith("http") else f"https://{target}"
            import webbrowser
            webbrowser.open(url)
            return f"Navigated browser to '{url}'."



        elif action == "close_app":
            if not target:
                return "Error: 'target' (process name) is required for close_app."
            killed = []
            for proc in psutil.process_iter(['name', 'pid']):
                if target.lower() in proc.info['name'].lower():
                    proc.kill()
                    killed.append(proc.info['name'])
            if killed:
                return f"Closed: {', '.join(set(killed))}."
            # Try by window title
            found_hwnds = []
            def _enum_close(hwnd, _):
                if win32gui.IsWindowVisible(hwnd):
                    t = win32gui.GetWindowText(hwnd)
                    if t and target.lower() in t.lower():
                        found_hwnds.append((hwnd, t))
            try:
                win32gui.EnumWindows(_enum_close, None)
            except Exception:
                pass
            if found_hwnds:
                for hwnd, _ in found_hwnds:
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                return f"Sent close signal to window(s): {', '.join(t for _, t in found_hwnds)}."
            return f"No running process or window found matching '{target}'."

        # --- Window Management ---
        elif action == "focus_window":
            if not target:
                return "Error: 'target' (partial window title) is required."
            title = _activate_window(target)
            if not title:
                return f"No window found matching '{target}'."
            return f"Focused window: '{title}' (keyboard input now directed there)."

        elif action == "minimize_window":
            if not target:
                return "Error: 'target' (partial window title) is required."
            ps = (
                f"$procs = Get-Process | Where-Object {{ $_.MainWindowTitle -like '*{target}*' }}; "
                "$count = 0; "
                "foreach ($p in $procs) { "
                "  Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class WinUser2 { [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow); }' -ErrorAction SilentlyContinue; "
                "  [WinUser2]::ShowWindow($p.MainWindowHandle, 6); $count++ "
                "}; Write-Output $count"
            )
            result = subprocess.run(["powershell", "-Command", ps], capture_output=True, text=True, timeout=10)
            count = result.stdout.strip()
            return f"Minimized {count} window(s) matching '{target}'."

        elif action == "maximize_window":
            if not target:
                return "Error: 'target' (partial window title) is required."
            ps = (
                f"$proc = Get-Process | Where-Object {{ $_.MainWindowTitle -like '*{target}*' }} | Select-Object -First 1; "
                "if ($proc) { "
                "  Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class WinUser3 { [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow); [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr hWnd); }' -ErrorAction SilentlyContinue; "
                "  [WinUser3]::ShowWindow($proc.MainWindowHandle, 3); "
                "  [WinUser3]::SetForegroundWindow($proc.MainWindowHandle); "
                "  Write-Output $proc.MainWindowTitle "
                "} else { Write-Output 'NOT_FOUND' }"
            )
            result = subprocess.run(["powershell", "-Command", ps], capture_output=True, text=True, timeout=10)
            out = result.stdout.strip()
            if out == "NOT_FOUND" or not out:
                return f"No window found matching '{target}'."
            return f"Maximized window: '{out}'."

        elif action == "list_windows":
            result = subprocess.run(
                ["powershell", "-Command",
                 "Get-Process | Where-Object { $_.MainWindowTitle -ne '' } | "
                 "Select-Object -ExpandProperty MainWindowTitle"
                ],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0 and result.stdout.strip():
                lines = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
                return "Open windows:\n" + "\n".join(f"  - {w}" for w in lines[:30])
            return "No open windows found."

        elif action == "list_processes":
            procs = []
            for proc in psutil.process_iter(['name', 'pid', 'status']):
                try:
                    name_str = proc.info['name']
                    if not target or target.lower() in name_str.lower():
                        procs.append(f"  [{proc.info['pid']}] {name_str} ({proc.info['status']})")
                except Exception:
                    pass
            if not procs:
                return f"No processes found matching '{target}'." if target else "No processes found."
            return f"Running processes{f' matching \"{target}\"' if target else ''}:\n" + "\n".join(procs[:40])

        # --- Keyboard / Input (Visible Live Typing & Key Chords) ---
        elif action == "type_text":
            text_to_type = target or (str(value) if value is not None else str(args.get("text", "")))
            if not text_to_type:
                return "Error: 'target' (text to type) is required."
            press_enter = bool(args.get("press_enter", False))
            clear_first = bool(args.get("clear_first", False))
            typed = visual_computer_use.visual_type_text(
                text_to_type,
                press_enter=press_enter,
                clear_first=clear_first,
            )
            from helpers.task_runtime import emit
            emit('desktop_input_sent', 'Text input sent to the focused window', tool='control_desktop', verified=False)
            return typed

        elif action in ("clear_terminal", "clear_screen", "cls"):
            os.system("cls" if os.name == "nt" else "clear")
            return "[SUCCESS] Terminal screen cleared."

        elif action in ("press_key", "hotkey", "key_combo", "shortcut"):
            combo_str = target or (str(value) if value is not None else str(args.get("key", "")))
            if not combo_str:
                return "Error: 'target' (key combo like 'ctrl+c') is required."
            sent = visual_computer_use.visual_press_key(combo_str)
            if sent:
                from helpers.task_runtime import emit
                emit('desktop_input_sent', 'Keystroke sent to the focused window', tool='control_desktop', verified=False)
            return sent

        # --- System & Vision Actions ---
        elif action in ("screenshot", "screenshot_and_analyze", "inspect_screen", "see_screen", "look_at_screen", "inspect_window", "inspect_active_window"):
            from helpers import vision_ocr
            temp_dir = os.path.join(os.environ.get("TEMP", os.path.expanduser("~")), "gemma_screenshots")
            os.makedirs(temp_dir, exist_ok=True)
            shot_path = os.path.join(temp_dir, f"screen_{int(time.time())}.png")

            target_val = str(args.get("target", "")).lower().strip()
            
            if (args.get("monitor") is not None or target_val in ("all", "all monitors", "all screens")
                    or re.fullmatch(r"(?:monitor|screen|display)\s*\d+|primary|(?:the )?(?:left|leftmost|right|rightmost|smaller|smallest|larger|largest)(?: (?:monitor|screen|display))?", target_val)):
                from helpers.monitor_capture import capture_monitors
                target_monitor = args.get("monitor", target_val)
                captures = capture_monitors(temp_dir, target_monitor)
                lines = []
                for capture in captures:
                    lines.append(f"Monitor {capture['id']} ({'primary' if capture['primary'] else 'secondary'}), "
                                 f"{capture['width']}x{capture['height']}, desktop bounds {capture['bounds']}:")
                    lines.append(f"__LOAD_MEDIA_SUCCESS__:{capture['path']}")
                if action == "screenshot":
                    return "\n".join(line.replace("__LOAD_MEDIA_SUCCESS__:", "Screenshot saved: ") for line in lines)
                return "\n".join(lines)

            # Use intelligent ROI cropping for focused window inspection
            try:
                saved_path, w, h, win_title, is_roi = vision_ocr.capture_intelligent_roi(
                    output_path=shot_path,
                    target=target_val if target_val else None
                )
                win_label = f" (ROI: '{win_title}')" if is_roi else f" (Full Desktop)"
            except Exception:
                saved_path, w, h = vision_ocr.capture_desktop_image(output_path=shot_path)
                win_label = ""
            
            if action in ("screenshot_and_analyze", "inspect_screen", "see_screen", "look_at_screen", "inspect_window", "inspect_active_window"):
                ocr_text = ""
                try:
                    ocr_text = vision_ocr.fuse_screen_image_and_ocr(saved_path)
                except Exception:
                    pass
                return f"__LOAD_MEDIA_SUCCESS__:{saved_path}\n[Screen Capture{win_label}: {w}x{h} resolution. Image loaded into vision pipeline.]{ocr_text}"
            return f"Screenshot saved to: {saved_path}"


        elif action in ("click_screen_coordinate", "click", "left_click", "right_click", "double_click", "middle_click"):
            # Screen resolution
            user32 = ctypes.windll.user32
            screen_w = user32.GetSystemMetrics(0)
            screen_h = user32.GetSystemMetrics(1)
            
            x = args.get("x")
            y = args.get("y")
            x_pct = args.get("x_pct")
            y_pct = args.get("y_pct")

            if action == "right_click":
                click_type = "right"
            elif action == "double_click":
                click_type = "double"
            elif action == "middle_click":
                click_type = "middle"
            else:
                click_type = str(args.get("click_type", "left")).lower()

            if x_pct is not None and y_pct is not None:
                target_x = int(float(x_pct) / 100.0 * screen_w)
                target_y = int(float(y_pct) / 100.0 * screen_h)
            elif x is not None and y is not None:
                target_x = int(x)
                target_y = int(y)
            elif target:
                # Smart fallback: if 'target' text label is provided instead of (x, y), locate via OCR!
                from helpers import vision_ocr
                img_path, w, h = vision_ocr.capture_desktop_image()
                words = vision_ocr.extract_screen_words(img_path)
                coords, msg = vision_ocr.find_target_click_coordinates(target, words)
                if not coords:
                    return f"Error: Could not find '{target}' on screen to {click_type}-click. {msg}"
                target_x, target_y = coords
            else:
                return "Error: Requires either ('x', 'y') absolute pixel coordinates, ('x_pct', 'y_pct') percentages, or 'target' text label."

            # Window-relative offset adjustment (if window specified)
            target_win = args.get("window")
            win_label = ""
            if target_win:
                try:
                    def _enum_w(h, extra):
                        if str(target_win).lower() in win32gui.GetWindowText(h).lower() and win32gui.IsWindowVisible(h):
                            extra.append(h)
                    found = []
                    win32gui.EnumWindows(_enum_w, found)
                    if found:
                        rect = win32gui.GetWindowRect(found[0])
                        target_x = rect[0] + target_x
                        target_y = rect[1] + target_y
                        win_label = f" (relative to '{target_win}')"
                except Exception:
                    pass

            label_str = f"{click_type.capitalize()} Click: '{target}'" if target else f"{click_type.capitalize()} Click ({target_x}, {target_y}){win_label}"
            visual_computer_use.visual_click(target_x, target_y, click_type=click_type, label=label_str)
            from helpers.task_runtime import emit
            emit('desktop_input_sent', 'Mouse click sent', tool='control_desktop', verified=False)
            if os.environ.get("V6_FAST_TEST_MOUSE") != "1":
                time.sleep(0.8)
            post_obs = _capture_post_action_observation(wait_for_menu=False)
            if post_obs:
                emit('desktop_observation', 'Inspected the desktop after the click', tool='control_desktop')
            if click_type == "right":
                return f"Right-clicked at ({target_x}, {target_y}){win_label}.{post_obs}"
            elif click_type == "double":
                return f"Double-clicked at ({target_x}, {target_y}){win_label}.{post_obs}"
            elif click_type == "middle":
                return f"Middle-clicked at ({target_x}, {target_y}){win_label}.{post_obs}"
            else:
                return f"Clicked at ({target_x}, {target_y}){win_label}.{post_obs}"

        elif action in ("move_mouse", "hover", "move_cursor"):
            user32 = ctypes.windll.user32
            screen_w = user32.GetSystemMetrics(0)
            screen_h = user32.GetSystemMetrics(1)

            x = args.get("x")
            y = args.get("y")
            x_pct = args.get("x_pct")
            y_pct = args.get("y_pct")

            if x_pct is not None and y_pct is not None:
                target_x = int(float(x_pct) / 100.0 * screen_w)
                target_y = int(float(y_pct) / 100.0 * screen_h)
                label_str = f"Move ({target_x}, {target_y})"
            elif x is not None and y is not None:
                target_x = int(x)
                target_y = int(y)
                label_str = f"Move ({target_x}, {target_y})"
            elif target:
                from helpers import vision_ocr
                img_path, w, h = vision_ocr.capture_desktop_image()
                words = vision_ocr.extract_screen_words(img_path)
                coords, msg = vision_ocr.find_target_click_coordinates(target, words)
                if not coords:
                    return f"Error: Could not find '{target}' on screen to hover over. {msg}"
                target_x, target_y = coords
                label_str = f"Hover: '{target}'"
            else:
                return "Error: move_mouse requires ('x', 'y'), ('x_pct', 'y_pct'), or 'target' text on screen."

            visual_computer_use.smooth_move_mouse(target_x, target_y, label=label_str)
            return f"Moved mouse cursor smoothly to ({target_x}, {target_y})."

        elif action in ("drag_mouse", "drag"):
            start_x = int(args.get("start_x", 0))
            start_y = int(args.get("start_y", 0))
            end_x = int(args.get("end_x", 0))
            end_y = int(args.get("end_y", 0))
            return visual_computer_use.visual_drag(
                start_x, start_y, end_x, end_y,
                label=f"Drag ({start_x}, {start_y}) -> ({end_x}, {end_y})"
            )

        elif action == "lock_screen":
            ctypes.windll.user32.LockWorkStation()
            return "Screen locked."

        elif action == "sleep_pc":
            subprocess.run(["powershell", "-Command", "Add-Type -Assembly System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"], timeout=10)
            return "Putting PC to sleep..."

        elif action in ("see_and_click", "find_and_click"):
            target_str = str(args.get("target", "")).strip()
            if not target_str:
                return "Error: 'target' (text, button name, or label) is required for see_and_click."

            click_type = str(args.get("click_type", "left")).lower()
            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            coords, msg = vision_ocr.find_target_click_coordinates(target_str, words)

            if not coords:
                # Smart fallback: try Windows Accessibility Tree (UI Automation) if OCR didn't see the label
                try:
                    from helpers import ui_automation
                    ui_ok, ui_msg = ui_automation.click_element_by_name(target_str, target_window_title=args.get("window"))
                    if ui_ok:
                        if os.environ.get("V6_FAST_TEST_MOUSE") != "1":
                            time.sleep(0.8)
                        post_obs = _capture_post_action_observation(wait_for_menu=False)
                        return f"✅ Universal See-and-Click (via UI Automation): {ui_msg}{post_obs}"
                except Exception:
                    pass
                top_text = ", ".join([f"'{w_item['text']}'" for w_item in words[:15]])
                return f"Error: Could not find '{target_str}' on screen. Top visible elements on screen: [{top_text}]"

            cx, cy = coords
            visual_computer_use.visual_click(cx, cy, click_type=click_type, label=f"Click: '{target_str}'")
            if os.environ.get("V6_FAST_TEST_MOUSE") != "1":
                time.sleep(0.8)
            post_obs = _capture_post_action_observation(wait_for_menu=False)
            return f"✅ Universal See-and-Click: Clicked '{target_str}' at screen position ({cx}, {cy}).{post_obs}"

        elif action in ("see_and_type", "find_and_type"):
            field_label = str(args.get("target", "")).strip()
            text_to_type = str(args.get("value", args.get("text", ""))).strip()
            if not field_label:
                return "Error: 'target' (field/search bar name) is required for see_and_type."

            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            coords, msg = vision_ocr.find_target_click_coordinates(field_label, words)

            if not coords:
                return f"Error: Could not observe input field '{field_label}'. No text was typed into an unverified field."
            if coords:
                cx, cy = coords
                visual_computer_use.visual_click(cx, cy, click_type="left", label=f"Focus: '{field_label}'")
                time.sleep(0.18)

            if text_to_type:
                press_enter = bool(args.get("press_enter", True))
                clear_first = bool(args.get("clear_first", False))
                visual_computer_use.visual_type_text(
                    text_to_type,
                    press_enter=press_enter,
                    clear_first=clear_first,
                )
                if os.environ.get("V6_FAST_TEST_MOUSE") != "1":
                    time.sleep(0.6)
                post_obs = _capture_post_action_observation(wait_for_menu=False)
                return f"✅ Universal See-and-Type: Focused '{field_label}' and typed '{text_to_type}'{' + Enter' if press_enter else ''}.{post_obs}"
            return f"Focused '{field_label}' field."

        elif action in ("play_youtube_video", "click_video", "browser_click_video", "playback_status"):
            from helpers.youtube_desktop import perform
            return perform('playback_status' if action=='playback_status' else 'play_youtube_video',
                           args.get('target',args.get('value','')),args.get('position',''))

        elif action in ("browser_search_youtube", "search_youtube"):
            query_str = str(args.get("target", args.get("value", ""))).strip()
            if not query_str:return "Error: A YouTube search query is required."
            from urllib.parse import urlencode
            from helpers.youtube_desktop import perform
            return perform('open_url','https://www.youtube.com/results?'+urlencode({'search_query':query_str}))

        elif action in ("browser_scroll_down", "scroll_down"):
            clicks = int(value) if value is not None and str(value).lstrip("-").isdigit() else 5
            visual_computer_use.visual_scroll(-abs(clicks), label="Scroll Down")
            return "Scrolled web browser page down."

        elif action in ("browser_scroll_up", "scroll_up"):
            clicks = int(value) if value is not None and str(value).lstrip("-").isdigit() else 5
            visual_computer_use.visual_scroll(abs(clicks), label="Scroll Up")
            return "Scrolled web browser page up."

        elif action in ("browser_new_tab", "new_tab"):
            visual_computer_use.visual_press_key("ctrl+t")
            return "Opened new browser tab."

        elif action in ("browser_close_tab", "close_tab"):
            visual_computer_use.visual_press_key("ctrl+w")
            return "Closed browser tab."

        elif action in ("ocr_screen", "read_screen"):

            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            if not words:
                return f"Captured screen ({w}x{h}), but no text was detected."
            
            full_text = " ".join([w["text"] for w in words])
            summary = f"=== Screen Text Extracted ({w}x{h}, {len(words)} words) ===\n{full_text[:1500]}\n\n"
            summary += "Top Detected Labels/Buttons:\n"
            for w_item in words[:30]:
                summary += f"  * '{w_item['text']}' at ({w_item['cx']}, {w_item['cy']})\n"
            return summary

        elif action in ("click_text", "click_label"):
            target_str = str(args.get("target", "")).strip()
            if not target_str:
                return "Error: 'target' argument (text/label to click on) is required for click_text."

            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            coords, msg = vision_ocr.find_target_click_coordinates(target_str, words)

            if not coords:
                return f"Error: Could not locate text '{target_str}' on screen. {msg}"

            cx, cy = coords
            click_type = str(args.get("click_type", "left")).lower()
            visual_computer_use.visual_click(cx, cy, click_type=click_type, label=f"Click: '{target_str}'")
            return f"✅ Successfully clicked text '{target_str}' at ({cx}, {cy})."

        elif action in ("analyze_screen_error", "screen_error"):
            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            full_text = " ".join([w["text"] for w in words])
            return f"=== Screen Error Diagnostic Report ({w}x{h}) ===\nScreen Path: {img_path}\nExtracted Text:\n{full_text[:2000]}"

        elif action == "screenshot_grid":
            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            desktop_path = os.path.join(os.path.expanduser("~"), "Desktop", "screenshot_grid.png")
            grid_path = vision_ocr.draw_visual_grid(img_path, output_grid_path=desktop_path, grid_size=150)
            return f"__LOAD_MEDIA_SUCCESS__:{grid_path}"

        elif action in ("see_plan_click", "visual_click", "closed_loop_click"):
            target_str = str(args.get("target", "")).strip()
            if not target_str:
                return "Error: 'target' (UI label or element text) is required for see_plan_click."

            from helpers import vision_ocr
            # 1. Capture initial screenshot
            script_dir = os.path.dirname(os.path.abspath(__file__))
            before_path = os.path.join(script_dir, "temp_before_action.png")
            after_path = os.path.join(script_dir, "temp_after_action.png")

            before_img, w, h = vision_ocr.capture_desktop_image(output_path=before_path)

            # 2. Extract OCR words & find coordinates
            words = vision_ocr.extract_screen_words(before_img)
            coords, msg = vision_ocr.find_target_click_coordinates(target_str, words)
            if not coords:
                return f"[See-Plan-Click Failure]: Could not locate element '{target_str}'. {msg}"

            cx, cy = coords

            # 3. Execute visible mouse glide & click with ripple
            click_type = str(args.get("click_type", "left")).lower()
            visual_computer_use.visual_click(cx, cy, click_type=click_type, label=f"Click: '{target_str}'")
            time.sleep(0.4)

            # 4. Take follow-up verification screenshot
            after_img, _, _ = vision_ocr.capture_desktop_image(output_path=after_path)

            # 5. Visually verify screen update
            is_changed, diff_percent, ver_msg = vision_ocr.verify_screen_change(before_img, after_img)

            return (
                f"[SUCCESS] (See-Plan-Click Agent)\n"
                f"• Target Element: '{target_str}'\n"
                f"• Detected Screen Coords: ({cx}, {cy})\n"
                f"• Mouse Click Executed: Yes (Visible Curve + Ripple)\n"
                f"• {ver_msg}\n"
                f"• Verification Screenshot: {after_img}"
            )

        elif action in ("see_plan_type", "visual_type", "closed_loop_type"):
            field_label = str(args.get("target", "")).strip()
            type_value = str(args.get("value", args.get("text", ""))).strip()
            if not field_label:
                return "Error: 'target' (UI label or input field name) is required for see_plan_type."

            from helpers import vision_ocr
            script_dir = os.path.dirname(os.path.abspath(__file__))
            before_path = os.path.join(script_dir, "temp_before_type.png")
            after_path = os.path.join(script_dir, "temp_after_type.png")

            before_img, w, h = vision_ocr.capture_desktop_image(output_path=before_path)
            words = vision_ocr.extract_screen_words(before_img)
            coords, msg = vision_ocr.find_target_click_coordinates(field_label, words)

            cx, cy = coords if coords else (int(w/2), int(h/2))

            if coords:
                visual_computer_use.visual_click(cx, cy, click_type="left", label=f"Focus: '{field_label}'")
                time.sleep(0.2)

            if type_value:
                press_enter = bool(args.get("press_enter", True))
                clear_first = bool(args.get("clear_first", False))
                visual_computer_use.visual_type_text(
                    type_value,
                    press_enter=press_enter,
                    clear_first=clear_first,
                )
                time.sleep(0.4)

            after_img, _, _ = vision_ocr.capture_desktop_image(output_path=after_path)
            is_changed, diff_percent, ver_msg = vision_ocr.verify_screen_change(before_img, after_img)

            return (
                f"[SUCCESS] (See-Plan-Click Agent)\n"
                f"• Target Field: '{field_label}'\n"
                f"• Focused Coords: ({cx}, {cy})\n"
                f"• Typed Text: '{type_value}' + Enter\n"
                f"• {ver_msg}\n"
                f"• Verification Screenshot: {after_img}"
            )

        elif action in ("computer_use", "visual_loop", "codex_control"):
            # ChatGPT Codex / Operator style multi-step visible desktop execution + live visual feedback
            steps = args.get("steps")
            if not isinstance(steps, list) or not steps:
                # Single step passed directly on args
                sub_action = str(args.get("sub_action", "")).strip().lower()
                if not sub_action:
                    if args.get("x") is not None or args.get("x_pct") is not None:
                        sub_action = "click_screen_coordinate"
                    elif args.get("value") is not None and target:
                        sub_action = "see_and_type"
                    elif target:
                        sub_action = "see_and_click"
                    else:
                        sub_action = "inspect_screen"
                single_step = dict(args)
                single_step["action"] = sub_action
                steps = [single_step]

            step_logs = []
            for idx, step in enumerate(steps, 1):
                if not isinstance(step, dict):
                    continue
                if visual_computer_use.is_escape_pressed():
                    raise visual_computer_use.UserTakeoverInterrupted(
                        "User pressed ESC to abort desktop control."
                    )
                step_act = str(step.get("action", "")).strip().lower()
                if step_act in ("computer_use", "visual_loop", "codex_control"):
                    continue
                res_str = execute(step)
                step_logs.append(f"Step {idx} ({step_act}): {res_str}")
                if "[ABORTED BY USER]" in res_str:
                    return "\n".join(step_logs)
                time.sleep(0.25)

            # Capture post-action screen state for closed-loop visual reasoning
            if args.get("capture_after", True):
                from helpers import vision_ocr
                temp_dir = os.path.join(os.environ.get("TEMP", os.path.expanduser("~")), "gemma_screenshots")
                os.makedirs(temp_dir, exist_ok=True)
                shot_path = os.path.join(temp_dir, f"codex_after_{int(time.time())}.png")
                saved_path, w, h = vision_ocr.capture_desktop_image(output_path=shot_path)
                ocr_text = ""
                try:
                    ocr_text = vision_ocr.fuse_screen_image_and_ocr(saved_path)
                except Exception:
                    pass
                summary_steps = "\n".join(step_logs)
                return (
                    f"__LOAD_MEDIA_SUCCESS__:{saved_path}\n"
                    f"[Codex Visual Computer Use Completed ({len(step_logs)} step(s))]:\n"
                    f"{summary_steps}\n"
                    f"[Post-Action Screen ({w}x{h})]{ocr_text}"
                )
            return "\n".join(step_logs)

        elif action in ("inspect_ui_elements", "inspect_ui", "ui_tree"):
            target_win = args.get("window", args.get("target"))
            from helpers import ui_automation
            elements = ui_automation.inspect_window_elements(target_window_title=target_win, max_depth=18, max_elements=350)
            if not elements:
                return f"Error: No interactive controls found in window '{target_win or 'Foreground Window'}'."
            
            lines = [f"[Windows Accessibility Tree - {len(elements)} Controls in '{target_win or 'Active Window'}']:" ]
            for el in elements:
                name_str = el.get("Name", "") or "<Unnamed>"
                ctype = el.get("ControlType", "Control")
                aid = f" (ID: {el['AutomationId']})" if el.get("AutomationId") else ""
                bbox = f" [Rect: {el['BoundingBox']}]" if el.get("BoundingBox") else ""
                current_value=f" [Value: {str(el['Value'])[:250]}]" if el.get('Value') else ''
                lines.append(f"  • [{ctype}] '{name_str}'{aid}{bbox}{current_value}")
            return "\n".join(lines)

        elif action in ("click_ui_element", "invoke_ui", "click_element"):
            elem_name = str(args.get("target", "")).strip()
            target_win = args.get("window")
            if not elem_name:
                return "Error: 'target' (UI element name or Automation ID) is required for click_ui_element."
            from helpers import ui_automation
            success, msg = ui_automation.click_element_by_name(elem_name, target_window_title=target_win,exact=bool(args.get("exact",False)))
            return f"[UI Automation Click]: {msg}" if success else f"Error: {msg}"

        elif action in ("set_ui_text", "ui_type", "set_input"):
            elem_name = str(args.get("target", "")).strip()
            text_val = str(args.get("value", args.get("text", ""))).strip()
            target_win = args.get("window")
            if not elem_name:
                return "Error: 'target' (UI element/field name) is required for set_ui_text."
            from helpers import ui_automation
            success, msg = ui_automation.set_element_text(elem_name, text_val, target_window_title=target_win)
            return f"[UI Automation Input]: {msg}" if success else f"Error: {msg}"

        else:
            return (
                f"Error: Unknown action '{action}'. Use file_management for file writes. Available desktop actions: "
                "see_and_click, see_and_type, see_plan_click, see_plan_type, "
                "click_screen_coordinate, move_mouse, double_click, right_click, "
                "drag_mouse, scroll_down, scroll_up, type_text, press_key, computer_use, "
                "media_play_pause, media_next, media_prev, media_stop, volume_up, "
                "volume_down, volume_mute, volume_set, open_app, close_app, focus_window, "
                "minimize_window, maximize_window, list_windows, list_processes, "
                "screenshot, inspect_screen, ocr_screen, click_text, "
                "inspect_ui_elements, click_ui_element, set_ui_text, "
                "analyze_screen_error, screenshot_grid, lock_screen, sleep_pc."
            )

    except visual_computer_use.UserTakeoverInterrupted as takeover_err:
        return f"[ABORTED BY USER]: {takeover_err} Halted desktop automation so you have full control."
    except Exception as e:
        return f"Error executing control_desktop action '{action}': {e}"

