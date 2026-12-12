import os
import sys
import time
import threading
import importlib

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
tools_dir = os.path.join(project_dir, "tools")

_LOCK = threading.RLock()
_WATCHED_FILES = {}
_RELOAD_CALLBACK = None
_RUNNING = False

def _get_tracked_files():
    files = {}
    # Track main script, helpers, and tools directly without walking runtime/logs/models/data trees
    for folder in (project_dir, script_dir, tools_dir):
        if not os.path.exists(folder):
            continue
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_file() and entry.name.endswith(".py"):
                        try:
                            files[entry.path] = entry.stat().st_mtime
                        except Exception:
                            pass
        except Exception:
            pass
    return files

def _reload_modified_file(file_path):
    rel_path = os.path.relpath(file_path, project_dir)
    fname = os.path.basename(file_path)

    # Sentinel AST Syntax Guard: verify file syntax before hot-reloading
    try:
        import ast
        with open(file_path, "r", encoding="utf-8-sig", errors="ignore") as sf:
            ast.parse(sf.read(), filename=file_path)
    except SyntaxError as se:
        print(f"\n\033[91m[Sentinel Protection Intercept: Hot-reload BLOCKED for {rel_path}:{se.lineno} - SyntaxError: {se.msg}]\033[0m")
        try:
            from helpers import sentinel_repair
            sentinel_repair.log_repair_action(f"Blocked hot-reload of corrupted file {rel_path}", "BLOCKED", f"Line {se.lineno}: {se.msg}")
        except Exception:
            pass
        return

    # Check if main script was modified
    if fname in ("Gemma 4 multimodel.py", "Gemma_4_multimodel.py"):
        print(f"\n\033[93m[Updating Gemma V6 Engine: {fname}... Hot-restarting process]\033[0m")
        try:
            main_mod = sys.modules.get("__main__")
            active_llm = getattr(main_mod, "llm", None) if main_mod else None
            if active_llm is not None and hasattr(active_llm, "close"):
                active_llm.close()
        except Exception:
            pass
        time.sleep(0.5)
        os.execv(sys.executable, [sys.executable] + sys.argv)
        return

    # Check if tool module was modified
    if file_path.startswith(tools_dir):
        mod_name = os.path.splitext(fname)[0]
        full_mod = f"tools.{mod_name}"
        try:
            print(f"\n\033[93m[Updating Tool: {mod_name}.py... Reloaded live]\033[0m")
            if full_mod in sys.modules:
                importlib.reload(sys.modules[full_mod])
            # Re-run load_tools in main module to refresh registered_tools dictionary
            main_mod = sys.modules.get("__main__")
            if main_mod and hasattr(main_mod, "load_tools"):
                main_mod.load_tools()
        except Exception as e:
            print(f"\n\033[91m[Update Error in {mod_name}.py]: {e}\033[0m")
        return


    # Check if helper module was modified
    if file_path.startswith(script_dir):
        mod_name = os.path.splitext(fname)[0]
        full_mod = f"helpers.{mod_name}"
        if full_mod in sys.modules and mod_name != "live_reloader":
            try:
                print(f"\n\033[93m[Updating Helper: {mod_name}.py... Reloaded live]\033[0m")
                importlib.reload(sys.modules[full_mod])
            except Exception as e:
                print(f"\n\033[91m[Update Error in {mod_name}.py]: {e}\033[0m")
        return

def _watcher_loop():
    global _WATCHED_FILES, _RUNNING
    _WATCHED_FILES = _get_tracked_files()

    while _RUNNING:
        time.sleep(4.0)
        current_files = _get_tracked_files()

        for fpath, mtime in current_files.items():
            old_mtime = _WATCHED_FILES.get(fpath)
            if old_mtime is not None and mtime > old_mtime + 0.1:
                _WATCHED_FILES[fpath] = mtime
                _reload_modified_file(fpath)
            elif old_mtime is None:
                _WATCHED_FILES[fpath] = mtime

def start_live_reloader():
    global _RUNNING
    if _RUNNING:
        return
    _RUNNING = True
    t = threading.Thread(target=_watcher_loop, daemon=True, name="LiveReloaderThread")
    t.start()

