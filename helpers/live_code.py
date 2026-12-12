"""Optional live coding preview underneath the editable terminal prompt."""
import re
import shutil
import sys
import threading

_lock = threading.RLock()
_session = None
_unavailable = False
_expanded = False
_text = ""
_status = "Idle"
_saved = None
_started = False


def begin(query=None):
    global _text, _status, _saved, _started
    with _lock:
        _text, _status, _saved, _started = "", "Writing code", None, True


def preview(text):
    global _text
    with _lock:
        _text = str(text)[-200_000:]


def progress(stage):
    global _status
    with _lock:
        _status = stage
    if _session is None:
        from helpers import output_mode
        output_mode.show_progress(stage)


def finish(saved_path=None, error=False):
    global _status, _saved
    with _lock:
        _status = "Failed" if error else "Done"
        _saved = str(saved_path) if saved_path else None


def toggle(value=None):
    global _expanded
    with _lock:
        _expanded = not _expanded if value is None else bool(value)
        visible = _expanded
    if _session is not None:
        _session.bottom_toolbar = toolbar if visible else None
    return visible


def clean_text(text):
    # Treat generated text as data, never as terminal escape sequences.
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    return "".join(c for c in text if c in "\n\t" or (ord(c) >= 32 and not 127 <= ord(c) <= 159)).expandtabs(4)


def code_lines(text):
    lines = clean_text(text).splitlines()
    inside = False
    code = []
    saw_fence = False
    for line in lines:
        if line.lstrip().startswith("```"):
            inside = not inside
            saw_fence = True
        elif inside:
            code.append(line)
    return code if saw_fence else lines


def toolbar(width=None, height=None):
    size = shutil.get_terminal_size((90, 30))
    width = max(1, width or size.columns)
    height = max(1, height or size.lines)
    with _lock:
        expanded, text, status, saved = _expanded, _text, _status, _saved
    marker = "v" if expanded else ">"
    header = f"Coding {marker}  {status} | F2: show/hide | /code on or off"
    rows = [header]
    if expanded and height >= 8:
        rows.append("Live preview - unfinished code; checks run after saving")
        lines = code_lines(text)
        count = min(10, max(1, height // 3 - 2))
        first = max(0, len(lines) - count)
        rows.extend(f"{i + 1:4} {line}" for i, line in enumerate(lines[first:], start=first))
        if not lines:
            rows.append("Waiting for code..." if _started else "Start a coding task to see its output here.")
        if saved:
            rows.append("Saved: " + clean_text(saved))
    # wcwidth-aware clipping avoids wrapping the panel over the input line.
    try:
        from wcwidth import wcwidth
    except ImportError:
        wcwidth = lambda char: 1
    clipped = []
    for row in rows:
        out, used = [], 0
        for char in row:
            cells = max(0, wcwidth(char))
            if used + cells > width - 1:
                break
            out.append(char)
            used += cells
        clipped.append("".join(out))
    return [("class:code-panel", "\n".join(clipped))]


def prompt_message(label="You: "):
    from prompt_toolkit.formatted_text import ANSI, to_formatted_text
    with _lock:
        status, started = _status, _started
    fragments = []
    if started and status not in ('Idle', 'Done', 'Failed', 'Cancelled'):
        fragments.append(('class:working', '[Working - ' + clean_text(status) + '...]\n'))
    fragments.extend(to_formatted_text(ANSI(label)))
    return fragments


def create_session(**kwargs):
    from prompt_toolkit import PromptSession
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.styles import Style
    keys = KeyBindings()

    @keys.add("f2")
    def expand(event):
        toggle()
        session.bottom_toolbar = toolbar if _expanded else None
        event.app.invalidate()

    session = PromptSession(
        key_bindings=keys, bottom_toolbar=toolbar if _expanded else None, refresh_interval=0.1,
        reserve_space_for_menu=0,
        style=Style.from_dict({"code-panel": "bg:#20252b #c8e6c9", "working": "bold #ffcc66"}),
        **kwargs,
    )
    return session


def read_input(label="You: "):
    global _session, _unavailable
    if not sys.stdin.isatty() or not sys.stdout.isatty() or _unavailable:
        return input(label)
    if _session is None:
        try:
            _session = create_session()
        except Exception:
            _unavailable = True
            _session = None
            return input(label)
    try:
        from prompt_toolkit.patch_stdout import patch_stdout
        # Background completion messages print above the prompt and preserve input.
        with patch_stdout(raw=True):
            return _session.prompt(lambda: prompt_message(label))
    except (EOFError, KeyboardInterrupt):
        raise
    except Exception:
        # Screen buffer handle detached or prompt_toolkit render error (e.g. NoConsoleScreenBufferError)
        _unavailable = True
        _session = None
        return input(label)


def handle_command(text):
    global _unavailable
    parts = text.lower().split()
    if not parts or parts[0] != "/code":
        return False
    if len(parts) == 1 or parts[1:] == ["toggle"]:
        toggle()
    elif parts[1:] in (["on"], ["off"]):
        toggle(parts[1] == "on")
        if parts[1] == "on":
            _unavailable = False
    else:
        print("Use /code, /code on, or /code off.")
        return True
    if _session is None:
        print("\n" + toolbar()[0][1])
        print("Live redraw needs an interactive terminal and prompt_toolkit.")
    return True


def clear_screen():
    """Clear the viewport without resetting chat, model, task, or preview state."""
    cleared = False
    if _session is not None:
        try:
            output = _session.app.output
            output.erase_screen()
            output.cursor_goto(0, 0)
            output.flush()
            _session.app.renderer.reset()
            cleared = True
        except Exception:
            pass
    if not cleared and sys.stdout.isatty():
        print("\033[2J\033[H", end="", flush=True)
    print("Screen cleared. Conversation kept.")


def handle_clear_command(text):
    if text.strip().lower() not in ('/clear', '/cls', 'clear', 'cls', 'clear screen', 'clear terminal'):
        return False
    clear_screen()
    return True
