import os
import sys
import json
import time
import traceback
import threading
import queue

DEFAULT_TOOL_TIMEOUT = 35.0  # default fallback timeout for interactive tools (seconds)

# Per-tool custom execution timeout limits (seconds). None = unlimited for heavy tasks like movie transcoding/disc ripping.
TOOL_TIMEOUTS = {
    "control_desktop": 35.0,
    "control_browser": 60.0,
    "web_search": 35.0,
    "run_command": 600.0,        # 10 minutes for long commands
    "sandbox_tools": None,       # Cooperative Stop cancels the owned WASM worker.
    "media_menu": 60,
    "music_downloader": 1800.0,  # 30 minutes for batch music downloads
    "rip_media": None,           # Unlimited for long media rips/downloads
    "rip_movie_disc": None,      # Unlimited for movie disc ripping
    "transcode_movie": None,     # Unlimited for heavy video transcoding
    "transcode_tv_show": None,   # Unlimited for heavy video transcoding
    "control_lights": 15.0,      # 15 seconds for smart lights control
}


# List of tools that require sandboxed execution with timeout guards
SANDBOXED_TOOLS = set(TOOL_TIMEOUTS.keys())

# Timed-out workers retain their slot until they actually finish. This prevents
# retries from overlapping an operation whose side effects may still be running.
_ACTIVE_TOOLS = set()
_ACTIVE_LOCK = threading.Lock()

def execute_sandboxed(tool_name: str, tool_func, args: dict, timeout_seconds: float = None) -> str:
    """Bound caller waiting and isolate exceptions; this is not an OS sandbox.

    A deadline cannot terminate a Python thread. Timed-out work runs to completion
    in a daemon worker, and further calls to that tool return ToolBusyError.
    """
    if timeout_seconds is None:
        timeout_seconds = TOOL_TIMEOUTS.get(tool_name, DEFAULT_TOOL_TIMEOUT)

    def error(kind, message, **details):
        return json.dumps({"status": "error", "error_type": kind,
                           "tool_name": tool_name, "message": message,
                           **details}, indent=2)

    with _ACTIVE_LOCK:
        if tool_name in _ACTIVE_TOOLS:
            return error("ToolBusyError", f"Tool '{tool_name}' is still running; do not retry yet.")
        _ACTIVE_TOOLS.add(tool_name)

    results = queue.Queue(maxsize=1)

    from contextvars import copy_context
    from helpers.task_runtime import CURRENT,worker_started,worker_finished
    task=CURRENT.get();context=copy_context();worker_started(task)
    def worker():
        try:
            result = str(context.run(tool_func,args))
        except BaseException as exc:
            result = error(type(exc).__name__, str(exc),
                           traceback_summary=traceback.format_exc().splitlines()[-3:])
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE_TOOLS.discard(tool_name)
            worker_finished(task)
        results.put(result)

    thread = threading.Thread(target=worker, daemon=True, name=f"Tool-{tool_name}")
    try:
        thread.start()
    except BaseException:
        worker_finished(task)
        with _ACTIVE_LOCK:
            _ACTIVE_TOOLS.discard(tool_name)
        raise
    try:
        return results.get(timeout=timeout_seconds)
    except queue.Empty:
        return error("TimeoutError",
                     f"Tool '{tool_name}' exceeded the {timeout_seconds}s wait limit. "
                     "Its worker may still be running; inspect completion before retrying.",
                     execution_may_continue=True)
