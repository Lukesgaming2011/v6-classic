import ctypes
import sys
from helpers import output_mode
import threading
import time
try:
    kernel32 = ctypes.windll.kernel32
    kernel32.SetConsoleOutputCP(65001)
    kernel32.SetConsoleCP(65001)
except Exception:
    pass
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

# --- Early ANSI Color Styling Constants ---
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"

import builtins
_orig_print = builtins.print

def safe_print(*args, **kwargs):
    """Unicode-safe print wrapper preventing charmap/cp1252 encode crashes on Windows terminals."""
    sep = kwargs.get("sep", " ")
    end = kwargs.get("end", "\n")
    msg = sep.join(str(a) for a in args) + end
    try:
        if hasattr(sys.stdout, "buffer") and sys.stdout.buffer:
            sys.stdout.buffer.write(msg.encode("utf-8", errors="replace"))
            if kwargs.get("flush", False):
                sys.stdout.buffer.flush()
            return
    except Exception:
        pass
    try:
        _orig_print(*args, **kwargs)
    except (UnicodeEncodeError, OSError):
        enc = getattr(sys.stdout, "encoding", "utf-8") or "utf-8"
        try:
            sanitized = msg.encode(enc, errors="replace").decode(enc, errors="replace")
            sys.stdout.write(sanitized)
            if kwargs.get("flush", False):
                sys.stdout.flush()
        except Exception:
            pass

builtins.print = safe_print

def copy_to_clipboard(text: str) -> bool:
    """Copies text directly to the 64-bit Windows Clipboard via native Win32 API."""
    if not text:
        return False
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        k32.GlobalAlloc.restype = wintypes.HGLOBAL
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

        if not user32.OpenClipboard(None):
            return False
        try:
            user32.EmptyClipboard()
            encoded = (str(text) + '\0').encode('utf-16-le')
            h_mem = k32.GlobalAlloc(0x0042, len(encoded))  # GMEM_MOVEABLE | GMEM_ZEROINIT
            if not h_mem:
                return False
            ptr = k32.GlobalLock(h_mem)
            if not ptr:
                return False
            ctypes.memmove(ptr, encoded, len(encoded))
            k32.GlobalUnlock(h_mem)
            user32.SetClipboardData(13, h_mem)  # CF_UNICODETEXT = 13
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return False

# --- Immediate Cold Boot Loading Screen & Live Startup Spinner ---
_boot_done_event = threading.Event()
_boot_status_text = ["Loading high-speed neural runtime & subsystems..."]
_boot_progress = [15]
_boot_spinner_thread = None

def _start_cold_boot_screen():
    global _boot_spinner_thread
    try:
        kernel32 = ctypes.windll.kernel32
        
        # 1. Enable Virtual Terminal Processing for stdout (-11)
        kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
        
        # 2. Enable QuickEdit Mode on stdin (-10) so user can easily click, highlight, select, and copy text
        h_in = kernel32.GetStdHandle(-10)
        in_mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(h_in, ctypes.byref(in_mode)):
            new_in_mode = in_mode.value | 0x0040 | 0x0080  # ENABLE_QUICK_EDIT_MODE (0x0040) & ENABLE_EXTENDED_FLAGS (0x0080)
            kernel32.SetConsoleMode(h_in, new_in_mode)

        # 3. Disable Windows 11 Power Throttling / EcoQoS (Efficiency Mode)
        # Prevents Windows from throttling the process or background model loading when unfocused
        class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [
                ("Version", ctypes.c_ulong),
                ("ControlMask", ctypes.c_ulong),
                ("StateMask", ctypes.c_ulong),
            ]
        # Version = 1, ControlMask = 0x1 (PROCESS_POWER_THROTTLING_EXECUTION_SPEED), StateMask = 0 (Disable)
        state = PROCESS_POWER_THROTTLING_STATE(1, 0x1, 0)
        kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state))

        # 4. Set process priority so Windows doesn't downgrade background threads
        # ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x00008000)

        # 5. Prevent system idle sleep / thread execution suspension
        # ES_CONTINUOUS (0x80000000) | ES_SYSTEM_REQUIRED (0x00000001)
        kernel32.SetThreadExecutionState(0x80000001)
    except Exception:
        pass

    if not output_mode.is_debug():
        return

    enc = getattr(sys.stdout, "encoding", "utf-8") or "utf-8"
    spinner_chars = ["|", "/", "-", "\\"]
    try:
        "\u280b".encode(enc)
        spinner_chars = ["\u280b", "\u2819", "\u2839", "\u2838", "\u283c", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f"]
    except Exception:
        pass

    def _boot_spinner_worker():
        idx = 0
        while not _boot_done_event.is_set():
            spin = spinner_chars[idx % len(spinner_chars)]
            idx += 1
            pct = min(99, max(5, _boot_progress[0]))
            bar_len = 20
            filled = int(bar_len * (pct / 100.0))
            bar_str = f"{COLOR_CYAN}[{COLOR_GREEN}{'█' * filled}{COLOR_GRAY}{'░' * (bar_len - filled)}{COLOR_CYAN}] {pct:2d}%{COLOR_RESET}"
            try:
                txt = _boot_status_text[0] if _boot_status_text else "Loading..."
                line = f"\r\033[2K{COLOR_CYAN}{spin}{COLOR_RESET} {bar_str} {txt}"
                if sys.stdout and not getattr(sys.stdout, "closed", False):
                    if hasattr(sys.stdout, "buffer") and sys.stdout.buffer:
                        sys.stdout.buffer.write(line.encode("utf-8", errors="replace"))
                        sys.stdout.buffer.flush()
                    else:
                        sys.stdout.write(line)
                        sys.stdout.flush()
            except Exception:
                pass
            time.sleep(0.06)

    _boot_spinner_thread = threading.Thread(target=_boot_spinner_worker, daemon=True, name="BootSpinner")
    _boot_spinner_thread.start()

import atexit

def stop_cold_boot_screen():
    if not output_mode.is_debug():return
    if _boot_done_event.is_set():
        return
    _boot_done_event.set()
    if _boot_spinner_thread and _boot_spinner_thread.is_alive():
        _boot_spinner_thread.join(timeout=0.8)
    try:
        done_bar = f"\r\033[2K{COLOR_CYAN}[{COLOR_GREEN}{'█' * 20}{COLOR_CYAN}] 100%{COLOR_RESET} {COLOR_GREEN}Neural Runtime & Engines Online! Ready for input.{COLOR_RESET}\n"
        if sys.stdout and not getattr(sys.stdout, "closed", False):
            if hasattr(sys.stdout, "buffer") and sys.stdout.buffer:
                sys.stdout.buffer.write(done_bar.encode("utf-8", errors="replace"))
                sys.stdout.buffer.flush()
            else:
                sys.stdout.write(done_bar)
                sys.stdout.flush()
    except Exception:
        pass

atexit.register(stop_cold_boot_screen)

_start_cold_boot_screen()

import msvcrt
import datetime
import os
import re
import urllib.request
import urllib.parse
import importlib.util
import glob
import json
from llama_cpp import Llama
from llama_cpp.llama_chat_format import Gemma4ChatHandler
import contextlib

@contextlib.contextmanager
def suppress_stdout_stderr(disable=False):
    yield

# --- Safe Path Setup for Helpers Package ---
script_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(script_dir)
for p in [script_dir, parent_dir, os.path.join(script_dir, "helpers"), os.path.join(script_dir, "scripts")]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.append(p)

# Install a no-op log callback directly into the llama.cpp C library
# This silences ALL output including delayed context logs
@ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p)
def _noop_log(level, text, user_data):
    pass

try:
    import llama_cpp.llama_cpp as _lib
    _lib.llama_log_set(_noop_log, None)
except Exception:
    pass

# --- Configuration Paths & Variables ---
CONFIG_FILE = os.path.join(script_dir, "config.json")
APP_CONFIG = {}
if os.path.exists(CONFIG_FILE):
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
            APP_CONFIG = json.load(f)
    except Exception:
        APP_CONFIG = {}

# --- Dynamic GPU Hardware & Model Autodetection ---
try:
    from helpers import hardware_autodetect
except Exception:
    class DummyHardwareAutodetect:
        @staticmethod
        def auto_configure_model_and_hardware(forced_model_path=None, script_dir=None):
            return {
                "gpu_info": {"name": "Auto-Detect Fallback", "total_vram_mb": 8192, "gpu_detected": True},
                "model_path": os.path.join(script_dir or ".", "models", "gemma-4-12b-it-Q4_K_M.gguf") if os.path.exists(os.path.join(script_dir or ".", "models", "gemma-4-12b-it-Q4_K_M.gguf")) else os.path.join(script_dir or ".", "gemma-4-12b-it-Q4_K_M.gguf"),
                "clip_path": os.path.join(script_dir or ".", "models", "mmproj-BF16.gguf") if os.path.exists(os.path.join(script_dir or ".", "models", "mmproj-BF16.gguf")) else os.path.join(script_dir or ".", "mmproj-BF16.gguf"),
                "tier_name": "Standard Tier (8GB-16GB)",
                "n_ctx": 12288,
                "n_gpu_layers": -1,
                "n_batch": 2048,
                "n_ubatch": 1024,
                "safe_token_budget": 10000,
                "flash_attn": True,
                "description": "Standard Hardware Profile"
            }
        @staticmethod
        def format_hardware_banner(cfg):
            return f"[Hardware Profile: {cfg.get('tier_name')}] Model: {os.path.basename(cfg.get('model_path'))}"
    hardware_autodetect = DummyHardwareAutodetect()

# --- CLI Flags & Hardware Override Parsing ---
FORCED_MODEL = None
if "--model" in sys.argv:
    idx = sys.argv.index("--model")
    if idx + 1 < len(sys.argv):
        FORCED_MODEL = sys.argv[idx + 1]
        del sys.argv[idx:idx + 2]
elif "--mini" in sys.argv:
    mini_path = os.path.join(script_dir, "models", "Gemma 4 Mini", "gemma-4-E2B-it-Q4_K_M.gguf")
    if os.path.exists(mini_path):
        FORCED_MODEL = mini_path
    sys.argv.remove("--mini")
elif "--12b" in sys.argv:
    cand_12b = os.path.join(script_dir, "models", "gemma-4-12b-it-Q4_K_M.gguf")
    m12b_path = cand_12b if os.path.exists(cand_12b) else os.path.join(script_dir, "gemma-4-12b-it-Q4_K_M.gguf")
    if os.path.exists(m12b_path):
        FORCED_MODEL = m12b_path
    sys.argv.remove("--12b")

# Run Dynamic Hardware & Model Auto-Configuration
HW_CONFIG = hardware_autodetect.auto_configure_model_and_hardware(
    forced_model_path=FORCED_MODEL,
    script_dir=script_dir
)

# CLI overrides for context size and layers
if "--ctx" in sys.argv:
    idx = sys.argv.index("--ctx")
    if idx + 1 < len(sys.argv):
        try:
            HW_CONFIG["n_ctx"] = int(sys.argv[idx + 1])
            HW_CONFIG["safe_token_budget"] = max(2048, HW_CONFIG["n_ctx"] - 2288)
        except ValueError:
            pass
        del sys.argv[idx:idx + 2]

if "--gpu-layers" in sys.argv:
    idx = sys.argv.index("--gpu-layers")
    if idx + 1 < len(sys.argv):
        try:
            HW_CONFIG["n_gpu_layers"] = int(sys.argv[idx + 1])
        except ValueError:
            pass
        del sys.argv[idx:idx + 2]

# Hardware Auto-Configuration completed silently for clean CLI startup
MODEL_PATH = HW_CONFIG["model_path"]
CLIP_PATH = HW_CONFIG["clip_path"]
VERBOSE = output_mode.is_debug()
STOP_TOKENS = ["<turn|>", "<|turn>", "<end_of_turn>", "<eos>"]

# --- TTS & Mode Configuration ---
TTS_ENABLED = APP_CONFIG.get("voice", {}).get("tts_enabled", False)
TTS_VOICE = APP_CONFIG.get("voice", {}).get("tts_voice", "af_bella")
CODING_MODE = False  # Toggle coding helper mode. Enable with --code CLI flag or /code in chat

# --- Handle Remaining CLI Flags ---
if "--tts" in sys.argv:
    TTS_ENABLED = True
    sys.argv.remove("--tts")
if "--code" in sys.argv:
    CODING_MODE = True
    sys.argv.remove("--code")
if "--server" in sys.argv:
    import api_server
    api_server.run_server(8000)

# --- Single-Model Architecture (Gemma 4 12B Systems Expert) ---
MODEL_READY_EVENT = threading.Event()
MODEL_LOAD_ERROR = None
llm = None
LLM_LOCK = threading.Lock()
chat_handler = None
multimodal_enabled = os.path.exists(CLIP_PATH)
messages = []
_MODEL_INIT_LOCK = threading.Lock()
_MODEL_INIT_STARTED = False

# Clean up any stale temp lock file from previous sessions
try:
    import tempfile
    _stale_lock = os.path.join(tempfile.gettempdir(), "gemma_v6_gpu.lock")
    if os.path.exists(_stale_lock):
        os.remove(_stale_lock)
except Exception:
    pass

def initialize_model_background():
    global llm, chat_handler, multimodal_enabled, MODEL_LOAD_ERROR, _MODEL_INIT_STARTED
    with _MODEL_INIT_LOCK:
        if _MODEL_INIT_STARTED:
            return
        _MODEL_INIT_STARTED = True
    try:
        multimodal_enabled = os.path.exists(CLIP_PATH)
        if not os.path.exists(MODEL_PATH):
            raise FileNotFoundError(f"LLM model not found at: {MODEL_PATH}")

        ctx_tokens = HW_CONFIG.get("n_ctx", int(APP_CONFIG.get("system", {}).get("context_tokens", 8192)))
        n_gpu_layers = HW_CONFIG.get("n_gpu_layers", -1)
        n_batch = HW_CONFIG.get("n_batch", 2048)
        n_ubatch = HW_CONFIG.get("n_ubatch", 1024)

        _boot_progress[0] = 30
        _boot_status_text[0] = f"Ingesting Gemma 12B Systems Model into VRAM ({os.path.basename(MODEL_PATH)})..."

        def load_original():
            model_inst = Llama(
                model_path=MODEL_PATH,
                chat_handler=None,
                n_gpu_layers=n_gpu_layers,
                n_ctx=ctx_tokens,
                n_batch=n_batch,
                n_ubatch=n_ubatch,
                n_threads=max(1, os.cpu_count() // 2),
                use_mlock=False,
                flash_attn=HW_CONFIG.get("flash_attn", True),
                swa_full=APP_CONFIG.get("performance", {}).get("swa_full", True),
                type_k=HW_CONFIG.get("type_k", 8),
                type_v=HW_CONFIG.get("type_v", 8),
                logits_all=False,
                embedding=False,
                verbose=False,
            )
    
            from helpers.sliding_cache_guard import install_sliding_cache_guard
            install_sliding_cache_guard(model_inst)
    
            return model_inst

        from helpers.mtp_backend import create_backend
        model_inst = create_backend(script_dir, APP_CONFIG, MODEL_PATH, CLIP_PATH,
            dict(HW_CONFIG, n_ctx=ctx_tokens, n_gpu_layers=n_gpu_layers, n_batch=n_batch,
                 n_ubatch=n_ubatch, n_threads=max(1, os.cpu_count() // 2),
                 swa_full=APP_CONFIG.get("performance", {}).get("swa_full", False)), load_original)

        from helpers.inference_guard import install_context_guard
        install_context_guard(model_inst)
        with LLM_LOCK:
            llm = model_inst

        _boot_progress[0] = 85
        _boot_status_text[0] = "Connecting subsystems & neural memory..."

        # Attach deferred subsystems to the 12B expert
        for _ in range(60):
            if "lora_manager" in globals() and "project_copilot" in globals() and "execute_tool" in globals():
                break
            time.sleep(0.08)

        if "moe_manager" in globals() and moe_manager and hasattr(moe_manager, "moe_engine"):
            moe_manager.moe_engine.set_primary_model(model_inst)

        _exp_weights_cfg = APP_CONFIG.get("experimental_weights", {}) if isinstance(APP_CONFIG, dict) else {}
        _compile_on_startup = bool(_exp_weights_cfg.get("compile_on_startup", False))
        _persist_gguf_per_turn = bool(_exp_weights_cfg.get("persist_gguf_per_turn", False))

        try: lora_manager.lora_manager.attach_llm(model_inst)
        except Exception: pass
        try:
            rome_rewriter.rome_rewriter.attach_llm(model_inst)
            if _compile_on_startup:
                rome_rewriter.rome_rewriter.sync_memory_to_weights(scale=1.0)
        except Exception: pass
        try:
            fast_weights.fast_weights.persist_gguf_per_turn = _persist_gguf_per_turn
            fast_weights.fast_weights.attach_llm(model_inst)
        except Exception: pass
        try:
            auto_tuner.auto_tuner.persist_gguf_per_turn = _persist_gguf_per_turn
            auto_tuner.auto_tuner.attach_llm(model_inst)
            neuroevolution.neuroevolution.persist_gguf_per_turn = _persist_gguf_per_turn
            neuroevolution.neuroevolution.attach_llm(model_inst)
            if _compile_on_startup:
                neuroevolution.neuroevolution.compile_and_load_policy()
        except Exception: pass
        try: deep_research_solver.deep_solver.attach_llm(model_inst)
        except Exception: pass
        try:
            self_training_coder.self_training_engine.attach_llm(model_inst)
            self_training_coder.idle_trainer.start_idle_daemon(idle_threshold_sec=1800)
        except Exception: pass
        try:
            project_copilot.smart_boy_worker.attach_llm(model_inst)
            project_copilot.smart_boy_worker.attach_tool_runner(execute_tool)
        except Exception: pass

        _boot_progress[0] = 100
        _boot_status_text[0] = "Gemma 12B Online! Ready for input."
        MODEL_READY_EVENT.set()

    except Exception as e:
        MODEL_LOAD_ERROR = str(e)
        if "sentinel_repair" in globals() and sentinel_repair:
            try:
                sentinel_repair.log_repair_action(f"12B model load error: {e}", "ERROR")
            except Exception:
                pass
        MODEL_READY_EVENT.set()
    finally:
        if llm is not None or MODEL_LOAD_ERROR:
            MODEL_READY_EVENT.set()

# Launch non-blocking background model ingestion immediately during startup
print('Loading models...',flush=True)
threading.Thread(target=initialize_model_background, daemon=True, name="EarlyModelLoader").start()

# --- Ultra-Modular Helper Imports with Safe Fallbacks ---
try:
    from helpers import memory_helpers
except Exception:
    class DummyMemoryHelpers:
        @staticmethod
        def load_memory(): return {"user_profile": {}, "conversations": [], "notes": []}
        @staticmethod
        def save_memory(data): pass
        @staticmethod
        def add_conversation_turn(*args, **kwargs): pass
        @staticmethod
        def add_session_summary(*args, **kwargs): pass
        @staticmethod
        def get_formatted_context(): return ""
        @staticmethod
        def format_memory_context(query=""): return ""
        @staticmethod
        def retrieve_memories(query=""): return []
        @staticmethod
        def get_time_elapsed_since_last_interaction(): return "Just now"
        @staticmethod
        def update_last_interaction_timestamp(): pass
    memory_helpers = DummyMemoryHelpers()

try:
    from helpers import network_transfer
except Exception:
    class DummyTransferManager:
        @staticmethod
        def get_progress_status_line(): return ""
    class DummyNetworkTransfer:
        transfer_manager = DummyTransferManager()
    network_transfer = DummyNetworkTransfer()

try:
    from helpers import scheduler_helpers
    def _on_reminder_trigger(msg):
        print(f"\n{COLOR_YELLOW}[System Reminder Alert]: {msg}{COLOR_RESET}")
    scheduler_helpers.register_notification_callback(_on_reminder_trigger)
except Exception:
    class DummySchedulerHelpers:
        @staticmethod
        def register_notification_callback(cb): pass
        @staticmethod
        def start_scheduler_loop(): pass
    scheduler_helpers = DummySchedulerHelpers()

try:
    from helpers import subagent_swarm
    subagent_swarm.swarm_manager.generate = lambda messages: subagent_swarm.generate_with_model(
        llm, LLM_LOCK, messages
    )
    def _on_subagent_finished(worker):
        print(f"\n[Subagent] {worker.subagent_id} ({worker.role}): {worker.status.lower()}.")
    subagent_swarm.swarm_manager.register_completion_callback(_on_subagent_finished)
except Exception:
    pass

try:
    from helpers import live_reloader
except Exception:
    class DummyLiveReloader:
        @staticmethod
        def start_live_reloader(): pass
        @staticmethod
        def _reload_modified_file(f): pass
    live_reloader = DummyLiveReloader()

try:
    from helpers import sentinel_repair
except Exception:
    class DummySentinelRepair:
        @staticmethod
        def start_sentinel_daemon(interval=45): pass
        @staticmethod
        def stop_sentinel_daemon(): pass
        @staticmethod
        def record_inference_heartbeat(): pass
        @staticmethod
        def clear_inference_heartbeat(): pass
        @staticmethod
        def log_repair_action(action, status="INFO", details=""): pass
        @staticmethod
        def run_full_diagnostics_and_repair():
            return {
                "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "health_score": 100,
                "status": "HEALTHY (Core Standalone Mode)",
                "code_syntax": {"scanned": 0, "issues": []},
                "json_state": [],
                "model_files": {},
                "resources": {"ram_percent": "N/A", "api_server_active": False},
                "crashes": {"crash_count": 0},
                "repairs_executed": []
            }
    sentinel_repair = DummySentinelRepair()

# --- Emergency Kill Switch / SCRAM Tripwire & Idle Contemplation ---
try:
    from helpers import kill_switch
except Exception:
    pass

try:
    from helpers import idle_contemplation
except Exception:
    pass

try:
    from helpers import desktop_awareness
except Exception:
    class DummyDesktopAwareness:
        @staticmethod
        def get_active_window_info(): return {"title": "", "process": "", "pid": 0}
        @staticmethod
        def get_ambient_hardware_summary(cache_ttl_sec=10.0): return {}
        @staticmethod
        def get_awareness_context_line(): return ""
    desktop_awareness = DummyDesktopAwareness()

try:
    from helpers import agentic_loop
except Exception:
    class DummyAgenticLoop:
        MAX_AGENTIC_STEPS = 8
        MAX_GOAL_STEPS = 30
        @staticmethod
        def format_agentic_loop_warning(reason):
            return f"\n[Agentic Guard: {reason}]"
        class GoalTracker:
            def __init__(self): self.active_goal = None; self.goal_description = ""; self.subtasks = []; self.current_step = 0; self.is_completed = False; self.history_logs = []
            def set_goal(self, d): self.active_goal = "goal"; self.goal_description = d; self.current_step = 0; self.history_logs = [d]
            def record_step(self, t, s): self.current_step += 1; self.history_logs.append(f"Step {self.current_step} [{t}]: {s}")
            def clear(self): self.active_goal = None
        goal_tracker = GoalTracker()
        class LoopSafetyTracker:
            def record_call(self, t, a): pass
            def is_trapped_in_loop(self): return False
            def record_error(self, t): return 1
            def reset_error(self, t): pass
        @staticmethod
        def verify_tool_call_safety(t, a): return True, "OK (Modular Fallback)"
        @staticmethod
        def detect_autonomous_goal(text): return False, text
        @staticmethod
        def build_goal_directive(goal): return f"\n[AUTONOMOUS GOAL DIRECTIVE: {goal}]"
    agentic_loop = DummyAgenticLoop()

try:
    from helpers import crash_helpers
except Exception:
    class DummyCrashHelpers:
        @staticmethod
        def record_crash(exctype, value, tb, script_dir, get_extra_context=None): pass
    crash_helpers = DummyCrashHelpers()

def global_crash_handler(exctype, value, tb):
    try:
        crash_helpers.record_crash(exctype, value, tb, script_dir, get_gemma_runtime_context)
    except Exception:
        pass
    sys.__excepthook__(exctype, value, tb)

sys.excepthook = global_crash_handler

def get_gemma_runtime_context():
    ctx = {
        "Model Loaded": llm is not None if "llm" in globals() else False,
        "Multimodal Enabled": multimodal_enabled if "multimodal_enabled" in globals() else False,
        "Registered Tools Count": len(registered_tools) if "registered_tools" in globals() else 0,
        "Total Messages in Chat": len(messages) if "messages" in globals() and isinstance(messages, list) else 0,
        "Coding Mode": CODING_MODE if "CODING_MODE" in globals() else False,
        "TTS Enabled": TTS_ENABLED if "TTS_ENABLED" in globals() else False
    }
    if "messages" in globals() and isinstance(messages, list) and messages:
        last_m = messages[-1]
        ctx["Last Message Role"] = last_m.get("role", "unknown")
        content = last_m.get("content", "")
        if isinstance(content, str):
            ctx["Last Message Preview"] = content[:150]
    return ctx


# --- CLI Color Styling & UI Helpers ---
try:
    from helpers import cli_ui
    COLOR_GRAY = cli_ui.COLOR_GRAY
    COLOR_GREEN = cli_ui.COLOR_GREEN
    COLOR_CYAN = cli_ui.COLOR_CYAN
    COLOR_YELLOW = cli_ui.COLOR_YELLOW
    COLOR_RED = cli_ui.COLOR_RED
    COLOR_MAGENTA = getattr(cli_ui, "COLOR_MAGENTA", "\033[35m")
    COLOR_BOLD = getattr(cli_ui, "COLOR_BOLD", "\033[1m")
    COLOR_RESET = cli_ui.COLOR_RESET
except Exception:
    class DummyCliUi:
        COLOR_GRAY = "\033[90m"
        COLOR_GREEN = "\033[32m"
        COLOR_CYAN = "\033[36m"
        COLOR_YELLOW = "\033[33m"
        COLOR_RED = "\033[31m"
        COLOR_MAGENTA = "\033[35m"
        COLOR_BOLD = "\033[1m"
        COLOR_RESET = "\033[0m"
        @staticmethod
        def print_welcome_banner(*args, **kwargs): pass
        @staticmethod
        def print_clear_screen_banner(*args, **kwargs): pass
        @staticmethod
        def print_sentinel_report(r): pass
        @staticmethod
        def start_spinner(msg, ev, prefix=""): return None
        @staticmethod
        def start_tool_spinner(msg, ev): return None
        @staticmethod
        def start_model_loading_spinner(ev, name=""): return None
        @staticmethod
        def print_memory_dashboard(*args, **kwargs): pass
        @staticmethod
        def print_session_recap(*args, **kwargs): pass
        @staticmethod
        def print_lora_dashboard(*args, **kwargs): pass
        @staticmethod
        def print_rome_dashboard(*args, **kwargs): pass
        @staticmethod
        def print_fast_weights_dashboard(*args, **kwargs): pass
        @staticmethod
        def print_autotuner_dashboard(*args, **kwargs): pass
        @staticmethod
        def print_deep_research_progress(*args, **kwargs): pass
        @staticmethod
        def print_deep_research_result(*args, **kwargs): pass
        @staticmethod
        def clear_spinner_line(): pass
    cli_ui = DummyCliUi()
    COLOR_GRAY = cli_ui.COLOR_GRAY
    COLOR_GREEN = cli_ui.COLOR_GREEN
    COLOR_CYAN = cli_ui.COLOR_CYAN
    COLOR_YELLOW = cli_ui.COLOR_YELLOW
    COLOR_RED = cli_ui.COLOR_RED
    COLOR_MAGENTA = cli_ui.COLOR_MAGENTA
    COLOR_BOLD = cli_ui.COLOR_BOLD
    COLOR_RESET = cli_ui.COLOR_RESET

# --- Dynamic Hot-Swappable LoRA Manager ---
try:
    from helpers import lora_manager
except Exception:
    class DummyLoRAManager:
        adapters = {}
        adapters_dir = os.path.join(script_dir, "adapters")
        def attach_llm(self, *args, **kwargs): pass
        def load_adapter(self, *args, **kwargs): return False, "LoRA manager unavailable"
        def unload_adapter(self, *args, **kwargs): return False, "LoRA manager unavailable"
        def unload_all(self): pass
        def set_adapter_scale(self, *args, **kwargs): return False, "LoRA manager unavailable"
        def get_active_adapters(self): return {}
        def list_available_adapters(self): return []
    class DummyLoRAModule:
        lora_manager = DummyLoRAManager()
        DynamicLoRAManager = DummyLoRAManager
    lora_manager = DummyLoRAModule()

# --- Closed-Form Surgical Fact Rewriter (ROME & MEMIT) ---
try:
    from helpers import rome_rewriter
except Exception:
    class DummyROMERewriter:
        def attach_llm(self, *args, **kwargs): pass
        def sync_memory_to_weights(self, *args, **kwargs): return False, "ROME rewriter unavailable", {}
        def rewire_fact(self, *args, **kwargs): return False, "ROME rewriter unavailable", {}
        def unload_memory_patch(self, *args, **kwargs): return False, "ROME rewriter unavailable"
        def get_status(self): return {"is_active": False, "facts_count": 0}
    class DummyROMEModule:
        rome_rewriter = DummyROMERewriter()
        ROMESurgicalRewriter = DummyROMERewriter
    rome_rewriter = DummyROMEModule()

# --- Continuous Fast-Weights & Working Memory Engine ---
try:
    from helpers import fast_weights
except Exception:
    class DummyFastWeights:
        def attach_llm(self, *args, **kwargs): pass
        def update_working_memory(self, *args, **kwargs): return False, "Fast-weights unavailable", {}
        def record_interaction_async(self, *args, **kwargs): pass
        def clear_working_memory(self): return False, "Fast-weights unavailable"
        def set_decay(self, *args, **kwargs): return False, "Fast-weights unavailable"
        def set_plasticity(self, *args, **kwargs): return False, "Fast-weights unavailable"
        def get_status(self): return {"is_active": False, "turns_count": 0}
    class DummyFastWeightsModule:
        fast_weights = DummyFastWeights()
        FastWeightsEngine = DummyFastWeights
    fast_weights = DummyFastWeightsModule()

# --- Self-Reflective Metacognitive Auto-Tuner & Neuroevolution ---
try:
    from helpers import auto_tuner, neuroevolution
except Exception:
    class DummyAutoTuner:
        def attach_llm(self, *args, **kwargs): pass
        def self_reflect_and_tune(self, *args, **kwargs): return {"status": "Disabled", "actions": []}
        def record_and_tune_async(self, *args, **kwargs): pass
        def set_mode(self, *args, **kwargs): return False, "Auto-tuner unavailable"
        def toggle_enabled(self, *args, **kwargs): return False
        def get_status(self): return {"is_enabled": False, "tuning_mode": "manual", "telemetry": {}, "subsystems": {}}
    class DummyAutoTunerModule:
        auto_tuner = DummyAutoTuner()
        MetacognitiveAutoTuner = DummyAutoTuner
    auto_tuner = DummyAutoTunerModule()

    class DummyNeuroevolution:
        def attach_llm(self, *args, **kwargs): pass
        def evaluate_and_step(self, *args, **kwargs): return False, "Neuroevolution unavailable"
        def reset_evolution(self): return False, "Neuroevolution unavailable"
        def get_status(self): return {"is_active": False, "generation": 0}
        def compile_and_load_policy(self, *args, **kwargs): return False, "Neuroevolution unavailable"
    class DummyNeuroevolutionModule:
        neuroevolution = DummyNeuroevolution()
        NeuroevolutionEngine = DummyNeuroevolution
    neuroevolution = DummyNeuroevolutionModule()

# --- Deep Research Autonomous Solver (HLE 54.6% Milestone) ---
try:
    from helpers import deep_research_solver
except Exception:
    class DummyDeepResearchSolver:
        def attach_llm(self, *args, **kwargs): pass
        def solve(self, *args, **kwargs):
            return {
                "success": False,
                "problem": "",
                "clean_answer": "Deep Research Solver unavailable.",
                "verification_status": "FAILED",
                "total_latency_ms": 0.0
            }
    class DummyDeepSolverModule:
        deep_solver = DummyDeepResearchSolver()
        DeepResearchSolver = DummyDeepResearchSolver
    deep_research_solver = DummyDeepSolverModule()

# --- Autonomous Ground-Truth Self-Training Coding Pipeline ---
try:
    from helpers import self_training_coder
except Exception:
    class DummySelfTrainingEngine:
        def attach_llm(self, *args, **kwargs): pass
        def run_training_cycle(self, *args, **kwargs): return {"passed": False}
        def synthesize_lora_from_corpus(self, *args, **kwargs): return False, "Self-training unavailable"
    class DummySelfTrainingModule:
        self_training_engine = DummySelfTrainingEngine()
        SelfTrainingEngine = DummySelfTrainingEngine
        ProblemPool = None
    self_training_coder = DummySelfTrainingModule()

# --- Dual-Agent Background Project Execution Engine (Smart Boy + Companion) ---
try:
    from helpers import project_copilot
except Exception:
    class DummyCopilot:
        class DummyBoard:
            def is_active(self): return False
            def format_status_text(self): return "Background worker unavailable."
            callbacks = []
        class DummyWorker:
            def attach_llm(self, *args): pass
            def attach_tool_runner(self, *args): pass
            def launch_project(self, *args): return "Unavailable"
            def cancel_active_project(self): pass
        class DummyCompanion:
            def is_project_query(self, *args): return False
            def handle_project_query(self, *args): return ""
        project_board = DummyBoard()
        smart_boy_worker = DummyWorker()
        companion_agent = DummyCompanion()
    project_copilot = DummyCopilot()

# --- Modular Architecture Helpers ---
try:
    from helpers import context_manager
except Exception:
    context_manager = None

try:
    from helpers import intent_router
except Exception:
    intent_router = None

try:
    from helpers import code_tracker
except Exception:
    code_tracker = None

try:
    from helpers import cli_commands
except Exception:
    cli_commands = None

try:
    from helpers import moe_manager
    if hasattr(moe_manager, "moe_engine"):
        if "llm" in globals() and llm is not None:
            moe_manager.moe_engine.set_primary_model(llm)
except Exception:
    moe_manager = None

try:
    from helpers import idle_contemplation
except Exception:
    idle_contemplation = None

# --- Multimodal & Media Processing Helpers ---
try:
    from helpers.multimodal_helpers import CustomGemma4ChatHandler, load_media_content
except Exception:
    CustomGemma4ChatHandler = Gemma4ChatHandler
    def load_media_content(path, *args, **kwargs): return None, "Multimodal media loader unavailable (helpers missing)."

# --- Dynamic Tools Loader & Execution Framework ---
try:
    from helpers import tool_executor
except Exception:
    tool_executor = None

try:
    from helpers import tool_sandbox
    from helpers import llm_autopatcher
except Exception:
    class DummyToolSandbox:
        SANDBOXED_TOOLS = set()
        @staticmethod
        def execute_sandboxed(tool_name, tool_func, args, timeout=35.0):
            try: return str(tool_func(args))
            except Exception as err: return f"Error executing tool '{tool_name}': {err}"
    tool_sandbox = DummyToolSandbox()
    
    class DummyAutoPatcher:
        @staticmethod
        def apply_tool_patch(tool_name, code): return False, "Auto-patcher unavailable"
    llm_autopatcher = DummyAutoPatcher()

registered_tools = {}

def load_tools():
    global registered_tools
    tools_dir = os.path.join(script_dir, "tools")
    if tool_executor:
        registered_tools = tool_executor.load_tools(tools_dir)
    else:
        registered_tools = {}
        if not os.path.isdir(tools_dir):
            return
        tool_files = glob.glob(os.path.join(tools_dir, "*.py"))
        for file_path in tool_files:
            mod_name = os.path.basename(file_path)[:-3]
            if mod_name.startswith("__"): continue
            try:
                spec = importlib.util.spec_from_file_location(mod_name, file_path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                t_exec = getattr(mod, "execute", None)
                if t_exec:
                    registered_tools[getattr(mod, "name", mod_name)] = {
                        "description": getattr(mod, "description", ""),
                        "arguments": getattr(mod, "arguments", ""),
                        "execute": t_exec
                    }
            except Exception: pass

def execute_tool(tool_name: str, args: dict, tools_dict: dict = None) -> str:
    active_tools = tools_dict if tools_dict is not None else registered_tools
    if tool_executor:
        return tool_executor.execute_tool(
            tool_name, args, active_tools,
            script_dir=script_dir,
            agentic_loop=agentic_loop,
            tool_sandbox=tool_sandbox,
            sentinel_repair=sentinel_repair
        )
    if tool_name in active_tools:
        try: return str(active_tools[tool_name]["execute"](args))
        except Exception as e: return f"Error executing tool '{tool_name}': {e}"
    return f"Error: Unknown tool '{tool_name}'."

def cap_tool_output(result: str, max_chars: int = 12000) -> str:
    if tool_executor:
        return tool_executor.cap_tool_output(result, max_chars)
    if isinstance(result, str) and len(result) > max_chars:
        return result[:max_chars] + f"\n...[Output capped at {max_chars} chars]"
    return result

def parse_tool_call(tool_name: str, args_block: str) -> dict:
    if tool_executor:
        return tool_executor.parse_tool_call(tool_name, args_block, registered_tools)
    return {"content": args_block}

def parse_native_arguments(args_block: str) -> dict:
    if tool_executor:
        return tool_executor.parse_native_arguments(args_block)
    return {}

def find_and_execute_tool_calls(clean_content: str, user_query: str = ""):
    if tool_executor:
        return tool_executor.find_and_execute_tool_calls(clean_content, registered_tools, user_query=user_query)
    return []

# Load the tools immediately
load_tools()
_boot_progress[0] = 50
_boot_status_text[0] = f"Registered {len(registered_tools)} smart tools (Lights, Desktop, Vision, Media)..."

# --- External entrypoint for batch music downloader ---
if len(sys.argv) > 1 and sys.argv[1] == "--download-list":
    script_dir = os.path.dirname(os.path.abspath(__file__))
    tool_path = os.path.join(script_dir, "tools", "music_downloader.py")
    if os.path.exists(tool_path):
        spec = importlib.util.spec_from_file_location("music_downloader", tool_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        file_path = sys.argv[2] if len(sys.argv) > 2 else None
        output_dir = sys.argv[3] if len(sys.argv) > 3 else None
        module.run_batch_download(file_path, output_dir)
    else:
        print("Error: music_downloader.py tool not found in tools directory.")
    sys.exit(0)

# --- Safe Import of Voice Helpers ---
VOICE_SUPPORT = False
try:
    from helpers import voice_helpers
    VOICE_SUPPORT = voice_helpers.VOICE_SUPPORT_AVAILABLE
    if not VOICE_SUPPORT and VERBOSE:
        err_msg = getattr(voice_helpers, "VOICE_IMPORT_ERROR", "Missing packages")
        print(f"\n[WARNING] Voice support packages are missing ({err_msg}). Voice input/output is disabled.")
except Exception as e:
    class DummyVoiceHelpers:
        VOICE_SUPPORT_AVAILABLE = False
        VOICE_IMPORT_ERROR = str(e)
        COLOR_GRAY = ""; COLOR_GREEN = ""; COLOR_CYAN = ""; COLOR_RED = ""; COLOR_YELLOW = ""; COLOR_RESET = ""; TTS_VOICE = ""
        @staticmethod
        def is_tts_playing(): return False
        @staticmethod
        def play_tts(t): pass
        @staticmethod
        def stop_tts(): pass
        @staticmethod
        def preload_tts_background(e): pass
        @staticmethod
        def record_mic_input(): return ""
    voice_helpers = DummyVoiceHelpers()
    if VERBOSE:
        print(f"\n[WARNING] Failed to load voice_helpers module ({e}). Voice input/output is disabled.")

# Propagation of styling configurations and variables
if VOICE_SUPPORT:
    voice_helpers.COLOR_GRAY = COLOR_GRAY
    voice_helpers.COLOR_GREEN = COLOR_GREEN
    voice_helpers.COLOR_CYAN = COLOR_CYAN
    voice_helpers.COLOR_RED = COLOR_RED
    voice_helpers.COLOR_YELLOW = COLOR_YELLOW
    voice_helpers.COLOR_RESET = COLOR_RESET
    voice_helpers.TTS_VOICE = TTS_VOICE
    voice_helpers.configure(APP_CONFIG.get("voice", {}))

# --- Background TTS Pre-loading ---
if VOICE_SUPPORT:
    voice_helpers.preload_tts_background(TTS_ENABLED)


try:
    from helpers import intent_router
except Exception:
    class DummyIntentRouter:
        @staticmethod
        def filter_relevant_tools(query, registered_tools, top_k=4):
            return registered_tools
    intent_router = DummyIntentRouter()

try:
    from helpers import prompt_builder
except Exception:
    prompt_builder = None

# --- System Prompt Construction ---
def build_system_prompt(mode="normal", user_query=""):
    if prompt_builder:
        return prompt_builder.build_system_prompt(
            registered_tools=registered_tools,
            mode=mode,
            user_query=user_query,
            intent_router=intent_router,
            memory_helpers=memory_helpers
        )
    return f"You are an Elite AI Coding Assistant with tools: {list(registered_tools.keys())}"


def build_base_system_prompt():
    if prompt_builder and hasattr(prompt_builder, "build_base_system_prompt"):
        return prompt_builder.build_base_system_prompt(memory_helpers=memory_helpers)
    return build_system_prompt(mode="code" if CODING_MODE else "normal")


SYSTEM_PROMPT = build_base_system_prompt()
messages = [{"role": "system", "content": SYSTEM_PROMPT}]

def ensure_chat_handler():
    global chat_handler, multimodal_enabled
    if getattr(llm, "_v6_remote_backend", False):
        return None
    if chat_handler is None and os.path.exists(CLIP_PATH):
        try:
            chat_handler = CustomGemma4ChatHandler(clip_model_path=CLIP_PATH, verbose=False)
            multimodal_enabled = True
        except Exception:
            chat_handler = None
            multimodal_enabled = False
    return chat_handler

def _start_post_startup_background_daemons():
    """Starts post-startup housekeeping tasks after CLI has taken control."""
    try:
        if "desktop_awareness" in globals() and desktop_awareness and hasattr(desktop_awareness, "start_focus_tracker"):
            desktop_awareness.start_focus_tracker(interval_sec=1.5)
    except Exception:
        pass
    try:
        if "scheduler_helpers" in globals() and scheduler_helpers:
            scheduler_helpers.start_scheduler_loop()
    except Exception:
        pass
    try:
        if "live_reloader" in globals() and live_reloader:
            live_reloader.start_live_reloader()
    except Exception:
        pass
    try:
        if "sentinel_repair" in globals() and sentinel_repair:
            sentinel_repair.start_sentinel_daemon(interval=180)
    except Exception:
        pass
    try:
        if "kill_switch" in globals() and kill_switch:
            kill_switch.arm_killswitch()
    except Exception:
        pass
    try:
        if "idle_contemplation" in globals() and idle_contemplation and hasattr(idle_contemplation, "contemplation_daemon"):
            idle_contemplation.contemplation_daemon.start(idle_threshold_sec=180)
    except Exception:
        pass
    try:
        from helpers import subconscious_engine
        subconscious_engine.subconscious_daemon.start()
    except Exception:
        pass

    def _bg_temp_prune():
        time.sleep(5)
        try:
            if "sentinel_repair" in globals() and sentinel_repair:
                sentinel_repair.prune_stale_temp_files(max_age_hours=1.0)
        except Exception:
            pass
    threading.Thread(target=_bg_temp_prune, daemon=True, name="BgTempPruner").start()

_KV_PREWARMED = False

def prewarm_system_kv_cache():
    global _KV_PREWARMED, llm, SYSTEM_PROMPT
    if _KV_PREWARMED or llm is None:
        return
    try:
        with LLM_LOCK:
            with suppress_stdout_stderr(disable=VERBOSE):
                llm.create_chat_completion(
                    messages=[{"role": "system", "content": SYSTEM_PROMPT}],
                    max_tokens=1
                )
        _KV_PREWARMED = True
    except Exception:
        pass

def ensure_model_ready():
    global MODEL_LOAD_ERROR
    if not _MODEL_INIT_STARTED:
        threading.Thread(target=initialize_model_background, daemon=True, name="EarlyModelLoader").start()
    if not MODEL_READY_EVENT.is_set():
        start_wait = time.time()
        while not MODEL_READY_EVENT.is_set():
            if MODEL_LOAD_ERROR:
                break
            if time.time() - start_wait > 90.0:
                MODEL_LOAD_ERROR = "Model loading timed out after 90 seconds."
                break
            MODEL_READY_EVENT.wait(timeout=0.1)

    if MODEL_LOAD_ERROR and llm is None:
        stop_cold_boot_screen()
        sys.exit(f"\n{COLOR_RED}[CRITICAL ERROR] Failed to load model: {MODEL_LOAD_ERROR}{COLOR_RESET}")

    if llm is not None:
        prewarm_system_kv_cache()



# --- Weather Helper for Query Context ---
WEATHER_CACHE = {"time": 0, "text": ""}

def fetch_weather_cached(city_name=None, api_key=None) -> str:
    global WEATHER_CACHE
    if city_name is None:
        city_name = APP_CONFIG.get("weather", {}).get("city_name", "")
    if api_key is None:
        api_key = APP_CONFIG.get("weather", {}).get("api_key", "")
    now = time.time()
    if now - WEATHER_CACHE["time"] < 1800 and WEATHER_CACHE["text"]:
        return WEATHER_CACHE["text"]
    try:
        encoded_city = urllib.parse.quote(city_name)
        url = f"http://api.openweathermap.org/data/2.5/weather?q={encoded_city}&appid={api_key}&units=imperial"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
            temp = data["main"]["temp"]
            feels_like = data["main"]["feels_like"]
            desc = data["weather"][0]["description"]
            humidity = data["main"]["humidity"]
            wind = data["wind"]["speed"]
            weather_str = f"Weather in {city_name}: {temp}°F (Feels like {feels_like}°F), {desc.capitalize()}, Humidity: {humidity}%, Wind: {wind} mph"
            WEATHER_CACHE["time"] = now
            WEATHER_CACHE["text"] = weather_str
            return weather_str
    except Exception as e:
        return f"Weather unavailable: {e}"

def save_session_summary(*args, **kwargs):
    global llm, messages
    if context_manager and "llm" in globals() and llm is not None and messages:
        try:
            context_manager.save_session_summary(llm, messages, memory_helpers=memory_helpers)
        except Exception:
            pass

atexit.register(save_session_summary)

# --- Context Management & Compaction Delegation ---
def get_safe_context_token_budget(target_llm=None) -> int:
    if context_manager:
        return context_manager.get_safe_context_token_budget(target_llm, APP_CONFIG)
    return 10000

def truncate_message_content(m, max_toks=8000):
    if context_manager:
        return context_manager.truncate_message_content(m, max_toks=max_toks)
    return m

def summarize_older_conversation_turns(target_llm, older_messages):
    if context_manager:
        return context_manager.summarize_older_conversation_turns(target_llm, older_messages)
    return ""

def prune_messages(messages, max_tokens=None, target_llm=None):
    if context_manager:
        return context_manager.prune_messages(messages, max_tokens=max_tokens, target_llm=target_llm)
    return messages, []

def consolidate_pruned_in_background(target_llm, excluded_messages):
    if context_manager:
        context_manager.consolidate_pruned_in_background(target_llm, excluded_messages, memory_helpers=memory_helpers)

def prepare_user_message(user_input: str, multimodal_enabled: bool, time_prefix: str = "") -> dict:
    if context_manager:
        return context_manager.prepare_user_message(user_input, multimodal_enabled, time_prefix=time_prefix, load_media_func=load_media_content)
    return {"role": "user", "content": f"{time_prefix}\n\n{user_input}" if time_prefix else user_input}

def route_query_complexity(user_input: str, messages: list = None) -> dict:
    if intent_router:
        return intent_router.route_query_complexity(user_input, coding_mode=CODING_MODE, messages=messages)
    return {"mode": "FAST", "score": 0.0, "temperature": 0.35, "min_p": 0.12, "max_tokens": None, "skip_thoughts": True}


def stream_and_render_response(llm_arg, messages, chat_handler_arg, verbose=False, routing_config=None, show_progress=True, defer_display=False):
    ensure_model_ready()
    target_llm = llm_arg if llm_arg is not None else llm
    target_chat_handler = chat_handler_arg if chat_handler_arg is not None else chat_handler
    
    if target_llm is None:
        print(f"\n{COLOR_RED}[CRITICAL ERROR] LLM model instance is None.{COLOR_RESET}")
        return "Model not ready.", False

    if routing_config is None:
        routing_config = {"temperature": 0.6, "min_p": 0.05, "max_tokens": None}

    active_chat_handler = None
    if messages:
        has_media = any(
            isinstance(m.get("content"), list) and
            any(isinstance(item, dict) and ("image_url" in item or "audio_url" in item) for item in m["content"])
            for m in messages
        )
        if has_media and not getattr(target_llm, "_v6_remote_backend", False):
            active_chat_handler = target_chat_handler if target_chat_handler is not None else ensure_chat_handler()

    if target_llm is not None:
        target_llm.chat_handler = active_chat_handler
    from helpers.response_metrics import decode_snapshot, response_metrics
    inference_start = time.perf_counter()
    if not verbose and show_progress:output_mode.show_progress('Writing code' if routing_config.get('is_coding') else 'Working',transient=True)
    try:
        if project_copilot and hasattr(project_copilot, "notify_user_active"):
            project_copilot.notify_user_active()
    except Exception:
        pass
    
    # Budgeting runs once inside the model-wide gate, including background callers.
    pruned_msgs = messages

    def _create_stream(msgs):
        with suppress_stdout_stderr(disable=False):
            return target_llm.create_chat_completion(
                messages=msgs,
                max_tokens=routing_config.get("max_tokens"),
                temperature=routing_config.get("temperature", 0.6),
                repeat_penalty=1.05,
                min_p=routing_config.get("min_p", 0.05),
                stop=STOP_TOKENS,
                stream=True,
                **routing_config.get('verification_options', {}),
            )

    def _safe_stream_iter(initial_msgs):
        nonlocal end_decode
        with LLM_LOCK:
            from helpers.mtp_backend import MtpStreamInterrupted
            try:
                yield from _create_stream(initial_msgs)
            except MtpStreamInterrupted:
                yield {"_v6_stream_reset": True}
                yield from _create_stream(initial_msgs)
            end_decode = decode_snapshot(target_llm)


    if defer_display:
        # Generate using the same inference path, but do not expose an unapproved
        # completion, copy it, speak it, or save it before the execution guard.
        end_decode = None
        first_decode = None
        start_time = None
        reply = ""
        target_llm._v6_last_finish_reason = None
        for chunk in _safe_stream_iter(pruned_msgs):
            if chunk.get("_v6_stream_reset"):
                reply = ""
                first_decode = start_time = None
                continue
            if chunk["choices"][0].get("finish_reason"):
                target_llm._v6_last_finish_reason = chunk["choices"][0]["finish_reason"]
            token = chunk["choices"][0]["delta"].get("content", "") or ""
            if token and start_time is None:
                start_time = time.perf_counter()
                first_decode = decode_snapshot(target_llm)
            reply += token
        end_time = time.perf_counter()
        for stop in STOP_TOKENS:
            reply = reply.replace(stop, "")
        target_llm._v6_last_response_metrics = response_metrics(inference_start, start_time, end_time, first_decode, end_decode)
        if project_copilot and hasattr(project_copilot, "notify_user_idle"):
            project_copilot.notify_user_idle()
        return reply.strip(), bool(find_and_execute_tool_calls(reply))

    # Define all tags we want to intercept and filter from display
    THOUGHT_START_TAGS = [
        "<thought>", "<think>", "<|thought>", "<|think>", "<|channel>thought", "<|channel>think",
        "thought:", "thought\n", "thinking process:", "here's a thinking process:", "plan:"
    ]
    THOUGHT_END_TAGS = [
        "</thought>", "</think>", "</|thought>", "<|thought_end|>", "</|think>", "<channel|>", "</channel>", "<|channel|>"
    ]
    TOOL_START_TAGS = ["<<tool:", "<<tool_call:", "<<tool", "<|tool_call>", "call:tool:", "call:tool"]
    TOOL_END_TAGS = ["<<end_tool>>", "<<end_write_file>>", "<tool_call|>", "<|tool_call_end|>", "<|tool_response>", "<tool_response|>"]
    
    ALL_TAGS = THOUGHT_START_TAGS + THOUGHT_END_TAGS + TOOL_START_TAGS + TOOL_END_TAGS

    start_time = None
    first_decode = None
    end_decode = None
    token_count = 0
    reply = ""
    buffer = ""
    in_thought = False
    in_tool = False
    has_printed_header = False
    header_flushed = False
    is_tag_turn = False
    is_coding_turn = bool(routing_config and routing_config.get("is_coding"))

    if is_coding_turn and not verbose:
        pass  # Show the completed code once.
    
    thought_buffer = ""
    printed_thought_len = 0
    pending_display = ""

    def ensure_header(thought=False):
        nonlocal has_printed_header, header_flushed, printed_thought_len
        if not has_printed_header:
            output_mode.clear_progress()
            if thought:
                if output_mode.is_expanded():
                    print(f"\nGemma: \033[36m▶ [Reasoning & Thinking... (press 'e' to collapse)]\033[0m\n{COLOR_GRAY}", end="", flush=True)
                else:
                    print(f"\nGemma: {COLOR_GRAY}[Thinking... (press 'e' to expand)]{COLOR_RESET}", end="", flush=True)
            else:
                print("\nGemma: ", end="", flush=True)
            has_printed_header = True
            header_flushed = True

    def emit_display_text(text):
        nonlocal pending_display, header_flushed, has_printed_header
        if not text or (is_coding_turn and not verbose):
            return
        if header_flushed:
            try:
                print(text, end="", flush=True)
            except UnicodeEncodeError:
                sys.stdout.buffer.write(text.encode('utf-8', errors='replace'))
                sys.stdout.buffer.flush()
        else:
            pending_display += text
            clean_p = pending_display.lstrip()
            is_tag_start = clean_p.startswith(("<", "thought", "call:"))
            if not is_tag_start or len(pending_display) >= 20 or "\n" in pending_display:
                ensure_header()
                try:
                    print(pending_display, end="", flush=True)
                except UnicodeEncodeError:
                    sys.stdout.buffer.write(pending_display.encode('utf-8', errors='replace'))
                    sys.stdout.buffer.flush()
                pending_display = ""

    def flush_thoughts():
        nonlocal thought_buffer
        if (verbose or output_mode.is_expanded()) and thought_buffer.strip() and printed_thought_len == 0:
            print(f"\n{COLOR_GRAY}[Thought Details: {thought_buffer.strip()}]{COLOR_RESET}")
        thought_buffer = ""

    for chunk in _safe_stream_iter(pruned_msgs):
        if chunk.get("_v6_stream_reset"):
            output_mode.debug_print("\n[Backend] Restarting interrupted answer with the original engine.", flush=True)
            reply = buffer = thought_buffer = pending_display = ""
            in_thought = in_tool = has_printed_header = header_flushed = is_tag_turn = False
            start_time = first_decode = end_decode = None
            token_count = 0
            # Total/TTFT include the failed attempt and fallback model load.
            continue
        token = chunk["choices"][0]["delta"].get("content", "")
        if not token:
            continue
            
        if start_time is None:
            start_time = time.perf_counter()
            first_decode = decode_snapshot(target_llm)
            
        reply += token
        token_count += 1
        if (in_thought or in_tool or not has_printed_header) and token_count % 8 == 0:
            if output_mode.check_expand_key():
                if in_thought:
                    if output_mode.is_expanded():
                        unprinted = thought_buffer[printed_thought_len:]
                        print(f"\r\033[2KGemma: \033[36m▶ [Reasoning & Thinking... (press 'e' to collapse)]\033[0m\n{COLOR_GRAY}{unprinted}", end="", flush=True)
                        printed_thought_len = len(thought_buffer)
                    else:
                        print(f"\r\033[2KGemma: {COLOR_GRAY}[Thinking... (press 'e' to expand)]{COLOR_RESET}", end="", flush=True)
        
        if verbose:
            if token_count == 1:
                print("\nGemma: ", end="", flush=True)
            print(token, end="", flush=True)
            continue
            
        buffer += token

        # Dynamic code block detection: if model starts emitting code, switch to clean Working status
        if not is_coding_turn and not verbose and "```" in buffer:
            is_coding_turn = True
            output_mode.debug_print("\r\033[2KGemma: Working...", end="", flush=True)
            has_printed_header = True
            header_flushed = True
            pending_display = ""
        if not has_printed_header and not in_thought and not in_tool:
            clean_b = buffer.lstrip().lower()
            if any(clean_b.startswith(p) for p in THOUGHT_START_TAGS) or "thought:" in clean_b[:30] or "thinking" in clean_b[:30]:
                in_thought = True
                ensure_header(thought=True)
        
        # Process complete tags in the buffer
        while True:
            buffer_lower = buffer.lower()
            earliest_idx = -1
            found_tag = None
            tag_type = None  # "THOUGHT_START", "THOUGHT_END", "TOOL_START", "TOOL_END"
            
            # Find the earliest tag match
            for tag in THOUGHT_START_TAGS:
                idx = buffer_lower.find(tag)
                if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                    earliest_idx = idx
                    found_tag = tag
                    tag_type = "THOUGHT_START"
            for tag in THOUGHT_END_TAGS:
                idx = buffer_lower.find(tag)
                if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                    earliest_idx = idx
                    found_tag = tag
                    tag_type = "THOUGHT_END"
            for tag in TOOL_START_TAGS:
                idx = buffer_lower.find(tag)
                if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                    earliest_idx = idx
                    found_tag = tag
                    tag_type = "TOOL_START"
            for tag in TOOL_END_TAGS:
                idx = buffer_lower.find(tag)
                if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                    earliest_idx = idx
                    found_tag = tag
                    tag_type = "TOOL_END"
                    
            if earliest_idx == -1:
                break  # No complete tags currently in buffer
                
            # Process content before the found tag
            pre_content = buffer[:earliest_idx]
            if pre_content:
                if in_thought:
                    thought_buffer += pre_content
                    if output_mode.is_expanded():
                        unprinted = thought_buffer[printed_thought_len:]
                        if unprinted:
                            print(f"{COLOR_GRAY}{unprinted}{COLOR_RESET}", end="", flush=True)
                            printed_thought_len = len(thought_buffer)
                elif not in_tool and tag_type != "TOOL_START":
                    emit_display_text(pre_content)
                    
            # Transition states based on tag type
            if tag_type == "THOUGHT_START":
                in_thought = True
                ensure_header(thought=True)
            elif tag_type == "THOUGHT_END":
                in_thought = False
                if output_mode.is_expanded() and printed_thought_len > 0:
                    print(f"{COLOR_RESET}\n\nGemma: ", end="", flush=True)
                else:
                    # Clear [Thinking...] and start actual reply header
                    print(f"\r{COLOR_RESET}\033[2KGemma: ", end="", flush=True)
                has_printed_header = True
                header_flushed = True
            elif tag_type == "TOOL_START":
                in_tool = True
                is_tag_turn = True
                if output_mode.is_expanded() and printed_thought_len > 0:
                    print(f"{COLOR_RESET}\n", end="", flush=True)
                # Tool invocation detected: suppress any pre-tool preamble chatter
                pending_display = ""
                if header_flushed:
                    print("\r\033[2K", end="", flush=True)
                    has_printed_header = False
                    header_flushed = False
            elif tag_type == "TOOL_END":
                in_tool = False
                
            # Discard tag and pre_content from buffer
            buffer = buffer[earliest_idx + len(found_tag):]
            
        # If there are no complete tags, print safe prefix of buffer
        # keeping any potential partial tag suffix at the end of the buffer.
        if buffer:
            buffer_lower = buffer.lower()
            printable_part = buffer
            keep_part = ""
            
            # Find if a suffix of buffer is a prefix of any known tag
            for i in range(len(buffer)):
                suffix = buffer_lower[i:]
                if any(tag.startswith(suffix) for tag in ALL_TAGS):
                    printable_part = buffer[:i]
                    keep_part = buffer[i:]
                    break
                    
            if printable_part:
                if in_thought:
                    thought_buffer += printable_part
                    if output_mode.is_expanded():
                        unprinted = thought_buffer[printed_thought_len:]
                        if unprinted:
                            print(f"{COLOR_GRAY}{unprinted}{COLOR_RESET}", end="", flush=True)
                            printed_thought_len = len(thought_buffer)
                elif not in_tool:
                    emit_display_text(printable_part)
                buffer = keep_part

    # Print remaining buffer content
    if buffer:
        if in_thought:
            thought_buffer += buffer
            if output_mode.is_expanded():
                unprinted = thought_buffer[printed_thought_len:]
                if unprinted:
                    print(f"{COLOR_GRAY}{unprinted}{COLOR_RESET}", end="", flush=True)
                    printed_thought_len = len(thought_buffer)
        elif not in_tool and not is_tag_turn:
            flush_thoughts()
            emit_display_text(buffer)
        buffer = ""

    if not is_tag_turn and not in_tool and pending_display:
        flush_thoughts()
        ensure_header()
        print(pending_display, end="", flush=True)
        pending_display = ""

    end_time = time.perf_counter()
    clean_reply = reply
    for stop in STOP_TOKENS:
        clean_reply = clean_reply.replace(stop, "")
    clean_reply = clean_reply.strip()

    # Check if this is a background memory update to suppress status outputs
    tool_calls = find_and_execute_tool_calls(clean_reply) if (is_tag_turn or "manage_memory" in clean_reply) else []
    is_memory_only = len(tool_calls) > 0 and all(tc[0] == "manage_memory" for tc in tool_calls)

    if is_tag_turn and not is_memory_only:
        flush_thoughts()
        if header_flushed:
            print("\r\033[2K", end="", flush=True)
            has_printed_header = False
            header_flushed = False

    if verbose:
        if clean_reply != reply.strip():
            print(f"\r\033[2KGemma: {clean_reply}")
        else:
            print()
    
    clipboard_note = ""
    if not is_coding_turn and not is_tag_turn and not is_memory_only and clean_reply:
        if copy_to_clipboard(clean_reply):
            clipboard_note = " | Copied to clipboard"

    target_llm._v6_last_response_metrics=response_metrics(inference_start,start_time,end_time,first_decode,end_decode)
    if not is_coding_turn and not is_tag_turn and not is_memory_only and start_time and end_time and (end_time - start_time) > 0 and clean_reply:
        metrics = response_metrics(inference_start, start_time, end_time, first_decode, end_decode)
        print('\n'+output_mode.format_speed(metrics,debug=verbose,clipboard_note=clipboard_note))

    try:
        if project_copilot and hasattr(project_copilot, "notify_user_idle"):
            project_copilot.notify_user_idle()
    except Exception:
        pass

    return clean_reply, is_tag_turn

def execute_tools_concurrently(tool_calls, multimodal_enabled, verbose=False, coding_session=None, result_records=None):
    """
    Executes adjacent reads in parallel, preserves mutation barriers and media observations.
    """
    import threading
    import time
    from helpers import output_mode
    from helpers.tool_outcomes import tool_result_is_error
    from helpers.tool_executor import execute_ordered_tool_calls
    
    is_memory_only = all(tc[0] == "manage_memory" for tc in tool_calls)
    
    status_msg = "Working..."
    for tool_name, args in tool_calls:
        if tool_name == "manage_memory":
            continue
        if tool_executor:
            status_msg = tool_executor.get_spinner_status_message(tool_name, args)
        else:
            status_msg = f"Executing {tool_name}..."
        break
        
    spinner_thread = None
    done_event = None
    if not verbose and not is_memory_only and output_mode.is_debug():
        done_event = threading.Event()
        spinner_thread = cli_ui.start_tool_spinner(status_msg, done_event)
    elif verbose:
        for tool_name, args in tool_calls:
            print(f"\n{COLOR_CYAN}[System: Executing tool '{tool_name}' with args {args}...]{COLOR_RESET}")

    def run_single_tool(t_name, t_args):
        t0 = time.perf_counter()
        if not verbose and t_name != 'manage_memory':
            output_mode.show_progress(output_mode.tool_progress(t_name, t_args), transient=True)
        res = coding_session.execute(t_name, t_args, execute_tool) if coding_session else execute_tool(t_name, t_args)
        dur = time.perf_counter() - t0
        is_err = tool_result_is_error(res)
        output_mode.record_tool_activity(1, t_name, t_args, result=res, duration=dur, is_error=is_err)
        return t_name, res

    try:
        # Check action-level purity for each call using tool_executor.is_read_only_tool_call
        def _is_read_only(name, args):
            # Preserve edit-then-verify dependencies in coding batches.
            if coding_session is not None:
                return False
            if tool_executor and hasattr(tool_executor, "is_read_only_tool_call"):
                return tool_executor.is_read_only_tool_call(name, args, registered_tools)
            return False

        if tool_executor:
            results = execute_ordered_tool_calls(tool_calls, run_single_tool, _is_read_only)
        else:
            results = [run_single_tool(name, args) for name, args in tool_calls]
        if result_records is not None:
            result_records.extend(result for _, result in results)
    finally:
        if done_event:
            done_event.set()
        if spinner_thread:
            spinner_thread.join(timeout=0.5)
        if not verbose and not is_memory_only:
            cli_ui.clear_spinner_line()


    observations = []
    media_items = []

    for tool_name, result in results:
        if isinstance(result, str) and "__LOAD_MEDIA_SUCCESS__:" in result:
            from helpers.monitor_capture import load_tool_media
            result, attachments = load_tool_media(result, lambda path: load_media_content(path, multimodal_enabled))
            media_items.extend(attachments)

        if verbose:
            print(f"{COLOR_GREEN}[System: Tool '{tool_name}' execution completed]{COLOR_RESET}")

        # Agentic Reflection Guard: Force model self-correction on tool failures
        is_error = tool_result_is_error(result)
        if isinstance(result, str):
            result = cap_tool_output(result, max_chars=12000)
        reflection_prompt = ""
        if is_error:
            reflection_prompt = (
                f"\n[Agentic Reflection Guard: Tool '{tool_name}' returned an error. "
                f"Analyze the cause of failure, verify parameters/paths, and self-correct with an alternative approach or fix.]"
            )

        observations.append(
            f"<<OBSERVATION:{tool_name}>>\n{result}{reflection_prompt}\n<<END_OBSERVATION>>\n"
            + (f"<|tool_response>{result}{reflection_prompt}<tool_response|>" if coding_session is None else "")
        )

    observation_msg = "\n\n".join(observations)
    return observation_msg, media_items

LAST_CODING_FILE = None

def save_code_block_interaction(reply, user_query, silent=False):
    global LAST_CODING_FILE
    if code_tracker:
        saved = code_tracker.save_code_block_interaction(reply, user_query, script_dir=script_dir, silent=silent)
        if saved:
            LAST_CODING_FILE = saved
        return saved
    return None

def is_coding_query(query: str, coding_mode=None) -> bool:
    if intent_router:
        mode = CODING_MODE if coding_mode is None else coding_mode
        # intent_router.is_coding_query already covers file extensions and test
        # runners; the broader is_coding_task regex fired on any bare "code".
        return intent_router.is_coding_query(query, coding_mode=mode)
    return False

def run_cli_interactive():
    global CODING_MODE, TTS_ENABLED, TTS_VOICE, messages, multimodal_enabled, llm, chat_handler, VERBOSE
    # Ensure the model is loaded once at startup so all subsequent turns are instantaneous
    ensure_model_ready()
    # Stop cold boot screen cleanly and wipe line before welcome banner
    stop_cold_boot_screen()

    # Clear initial "Loading models..." status line cleanly so it does not linger
    try:
        sys.stdout.write("\033[F\033[2K")
        sys.stdout.flush()
    except Exception:
        pass

    if output_mode.is_debug():cli_ui.print_welcome_banner(
        os.path.basename(MODEL_PATH) if MODEL_PATH else "Gemma",
        len(registered_tools),
        is_ready=True
    )
    sys.stdout.flush()

    # Launch background post-startup tasks (pruner, idle vision mount) non-blockingly
    _start_post_startup_background_daemons()

    output_mode.debug_print(f"{COLOR_GREEN}● Ready! Type your prompt or command below:{COLOR_RESET}\n")

    # --- Main CLI Runtime Loop ---
    continuous_voice_mode = False
    auto_code_active = False

    while True:
        if continuous_voice_mode and VOICE_SUPPORT:
            # Wait for TTS to finish speaking before recording again
            interrupted = False
            while voice_helpers.is_tts_playing():
                if msvcrt.kbhit():
                    key = msvcrt.getch()
                    if key in (b'\r', b'\n'):  # Enter key
                        voice_helpers.stop_tts()
                        continuous_voice_mode = False
                        interrupted = True
                        print(f"{COLOR_YELLOW}[System: Continuous voice mode deactivated]{COLOR_RESET}")
                        break
                time.sleep(0.1)
            
            if interrupted:
                continue
            
            transcribed_text = voice_helpers.record_mic_input()
            if not transcribed_text:
                print(f"{COLOR_YELLOW}[System: Continuous voice mode deactivated (empty input or stopped)]{COLOR_RESET}")
                continuous_voice_mode = False
                continue
            print(f"You (Voice): {transcribed_text}")
            user_input = transcribed_text

        else:
            try:
                status_line = network_transfer.transfer_manager.get_progress_status_line()
                if status_line:
                    print(f"\n{status_line}")
                prompt_label = f"{COLOR_GREEN}You:{COLOR_RESET} "
                from helpers import live_code
                user_input = live_code.read_input(prompt_label).strip()

            except (EOFError, KeyboardInterrupt):
                if VOICE_SUPPORT:
                    voice_helpers.stop_tts()
                print("\n\n  Goodbye!")
                break
            except Exception:
                try:
                    user_input = input(f"{COLOR_GREEN}You:{COLOR_RESET} ").strip()
                except (EOFError, KeyboardInterrupt):
                    if VOICE_SUPPORT:
                        voice_helpers.stop_tts()
                    print("\n\n  Goodbye!")
                    break

        input_received_at = time.perf_counter()

        if not user_input:
            continue

        if not user_input.strip().lower().startswith(('/expand', '/working', '/activity')):
            output_mode.clear_recent_activity()

        from helpers import live_code
        if live_code.handle_clear_command(user_input) or live_code.handle_command(user_input):
            continue

        # Stop TTS immediately when user submits input or hits enter
        if VOICE_SUPPORT:
            voice_helpers.stop_tts()

        from helpers.fast_commands import try_execute
        fast_result = try_execute(user_input, messages, execute_tool, registered_tools, received_at=input_received_at)
        if fast_result is not None:
            reply = fast_result["reply"]
            messages.extend([{"role": "user", "content": user_input},
                             {"role": "assistant", "content": f"[Tool result: {fast_result['tool']}] {reply}"}])
            memory_helpers.update_last_interaction_timestamp()
            print(f"\nGemma: {reply}")
            from helpers.command_timing import format_timing
            print(format_timing(fast_result["timing"]))
            # Update idle timers after dispatch, so recap locks cannot delay music.
            try:
                self_training_coder.idle_trainer.notify_user_activity()
                if idle_contemplation and hasattr(idle_contemplation, "contemplation_daemon"):
                    idle_contemplation.contemplation_daemon.notify_user_activity()
            except Exception:
                pass
            if TTS_ENABLED and VOICE_SUPPORT:
                voice_helpers.play_tts(reply)
            continue

        # Check if idle self-training or contemplation ran while user was away
        try:
            idle_recap = self_training_coder.idle_trainer.notify_user_activity()
            if idle_recap:
                output_mode.debug_print(f"\n{COLOR_CYAN}[Idle Self-Training Update]: {idle_recap}{COLOR_RESET}\n")
        except Exception:
            pass

        try:
            if idle_contemplation and hasattr(idle_contemplation, "contemplation_daemon"):
                idle_contemplation.contemplation_daemon.notify_user_activity()
                briefing = idle_contemplation.contemplation_daemon.get_awakening_briefing()
                if briefing:
                    output_mode.debug_print(f"\n{COLOR_MAGENTA}[Cognitive Awakening - Idle Contemplation Report]:{COLOR_RESET}\n{briefing}\n")
        except Exception:
            pass

        if not continuous_voice_mode:
            # If background project or coding task is active, handle any user query via Companion Agent
            if project_copilot and hasattr(project_copilot, "project_board") and project_copilot.project_board.is_active():
                copilot_reply, elapsed_sec, tok_cnt = project_copilot.companion_agent.handle_user_message(user_input, messages)
                print(f"\nGemma: {copilot_reply}")
                if elapsed_sec and tok_cnt and elapsed_sec > 0:
                    # The companion runs on its own CPU model, so the 12B decode
                    # counters never move; report the companion's own rate.
                    companion_metrics={'decode_tokens_per_second':tok_cnt/elapsed_sec,'total_s':elapsed_sec}
                    print(output_mode.format_speed(companion_metrics,debug=VERBOSE))
                if TTS_ENABLED and VOICE_SUPPORT:
                    voice_helpers.play_tts(copilot_reply)
                continue

            # Interactive Slash Commands & Dashboards Handler
            if cli_commands:
                cmd_ctx = {
                    "registered_tools": registered_tools,
                    "CODING_MODE": CODING_MODE,
                    "TTS_ENABLED": TTS_ENABLED,
                    "cli_ui": cli_ui,
                    "sentinel_repair": sentinel_repair,
                    "agentic_loop": agentic_loop,
                    "memory_helpers": memory_helpers,
                    "lora_manager": lora_manager,
                    "self_training_coder": self_training_coder,
                    "deep_research_solver": deep_research_solver,
                    "project_copilot": project_copilot,
                    "fast_weights": fast_weights,
                    "auto_tuner": auto_tuner,
                    "neuroevolution": neuroevolution,
                    "desktop_awareness": desktop_awareness,
                    "network_transfer": network_transfer,
                    "scheduler_helpers": scheduler_helpers,
                    "llm": llm,
                    "messages": messages,
                    "HW_CONFIG": HW_CONFIG,
                    "code_tracker": code_tracker,
                    "script_dir": script_dir,
                    "voice_helpers": voice_helpers if VOICE_SUPPORT else None,
                    "continuous_voice_mode": continuous_voice_mode,
                    "copy_to_clipboard": copy_to_clipboard,
                }
                was_handled, should_exit = cli_commands.handle_slash_command(user_input, cmd_ctx)
                VERBOSE=cmd_ctx.get('VERBOSE',VERBOSE)
                if should_exit:
                    break
                continuous_voice_mode = cmd_ctx.get("continuous_voice_mode", continuous_voice_mode)
                prev_mode = CODING_MODE
                CODING_MODE = cmd_ctx.get("CODING_MODE", CODING_MODE)
                TTS_ENABLED = cmd_ctx.get("TTS_ENABLED", TTS_ENABLED)
                if CODING_MODE != prev_mode:
                    SYSTEM_PROMPT = build_base_system_prompt()
                    if messages and messages[0].get("role") == "system":
                        messages[0]["content"] = SYSTEM_PROMPT
                if cmd_ctx.get("injected_user_input"):
                    user_input = cmd_ctx["injected_user_input"]
                elif was_handled:
                    continue
            else:
                if user_input.lower() in ("exit", "quit"):
                    print("\n  Goodbye!")
                    break
                if user_input.lower() in ("clear", "cls", "/clear", "/cls"):
                    cli_ui.print_clear_screen_banner(registered_tools)
                    continue

            if not user_input:
                continue


        try:
            prev_mode = CODING_MODE
            # Auto-detect mode based on query content
            if is_coding_query(user_input, coding_mode=False):
                if not CODING_MODE:
                    CODING_MODE = True
                    auto_code_active = True
            elif auto_code_active:
                # Auto-enabled coding mode lasts for one coding turn only. Leaving it
                # on routed every later chat message ("go", "wanna try it?") into a
                # new background coding job. /code mode set by the user is untouched.
                CODING_MODE = False
                auto_code_active = False

            # Strip any transient per-turn tool context from prior turns while keeping messages[0] and history intact.
            messages[:] = [m for m in messages if not m.get("_v6_turn_tools") and not m.get("_v6_action_guard")]

            now_str = datetime.datetime.now().strftime("%A, %B %d, %Y, %I:%M %p")
            mode_str = "Coding Helper Mode (rules: focus on precision, edit patches, clean architecture)" if CODING_MODE else "Normal Assistant Mode"
        
            # Session time elapsed tracking
            elapsed_str = memory_helpers.get_time_elapsed_since_last_interaction()
            elapsed_context = f" | Last Interaction: {elapsed_str}"

            # Upcoming scheduled reminders tracking
            pending_reminders = scheduler_helpers.list_reminders()
            schedule_context = f" | Upcoming Reminders: [{pending_reminders.replace('ACTIVE SCHEDULED REMINDERS:', '').strip()}]" if "No active" not in pending_reminders else ""

            # Retrieve context-aware memories dynamically for this query
            direct_media = bool(prompt_builder and prompt_builder.is_direct_media_analysis(user_input))
            memory_context = "" if direct_media else memory_helpers.format_memory_context(user_input)
            if memory_context:
                memory_context = " | " + memory_context.replace("\n", " ")
            
            weather_info = fetch_weather_cached() if re.search(r'\b(weather|forecast|temperature outside)\b', user_input, re.I) else WEATHER_CACHE.get("text", "")
            weather_context = f" | Current Weather: {weather_info}" if "unavailable" not in weather_info else ""

            # Real-time desktop and environmental awareness context (foreground window & hardware telemetry)
            needs_live_awareness = bool(re.search(
                r"\b(desktop|screen|monitor|window|volume|playing|music|hardware|cpu|gpu|vram|active window|what am i|what i'?m|doing|watching|working on|looking at|see what)\b",
                user_input, re.I
            ))
            awareness_context = (desktop_awareness.get_awareness_context_line() if needs_live_awareness
                                 else desktop_awareness.get_cached_awareness_context_line())
            
            subconscious_context = ""
            awakening_directive = ""
            try:
                from helpers import subconscious_engine
                subconscious_engine.subconscious_daemon.notify_user_activity()
                subconscious_context = subconscious_engine.subconscious_daemon.get_context_metadata()
                awakening_note = subconscious_engine.subconscious_daemon.get_awakening_note()
                if awakening_note:
                    awakening_directive = f"\n{awakening_note}"
            except Exception:
                pass

            time_prefix = f"[System Metadata - Time: {now_str} | Active Mode: {mode_str}{elapsed_context}{schedule_context}{awareness_context}{memory_context}{weather_context}{subconscious_context}]"

            # Autonomous Goal Detection (automatically activates for multi-step / batch / compound / explicit goal tasks)
            is_goal, goal_desc = agentic_loop.detect_autonomous_goal(user_input)
            goal_directive = ""
            if is_goal:
                agentic_loop.goal_tracker.set_goal(goal_desc)
                max_turn_steps = getattr(agentic_loop, "MAX_GOAL_STEPS", 30)
                output_mode.debug_print(f"\n{COLOR_CYAN}[GOAL] Autonomous Goal Mode Engaged: Multi-step pipeline activated (up to {max_turn_steps} steps){COLOR_RESET}")
                output_mode.debug_print(f"{COLOR_CYAN}[GOAL] Objective: {goal_desc}{COLOR_RESET}\n")
                goal_directive = "\n" + agentic_loop.build_goal_directive(goal_desc)
            else:
                max_turn_steps = getattr(agentic_loop, "MAX_AGENTIC_STEPS", 8)

            routing_cfg = route_query_complexity(user_input, messages=messages)
            is_action_query = bool(routing_cfg and (routing_cfg.get("is_action") or routing_cfg.get("mode") == "ACTION"))
            if is_action_query:
                fast_hint = "\n[MANDATORY TOOL DIRECTIVE: The user is commanding a PC application, game, GUI menu, device, smart home, or system action. You MUST call the appropriate tool (such as <<TOOL:control_desktop>> with action: open_app, see_and_click, click_screen_coordinate, or see_and_type) immediately. NEVER refuse or claim you cannot open games/apps or interact with their internal menus—execute the first step now and use the returned screenshot observation to click through menus in subsequent steps.]"
            else:
                fast_hint = "\n[Directive: Reply naturally and directly without internal thought tags. Provide complete, full outputs when asked for lyrics, lists, code, or detailed content.]" if routing_cfg.get("skip_thoughts") else ""

            if any(k in user_input.lower() for k in ("list", "everything on there", "all the movies", "scan all the movies", "what movies")):
                fast_hint += "\n[MANDATORY INVENTORY DIRECTIVE: The user wants a direct scan or complete list of files/movies. Autonomously scan all relevant media directories (e.g. both 'Movies (BlueRay)' and 'Movies (DVD)' on Z:\\). When delivering the response, output the actual list of titles directly. NEVER ask narrowing questions like 'Would you like to scan a specific category or look for something specific?'.]"

            # Realtime sub-1s TTFT directive: start generating final answer on token 1 without thoughts or preamble
            realtime_hint = "\n[REALTIME RESPONSE DIRECTIVE: Respond directly and immediately. Do NOT emit internal thinking tags (<thought>) or reasoning preamble. Output your final response starting directly on token 1 for sub-1s realtime TTFT.]"

            coding_directive = ""
            if CODING_MODE:
                coding_directive = "\n[Coding: Inspect relevant source/API evidence; use focused edits and actual verification. Never claim tests that did not run.]"

            # Inject dynamic context and turn-specific tool schemas right before the latest user turn
            # to preserve 100% of the KV cache prefix across messages[0..N-1].
            turn_tool_ctx = (
                prompt_builder.build_turn_tool_context(
                    registered_tools=registered_tools,
                    mode="code" if CODING_MODE else "normal",
                    user_query=user_input,
                    intent_router=intent_router,
                )
                if prompt_builder and hasattr(prompt_builder, "build_turn_tool_context")
                else ""
            )
            if turn_tool_ctx:
                messages.append({"role": "system", "content": turn_tool_ctx, "_v6_turn_tools": True})

            daydream_answer_directive = ""
            if any(p in user_input.lower() for p in ("what are you thinking", "what r u thinking", "what's on your mind", "whats on your mind", "daydream", "subconscious")):
                try:
                    from helpers import subconscious_engine
                    current_t = subconscious_engine.subconscious_daemon.get_current_thought()
                    daydream_answer_directive = f"\n[Subconscious Directives: You have a continuous subconscious inner monologue running in the background on your 2B model. Your current thought is: \"{current_t}\". When asked what you are thinking about right now or what is on your mind, share your current subconscious thought genuinely and naturally!]"
                except Exception:
                    pass

            style_directive = ""
            try:
                from helpers import style_adaptation
                style_adaptation.style_engine.analyze_message(user_input)
                style_directive = style_adaptation.style_engine.get_prompt_directive(user_input)
            except Exception:
                pass

            turn_prefix = f"{time_prefix}{awakening_directive}{daydream_answer_directive}{style_directive}{goal_directive}{coding_directive}{fast_hint}{realtime_hint}"
            user_message = prepare_user_message(user_input, multimodal_enabled, turn_prefix)
            messages.append(user_message)

            # Asynchronous background execution for coding tasks: allows user to type while Gemma works
            is_coding_turn = bool(routing_cfg and routing_cfg.get("is_coding"))
            from helpers.coding_workflow import needs_tools, CodingSession, save_example
            needs_verification_tools = needs_tools(user_input)
            if is_coding_turn and not VERBOSE and not is_goal and not needs_verification_tools:
                live_code.begin(user_input)
                # Live preview is separate from the verified final answer.
                def _on_code_complete(clean_reply, saved_path, task_query=user_input):
                    from helpers import live_code
                    global messages
                    messages[:] = [m for m in messages if not m.get("_v6_turn_tools") and not m.get("_v6_action_guard")]
                    messages.append({"role": "assistant", "content": clean_reply})
                    try:
                        fast_weights.fast_weights.record_interaction_async(task_query, clean_reply)
                        auto_tuner.auto_tuner.record_and_tune_async(task_query, clean_reply, tool_calls=[])
                    except Exception:
                        pass
                    live_code.finish(saved_path, error=clean_reply.startswith('Error:'))
                    live_code.preview(clean_reply)
                    from helpers.coding_output import format_coding_result
                    checks = getattr(project_copilot.smart_boy_worker, "last_verification", None)
                    metrics=getattr(project_copilot.smart_boy_worker,'last_response_metrics',None)
                    safe_print(format_coding_result(clean_reply, saved_path, checks,metrics=metrics,debug=VERBOSE), end="", flush=True)
                    if saved_path and TTS_ENABLED and VOICE_SUPPORT:
                        voice_helpers.play_tts(f"Saved {os.path.basename(saved_path)}.")

                worker_messages = list(messages)
                messages[:] = [m for m in messages if not m.get("_v6_turn_tools") and not m.get("_v6_action_guard")]
                project_copilot.smart_boy_worker.launch_coding_task(
                    user_query=user_input,
                    messages=worker_messages,
                    llm=llm,
                    routing_cfg=routing_cfg,
                    save_fn=lambda reply, query, **kwargs: save_example(reply,query,script_dir),
                    on_complete=_on_code_complete,
                    on_progress=live_code.progress,
                    on_preview=live_code.preview
                )
                continue

            coding_session = CodingSession(user_input) if CODING_MODE else None
            agent_turn = True
            safety_tracker = agentic_loop.LoopSafetyTracker()
            from helpers.action_observation import ActionObservationGuard, calls_for_history
            action_guard = ActionObservationGuard(registered_tools)
            action_guard.install(messages)
            step_count = 0

            while agent_turn:
                step_count += 1
                if step_count > max_turn_steps:
                    output_mode.debug_print(agentic_loop.format_agentic_loop_warning(f"Exceeded max {max_turn_steps} autonomous steps"))
                    print("\nGemma: I couldn't finish that request. Use /debug on for details.")
                    if is_goal:
                        agentic_loop.goal_tracker.clear()
                    break

                routing_cfg['verification_options'] = action_guard.generation_options()
                try:
                    from helpers import subconscious_engine
                    subconscious_engine.subconscious_daemon.pause()
                except Exception:
                    pass
                reply, is_tag_turn = stream_and_render_response(llm, messages, chat_handler, verbose=VERBOSE, routing_config=routing_cfg,show_progress=step_count==1,defer_display=True)
                try:
                    from helpers import subconscious_engine
                    subconscious_engine.subconscious_daemon.resume()
                except Exception:
                    pass

                # Clean reply for history storage: strip scratchpad thoughts to conserve context tokens
                clean_history_reply = re.sub(r"<thought>.*?</thought>", "", reply, flags=re.DOTALL)
                clean_history_reply = re.sub(r"<think>.*?</think>", "", clean_history_reply, flags=re.DOTALL)
                clean_history_reply = re.sub(r"<\|thought\|>.*?<\|thought_end\|>", "", clean_history_reply, flags=re.DOTALL)
                clean_history_reply = re.sub(r"<\|channel>thought.*?<channel\|>", "", clean_history_reply, flags=re.DOTALL)
                clean_history_reply = clean_history_reply.strip()
                if not clean_history_reply:
                    clean_history_reply = reply

                messages.append({"role": "assistant", "content": clean_history_reply})

                if is_goal:
                    agentic_loop.goal_tracker.update_from_text(reply)

                reply, explicit_final = action_guard.prepare_reply(reply)
                tool_calls = [] if explicit_final else find_and_execute_tool_calls(reply, user_query=user_input if step_count == 1 else "")

                if not tool_calls:
                    reply = action_guard.response_contract.normalize(reply)
                    feedback = action_guard.completion_feedback(reply, getattr(llm, '_v6_last_finish_reason', None))
                    if feedback is None:
                        output_mode.clear_progress()
                        safe_print("\nGemma: " + action_guard.incomplete_reply())
                        if is_goal:
                            agentic_loop.goal_tracker.clear()
                        break
                    if feedback:
                        messages[-1]["content"] = "[Proposed completion withheld pending artifact verification.]"
                        messages.append({"role": "user", "content": feedback})
                        continue
                    output_mode.clear_progress()
                    messages[-1]['content'] = reply
                    agent_turn = False
                    if is_goal:
                        output_mode.debug_print(f"\n{COLOR_GREEN}[GOAL] Autonomous Goal Completed in {step_count} step(s): '{goal_desc}'{COLOR_RESET}\n")
                        agentic_loop.goal_tracker.clear()

                    saved_path = None if coding_session and needs_verification_tools else save_code_block_interaction(reply, user_input, silent=True)
                    if saved_path and os.path.exists(saved_path):
                        try:
                            with open(saved_path, "r", encoding="utf-8", errors="ignore") as cf:
                                copy_to_clipboard(cf.read())
                        except Exception:
                            pass
                    is_coding_turn = bool(routing_cfg and routing_cfg.get("is_coding"))
                    if not is_coding_turn and reply.strip():
                        copy_to_clipboard(reply.strip())

                    # Ensure clean single "Gemma:" label by stripping any duplicate speaker prefix emitted by the model
                    display_reply = reply.strip()
                    display_reply = re.sub(r"^(?:gemma|assistant):\s*", "", display_reply, flags=re.IGNORECASE).strip()

                    # Anti-parroting safety guard: ensure Gemma never repeats prior user inputs word-for-word
                    prior_user_turns = []
                    for m in messages:
                        if m.get("role") == "user":
                            c = m.get("content", "")
                            if isinstance(c, str):
                                clean_u = re.sub(r"\[.*?\]", "", c, flags=re.DOTALL).strip().lower()
                                if len(clean_u) >= 4:
                                    prior_user_turns.append(clean_u)
                    if display_reply.lower().strip() in prior_user_turns:
                        if any(w in display_reply.lower() for w in ("what", "thinking", "abt", "rn", "?")):
                            display_reply = "just kicking back and ready whenever you are. what's the move?"
                        else:
                            display_reply = "for sure, i'm with you. what do you want to get into next?"
                        messages[-1]["content"] = display_reply

                    if not VERBOSE:
                        if is_coding_turn:
                            if saved_path:
                                print(f"\nGemma: {display_reply}\n", flush=True)
                            else:
                                clean_r = display_reply
                                for stop in STOP_TOKENS:
                                    clean_r = clean_r.replace(stop, "")
                                clean_r = clean_r.strip()
                                if clean_r:
                                    print(f"\r\033[2KGemma: {clean_r}\n", flush=True)
                        elif is_tag_turn:
                            clean_r = display_reply
                            for stop in STOP_TOKENS:
                                clean_r = clean_r.replace(stop, "")
                            clean_r = clean_r.strip()
                            if clean_r:
                                print(f"\r\033[2KGemma: {clean_r}")
                        else:
                            safe_print("\nGemma: " + display_reply + "\n", flush=True)
                            print(output_mode.format_speed(getattr(llm,'_v6_last_response_metrics',{}),debug=VERBOSE))
                        if is_coding_turn:
                            print(output_mode.format_speed(getattr(llm,'_v6_last_response_metrics',{}),debug=VERBOSE))
                
                    if VERBOSE:
                        safe_print("\nGemma: " + display_reply + "\n", flush=True)
                    if TTS_ENABLED and VOICE_SUPPORT:
                        if is_coding_turn and saved_path:
                            voice_helpers.play_tts(f"Done! Updated {os.path.basename(saved_path)}.")
                        elif not is_coding_turn:
                            voice_helpers.play_tts(reply)
                    try:
                        fast_weights.fast_weights.record_interaction_async(user_input, reply)
                        auto_tuner.auto_tuner.record_and_tune_async(user_input, reply, tool_calls=[])
                    except Exception:
                        pass
                else:
                    if not is_tag_turn and step_count == 1:
                        # Fallback 3 intercepted a plain-text reply/refusal on Step 1:
                        # replace the assistant history entry with the canonical tool block so Step 2 isn't poisoned.
                        print("\r\033[2K", end="", flush=True)
                        synth_blocks = []
                        for t_name, t_args in tool_calls:
                            arg_lines = "\n".join(f"{k}: {v}" for k, v in (t_args or {}).items())
                            synth_blocks.append(f"<<TOOL:{t_name}>>\n{arg_lines}\n<<END_TOOL>>")
                        messages[-1]["content"] = "\n".join(synth_blocks)

                    tool_calls = action_guard.select(tool_calls)
                    messages[-1]["content"] = calls_for_history(tool_calls)
                    for t_name, t_args in tool_calls:
                        safety_tracker.record_call(t_name, t_args)
                        if is_goal:
                            agentic_loop.goal_tracker.record_step(t_name, f"Executed {t_name}")

                    if safety_tracker.is_trapped_in_loop():
                        output_mode.debug_print(agentic_loop.format_agentic_loop_warning("Duplicate tool calls detected"))
                        print("\nGemma: I stopped because the task kept repeating. Use /debug on for details.")
                        if is_goal:
                            agentic_loop.goal_tracker.clear()
                        break

                    is_memory_only = all(tc[0] == "manage_memory" for tc in tool_calls)
                    result_records = []
                    observation_msg, media_items = execute_tools_concurrently(tool_calls, multimodal_enabled, verbose=VERBOSE, coding_session=coding_session, result_records=result_records)
                    observation_msg += "\n" + action_guard.observe(tool_calls, result_records, execute_tool)

                    # Dynamic Loop Circuit Breaker & Consecutive Error Nudge
                    loop_aborted = False
                    for (t_name, t_args), result in zip(tool_calls, result_records):
                        should_abort, steering = safety_tracker.record_tool_result(t_name, t_args, result)
                        if should_abort:
                            output_mode.debug_print(agentic_loop.format_agentic_loop_warning(steering))
                            print("\nGemma: I couldn't complete that action. Use /debug on for details.")
                            if is_goal:
                                agentic_loop.goal_tracker.clear()
                            loop_aborted = True
                            break
                        elif steering:
                            observation_msg += steering

                    if loop_aborted:
                        break

                    from helpers.tool_outcomes import tool_result_is_error
                    if is_memory_only and not action_guard.deferred and not action_guard.pending and not any(tool_result_is_error(r) for r in result_records):
                        # Silently commit memory writes — no need to feed observation back or generate another reply
                        agent_turn = False
                        if is_goal:
                            agentic_loop.goal_tracker.clear()
                        try:
                            fast_weights.fast_weights.record_interaction_async(user_input, reply)
                            auto_tuner.auto_tuner.record_and_tune_async(user_input, reply, tool_calls=tool_calls)
                        except Exception:
                            pass
                    else:
                        if is_goal:
                            observation_msg += (
                                f"\n[Autonomous Goal Progress: Step {step_count}/{max_turn_steps} for '{goal_desc}'. "
                                f"Continue with the appropriate available tools for unfinished subtasks. "
                                f"Check actual results before claiming completion; report unresolved obstacles honestly.]"
                            )
                        if any(k in user_input.lower() for k in ("list", "everything", "all the movies", "scan all", "show me all", "what movies")):
                            observation_msg += (
                                "\n[Directive: The user explicitly requested the file/movie list. Do NOT deflect, truncate to zero items, or ask questions like 'Would you like me to scan a specific category or look for something specific?'. Output the clean, complete list of discovered titles directly now.]"
                            )
                        has_blueray = "Movies (BlueRay)" in observation_msg
                        has_dvd = "Movies (DVD)" in observation_msg
                        if has_blueray and has_dvd and any(k in user_input.lower() for k in ("scan all", "all the movies", "everything", "all movies")):
                            observation_msg += (
                                "\n[Autonomous Media Directive: You discovered both 'Movies (BlueRay)' and 'Movies (DVD)'. Scan both directories before delivering the final response. Call <<TOOL:file_management>> action: list for 'Z:\\Movies (BlueRay)/' and 'Z:\\Movies (DVD)/' now.]"
                            )
                        if media_items and multimodal_enabled:
                            content_payload = [{"type": "text", "text": observation_msg}] + media_items
                            messages.append({"role": "user", "content": content_payload})
                        else:
                            messages.append({"role": "user", "content": observation_msg})

            messages[:] = [m for m in messages if not m.get("_v6_turn_tools") and not m.get("_v6_action_guard")]
            memory_helpers.update_last_interaction_timestamp()
        except Exception as loop_err:
            messages[:] = [m for m in messages if not m.get("_v6_turn_tools") and not m.get("_v6_action_guard")]
            exctype, val, tb = sys.exc_info()
            crash_helpers.record_crash(exctype, val, tb, script_dir, get_gemma_runtime_context)
            output_mode.debug_print(f"\n{COLOR_YELLOW}[System Recovery: Intercepted runtime error ({loop_err}). Diagnostic log saved to crash_log.txt. Restoring session state...]{COLOR_RESET}")
            print("\nGemma: That request failed. Use /debug on for details.")
            time.sleep(0.5)


if __name__ == "__main__":
    run_cli_interactive()
