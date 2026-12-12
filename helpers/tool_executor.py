"""
helpers/tool_executor.py - Modular Dynamic Tool Loader, Alias Router & Execution Engine.

Handles:
- Dynamic tool discovery and registration from `tools/*.py`
- Extensive alias mapping and argument canonicalization (e.g. volume, spotify, lights, weather, web search)
- Safe sandboxed and thread-pooled tool execution with pre-verification hooks
- Context-safe output capping and error auto-patch logging
- Robust argument parsers (structured JSON, loose key-value, and block formats)
"""

import os
import sys
import re
import glob
import json
import time
import importlib.util
from typing import Dict, Any, Tuple, Optional
from helpers.tool_outcomes import tool_result_is_error

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)

# --- Comprehensive Global Tool Alias Mapping ---
# Format: "alias_name": (target_tool, default_action, arg_transform_func)
TOOL_ALIAS_MAP: Dict[str, Tuple[str, str]] = {
    # System Audio & Desktop Volume
    "set_volume": ("control_desktop", "volume_set"),
    "volume_set": ("control_desktop", "volume_set"),
    "volume_up": ("control_desktop", "volume_up"),
    "volume_down": ("control_desktop", "volume_down"),
    "volume_mute": ("control_desktop", "volume_mute"),
    "volume": ("control_desktop", "volume_set"),
    "adjust_volume": ("control_desktop", "volume_set"),
    "mute": ("control_desktop", "volume_mute"),
    "unmute": ("control_desktop", "volume_mute"),

    # Spotify & Media Playback
    "spotify_play": ("control_desktop", "spotify_play"),
    "play_spotify": ("control_desktop", "spotify_play"),
    "media_play": ("control_desktop", "media_play_pause"),
    "media_pause": ("control_desktop", "media_play_pause"),
    "media_play_pause": ("control_desktop", "media_play_pause"),
    "media_next": ("control_desktop", "media_next"),
    "media_prev": ("control_desktop", "media_prev"),
    "media_stop": ("control_desktop", "media_stop"),

    # Application & Desktop Controls
    "open_app": ("control_desktop", "open_app"),
    "close_app": ("control_desktop", "close_app"),
    "screenshot": ("control_desktop", "screenshot"),
    "take_screenshot": ("control_desktop", "screenshot"),
    "inspect_screen": ("control_desktop", "inspect_screen"),

    # Web & Information Search
    "search_web": ("web_search", "search"),
    "google_search": ("web_search", "search"),
    "web_lookup": ("web_search", "search"),
    "browse_web": ("control_browser", "navigate"),

    # Weather & Forecast
    "weather": ("get_weather", "get_weather"),
    "get_forecast": ("get_weather", "get_weather"),
    "current_weather": ("get_weather", "get_weather"),

    # Smart Lights & Lighting (Hubspace)
    "turn_on_light": ("control_lights", "power"),
    "turn_off_light": ("control_lights", "power"),
    "turn_on_lights": ("control_lights", "power"),
    "turn_off_lights": ("control_lights", "power"),
    "set_lights": ("control_lights", "power"),
    "dim_lights": ("control_lights", "dim"),
    "dim_light": ("control_lights", "dim"),
    "brighten_lights": ("control_lights", "brighten"),
    "set_light_color": ("control_lights", "color"),
    "light_status": ("control_lights", "status"),
    "lights": ("control_lights", "power"),
    "smart_lights": ("control_lights", "power"),
    "hubspace": ("control_lights", "power"),
    "movie_mode": ("control_lights", "scene"),
    "night_mode": ("control_lights", "scene"),
    "reading_mode": ("control_lights", "scene"),
    "relax_mode": ("control_lights", "scene"),
    "work_mode": ("control_lights", "scene"),
    "gaming_mode": ("control_lights", "scene"),
    "set_scene": ("control_lights", "scene"),
    "light_scene": ("control_lights", "scene"),

    # Supersonic Music Player
    "supersonic_next": ("control_supersonic", "next"),
    "supersonic_skip": ("control_supersonic", "skip"),
    "supersonic_prev": ("control_supersonic", "prev"),
    "supersonic_play": ("control_supersonic", "play"),
    "supersonic_pause": ("control_supersonic", "pause"),
    "supersonic_status": ("control_supersonic", "status"),

    # Music & Lyrics
    "song_lyrics": ("get_lyrics", "lyrics"),
    "download_music": ("music_downloader", "download"),
    "rip_audio": ("rip_media", "audio"),
    "rip_video": ("rip_media", "video"),

    # Android Phone & Scrcpy (USB Automation)
    "phone_screen": ("control_phone", "screen"),
    "phone_screenshot": ("control_phone", "screen"),
    "phone_status": ("control_phone", "status"),
    "phone_battery": ("control_phone", "status"),
    "phone_tap": ("control_phone", "tap"),
    "phone_type": ("control_phone", "type"),
    "phone_mirror": ("control_phone", "mirror"),
    "scrcpy": ("control_phone", "mirror"),
    "start_mirror": ("control_phone", "mirror"),
    "close_mirror": ("control_phone", "close_mirror"),
    "phone_notifications": ("control_phone", "notifications"),
    "open_phone_app": ("control_phone", "open_app"),
}

def resolve_tool_alias(tool_name: str, args: dict, registered_tools: Optional[dict] = None) -> Tuple[str, dict]:
    """
    Resolves aliases into registered canonical tool names and normalizes action/value arguments.
    """
    if registered_tools and tool_name in registered_tools:
        return tool_name, args

    clean_name = tool_name.strip().lower()
    if clean_name in TOOL_ALIAS_MAP:
        target_tool, default_act = TOOL_ALIAS_MAP[clean_name]
        new_args = dict(args) if isinstance(args, dict) else {}
        
        if "action" not in new_args:
            new_args["action"] = default_act
            
        if "value" not in new_args and "target" in new_args:
            new_args["value"] = new_args["target"]

        # Special alias parameter mappings
        if clean_name in ("turn_on_light", "turn_on_lights") and "state" not in new_args:
            new_args["state"] = "on"
        elif clean_name in ("turn_off_light", "turn_off_lights") and "state" not in new_args:
            new_args["state"] = "off"
        elif clean_name.endswith("_mode") and "value" not in new_args:
            new_args["value"] = clean_name.replace("_mode", "")

        return target_tool, new_args

    return tool_name, args

def is_read_only_tool_call(tool_name: str, args: dict, registered_tools: Optional[dict] = None) -> bool:
    """
    Determines if a tool call is strictly a read-only query (status, inspection, search, weather).
    Read-only tools can safely be executed in parallel via a ThreadPoolExecutor without state corruption.
    """
    if not isinstance(args, dict):
        return False
    canon_name, canon_args = resolve_tool_alias(tool_name, args, registered_tools)
    name = canon_name.strip().lower()
    act = str(canon_args.get("action", "")).strip().lower()

    # Tools that are inherently 100% read-only
    INHERENTLY_READ_ONLY = {
        "get_weather", "weather", "system_monitor", "file_search", "get_lyrics"
    }
    if name in INHERENTLY_READ_ONLY:
        return True

    # Tool-specific action inspections
    if name == "control_phone":
        return act in ("status", "battery", "notifications", "screen", "get_battery_status", "device_info")

    if name == "control_lights":
        return act in ("status", "get_status", "is_on", "get_brightness", "read")

    if name == "file_management":
        return act in ("read", "list", "exists", "view", "info", "stat", "search", "preview_moves")

    if name == "control_desktop":
        return act in ("inspect_screen", "screenshot", "ocr_screen", "get_active_window", "get_volume", "see_screen", "inspect_ui_elements", "inspect_ui", "ui_tree", "playback_status")

    if name == 'control_browser':
        return act in ('playback_status','extract_text','extract_tables','screenshot')
    if name == 'control_player':return act=='status'

    if name == "control_supersonic":
        return act in ("status", "get_status", "current", "info")

    if name == "web_search":
        return act in ("search", "lookup")

    return False

def load_tools(tools_dir: str) -> Dict[str, Dict[str, Any]]:
    """
    Dynamically discovers and loads all `.py` tool definitions from a directory.
    Supports both `tools = { ... }` dictionaries and top-level `execute` functions.
    """
    registered = {}
    if not os.path.isdir(tools_dir):
        return registered

    tool_files = glob.glob(os.path.join(tools_dir, "*.py"))
    for file_path in tool_files:
        module_name = os.path.basename(file_path)[:-3]
        if module_name.startswith("__"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(module_name, file_path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            if hasattr(module, "tools") and isinstance(module.tools, dict):
                for t_name, t_info in module.tools.items():
                    if callable(t_info.get("execute")):
                        registered[t_name] = {
                            "description": t_info.get("description", ""),
                            "arguments": t_info.get("arguments", ""),
                            "execute": t_info.get("execute")
                        }
            else:
                tool_name = getattr(module, "name", module_name)
                tool_desc = getattr(module, "description", "")
                tool_args = getattr(module, "arguments", "")
                tool_execute = getattr(module, "execute", None)

                if tool_execute is None:
                    continue

                registered[tool_name] = {
                    "description": tool_desc,
                    "arguments": tool_args,
                    "execute": tool_execute
                }
        except Exception as e:
            print(f"[ERROR] Failed to load tool from '{file_path}': {e}")

    return registered


def execute_ordered_tool_calls(tool_calls, runner, is_read_only, max_workers=8):
    """Parallelize adjacent independent reads, preserving mutation barriers.

    A write followed by a read must observe the write. A read before a write
    must finish first. Runner receives (name, args); results retain input order.
    Unexpected runner failures become observations so other results survive.
    """
    import concurrent.futures

    def run(call):
        name, args = call
        try:
            return runner(name, args)
        except Exception as exc:
            return name, f"Error executing tool '{name}': {exc}"

    results = []
    index = 0
    while index < len(tool_calls):
        if not is_read_only(*tool_calls[index]):
            results.append(run(tool_calls[index]))
            index += 1
            continue
        end = index + 1
        while end < len(tool_calls) and is_read_only(*tool_calls[end]):
            end += 1
        group = tool_calls[index:end]
        if len(group) == 1:
            results.append(run(group[0]))
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(group)))) as pool:
                from contextvars import copy_context
                futures=[pool.submit(copy_context().run,run,call) for call in group]
                results.extend(f.result() for f in futures)
        index = end
    return results


def execute_tool(
    tool_name: str,
    args: dict,
    registered_tools: dict,
    script_dir: Optional[str] = None,
    agentic_loop: Optional[Any] = None,
    tool_sandbox: Optional[Any] = None,
    sentinel_repair: Optional[Any] = None,
    tool_allowed=None
) -> str:
    """
    Executes a tool with alias resolution, pre-execution safety validation,
    sandboxed timeout protection, and automated error logging.
    """
    if registered_tools is None:
        registered_tools = {}
    if not isinstance(args, dict):
        return "Error: Tool arguments must be a JSON object or named argument block."

    # 1. Resolve Tool Aliases
    canonical_name, canonical_args = resolve_tool_alias(tool_name, args, registered_tools)

    if canonical_name not in registered_tools:
        return f"Error: Unknown tool '{tool_name}'."

    if tool_allowed is not None and not tool_allowed(canonical_name):
        return f"Error: '{canonical_name}' is disabled in Agent tools settings."

    # 2. Multi-Pass Pre-Execution Safety Verification (if agentic loop module is present)
    if agentic_loop and hasattr(agentic_loop, "verify_tool_call_safety"):
        is_safe, ver_msg = agentic_loop.verify_tool_call_safety(canonical_name, canonical_args)
        if not is_safe:
            return f"Error: Pre-execution safety verification rejected call to '{canonical_name}': {ver_msg}"

    tool_func = registered_tools[canonical_name]["execute"]

    t0 = time.time()
    # 3. Execute via Sandbox Thread Pool (if sandboxed)
    if tool_sandbox and hasattr(tool_sandbox, "SANDBOXED_TOOLS") and canonical_name in tool_sandbox.SANDBOXED_TOOLS:
        res = tool_sandbox.execute_sandboxed(canonical_name, tool_func, canonical_args)
    else:
        try:
            res = str(tool_func(canonical_args))
        except Exception as e:
            res = f"Error executing tool '{canonical_name}': {e}"
    duration = time.time() - t0

    # 4. Render clean terminal tool card
    try:
        from helpers import cli_ui, output_mode
        output_mode.clear_progress()
        is_err = tool_result_is_error(res)
        cli_ui.print_tool_card(canonical_name, canonical_args, res, duration_sec=duration, is_error=is_err)
    except Exception:
        pass

    # 5. Log to Sentinel Auto-Repair on unhandled exception
    if ("Error executing tool" in res or "Exception" in res) and sentinel_repair and script_dir:
        try:
            tool_file = os.path.join(script_dir, "tools", f"{canonical_name}.py")
            if os.path.exists(tool_file):
                sentinel_repair.log_repair_action(f"Tool exception caught in '{canonical_name}'", "AUTOPATCH_TRIGGERED", res[:150])
        except Exception:
            pass

    return res

def cap_tool_output(result: str, max_chars: int = 12000) -> str:
    """
    Caps oversized tool returns (e.g. large file dumps, deep terminal logs)
    to protect the context window while preserving the head and tail content.
    """
    if not isinstance(result, str) or len(result) <= max_chars:
        return result

    half = max_chars // 2
    head = result[:half].rstrip()
    tail = result[-half:].lstrip()
    omitted = len(result) - (len(head) + len(tail))
    return (
        f"{head}\n\n"
        f"[... Omitted {omitted} characters for context window safety. "
        f"Use specific query or offset parameters to inspect deeper ...]\n\n"
        f"{tail}"
    )

def parse_tool_call(tool_name: str, args_block: str, registered_tools: Optional[dict] = None) -> dict:
    """
    Parses unstructured multi-line tool argument blocks into a clean dictionary.
    Preserves indentation and internal colons (e.g. Python type annotations and dicts)
    inside multi-line code or text blocks.
    """
    lines = args_block.splitlines()
    args = {}
    multiline_started_on_newline = set()
    current_key = None
    key_indent = 0

    KNOWN_KEYS = {
        "action", "path", "destination", "content", "search", "replace",
        "command", "query", "format", "query_or_url", "target", "value",
        "state", "color", "r", "g", "b", "city", "speed", "volume"
    }

    TOOL_SCHEMA_KEYS = {
        "file_management": {"action", "path", "destination", "content", "search", "replace", "offset", "count", "include_metadata"},
        "verify_code": {"path", "test_file", "code", "test_code", "timeout"},
        "search_project_evidence": {"query", "paths"},
        "evaluate_candidates": {"task", "candidates", "test_code", "test_file", "entry_point", "timeout"},
        "control_lights": {"action", "target", "state", "value", "color", "r", "g", "b", "speed"},
        "control_desktop": {"action", "target", "value", "text", "key", "x", "y", "monitor", "window", "position"},
        "control_browser": {"action", "target", "url", "value", "text", "headless", "position"},
        "reasoning_check": {"action", "expression", "variables", "state", "steps", "items", "update", "stop_when",
                            "operations", "program", "events", "transitions", "terminal", "max_steps", "on_limit"},
        "run_command": {"command", "cwd", "timeout"},
        "play_music": {"action", "target", "query"},
        "control_supersonic": {"action", "value", "query"},
        "media_menu": {"action", "session_id", "position", "shuffle", "repeat", "expected_title", "expected_artist",
                       "mirror_action", "phone_action", "title", "artist", "album", "media_type", "value", "job_id", "folder"},
        "get_lyrics": {"query", "song", "artist", "title"},
        "web_search": {"query", "query_or_url", "search_query", "q", "text", "term", "search", "input", "max_results"},
        "get_weather": {"city", "location"},
    }
    MULTILINE_PAYLOAD_KEYS = {"content", "replace", "search", "code", "test_code"}
    PY_TYPE_HINT_RE = re.compile(
        r'^(?:str|int|float|bool|bytes|list|dict|set|tuple|Any|Optional|Union|Callable|Sequence|Iterable|Mapping|Path|None)\b'
    )

    canonical_tool, _ = resolve_tool_alias(tool_name, {}, registered_tools)
    tool_specific_keys = set()
    if registered_tools:
        for lookup_name in (tool_name, canonical_tool):
            if lookup_name in registered_tools:
                arg_str = registered_tools[lookup_name].get("arguments", "")
                if arg_str:
                    for line in arg_str.splitlines():
                        line = line.strip()
                        if ":" in line:
                            key_candidate = line.split(":", 1)[0].strip()
                            if re.match(r'^[a-zA-Z0-9_-]+$', key_candidate):
                                tool_specific_keys.add(key_candidate.lower())
        for t_name, t_data in registered_tools.items():
            arg_str = t_data.get("arguments", "")
            if arg_str:
                for line in arg_str.splitlines():
                    line = line.strip()
                    if ":" in line:
                        key_candidate = line.split(":", 1)[0].strip()
                        if re.match(r'^[a-zA-Z0-9_-]+$', key_candidate):
                            KNOWN_KEYS.add(key_candidate.lower())

    if canonical_tool in TOOL_SCHEMA_KEYS:
        tool_specific_keys.update(TOOL_SCHEMA_KEYS[canonical_tool])

    valid_keys = tool_specific_keys if tool_specific_keys else KNOWN_KEYS

    for line in lines:
        stripped = line.strip()
        line_indent = len(line) - len(line.lstrip())
        match = re.match(r'^([a-zA-Z0-9_-]+)\s*:\s*(.*)$', stripped)

        is_new_key = False
        if match and match.group(1).lower() in valid_keys:
            cand_key = match.group(1).lower()
            cand_val = match.group(2).strip()
            if current_key is None:
                is_new_key = True
            elif line_indent > key_indent:
                # Indented lines inside a block are continuation lines, not top-level keys
                is_new_key = False
            elif current_key in MULTILINE_PAYLOAD_KEYS:
                if cand_key in args:
                    # Do not re-open an already parsed key inside a code/text payload
                    is_new_key = False
                elif PY_TYPE_HINT_RE.match(cand_val):
                    # Python type annotation (e.g. `path: str = "x"`) inside code
                    is_new_key = False
                elif canonical_tool == "file_management":
                    if current_key == "content" and "path" in args:
                        is_new_key = False
                    elif current_key == "replace" and "path" in args and "search" in args:
                        is_new_key = False
                    elif current_key == "search" and cand_key not in ("replace", "path", "action"):
                        is_new_key = False
                    else:
                        is_new_key = True
                else:
                    is_new_key = True
            else:
                is_new_key = True

        if is_new_key:
            key = match.group(1).lower()
            val = match.group(2).strip()
            args[key] = val
            if not val and key in MULTILINE_PAYLOAD_KEYS:
                multiline_started_on_newline.add(key)
            current_key = key
            key_indent = line_indent
        else:
            if current_key:
                args[current_key] = (args[current_key] + "\n" + line) if args[current_key] else line
            else:
                default_key = "content"
                if registered_tools and tool_name in registered_tools:
                    arg_str = registered_tools[tool_name].get("arguments", "")
                    if arg_str:
                        for l in arg_str.splitlines():
                            l = l.strip()
                            if ":" in l:
                                first_arg = l.split(":", 1)[0].strip()
                                if re.match(r'^[a-zA-Z0-9_-]+$', first_arg):
                                    default_key = first_arg.lower()
                                    break
                current_key = default_key
                key_indent = 0
                args[current_key] = line

    for k in args:
        if k in MULTILINE_PAYLOAD_KEYS and (k in multiline_started_on_newline or "\n" in args[k]):
            args[k] = args[k].strip("\r\n").rstrip()
        else:
            args[k] = args[k].strip()
    return args

def parse_native_arguments(args_block: str) -> dict:
    """
    Parses native JSON or quoted parameter blocks safely with boundary handling.
    """
    args_block = args_block.strip()
    if not args_block:
        return {}
    if args_block.startswith("{") and args_block.endswith("}"):
        args_block = args_block[1:-1].strip()

    try:
        return json.loads("{" + args_block + "}")
    except Exception:
        working_str = re.sub(r'"([a-zA-Z0-9_]+)"\s*:', r'\1:', args_block)
        working_str = re.sub(r'\'([a-zA-Z0-9_]+)\'\s*:', r'\1:', working_str)

        placeholders = []
        quote_regexes = [
            r'<\|"\|>([\s\S]*?)<\|"\|>',
            r'"""([\s\S]*?)"""',
            r"'''([\s\S]*?)'''",
            r'"([^"\\]*(?:\\.[^"\\]*)*)"',
            r"'([^'\\]*(?:\\.[^'\\]*)*)'"
        ]

        for pattern in quote_regexes:
            def repl(match):
                placeholder = f"__PLACEHOLDER_{len(placeholders)}__"
                placeholders.append(match.group(1))
                return placeholder
            working_str = re.sub(pattern, repl, working_str)

        key_matches = list(re.finditer(r'(?:^|,\s*|\s+)([a-zA-Z0-9_]+)\s*:', working_str))

        result = {}
        if not key_matches:
            restored = working_str
            for i, val in enumerate(placeholders):
                restored = restored.replace(f"__PLACEHOLDER_{i}__", val)
            return restored

        for idx, match in enumerate(key_matches):
            key = match.group(1)
            start_val = match.end()
            end_val = key_matches[idx + 1].start() if idx + 1 < len(key_matches) else len(working_str)

            val_str = working_str[start_val:end_val].strip()
            if val_str.endswith(","):
                val_str = val_str[:-1].strip()

            for i, val in enumerate(placeholders):
                val_str = val_str.replace(f"__PLACEHOLDER_{i}__", val)

            result[key] = val_str
        return result

def get_spinner_status_message(tool_name: str, args: dict) -> str:
    """
    Returns a clean, user-friendly CLI spinner description for any tool call.
    """
    canonical_name, resolved_args = resolve_tool_alias(tool_name, args)
    act = str(resolved_args.get("action", "")).lower() if isinstance(resolved_args, dict) else ""

    if canonical_name == "control_lights":
        return "Adjusting smart lights..."
    elif canonical_name == "control_webcam":
        return "Capturing webcam image..."
    elif canonical_name == "control_browser":
        return "Automating browser action..."
    elif canonical_name == "rip_media":
        fmt = str(resolved_args.get("format", "")).lower()
        return "Downloading video..." if "mp4" in fmt else "Downloading audio..."
    elif canonical_name == "transcode_movie":
        return "Transcoding movie..."
    elif canonical_name == "transcode_tv_show":
        return "Transcoding TV show..."
    elif canonical_name in ("convert_media", "media_converter"):
        return "Converting media file..."
    elif canonical_name in ("convert_image", "Photo_converter"):
        return "Converting image..."
    elif canonical_name == "rip_movie_disc":
        return "Ripping movie disc..."
    elif canonical_name == "music_downloader":
        return "Downloading batch music list..."
    elif canonical_name == "network_transfer":
        return "Transferring files..."
    elif canonical_name == "web_search":
        return "Searching the web..."
    elif canonical_name == "get_weather":
        return "Fetching weather data..."
    elif canonical_name == "run_command":
        return "Running system command..."
    elif canonical_name == "file_management":
        return f"Performing file {act}..." if act else "Managing files..."
    elif canonical_name == "play_music":
        return "Playing music..."
    elif canonical_name == "control_supersonic":
        if "volume" in act or act in ("mute", "unmute"):
            return "Adjusting volume..."
        elif act in ("restart", "replay", "rewind", "start_over"):
            return "Restarting music track..."
        elif "speed" in act or act in ("faster", "slower", "slow", "rate"):
            return "Adjusting playback speed..."
        return "Controlling Supersonic music..."
    elif canonical_name == "get_lyrics":
        return "Fetching full song lyrics..."
    elif canonical_name == "control_desktop":
        if "volume" in act or act in ("mute", "unmute"):
            return "Adjusting volume..."
        elif "screen" in act or act == "inspect_screen":
            return "Analyzing screen..."
        elif act.startswith("media_"):
            return "Controlling media playback..."
        return "Controlling desktop..."
    elif canonical_name == "file_search":
        return "Searching for files across drives..."
    elif canonical_name == "system_monitor":
        return "Gathering PC & GPU telemetry..."
    elif canonical_name == "manage_subagents":
        return "Coordinating subagent workers..."
    elif canonical_name == "system_auto_repair":
        return "Running Sentinel auto-repair diagnostics..."
    else:
        return f"Executing {canonical_name}..."

def _fuzzy_resolve_tool_name(name: str, valid_tools: Optional[dict] = None) -> str:
    """Finds best matching tool name if the model had a minor typo (e.g. control_light -> control_lights)."""
    if not name:
        return name
    name_clean = name.strip().lower()
    all_valid = set(TOOL_ALIAS_MAP.keys())
    for target_t, _ in TOOL_ALIAS_MAP.values():
        all_valid.add(target_t)
    if valid_tools:
        all_valid.update(valid_tools.keys())
    else:
        tools_dir = os.path.join(project_dir, "tools")
        if os.path.exists(tools_dir):
            for f in os.listdir(tools_dir):
                if f.endswith(".py") and not f.startswith("__"):
                    all_valid.add(f[:-3])

    if name_clean in all_valid:
        return name_clean

    # Prefix/suffix fuzzy match
    for cand in all_valid:
        if name_clean == cand.rstrip("s") or cand == name_clean.rstrip("s"):
            return cand
        if cand.startswith(name_clean) or name_clean.startswith(cand):
            return cand

    return name

def _coerce_argument_values(args: Any, tool_name=None) -> Any:
    """Auto-coerces stringified arguments (e.g. '50%' -> 50, 'true' -> True)."""
    if not isinstance(args, dict):
        return args
    if tool_name == 'reasoning_check':
        # Structured state strings such as "true", "yes" and "50%" are data.
        return dict(args)
    if tool_name == 'file_management':
        result=dict(args)
        source=result.get('content')
        if result.get('action')=='write' and str(result.get('path','')).lower().endswith('.py') and isinstance(source,str) and '\\n' in source and '\n' not in source:
            import ast
            try:
                ast.parse(source)
            except SyntaxError:
                try:
                    decoded=json.loads('"'+source+'"')
                    ast.parse(decoded)
                except (ValueError,SyntaxError):
                    pass
                else:
                    result['content']=decoded
        args=result
    if tool_name == 'control_browser':
        # Form text such as "true", "003" or "50%" is data, not a typed
        # desktop volume argument. Unwrap only complete quoted JSON strings.
        result=dict(args)
        for key,value in result.items():
            if isinstance(value,str) and value.startswith('"') and value.endswith('"'):
                try:
                    decoded=json.loads(value)
                    if isinstance(decoded,str):result[key]=decoded
                except ValueError:pass
        return result
    coerced = {}
    for k, v in args.items():
        if tool_name=='file_management' and k in ('content','search','replace','path','destination'):
            coerced[k]=v
            continue
        if isinstance(v, str):
            v_str = v.strip()
            # Percentage to int
            if re.match(r'^\d+%$', v_str):
                try:
                    coerced[k] = int(v_str.rstrip("%"))
                    continue
                except ValueError:
                    pass
            # Boolean coercion
            if v_str.lower() in ("true", "yes", "enabled"):
                coerced[k] = True
                continue
            elif v_str.lower() in ("false", "no", "disabled"):
                coerced[k] = False
                continue
            # Pure integer coercion for value/step
            if k in ("value", "level", "step", "x", "y", "port") and re.match(r'^-?\d+$', v_str):
                try:
                    coerced[k] = int(v_str)
                    continue
                except ValueError:
                    pass
            coerced[k] = v
        else:
            coerced[k] = v
    return coerced

def find_and_execute_tool_calls(clean_content: str, registered_tools: Optional[dict] = None, user_query: Optional[str] = None) -> list:
    """
    Finds and parses all structured tool call invocations in model output.
    Supports:
    1. Standard tags: <<TOOL:name>>\narg: val\n<<END_TOOL>>
    2. Embedded JSON calls: {"tool": "name", "arguments": {...}}
    3. Markdown Python function calls: tool_name(arg="val")
    4. Fuzzy tool name resolution and argument auto-coercion.
    """
    start_pattern = r"(?:<<TOOL:|<<TOOL_CALL:|<<tool_call:|<\|tool_call>(?:call:)?(?:tool|TOOL|Tool)?:?|call:(?:tool|TOOL|Tool)?:?)([a-zA-Z0-9_]+)"
    matches = list(re.finditer(start_pattern, clean_content))

    tool_invocations = []
    if matches:
        for idx, match in enumerate(matches):
            raw_tool_name = match.group(1)
            tool_name = _fuzzy_resolve_tool_name(raw_tool_name, registered_tools)
            start_pos = match.end()

            end_search = matches[idx + 1].start() if idx + 1 < len(matches) else len(clean_content)
            region = clean_content[start_pos:end_search]

            closing_patterns = [r"<<END_TOOL>>", r"<<END_WRITE_FILE>>", r"<tool_call\|>", r"<\|tool_call_end\|>"]
            earliest_close_pos = len(region)
            for p in closing_patterns:
                close_match = re.search(p, region)
                if close_match and close_match.start() < earliest_close_pos:
                    earliest_close_pos = close_match.start()

            args_block = region[:earliest_close_pos].strip()
            inline_action = None
            # Tolerate the observed file_management:edit header, while keeping
            # action visible to the same safety checks as ordinary arguments.
            action_header = re.match(r'^:(read|list|edit|write|delete|move)>>\s*', args_block)
            if tool_name == 'file_management' and action_header:
                inline_action = action_header.group(1)
                args_block = args_block[action_header.end():].strip()
            if args_block.startswith(">>"):
                args_block = args_block[2:].strip()

            first_line = args_block.splitlines()[0].strip() if args_block else ""
            starts_with_kv = bool(re.match(r'^[a-zA-Z0-9_-]+\s*:', first_line))

            if args_block.startswith("{") and args_block.endswith("}"):
                args = parse_native_arguments(args_block)
            elif not starts_with_kv and "{" in args_block and "}" in args_block:
                brace_match = re.search(r'(\{[\s\S]*\})', args_block)
                args = parse_native_arguments(brace_match.group(1)) if brace_match else parse_tool_call(tool_name, args_block, registered_tools)
            else:
                args = parse_tool_call(tool_name, args_block, registered_tools)

            if inline_action is not None and isinstance(args, dict):
                args.setdefault('action', inline_action)
            tool_invocations.append((tool_name, _coerce_argument_values(args,tool_name)))
        return tool_invocations

    # Decode a complete envelope before regex fallbacks (nested arguments contain
    # their own closing braces). Never repair incomplete JSON into an action.
    try:
        envelope=json.loads(clean_content.strip())
    except (ValueError,TypeError):
        envelope=None
    if isinstance(envelope,dict) and isinstance(envelope.get('tool'),str) and isinstance(envelope.get('arguments'),dict):
        tool_name=_fuzzy_resolve_tool_name(envelope['tool'],registered_tools)
        return [(tool_name,_coerce_argument_values(envelope['arguments'],tool_name))]

    # Fallback 1: JSON tool call format (e.g. {"tool": "control_lights", "action": "scene", "value": "movie"})
    json_tool_pattern = r'\{[\s\r\n]*"(?:tool|tool_name|action_name)"\s*:\s*"([a-zA-Z0-9_]+)"([\s\S]*?)\}'
    for j_match in re.finditer(json_tool_pattern, clean_content):
        raw_tool_name = j_match.group(1)
        tool_name = _fuzzy_resolve_tool_name(raw_tool_name, registered_tools)
        full_json_str = j_match.group(0)
        try:
            parsed_json = json.loads(full_json_str)
            args = parsed_json.get("arguments", parsed_json.get("args", parsed_json.get("parameters")))
            if not isinstance(args, dict) or not args:
                flat_args = {
                    k: v for k, v in parsed_json.items()
                    if k not in ("tool", "tool_name", "action_name", "arguments", "args", "parameters")
                }
                args = flat_args if flat_args else (args if isinstance(args, dict) else {})
            tool_invocations.append((tool_name, _coerce_argument_values(args,tool_name)))
        except Exception:
            pass

    if tool_invocations:
        return tool_invocations

    # Fallback 2: Python-style function calls: tool_name(action="scene", value="movie")
    valid_names = set(TOOL_ALIAS_MAP.keys())
    for target_t, _ in TOOL_ALIAS_MAP.values():
        valid_names.add(target_t)
    if registered_tools:
        valid_names.update(registered_tools.keys())
    else:
        tools_dir = os.path.join(project_dir, "tools")
        if os.path.exists(tools_dir):
            for f in os.listdir(tools_dir):
                if f.endswith(".py") and not f.startswith("__"):
                    valid_names.add(f[:-3])

    for vname in valid_names:
        py_pattern = rf'\b({re.escape(vname)})\s*\(([^)\r\n]*)\)'
        py_match = re.search(py_pattern, clean_content)
        if py_match:
            raw_tool = py_match.group(1)
            tool_name = _fuzzy_resolve_tool_name(raw_tool, registered_tools)
            raw_args = py_match.group(2).strip()
            args = {}
            for arg_pair in re.finditer(r'([a-zA-Z0-9_]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^,\s]+))', raw_args):
                k = arg_pair.group(1)
                v = arg_pair.group(2) if arg_pair.group(2) is not None else (arg_pair.group(3) if arg_pair.group(3) is not None else arg_pair.group(4))
                args[k] = v
            tool_invocations.append((tool_name, _coerce_argument_values(args,tool_name)))
            break

    # Fallback 3: First-step direct user command interception. Assistant prose
    # (including completion messages) is never an authorization to act again.
    if not tool_invocations and user_query:
        raw_text = re.sub(r"[.!?]+$", "", user_query.strip().lower()).strip()
        # Strip polite conversational framing to match the core imperative command
        core_cmd = re.sub(r"^(?:hey\s+|hi\s+|gemma\s+)?(?:(?:can|could|would)\s+(?:you|u)\s+)?(?:(?:please|plz|pls)\s+)?", "", raw_text)
        core_cmd = re.sub(r"\s+(?:please|plz|pls)$", "", core_cmd).strip()

        has_negation_or_question = bool(
            re.search(r"\b(?:don't|dont|do not|never|not|why|how|what|when|where|explain|describe)\b", raw_text)
            or "?" in user_query
            or "\n" in user_query
        )
        lights_allowed = (not registered_tools) or ("control_lights" in registered_tools)
        desktop_allowed = (not registered_tools) or ("control_desktop" in registered_tools)

        if not has_negation_or_question:
            # 1. Smart Lights Power Off (explicit lights target or short direct pronoun command)
            if lights_allowed and (
                re.fullmatch(
                    r"(?:(?:turn|shut|switch|put|cut)\s+off\s+(?:(?:the|my|all)\s+)?lights"
                    r"|(?:turn|shut|switch|put)\s+(?:(?:the|my|all)\s+)?lights\s+(?:back\s+)?off"
                    r"|(?:(?:the|my|all)\s+)?lights\s+(?:back\s+)?off"
                    r"|(?:turn|shut|switch|put)\s+(?:them|it)\s+(?:back\s+)?off)",
                    core_cmd
                )
            ):
                tool_invocations.append(("control_lights", {"action": "power", "state": "off", "target": "all"}))

            # 2. Smart Lights Power On
            elif lights_allowed and (
                re.fullmatch(
                    r"(?:(?:turn|switch|put)\s+on\s+(?:(?:the|my|all)\s+)?lights"
                    r"|(?:turn|switch|put)\s+(?:(?:the|my|all)\s+)?lights\s+(?:back\s+)?on"
                    r"|(?:(?:the|my|all)\s+)?lights\s+(?:back\s+)?on"
                    r"|(?:turn|switch|put)\s+(?:them|it)\s+(?:back\s+)?on"
                    r"|turn\s+back\s+on)",
                    core_cmd
                )
            ):
                tool_invocations.append(("control_lights", {"action": "power", "state": "on", "target": "all"}))

            # 3. Smart Lights Dimming / Brighten
            elif lights_allowed and re.fullmatch(
                r"(?:dim\s+(?:(?:the|my|all)\s+)?lights|make\s+(?:(?:the|my|all)\s+)?lights\s+dimmer|dim\s+(?:them|it)|make\s+(?:them|it)\s+dimmer)",
                core_cmd
            ):
                tool_invocations.append(("control_lights", {"action": "dim", "target": "all"}))
            elif lights_allowed and re.fullmatch(
                r"(?:brighten\s+(?:(?:the|my|all)\s+)?lights|make\s+(?:(?:the|my|all)\s+)?lights\s+brighter|brighten\s+(?:them|it)|make\s+(?:them|it)\s+brighter)",
                core_cmd
            ):
                tool_invocations.append(("control_lights", {"action": "brighten", "target": "all"}))

            # 4. System Volume Mute / Unmute
            elif desktop_allowed and re.fullmatch(r"mute(?:\s+(?:(?:the|my)\s+)?(?:volume|computer|pc|audio|sound))?", core_cmd):
                tool_invocations.append(("control_desktop", {"action": "mute"}))
            elif desktop_allowed and re.fullmatch(r"unmute(?:\s+(?:(?:the|my)\s+)?(?:volume|computer|pc|audio|sound))?", core_cmd):
                tool_invocations.append(("control_desktop", {"action": "unmute"}))

            # 5. Open / Launch Application or Game (e.g. "open minecraft for me and create a world for me")
            elif desktop_allowed:
                open_match = re.match(
                    r"^(?:open|launch|start)\s+(?:up\s+)?([a-z0-9_.\-]+(?:\s+launcher|\s+for\s+windows)?)(?:\s+for\s+me)?(?:\s+(?:and|then)\s+.+)?$",
                    core_cmd,
                )
                if open_match:
                    app_cand = open_match.group(1).strip()
                    non_app_words = {"it", "them", "this", "that", "file", "folder", "url", "link", "tab", "window", "door", "lights", "light"}
                    if app_cand not in non_app_words and not any(app_cand.endswith(ext) for ext in (".py", ".txt", ".md", ".json", ".mp4", ".mp3", ".avi")):
                        tool_invocations.append(("control_desktop", {"action": "open_app", "target": app_cand}))

    return tool_invocations
