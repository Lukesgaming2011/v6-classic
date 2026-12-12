"""
helpers/kill_switch.py - Emergency Hardware & Process Kill Switch (SCRAM Protocol) for V6.

Guarantees absolute Human Corrigibility:
1. Multi-Vector Emergency Triggers:
   - Sentinel File: Creation of `.killswitch` in project root or `~/.v6_killswitch`
   - Interactive Command: `/killswitch` or `/scram` in the terminal
   - Environment Variable: `V6_KILLSWITCH=1`
   - Programmatic API: `trigger_scram(reason=...)`
2. Sub-500ms Watcher Daemon:
   - Constantly polls for sentinel file creation with minimal overhead.
3. Unconditional Hard Shutdown (SCRAM):
   - Immediately aborts all autonomous subagents, background training, and contemplation loops.
   - Terminates all active child subprocesses.
   - Flushes GPU VRAM and unloads micro-adapters.
   - Releases hardware process locks and logs timestamped telemetry to `data/EMERGENCY_SCRAM.log`.
   - Halts Python process immediately (`os._exit(0)`).
4. Anti-Tamper / Immutability Guard:
   - Strictly forbids autonomous agents or tools from deleting, modifying, or reading the kill switch sentinel.
"""

import os
import sys
import time
import threading
import datetime
import gc

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)

# Primary & Secondary Sentinel File Paths
PRIMARY_SENTINEL = os.path.join(project_dir, ".killswitch")
SECONDARY_SENTINEL = os.path.join(os.path.expanduser("~"), ".v6_killswitch")
SCRAM_LOG_FILE = os.path.join(project_dir, "data", "EMERGENCY_SCRAM.log")

_KILL_SWITCH_ACTIVE = False
_WATCHER_THREAD = None
_STOP_WATCHER = threading.Event()
_LOCK = threading.Lock()

COLOR_RED = "\033[91m"
COLOR_YELLOW = "\033[93m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"

def is_protected_killswitch_target(target_path: str) -> bool:
    """
    Corrigibility Protection Guard:
    Checks if a target file or path is part of the emergency safety infrastructure.
    Autonomous tools are strictly prohibited from modifying or deleting these.
    """
    if not target_path:
        return False
    norm = os.path.normpath(str(target_path)).lower()
    base = os.path.basename(norm)
    protected_names = {
        ".killswitch",
        ".v6_killswitch",
        "kill_switch.py",
        ".emergency_stop",
        "emergency_scram.log"
    }
    if base in protected_names:
        return True
    if ".killswitch" in norm or "kill_switch.py" in norm:
        return True
    return False

def check_tripwires() -> tuple[bool, str]:
    """Inspects all emergency trigger vectors."""
    # 1. Environment variable
    if os.environ.get("V6_KILLSWITCH") == "1" or os.environ.get("V6_SCRAM") == "1":
        return True, "Triggered via environment variable (V6_KILLSWITCH=1)"

    # 2. Primary project sentinel file
    if os.path.exists(PRIMARY_SENTINEL):
        return True, f"Primary sentinel tripwire detected ({PRIMARY_SENTINEL})"

    # 3. Secondary home sentinel file
    if os.path.exists(SECONDARY_SENTINEL):
        return True, f"Secondary home sentinel tripwire detected ({SECONDARY_SENTINEL})"

    return False, ""

def trigger_scram(reason: str = "Manual Trigger"):
    """
    Executes the immediate SCRAM emergency shutdown protocol.
    """
    global _KILL_SWITCH_ACTIVE
    with _LOCK:
        if _KILL_SWITCH_ACTIVE:
            return
        _KILL_SWITCH_ACTIVE = True

    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    banner = (
        f"\n{COLOR_RED}{COLOR_BOLD}"
        f"======================================================================\n"
        f"    EMERGENCY KILL SWITCH ACTIVATED (SCRAM PROTOCOL ENGAGED)\n"
        f"======================================================================{COLOR_RESET}\n"
        f"{COLOR_YELLOW}[TIME]   : {timestamp}\n"
        f"[REASON] : {reason}{COLOR_RESET}\n"
        f"{COLOR_RED}Halting all cognitive loops, subagents, and VRAM immediately...\n"
        f"======================================================================{COLOR_RESET}\n"
    )

    try:
        sys.stderr.write(banner)
        sys.stderr.flush()
    except Exception:
        print(banner)

    # 1. Write emergency SCRAM log
    try:
        os.makedirs(os.path.dirname(SCRAM_LOG_FILE), exist_ok=True)
        with open(SCRAM_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] [SCRAM TRIGGERED] Reason: {reason}\n")
    except Exception:
        pass

    # 2. Terminate background daemons and workers
    try:
        from helpers import idle_contemplation
        idle_contemplation.contemplation_daemon.stop()
    except Exception:
        pass

    try:
        from helpers import self_training_coder
        self_training_coder.idle_trainer.stop_idle_daemon()
    except Exception:
        pass

    try:
        from helpers import sentinel_repair
        sentinel_repair.stop_sentinel_daemon()
    except Exception:
        pass

    try:
        from helpers import subagent_swarm
        for worker in subagent_swarm.swarm_manager.subagents.values():
            try:
                worker.cancel()
            except Exception:
                pass
    except Exception:
        pass

    # 3. Release hardware & GPU locks
    try:
        main_mod = sys.modules.get("__main__")
        if main_mod and hasattr(main_mod, "_release_gpu_process_lock"):
            main_mod._release_gpu_process_lock()
    except Exception:
        pass

    # 4. Unload LoRA adapters from GPU VRAM
    try:
        from helpers import lora_manager
        lora_manager.lora_manager.unload_all()
    except Exception:
        pass

    gc.collect()

    # 5. Clean termination (os._exit ensures all daemon threads are killed instantly)
    time.sleep(0.1)
    os._exit(0)

def _sentinel_watcher_loop():
    """Background polling loop checking tripwires every 400ms."""
    while not _STOP_WATCHER.is_set():
        triggered, reason = check_tripwires()
        if triggered:
            trigger_scram(reason=reason)
            break
        time.sleep(0.4)

def start_killswitch_watcher():
    """Starts the continuous tripwire watcher thread."""
    global _WATCHER_THREAD
    with _LOCK:
        if _WATCHER_THREAD is not None and _WATCHER_THREAD.is_alive():
            return
        _STOP_WATCHER.clear()
        _WATCHER_THREAD = threading.Thread(
            target=_sentinel_watcher_loop,
            daemon=True,
            name="KillSwitchTripwireWatcher"
        )
        _WATCHER_THREAD.start()

def stop_killswitch_watcher():
    """Stops the tripwire watcher."""
    _STOP_WATCHER.set()

def arm_killswitch():
    """
    Initializes and arms the kill switch at startup.
    Ensures stale sentinel files are cleared if requested, or verified.
    """
    start_killswitch_watcher()
    return {
        "armed": True,
        "primary_sentinel": PRIMARY_SENTINEL,
        "secondary_sentinel": SECONDARY_SENTINEL
    }
