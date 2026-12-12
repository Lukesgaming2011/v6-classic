"""
tools/control_phone.py - Wired Android Phone Automation & Scrcpy Mirror Tool for Gemma V6.

Provides direct programmatic control and live visual mirroring for Android devices:
- Device status (model, battery, screen power state, lock status)
- High-res screenshots directly passed into Gemma's multimodal vision engine
- Touch inputs (tap, double tap, long press, swipe, scroll)
- Text input and keycodes (HOME, BACK, POWER, ENTER, VOLUME, RECENTS)
- App launching by friendly name (Camera, Messages, Spotify, YouTube, Chrome, etc.) or package ID
- Desktop live visual mirror via scrcpy
- Notification reading and photo extraction
- Security guardrails blocking financial and sensitive system apps
"""

import os
import sys
import re
import json
import time
import shutil
import subprocess
from typing import Optional, Dict, Any, Tuple, List

tools_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(tools_dir)

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

# --- Binary Auto-Discovery ---
CANDIDATE_DIRS = [
    os.path.join(project_dir, 'runtime', 'scrcpy'),
    os.path.join(project_dir, 'scrcpy-win64-v4.1', 'scrcpy-win64-v4.1'),
    os.path.join(project_dir, 'scrcpy-win64-v4.1'),
    os.path.expanduser(r"~\Downloads\scrcpy-win64-v3.3.4\scrcpy-win64-v3.3.4"),
    r"C:\scrcpy",
    r"C:\tools\scrcpy",
    r"C:\platform-tools",
    os.path.expanduser(r"~\AppData\Local\Android\Sdk\platform-tools"),
]

def _find_binary(name: str) -> Optional[str]:
    # Check system PATH first
    which_path = shutil.which(name)
    if which_path and os.path.isfile(which_path):
        return which_path

    # Check known directories
    exe_name = f"{name}.exe" if os.name == "nt" and not name.endswith(".exe") else name
    for d in CANDIDATE_DIRS:
        cand = os.path.join(d, exe_name)
        if os.path.isfile(cand):
            return cand

    return None

ADB_PATH = _find_binary("adb")
SCRCPY_PATH = _find_binary("scrcpy")

# Blacklisted apps for safety
BLACKLISTED_PACKAGES = {
    "com.chase.sig.android",
    "com.bankofamerica.mobilebanking",
    "com.wellsfargo.mobile",
    "com.citi.citimobile",
    "com.paypal.android.p2pmobile",
    "com.squareup.cash",
    "com.venmo",
    "com.robinhood.android",
    "com.coinbase.android",
    "com.binance.dev",
}

# Friendly app name mapping (Samsung & Stock Android)
APP_PACKAGE_MAP = {
    "camera": ["com.sec.android.app.camera", "com.google.android.GoogleCamera"],
    "messages": ["com.google.android.apps.messaging", "com.samsung.android.messaging"],
    "sms": ["com.google.android.apps.messaging", "com.samsung.android.messaging"],
    "text": ["com.google.android.apps.messaging", "com.samsung.android.messaging"],
    "spotify": ["com.spotify.music"],
    "youtube": ["com.google.android.youtube"],
    "chrome": ["com.android.chrome"],
    "browser": ["com.android.chrome", "com.sec.android.app.sbrowser"],
    "clock": ["com.sec.android.app.clockpackage", "com.google.android.deskclock"],
    "alarm": ["com.sec.android.app.clockpackage", "com.google.android.deskclock"],
    "maps": ["com.google.android.apps.maps"],
    "gallery": ["com.sec.android.gallery3d", "com.google.android.apps.photos"],
    "photos": ["com.sec.android.gallery3d", "com.google.android.apps.photos"],
    "calculator": ["com.sec.android.app.popupcalculator", "com.google.android.calculator"],
    "phone": ["com.samsung.android.dialer", "com.google.android.dialer"],
    "dialer": ["com.samsung.android.dialer", "com.google.android.dialer"],
    "settings": ["com.android.settings"],
    "calendar": ["com.samsung.android.calendar", "com.google.android.calendar"],
    "notes": ["com.samsung.android.app.notes", "com.google.android.keep"],
}

# Friendly keycode mapping
KEYCODES = {
    "home": "KEYCODE_HOME",
    "back": "KEYCODE_BACK",
    "power": "KEYCODE_POWER",
    "wake": "KEYCODE_WAKEUP",
    "wakeup": "KEYCODE_WAKEUP",
    "sleep": "KEYCODE_SLEEP",
    "enter": "KEYCODE_ENTER",
    "volume_up": "KEYCODE_VOLUME_UP",
    "volume_down": "KEYCODE_VOLUME_DOWN",
    "mute": "KEYCODE_VOLUME_MUTE",
    "recents": "KEYCODE_APP_SWITCH",
    "app_switch": "KEYCODE_APP_SWITCH",
    "menu": "KEYCODE_MENU",
    "play_pause": "KEYCODE_MEDIA_PLAY_PAUSE",
    "next": "KEYCODE_MEDIA_NEXT",
    "prev": "KEYCODE_MEDIA_PREVIOUS",
}

name = "control_phone"
description = (
    "Controls connected Android phone via wired USB (ADB and scrcpy). "
    "Allows capturing phone screen for Gemma vision analysis, tapping coordinates, typing text, "
    "launching apps (camera, spotify, messages, youtube, chrome, clock), pressing hardware keys (HOME, BACK, POWER), "
    "launching desktop live scrcpy mirror, reading notifications, and checking battery/status."
)
arguments = """\
  action: Action to perform on phone. Options:
    status       - Query device connection, model, battery percentage, and screen power state
    screen       - Capture screenshot and return path for Gemma multimodal visual inspection
    tap          - Tap screen coordinate (requires 'x', 'y' or 'value': 'x, y')
    swipe        - Swipe screen (requires 'x1', 'y1', 'x2', 'y2' or 'value': 'x1,y1,x2,y2')
    scroll_up    - Scroll screen upward
    scroll_down  - Scroll screen downward
    type         - Input text string onto active phone field (requires 'text' or 'value')
    key          - Send key event (requires 'key': 'home', 'back', 'power', 'wake', 'recents', 'volume_up', 'volume_down')
    open_app     - Launch application (requires 'app' or 'value': 'camera', 'messages', 'spotify', 'youtube', 'chrome', 'clock', etc.)
    mirror       - Launch live scrcpy screen mirror window on desktop
    close_mirror - Terminate live scrcpy mirror window
    notifications- Dump active notifications
    pull_photos  - Copy latest photos from phone camera to PC (optional 'count': 1-10)
  target / app: App name or package ID (for open_app)
  value / text: Text string, coordinates ('x,y'), keycode, or scene value
  x, y: Integer coordinates (for tap)
  x1, y1, x2, y2: Coordinates (for swipe)
  key: Key name (home, back, power, wake, recents, volume_up, volume_down)
"""

def _run_adb(args: List[str], timeout: float = 15.0, capture_output: bool = True) -> Tuple[int, str, bytes]:
    """Runs an ADB command and returns (code, stdout_str, raw_bytes)."""
    adb_bin = ADB_PATH or _find_binary("adb")
    if not adb_bin:
        return 1, "Error: adb.exe not found. Please ensure Android platform-tools or scrcpy is installed.", b""

    cmd = [adb_bin] + args
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE if capture_output else subprocess.DEVNULL,
            stderr=subprocess.PIPE if capture_output else subprocess.DEVNULL,
            timeout=timeout,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        )
        out_str = proc.stdout.decode("utf-8", errors="replace").strip() if capture_output else ""
        err_str = proc.stderr.decode("utf-8", errors="replace").strip() if capture_output else ""
        res_str = out_str if out_str else err_str
        return proc.returncode, res_str, proc.stdout
    except subprocess.TimeoutExpired:
        return 1, f"Error: ADB command timed out after {timeout}s: {' '.join(cmd)}", b""
    except Exception as e:
        return 1, f"Error executing ADB: {e}", b""

PHONE_CONFIG_FILE = os.path.join(project_dir, "data", "phone_config.json")

def _load_phone_config() -> dict:
    if os.path.exists(PHONE_CONFIG_FILE):
        try:
            with open(PHONE_CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def _save_phone_config(cfg: dict):
    os.makedirs(os.path.dirname(PHONE_CONFIG_FILE), exist_ok=True)
    try:
        with open(PHONE_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass

def _get_connected_device() -> Tuple[bool, str]:
    """Verifies that an authorized device is attached, checking USB first then wireless Wi-Fi."""
    code, out, _ = _run_adb(["devices"])
    if code != 0:
        return False, out

    lines = [l.strip() for l in out.splitlines() if l.strip() and not l.startswith("List of devices")]
    device_lines = [l for l in lines if "\tdevice" in l]

    # If already connected via USB or existing Wi-Fi connection
    if device_lines:
        serial = device_lines[0].split("\t")[0].strip()
        return True, serial

    # If no active device, attempt auto-reconnect to stored wireless IP
    cfg = _load_phone_config()
    saved_ip = cfg.get("last_wifi_ip")
    if saved_ip:
        conn_code, conn_out, _ = _run_adb(["connect", f"{saved_ip}:5555"], timeout=3)
        if conn_code == 0 and "connected" in conn_out.lower():
            code2, out2, _ = _run_adb(["devices"])
            dev_lines2 = [l for l in out2.splitlines() if "\tdevice" in l]
            if dev_lines2:
                serial = dev_lines2[0].split("\t")[0].strip()
                return True, serial

    if any("unauthorized" in l for l in lines):
        return False, "Error: Android phone is plugged in but unauthorized. Please unlock your phone and tap 'Allow USB Debugging'."
    return False, "Error: No Android phone detected (USB or Wireless). Please plug your phone in or run action='wireless' to pair via Wi-Fi."

def execute(args: dict) -> str:
    """Synchronous execution entrypoint for Gemma V6 tool engine."""

    action = str(args.get("action", "")).strip().lower()
    val_arg = args.get("value")
    text_arg = str(args.get("text", val_arg or "")).strip()
    app_arg = str(args.get("app", args.get("target", val_arg or ""))).strip().lower()
    key_arg = str(args.get("key", val_arg or "")).strip().lower()

    # Normalization of action aliases
    if not action:
        if app_arg in APP_PACKAGE_MAP or any(k in app_arg for k in ("app", "open", "launch")):
            action = "open_app"
        elif key_arg in KEYCODES:
            action = "key"
        elif args.get("x") is not None and args.get("y") is not None:
            action = "tap"
        elif any(w in str(val_arg).lower() for w in ("mirror", "scrcpy")):
            action = "mirror"
        else:
            action = "status"

    if action in ("screen", "screenshot", "capture", "look"):
        action = "screen"
    elif action in ("tap", "click", "touch"):
        action = "tap"
    elif action in ("type", "text", "write", "send_text"):
        action = "type"
    elif action in ("app", "launch", "launch_app"):
        action = "open_app"
    elif action in ("scrcpy", "start_mirror"):
        action = "mirror"
    elif action in ("info", "battery", "query"):
        action = "status"

    if action in ('mirror','close_mirror'):
        # In the desktop app, share one process owner with the UI; standalone
        # callers still get the same USB-only implementation.
        mirror_action='start' if action=='mirror' else 'stop'
        if os.environ.get('V6_PLAYER_URL'):
            from tools.media_menu import workspace
            try:return workspace('/api/media/phone-mirror',{'action':mirror_action})
            except Exception:return json.dumps({'status':'error','verified':False,'error':'The V6 mirror service is unavailable.'})
        from helpers.phone_mirror import execute as mirror
        return json.dumps(mirror(mirror_action),ensure_ascii=False)

    # Verify device connection
    is_connected, dev_or_err = _get_connected_device()
    if not is_connected:
        return dev_or_err

    # Wireless Wi-Fi ADB Pairing Action
    if action in ("wireless", "wifi", "tcpip", "wireless_setup"):
        ip_target = str(args.get("ip", args.get("value", ""))).strip()
        if not ip_target:
            _, ip_out, _ = _run_adb(["shell", "ip", "-f", "inet", "addr", "show", "wlan0"])
            m = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", ip_out)
            if m:
                ip_target = m.group(1)
            else:
                _, route_out, _ = _run_adb(["shell", "ip", "route"])
                m2 = re.search(r"src\s+(\d+\.\d+\.\d+\.\d+)", route_out)
                if m2:
                    ip_target = m2.group(1)

        if not ip_target:
            return "Error: Could not automatically detect the phone's Wi-Fi IP address. Connect it to Wi-Fi and specify its IP address."

        t_code, t_out, _ = _run_adb(["tcpip", "5555"])
        time.sleep(1.0)
        c_code, c_out, _ = _run_adb(["connect", f"{ip_target}:5555"])
        
        cfg = _load_phone_config()
        cfg["last_wifi_ip"] = ip_target
        _save_phone_config(cfg)

        return (
            f"[Wireless Phone Pairing]:\n"
            f"• ADB TCP/IP Port: 5555\n"
            f"• Phone Wi-Fi IP: {ip_target}\n"
            f"• Status: {c_out.strip()}\n"
            f"✓ Wireless connection established! You can now unplug the USB cable and continue controlling your phone wire-free."
        )

    # 1. Device Status
    if action == "status":
        _, model, _ = _run_adb(["shell", "getprop", "ro.product.model"])
        _, brand, _ = _run_adb(["shell", "getprop", "ro.product.brand"])
        _, android_ver, _ = _run_adb(["shell", "getprop", "ro.build.version.release"])

        # Battery info
        _, batt_out, _ = _run_adb(["shell", "dumpsys", "battery"])
        level_m = re.search(r"level:\s*(\d+)", batt_out)
        level_str = f"{level_m.group(1)}%" if level_m else "Unknown"
        usb_charging = "usb: true" in batt_out.lower() or "status: 2" in batt_out.lower()

        # Display power status
        _, pwr_out, _ = _run_adb(["shell", "dumpsys", "power"])
        screen_on = "Display Power: state=ON" in pwr_out or "mHoldingDisplaySuspendBlocker=true" in pwr_out

        charge_badge = "Charging (USB)" if usb_charging else "Discharging"
        screen_badge = "ON" if screen_on else "OFF (Asleep)"

        return (
            f"[Phone Status]:\n"
            f"• Device: {brand.title()} {model} (Android {android_ver})\n"
            f"• Battery: {level_str} ({charge_badge})\n"
            f"• Screen: {screen_badge}\n"
            f"• Connection: Wired USB (ADB Active, Serial: {dev_or_err})"
        )

    # 2. Capture Screen for Gemma Multimodal Vision
    elif action == "screen":
        temp_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "temp")
        os.makedirs(temp_dir, exist_ok=True)
        img_path = os.path.join(temp_dir, "phone_screen.png")

        adb_bin = ADB_PATH or _find_binary("adb")
        try:
            with open(img_path, "wb") as f:
                subprocess.run([adb_bin, "exec-out", "screencap", "-p"], stdout=f, timeout=12)

            if os.path.exists(img_path) and os.path.getsize(img_path) > 1000:
                # Optionally downscale if PIL is available to keep vision processing fast
                dims_str = ""
                try:
                    from PIL import Image
                    with Image.open(img_path) as im:
                        w, h = im.size
                        dims_str = f" ({w}x{h})"
                        # Scale down if overly massive (e.g. 1440x3120) to reduce token count
                        if w > 1080:
                            ratio = 1080.0 / w
                            new_h = int(h * ratio)
                            resized = im.resize((1080, new_h), Image.Resampling.LANCZOS)
                            resized.save(img_path, "PNG", optimize=True)
                            dims_str = f" (Optimized to 1080x{new_h})"
                except Exception:
                    pass

                size_mb = os.path.getsize(img_path) / (1024 * 1024)
                return (
                    f"[Media Attached - Image: 'phone_screen.png' ({img_path})]\n"
                    f"Successfully captured phone screenshot{dims_str} ({size_mb:.2f} MB). "
                    f"Screen image is attached for multimodal visual inspection."
                )
            else:
                return "Error: Captured phone screenshot file is empty or corrupted."
        except Exception as e:
            return f"Error capturing phone screenshot: {e}"

    # 3. Tap Screen Coordinates
    elif action == "tap":
        x = args.get("x")
        y = args.get("y")
        if x is None or y is None:
            m = re.search(r"(\d+)[,\s]+(\d+)", str(val_arg or text_arg))
            if m:
                x, y = m.group(1), m.group(2)
            else:
                return "Error: 'x' and 'y' pixel coordinates are required for tap (e.g. x=500, y=1000)."

        code, out, _ = _run_adb(["shell", "input", "tap", str(x), str(y)])
        if code == 0:
            return f"Successfully tapped phone screen at ({x}, {y})."
        return f"Error tapping screen: {out}"

    # 4. Swipe / Scroll
    elif action in ("swipe", "scroll_up", "scroll_down"):
        if action == "scroll_up":
            x1, y1, x2, y2, dur = 540, 1500, 540, 600, 300
        elif action == "scroll_down":
            x1, y1, x2, y2, dur = 540, 600, 540, 1500, 300
        else:
            x1 = args.get("x1")
            y1 = args.get("y1")
            x2 = args.get("x2")
            y2 = args.get("y2")
            dur = args.get("duration", 300)
            if any(v is None for v in (x1, y1, x2, y2)):
                m = re.search(r"(\d+)[,\s]+(\d+)[,\s]+(\d+)[,\s]+(\d+)", str(val_arg or ""))
                if m:
                    x1, y1, x2, y2 = m.group(1), m.group(2), m.group(3), m.group(4)
                else:
                    return "Error: 'x1', 'y1', 'x2', 'y2' coordinates are required for swipe."

        code, out, _ = _run_adb(["shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(dur)])
        if code == 0:
            return f"Successfully swiped phone screen from ({x1}, {y1}) to ({x2}, {y2})."
        return f"Error swiping screen: {out}"

    # 5. Type Text
    elif action == "type":
        if not text_arg:
            return "Error: 'text' string is required for type action."

        escaped_text = text_arg.replace(" ", "%s").replace("'", "\\'").replace('"', '\\"')
        code, out, _ = _run_adb(["shell", "input", "text", escaped_text])
        if code == 0:
            return f"Successfully typed text onto phone: \"{text_arg}\""
        return f"Error typing text: {out}"

    # 6. Keycode / Button Event
    elif action == "key":
        key_name = key_arg or "home"
        code_val = KEYCODES.get(key_name, key_name.upper())
        if not code_val.startswith("KEYCODE_"):
            code_val = f"KEYCODE_{code_val}"

        code, out, _ = _run_adb(["shell", "input", "keyevent", code_val])
        if code == 0:
            return f"Successfully sent key event '{code_val}' to phone."
        return f"Error sending keyevent: {out}"

    # 7. Launch App
    elif action == "open_app":
        if not app_arg:
            return "Error: 'app' name is required (e.g. 'camera', 'messages', 'spotify', 'youtube', 'chrome', 'clock')."

        # Check safety blacklist
        for bl in BLACKLISTED_PACKAGES:
            if bl in app_arg:
                return f"Access Denied: Application '{app_arg}' is on the protected safety blacklist."

        # Wake phone screen if sleeping
        _run_adb(["shell", "input", "keyevent", "KEYCODE_WAKEUP"])

        target_pkg = None
        if app_arg in APP_PACKAGE_MAP:
            candidates = APP_PACKAGE_MAP[app_arg]
            for c in candidates:
                c_test, c_out, _ = _run_adb(["shell", "pm", "path", c])
                if c_test == 0 and "package:" in c_out:
                    target_pkg = c
                    break
            if not target_pkg:
                target_pkg = candidates[0]
        else:
            target_pkg = app_arg

        code, out, _ = _run_adb(["shell", "monkey", "-p", target_pkg, "-c", "android.intent.category.LAUNCHER", "1"])
        if "No activities found to run" in out:
            code, out, _ = _run_adb(["shell", "am", "start", "-n", f"{target_pkg}/.MainActivity"])

        if "Error" not in out and "Cannot" not in out:
            return f"Successfully launched '{app_arg.title()}' ({target_pkg}) on phone."
        return f"Attempted to launch '{target_pkg}', response: {out[:120]}"

    # 9. Read Notifications
    elif action in ("notifications", "notification"):
        code, out, _ = _run_adb(["shell", "dumpsys", "notification", "--noredact"], timeout=10.0)
        if code != 0:
            return f"Error reading notifications: {out}"

        matches = re.findall(r"android.title=String \((.*?)\)[\s\S]*?android.text=String \((.*?)\)", out)
        if not matches:
            matches = re.findall(r"tickerText=(.*)", out)
            if matches:
                return "Recent Phone Notifications:\n" + "\n".join(f"• {m.strip()}" for m in matches[:5])
            return "No active unread notifications found on phone."

        reports = []
        seen = set()
        for title, text in matches:
            entry = f"• [{title.strip()}]: {text.strip()}"
            if entry not in seen and title.strip():
                seen.add(entry)
                reports.append(entry)

        if not reports:
            return "No active unread notifications found on phone."
        return "Recent Phone Notifications:\n" + "\n".join(reports[:8])

    # 10. Pull Latest Photos from Phone Camera
    elif action in ("pull_photos", "photos", "get_photos"):
        try:
            count = int(args.get("count", 1))
        except (ValueError, TypeError):
            count = 1
        count = max(1, min(10, count))

        code, out, _ = _run_adb(["shell", "ls -t /sdcard/DCIM/Camera/"])
        if code != 0:
            return f"Error accessing phone camera directory: {out}"

        photo_files = [f.strip() for f in out.splitlines() if f.strip().lower().endswith((".jpg", ".jpeg", ".png", ".mp4"))]
        if not photo_files:
            return "No camera photos found in /sdcard/DCIM/Camera/."

        selected_photos = photo_files[:count]
        dest_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scratch", "phone_photos")
        os.makedirs(dest_dir, exist_ok=True)

        pulled = []
        for p in selected_photos:
            remote_p = f"/sdcard/DCIM/Camera/{p}"
            local_p = os.path.join(dest_dir, p)
            p_code, _, _ = _run_adb(["pull", remote_p, local_p], timeout=20.0)
            if p_code == 0:
                pulled.append(local_p)

        if not pulled:
            return "Error: Failed to pull photos from phone."

        return f"Successfully copied {len(pulled)} photo(s) from phone to PC:\n" + "\n".join(f"• {p}" for p in pulled)

    else:
        return f"Error: Unknown phone action '{action}'. Valid actions: status, screen, tap, swipe, type, key, open_app, mirror, close_mirror, notifications, pull_photos."

# Export for framework compatibility
tools = {
    "control_phone": {
        "description": description,
        "arguments": arguments,
        "execute": execute
    }
}

if __name__ == "__main__":
    print("Testing control_phone status:")
    print(execute({"action": "status"}))
