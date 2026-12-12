import os
import sys
import ast
import json
import time
import gc
import socket
import datetime
import threading
import traceback
import shutil

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
tools_dir = os.path.join(project_dir, "tools")
logs_dir = os.path.join(project_dir, "logs")
os.makedirs(logs_dir, exist_ok=True)
log_file = os.path.join(logs_dir, "auto_repair.log")
crash_file = os.path.join(logs_dir, "crash_log.txt")

_DAEMON_RUNNING = False
_DAEMON_THREAD = None
_LOCK = threading.RLock()

# Color styling for CLI output
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_RESET = "\033[0m"

def log_repair_action(action: str, status: str = "SUCCESS", details: str = ""):
    """Logs an auto-repair action to auto_repair.log with timestamp."""
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] [{status}] {action}"
    if details:
        entry += f" | Details: {details}"
    entry += "\n"
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception as e:
        print(f"{COLOR_RED}[Sentinel Error: Failed to write repair log: {e}]{COLOR_RESET}")

class SentinelDiagnosticEngine:
    """Proactive System Health and Integrity Inspector."""

    _SYNTAX_CACHE = {}  # filepath -> (mtime_ns, size, issue_or_None)
    _JSON_CACHE = {}    # jpath -> (mtime_ns, size, result_dict)
    _SKIP_DIRS = {".git", "__pycache__", "models", "runtime", "logs", "data", "venv", ".venv", "node_modules"}

    @staticmethod
    def check_code_syntax():
        """Scans Python files in project_dir, helpers, and tools for syntax errors using ast.parse with mtime caching."""
        issues = []
        scanned_count = 0
        seen_files = set()
        directories_to_scan = [project_dir, script_dir, tools_dir]
        cache = SentinelDiagnosticEngine._SYNTAX_CACHE
        skip_dirs = SentinelDiagnosticEngine._SKIP_DIRS

        for folder in directories_to_scan:
            if not os.path.exists(folder):
                continue
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if d not in skip_dirs]
                if ".git" in root or "__pycache__" in root:
                    continue
                for file in files:
                    if file.endswith(".py"):
                        filepath = os.path.normpath(os.path.join(root, file))
                        if filepath in seen_files:
                            continue
                        seen_files.add(filepath)
                        scanned_count += 1
                        try:
                            st = os.stat(filepath)
                            sig = (st.st_mtime_ns, st.st_size)
                            cached = cache.get(filepath)
                            if cached is not None and cached[0] == sig[0] and cached[1] == sig[1]:
                                if cached[2] is not None:
                                    issues.append(dict(cached[2]))
                                continue

                            with open(filepath, "r", encoding="utf-8-sig", errors="ignore") as f:
                                code = f.read()
                            ast.parse(code, filename=filepath)
                            cache[filepath] = (sig[0], sig[1], None)
                        except SyntaxError as se:
                            issue = {
                                "file": filepath,
                                "rel_path": os.path.relpath(filepath, project_dir),
                                "line": se.lineno,
                                "error": str(se.msg)
                            }
                            if "sig" in locals():
                                cache[filepath] = (sig[0], sig[1], issue)
                            issues.append(issue)
                        except Exception as e:
                            issue = {
                                "file": filepath,
                                "rel_path": os.path.relpath(filepath, project_dir),
                                "line": 0,
                                "error": f"Read/Parse failure: {e}"
                            }
                            issues.append(issue)
        return {
            "status": "OK" if not issues else "ISSUES_FOUND",
            "scanned": scanned_count,
            "issues": issues
        }

    @staticmethod
    def check_json_integrity():
        """Validates key JSON state files in the system with mtime caching."""
        json_files = [
            os.path.join(script_dir, "memory.json"),
            os.path.join(script_dir, "scheduler_jobs.json"),
            os.path.join(script_dir, "vector_index.json")
        ]
        results = []
        cache = SentinelDiagnosticEngine._JSON_CACHE
        for jpath in json_files:
            rel = os.path.basename(jpath)
            if not os.path.exists(jpath):
                cache.pop(jpath, None)
                results.append({"file": jpath, "name": rel, "status": "MISSING"})
                continue
            try:
                st = os.stat(jpath)
                if st.st_size == 0:
                    cache.pop(jpath, None)
                    results.append({"file": jpath, "name": rel, "status": "CORRUPTED", "error": "Empty file"})
                    continue
                sig = (st.st_mtime_ns, st.st_size)
                cached = cache.get(jpath)
                if cached is not None and cached[0] == sig[0] and cached[1] == sig[1]:
                    results.append(dict(cached[2]))
                    continue
                with open(jpath, "r", encoding="utf-8") as f:
                    json.load(f)
                res_entry = {"file": jpath, "name": rel, "status": "OK", "size_bytes": st.st_size}
                cache[jpath] = (sig[0], sig[1], res_entry)
                results.append(dict(res_entry))
            except json.JSONDecodeError as jde:
                cache.pop(jpath, None)
                results.append({
                    "file": jpath,
                    "name": rel,
                    "status": "CORRUPTED",
                    "error": str(jde),
                    "line": jde.lineno,
                    "col": jde.colno
                })
            except Exception as e:
                cache.pop(jpath, None)
                results.append({"file": jpath, "name": rel, "status": "ERROR", "error": str(e)})
        return results

    @staticmethod
    def check_model_files():
        """Verifies presence and accessibility of model files."""
        candidate_dirs = [
            os.path.join(project_dir, "models"),
            project_dir,
            os.path.join(project_dir, "models", "Gemma 4 Mini"),
            os.path.join(project_dir, "models", "Gemma 4 Mini", "models")
        ]

        cfg_model = "gemma-4-12b-it-Q4_K_M.gguf"
        cfg_clip = "mmproj-BF16.gguf"
        cfg_path = os.path.join(project_dir, "config.json")
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    cdata = json.load(f)
                    cfg_model = cdata.get("system", {}).get("model_filename", cfg_model)
                    cfg_clip = cdata.get("system", {}).get("clip_filename", cfg_clip)
            except Exception:
                pass

        model_path = None
        for candidate_name in [cfg_model, "gemma-4-12b-it-Q4_K_M.gguf", "gemma-4-26B-A4B-it-UD-Q4_K_M.gguf", "gemma-4-E2B-it-Q4_K_M.gguf"]:
            for d in candidate_dirs:
                p = os.path.join(d, candidate_name)
                if os.path.exists(p):
                    model_path = p
                    break
            if model_path:
                break

        clip_path = None
        for candidate_name in [cfg_clip, "mmproj-BF16.gguf"]:
            for d in candidate_dirs:
                p = os.path.join(d, candidate_name)
                if os.path.exists(p):
                    clip_path = p
                    break
            if clip_path:
                break

        models = {}
        if model_path and os.path.exists(model_path):
            sz_gb = os.path.getsize(model_path) / (1024 ** 3)
            models["Primary LLM"] = {"status": "OK", "path": model_path, "size_gb": round(sz_gb, 2), "name": os.path.basename(model_path)}
        else:
            models["Primary LLM"] = {"status": "MISSING", "path": os.path.join(project_dir, "models", cfg_model), "size_gb": 0}

        if clip_path and os.path.exists(clip_path):
            sz_gb = os.path.getsize(clip_path) / (1024 ** 3)
            models["Multimodal Vision Projector"] = {"status": "OK", "path": clip_path, "size_gb": round(sz_gb, 2), "name": os.path.basename(clip_path)}
        else:
            models["Multimodal Vision Projector"] = {"status": "MISSING", "path": os.path.join(project_dir, "models", cfg_clip), "size_gb": 0}

        return models

    @staticmethod
    def check_resource_health():
        """Checks system resource health (RAM, CPU, GPU telemetry, and background jobs) using cached telemetry."""
        resource_stats = {
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "garbage_objects": sum(gc.get_count())
        }

        # Test API server port 8000
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.25)
        api_online = sock.connect_ex(("127.0.0.1", 8000)) == 0
        sock.close()
        resource_stats["api_server_active"] = api_online

        # Reuse cached ambient hardware telemetry from desktop_awareness to avoid redundant subprocesses/process_iter
        try:
            from helpers import desktop_awareness
            hw = desktop_awareness.get_ambient_hardware_summary(cache_ttl_sec=30.0)
            resource_stats["ram_percent"] = hw.get("ram_percent", "N/A")
            total_gb = hw.get("ram_total_gb", 0.0)
            used_gb = hw.get("ram_used_gb", 0.0)
            resource_stats["ram_available_mb"] = round(max(0.0, total_gb - used_gb) * 1024, 2)
            resource_stats["cpu_percent"] = hw.get("cpu_percent", 0.0)
            resource_stats["active_transcodes"] = hw.get("active_transcodes", 0)
            if hw.get("gpu_temp_c") is not None:
                resource_stats["gpu_temp_c"] = str(hw["gpu_temp_c"])
                resource_stats["gpu_vram_used_mb"] = str(hw.get("gpu_mem_used_mb", 0))
                resource_stats["gpu_vram_total_mb"] = str(hw.get("gpu_mem_total_mb", 0))
            return resource_stats
        except Exception:
            pass

        # Fallback if desktop_awareness is unavailable
        try:
            import psutil
            mem = psutil.virtual_memory()
            resource_stats["ram_percent"] = mem.percent
            resource_stats["ram_available_mb"] = round(mem.available / (1024 * 1024), 2)
            resource_stats["cpu_percent"] = psutil.cpu_percent(interval=None)
            resource_stats["active_transcodes"] = 0
        except Exception:
            resource_stats["ram_percent"] = "N/A"
            resource_stats["active_transcodes"] = 0

        return resource_stats

    @staticmethod
    def check_crash_logs():
        """Parses crash_log.txt for total crash count and recent crashes."""
        if not os.path.exists(crash_file):
            return {"crash_log_exists": False, "crash_count": 0}
        try:
            with open(crash_file, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            occurrences = content.count("CRASH OCCURRED AT:")
            return {
                "crash_log_exists": True,
                "crash_count": occurrences,
                "log_size_bytes": os.path.getsize(crash_file)
            }
        except Exception as e:
            return {"crash_log_exists": True, "error": str(e)}


class SentinelAutoRepairEngine:
    """Self-Healing Remediation and Auto-Repair Handler."""

    @staticmethod
    def repair_corrupted_json(filepath: str, error_info: str = ""):
        """Restores or auto-heals corrupted JSON state files."""
        if not os.path.exists(filepath):
            return False, "File does not exist"

        filename = os.path.basename(filepath)
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = f"{filepath}.bak_{timestamp}"

        try:
            # Create timestamped backup
            shutil.copy2(filepath, backup_path)
            log_repair_action(f"Backup created for corrupted {filename}", "INFO", f"Backup: {backup_path}")

            # Define standard default structures
            default_structures = {
                "memory.json": {"user_profile": {}, "conversations": [], "notes": []},
                "scheduler_jobs.json": [],
                "vector_index.json": {"documents": [], "embeddings": []}
            }

            default_data = default_structures.get(filename, {})

            # Attempt recovery: read content and strip trailing commas or broken syntax if possible
            repaired_data = None
            try:
                with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                    raw_text = f.read()

                # Basic regex clean trailing commas before closing braces/brackets
                cleaned_text = raw_text.strip()
                cleaned_text = cleaned_text.replace(",}", "}").replace(",]", "]")
                repaired_data = json.loads(cleaned_text)
                log_repair_action(f"Auto-fixed syntax formatting in {filename}", "SUCCESS")
            except Exception:
                # Fallback to default safe schema structure
                repaired_data = default_data
                log_repair_action(f"Reset {filename} to clean safe structural schema", "WARNING", f"Error: {error_info}")

            # Write clean data back
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(repaired_data, f, indent=2)

            return True, f"Repaired {filename} (Backup saved: {os.path.basename(backup_path)})"

        except Exception as e:
            msg = f"Failed to repair JSON {filename}: {e}"
            log_repair_action(f"JSON Repair Error on {filename}", "FAILED", msg)
            return False, msg

    @staticmethod
    def repair_missing_structure():
        """Ensures essential folders and default state files exist."""
        actions_taken = []
        for folder in [script_dir, tools_dir]:
            if not os.path.exists(folder):
                os.makedirs(folder, exist_ok=True)
                actions_taken.append(f"Created missing directory: {folder}")
                log_repair_action(f"Created missing directory {os.path.basename(folder)}")

        # Ensure default JSON state files exist
        defaults = {
            "memory.json": {"user_profile": {}, "conversations": [], "notes": []},
            "scheduler_jobs.json": [],
            "vector_index.json": {"documents": [], "embeddings": []}
        }

        for fname, default_content in defaults.items():
            fpath = os.path.join(script_dir, fname)
            if not os.path.exists(fpath) or os.path.getsize(fpath) == 0:
                try:
                    with open(fpath, "w", encoding="utf-8") as f:
                        json.dump(default_content, f, indent=2)
                    actions_taken.append(f"Initialized default {fname}")
                    log_repair_action(f"Initialized default schema for {fname}")
                except Exception as e:
                    actions_taken.append(f"Failed to initialize {fname}: {e}")

        return actions_taken

    @staticmethod
    def cleanup_stale_locks_and_memory():
        """Performs routine memory collection and stale temporary artifact removal."""
        maintenance = []
        collected = gc.collect()
        if collected > 0:
            maintenance.append(f"Garbage collector freed {collected} objects")

        # Automatic stale temporary artifact removal (media older than 30 mins)
        prune_res = prune_stale_temp_files(max_age_hours=0.5)
        if prune_res["removed_count"] > 0:
            maintenance.append(f"Pruned {prune_res['removed_count']} stale temp file(s) ({prune_res['freed_str']} freed)")

        return maintenance

    @staticmethod
    def repair_stale_locks_and_memory():
        """Flushes memory garbage collection and cleans up stale lock/temp files (backward-compatible alias)."""
        return SentinelAutoRepairEngine.cleanup_stale_locks_and_memory()

def prune_stale_temp_files(max_age_hours: float = 2.0, force: bool = False) -> dict:
    """
    Safely scans and removes temporary screenshots, webcam frames,
    browser snapshots, audio buffers, and .tmp artifacts across project dirs.
    """
    import tempfile
    now = time.time()
    max_age_sec = max_age_hours * 3600.0
    removed_files = []
    freed_bytes = 0

    scan_dirs = [project_dir, script_dir, tools_dir]
    temp_dir = tempfile.gettempdir()

    temp_patterns = ("temp_", "whisper_temp_", "screen_cap_", "tmp_")
    temp_extensions = (".tmp", ".part.tmp")

    for folder in scan_dirs:
        if not os.path.exists(folder):
            continue
        try:
            for fname in os.listdir(folder):
                fpath = os.path.join(folder, fname)
                if not os.path.isfile(fpath):
                    continue

                fname_lower = fname.lower()
                is_temp = (
                    any(fname_lower.startswith(prefix) for prefix in temp_patterns) or
                    any(fname_lower.endswith(ext) for ext in temp_extensions)
                )

                if not is_temp or fname_lower in ("config.json", "crash_log.txt", "auto_repair.log"):
                    continue

                try:
                    f_mtime = os.path.getmtime(fpath)
                    if force or (now - f_mtime) >= max_age_sec:
                        f_size = os.path.getsize(fpath)
                        os.remove(fpath)
                        freed_bytes += f_size
                        rel = os.path.relpath(fpath, project_dir)
                        removed_files.append(rel)
                except Exception:
                    pass
        except Exception:
            pass

    # Also clean orphaned whisper/gemma temp audio in OS tempdir
    if os.path.exists(temp_dir):
        try:
            for fname in os.listdir(temp_dir):
                fname_lower = fname.lower()
                if fname_lower.startswith(("whisper_temp_", "gemma_temp_")) and fname_lower.endswith((".wav", ".mp3", ".tmp")):
                    fpath = os.path.join(temp_dir, fname)
                    if os.path.isfile(fpath):
                        try:
                            f_mtime = os.path.getmtime(fpath)
                            if force or (now - f_mtime) >= max_age_sec:
                                f_size = os.path.getsize(fpath)
                                os.remove(fpath)
                                freed_bytes += f_size
                                removed_files.append(f"temp:{fname}")
                        except Exception:
                            pass
        except Exception:
            pass

    if freed_bytes >= 1024 * 1024:
        freed_str = f"{freed_bytes / (1024 * 1024):.2f} MB"
    elif freed_bytes >= 1024:
        freed_str = f"{freed_bytes / 1024:.1f} KB"
    else:
        freed_str = f"{freed_bytes} bytes"

    return {
        "removed_count": len(removed_files),
        "removed_files": removed_files,
        "freed_bytes": freed_bytes,
        "freed_str": freed_str
    }


def run_full_diagnostics_and_repair():
    """Performs a full diagnostic cycle and automatically repairs any discovered issues."""
    with _LOCK:
        diag = SentinelDiagnosticEngine()
        repair = SentinelAutoRepairEngine()

        repairs_performed = []

        # 1. Structural integrity check
        struct_actions = repair.repair_missing_structure()
        if struct_actions:
            repairs_performed.extend(struct_actions)

        # 2. Syntax check
        syntax_res = diag.check_code_syntax()

        # 3. JSON integrity check
        json_res = diag.check_json_integrity()
        for jitem in json_res:
            if jitem["status"] in ("CORRUPTED", "MISSING"):
                ok, msg = repair.repair_corrupted_json(jitem["file"], jitem.get("error", ""))
                repairs_performed.append(msg)

        # 4. Memory & resource cleanup (routine maintenance, not counted as fault repairs)
        maintenance_actions = repair.cleanup_stale_locks_and_memory()
        try:
            from helpers import memory_helpers
            recon = memory_helpers.reconcile_and_deduplicate_memories()
            if recon.get("archived_count", 0) > 0:
                maintenance_actions.append(f"Memory Reconciler: Archived {recon['archived_count']} duplicate/superseded facts.")
        except Exception:
            pass

        # Build comprehensive health status
        model_res = diag.check_model_files()
        res_health = diag.check_resource_health()
        crash_res = diag.check_crash_logs()

        health_score = 100
        if syntax_res["status"] != "OK":
            health_score -= 20 * len(syntax_res["issues"])
        for item in json_res:
            if item["status"] != "OK":
                health_score -= 15
        for m_name, m_info in model_res.items():
            if m_info["status"] != "OK":
                health_score -= 30
        health_score = max(0, health_score)

        report = {
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "health_score": health_score,
            "status": "HEALTHY" if health_score >= 80 else ("DEGRADED" if health_score >= 50 else "CRITICAL"),
            "code_syntax": syntax_res,
            "json_state": json_res,
            "model_files": model_res,
            "resources": res_health,
            "crashes": crash_res,
            "repairs_executed": repairs_performed,
            "maintenance_executed": maintenance_actions
        }

        if repairs_performed:
            log_repair_action("Full Auto-Repair Diagnostic Run completed", "SUCCESS", f"Repairs: {len(repairs_performed)} ({'; '.join(repairs_performed)})")

        return report


_LAST_INFERENCE_BEAT = time.time()
_INFERENCE_IN_PROGRESS = False

def record_inference_heartbeat():
    """Call during LLM inference streaming to notify Watchdog that generation is active."""
    global _LAST_INFERENCE_BEAT, _INFERENCE_IN_PROGRESS
    _LAST_INFERENCE_BEAT = time.time()
    _INFERENCE_IN_PROGRESS = True

def clear_inference_heartbeat():
    """Call when LLM inference completes."""
    global _INFERENCE_IN_PROGRESS
    _INFERENCE_IN_PROGRESS = False

def check_watchdog_heartbeat(timeout_threshold: float = 90.0):
    """Monitors if inference has been frozen for too long and flushes locks/memory."""
    global _INFERENCE_IN_PROGRESS, _LAST_INFERENCE_BEAT
    if _INFERENCE_IN_PROGRESS and (time.time() - _LAST_INFERENCE_BEAT > timeout_threshold):
        log_repair_action(f"Watchdog Alert: Inference freeze detected (> {timeout_threshold}s). Resetting locks.", "WARNING")
        _INFERENCE_IN_PROGRESS = False
        gc.collect()
        return True, "Watchdog unblocked frozen inference state and flushed GC."
    return False, "Heartbeat healthy."

def _sentinel_daemon_loop(interval: int = 180, initial_delay: int = 20):
    """Background monitoring daemon loop."""
    global _DAEMON_RUNNING
    log_repair_action(f"Proactive Sentinel Daemon started (interval={interval}s, initial_delay={initial_delay}s)")

    # Defer initial deep codebase scan so cold boot and model loading have 100% disk/CPU bandwidth
    if initial_delay > 0:
        for _ in range(int(initial_delay * 10)):
            if not _DAEMON_RUNNING:
                return
            time.sleep(0.1)

    while _DAEMON_RUNNING:
        try:
            # Watchdog heartbeat check
            stuck, wd_msg = check_watchdog_heartbeat()
            if stuck:
                log_repair_action(f"Watchdog: {wd_msg}", "WARNING")

            report = run_full_diagnostics_and_repair()
            
            # Print to console ONLY if there are code syntax errors or CRITICAL health degradation
            if report["code_syntax"]["issues"]:
                print(f"\n{COLOR_RED}[Sentinel Warning: Detected {len(report['code_syntax']['issues'])} syntax error(s) in codebase]{COLOR_RESET}")
                for err in report["code_syntax"]["issues"]:
                    print(f"  {COLOR_RED}↳ {err['rel_path']}:{err['line']} - {err['error']}{COLOR_RESET}")
            elif report["status"] == "CRITICAL":
                print(f"\n{COLOR_RED}[Sentinel Alert: System status CRITICAL ({report['health_score']}/100)]{COLOR_RESET}")

        except Exception as e:
            log_repair_action("Sentinel Daemon Loop Error", "ERROR", str(e))
        time.sleep(interval)




def start_sentinel_daemon(interval: int = 180, initial_delay: int = 20):
    """Starts the Sentinel background daemon thread if not already running."""
    global _DAEMON_RUNNING, _DAEMON_THREAD
    if _DAEMON_RUNNING:
        return
    _DAEMON_RUNNING = True
    _DAEMON_THREAD = threading.Thread(target=_sentinel_daemon_loop, args=(interval, initial_delay), daemon=True, name="SentinelRepairDaemon")
    _DAEMON_THREAD.start()


def stop_sentinel_daemon():
    """Stops the Sentinel daemon thread."""
    global _DAEMON_RUNNING
    _DAEMON_RUNNING = False
