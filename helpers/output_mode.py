"""Shared CLI display policy; debug and expanded mode never change inference settings."""
import os, sys, threading, time

DEBUG = os.environ.get('V6_DEBUG', '').lower() in ('1', 'true', 'on') or '--debug' in sys.argv
EXPANDED = os.environ.get('V6_EXPAND', '').lower() in ('1', 'true', 'on')

def set_debug(enabled):
    global DEBUG, EXPANDED
    DEBUG = bool(enabled)
    if not enabled:
        EXPANDED = False

def is_debug():
    return DEBUG

def set_expanded(enabled):
    global EXPANDED
    EXPANDED = bool(enabled)

def is_expanded():
    return EXPANDED or DEBUG

def toggle_expanded():
    global EXPANDED
    EXPANDED = not EXPANDED
    return EXPANDED

_PROGRESS_LOCK = threading.RLock()
_ACTIVE_PROGRESS = None
_RECENT_ACTIVITY = []

try:
    import msvcrt
except ImportError:
    msvcrt = None

def check_expand_key():
    """Non-blocking check for interactive keypress ('e' or 'E') to toggle seeing what it's working on."""
    global _ACTIVE_PROGRESS
    if msvcrt and sys.stdin.isatty():
        try:
            toggled = False
            while msvcrt.kbhit():
                ch = msvcrt.getch()
                if ch in (b'e', b'E'):
                    toggled = True
                    # Drain consecutive buffered 'e' keystrokes to prevent bounce/chatter
                    while msvcrt.kbhit():
                        peek = msvcrt.getch()
                        if peek not in (b'e', b'E'):
                            break
                    break
            if toggled:
                new_state = toggle_expanded()
                with _PROGRESS_LOCK:
                    if _ACTIVE_PROGRESS is not None:
                        # Re-render active progress in-place smoothly
                        stage = _ACTIVE_PROGRESS
                        _ACTIVE_PROGRESS = None
                        show_progress(stage, transient=True)
                    else:
                        state_msg = "ON - Showing Live Tool Details" if new_state else "OFF - Clean Progress Mode"
                        print(f"\r\033[2K\033[36m[Expanded Working Mode: {state_msg}]\033[0m", flush=True)
                return True
        except Exception:
            pass
    return False

def clear_progress():
    global _ACTIVE_PROGRESS
    with _PROGRESS_LOCK:
        if _ACTIVE_PROGRESS is not None:
            print('\r\033[2K', end='', flush=True)
            _ACTIVE_PROGRESS = None

def show_progress(stage, transient=False):
    global _ACTIVE_PROGRESS
    check_expand_key()
    with _PROGRESS_LOCK:
        if is_expanded():
            clear_progress()
            print(f"\033[36m▶ [Working: {stage}... (press 'e' to collapse)]\033[0m", flush=True)
            return
        if transient:
            if _ACTIVE_PROGRESS == str(stage):
                return
            print('\r\033[2K[' + str(stage) + '…]', end='', flush=True)
            _ACTIVE_PROGRESS = str(stage)
        else:
            clear_progress()
            print('\n[' + str(stage) + '…]', flush=True)

def tool_progress(name, args):
    if not isinstance(args, dict):
        args = {}
    act = str(args.get("action", "")).strip().lower()
    tgt = str(args.get("target", "") or args.get("query", "") or args.get("path", "") or args.get("command", "") or args.get("pattern", "")).strip()
    if len(tgt) > 40:
        tgt = tgt[:37] + "..."

    if name == 'file_management':
        base = {'read': 'Reading files', 'list': 'Reading files', 'edit': 'Editing code', 'write': 'Saving files'}.get(act, 'Working with files')
        return f"{base}: {tgt}" if tgt else base
    if name == 'play_music':
        if act == 'play':
            return f"Finding & playing music: '{tgt}'" if tgt else "Playing music"
        elif act in ('next', 'skip'):
            return "Skipping to next track"
        elif act in ('pause', 'stop'):
            return "Pausing music"
        elif act == 'resume':
            return "Resuming music"
        elif act in ('check_favorites', 'list'):
            return "Checking music library"
        return f"Music: {act}" if act else "Controlling music"
    if name == 'get_lyrics':
        return f"Fetching lyrics: '{tgt}'" if tgt else "Fetching lyrics"
    if name == 'music_downloader':
        return f"Searching & downloading music: '{tgt}'" if tgt else "Downloading music"
    if name in ('web_search', 'search_web'):
        return f"Searching: '{tgt}'" if tgt else "Searching"
    if name == 'control_desktop':
        if act == 'open_app':
            return f"Opening app: {tgt}" if tgt else "Opening app"
        elif act in ('see_and_click', 'click_text'):
            return f"Finding & clicking '{tgt}'" if tgt else "Clicking screen"
        elif act == 'see_and_type':
            return f"Typing into '{tgt}'" if tgt else "Typing on keyboard"
        elif act == 'click_screen_coordinate':
            return f"Clicking ({args.get('x','')}, {args.get('y','')})"
        elif act == 'inspect_screen':
            return "Analyzing screen"
        return f"Desktop: {act}" if act else "Controlling desktop"
    if name == 'control_lights':
        return f"Adjusting lights: {tgt or act}" if (tgt or act) else "Adjusting lights"
    if name == 'verify_code':
        return "Checking code"
    if name == 'evaluate_candidates':
        return "Testing candidates"
    if name == 'search_project_evidence':
        return f"Reading project files: '{tgt}'" if tgt else "Reading project files"
    if name == 'run_command':
        return f"Running command: '{tgt}'" if tgt else "Running command"
    if name == 'file_search':
        return f"Searching files: '{tgt}'" if tgt else "Searching files"
    if name == 'load_media':
        return f"Reading media: {tgt}" if tgt else "Reading media"
    if name == 'system_monitor':
        return "Checking system resources"
    if name == 'control_browser':
        return f"Browser: {act or tgt}" if (act or tgt) else "Automating browser"
    if name == 'synthesize_tool':
        return f"Synthesizing tool: '{args.get('tool_name', tgt)}'"
    return f"Working: {name}" if name else "Working"

def record_tool_activity(step_idx, tool_name, args, result=None, duration=0.0, is_error=False):
    with _PROGRESS_LOCK:
        _RECENT_ACTIVITY.append({
            "step": step_idx,
            "tool": tool_name,
            "args": args if isinstance(args, dict) else {},
            "result": str(result) if result is not None else "",
            "duration": float(duration),
            "is_error": bool(is_error),
            "timestamp": time.time(),
        })

def get_recent_activity():
    with _PROGRESS_LOCK:
        return list(_RECENT_ACTIVITY)

def clear_recent_activity():
    global _RECENT_ACTIVITY
    with _PROGRESS_LOCK:
        _RECENT_ACTIVITY = []

def format_recent_activity():
    with _PROGRESS_LOCK:
        items = list(_RECENT_ACTIVITY)
    if not items:
        return "No recent tool activity found for the latest turn."
    lines = ["\n\033[36m┌── Recent Working Activity ─────────────────────────────────────┐\033[0m"]
    for it in items:
        step = it.get("step", 1)
        tool = it.get("tool", "unknown")
        dur = it.get("duration", 0.0)
        err = it.get("is_error", False)
        badge = "\033[31m[FAILED]\033[0m" if err else "\033[32m[OK]\033[0m"
        args_clean = ", ".join(f"{k}={repr(v)}" for k, v in it.get("args", {}).items() if k not in ("content", "patch"))
        if len(args_clean) > 65:
            args_clean = args_clean[:62] + "..."
        lines.append(f"\033[36m│\033[0m \033[1mStep {step}: {tool}\033[0m ({args_clean}) | {badge} \033[33m{dur:.2f}s\033[0m")
        res = it.get("result", "").strip()
        if res:
            res_line = res.replace("\r", " ").replace("\n", " ")
            if len(res_line) > 95:
                res_line = res_line[:92] + "..."
            lines.append(f"\033[36m│\033[0m   \033[90m↳ Result:\033[0m {res_line}")
    lines.append("\033[36m└───────────────────────────────────────────────────────────────┘\033[0m")
    return "\n".join(lines)

def debug_print(*args, **kwargs):
    if DEBUG:
        print(*args, **kwargs)

def format_speed(metrics, debug=None, clipboard_note=''):
    debug = DEBUG if debug is None else debug
    rate = metrics.get('decode_tokens_per_second')
    speed = f'{rate:.2f} tokens/sec' if rate is not None else 'tokens/sec: N/A'
    if not debug:
        return '[' + speed + ']'
    ttft = metrics.get('ttft_s')
    ttft = f'{ttft:.4f}s' if ttft is not None else 'N/A'
    return f"[Decode: {speed}, TTFT: {ttft}, Total: {metrics.get('total_s',0):.2f}s{clipboard_note}]"
