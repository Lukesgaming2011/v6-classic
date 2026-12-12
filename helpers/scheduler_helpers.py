import os
import json
import time
import re
import datetime
import threading

JOBS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler_jobs.json")
_LOCK = threading.RLock()
_CALLBACKS = []
_JOBS_CACHE = {"sig": None, "jobs": []}

def load_jobs() -> list:
    with _LOCK:
        if not os.path.exists(JOBS_FILE):
            _JOBS_CACHE["sig"] = None
            _JOBS_CACHE["jobs"] = []
            return []
        try:
            st = os.stat(JOBS_FILE)
            sig = (st.st_mtime_ns, st.st_size)
            if _JOBS_CACHE["sig"] == sig:
                return [dict(j) for j in _JOBS_CACHE["jobs"]]
            with open(JOBS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                _JOBS_CACHE["sig"] = sig
                _JOBS_CACHE["jobs"] = [dict(j) for j in data]
                return [dict(j) for j in data]
            return []
        except Exception:
            return []

def save_jobs(jobs: list):
    with _LOCK:
        try:
            temp_file = JOBS_FILE + ".tmp"
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(jobs, f, indent=4)
            os.replace(temp_file, JOBS_FILE)
            st = os.stat(JOBS_FILE)
            _JOBS_CACHE["sig"] = (st.st_mtime_ns, st.st_size)
            _JOBS_CACHE["jobs"] = [dict(j) for j in jobs]
        except Exception:
            _JOBS_CACHE["sig"] = None

def register_notification_callback(cb):
    """Registers a callback function fn(message_text) to notify when a job fires."""
    if cb not in _CALLBACKS:
        _CALLBACKS.append(cb)

def _notify(text: str):
    for cb in _CALLBACKS:
        try:
            cb(text)
        except Exception:
            pass

def parse_time_duration(time_str: str) -> int:
    """Parses time strings like '10s', '5m', '2h', '1d' into seconds."""
    time_str = time_str.strip().lower()
    match = re.match(r"^(\d+)\s*([s|m|h|d])?$", time_str)
    if not match:
        return None
    val = int(match.group(1))
    unit = match.group(2) or "m"
    if unit == "s":
        return val
    elif unit == "m":
        return val * 60
    elif unit == "h":
        return val * 3600
    elif unit == "d":
        return val * 86400
    return val * 60

def add_reminder(time_str: str, task: str) -> str:
    seconds = parse_time_duration(time_str)
    if not seconds:
        return f"Invalid time format '{time_str}'. Use formats like '30s', '15m', '2h'."
        
    fire_time = time.time() + seconds
    timestamp_str = datetime.datetime.fromtimestamp(fire_time).strftime("%I:%M:%S %p")
    
    with _LOCK:
        jobs = load_jobs()
        job_id = str(int(time.time() * 1000))[-6:]
        new_job = {
            "id": job_id,
            "task": task.strip(),
            "fire_time": fire_time,
            "formatted_time": timestamp_str,
            "created_at": datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")
        }
        jobs.append(new_job)
        save_jobs(jobs)
        
    return f"Reminder set [ID: {job_id}]: '{task}' scheduled for {timestamp_str} (in {time_str})."

def list_reminders() -> str:
    with _LOCK:
        jobs = load_jobs()
        if not jobs:
            return "No active reminders or scheduled tasks."
            
        lines = ["ACTIVE SCHEDULED REMINDERS:"]
        now = time.time()
        for j in jobs:
            rem_sec = max(0, int(j["fire_time"] - now))
            lines.append(f"  * ID: {j['id']} | Fire Time: {j['formatted_time']} (in {rem_sec}s) | Task: {j['task']}")
        return "\n".join(lines)

def cancel_reminder(job_id: str) -> str:
    with _LOCK:
        jobs = load_jobs()
        new_jobs = [j for j in jobs if j["id"] != job_id]
        if len(new_jobs) == len(jobs):
            return f"No scheduled reminder found with ID '{job_id}'."
        save_jobs(new_jobs)
        return f"Cancelled reminder ID '{job_id}'."

_SCHEDULER_RUNNING = False

def start_scheduler_loop():
    global _SCHEDULER_RUNNING
    if _SCHEDULER_RUNNING:
        return
    _SCHEDULER_RUNNING = True
    
    def loop():
        while True:
            time.sleep(1)
            now = time.time()
            to_fire = []
            with _LOCK:
                jobs = load_jobs()
                remaining_jobs = []
                for j in jobs:
                    if j["fire_time"] <= now:
                        to_fire.append(j)
                    else:
                        remaining_jobs.append(j)
                if to_fire:
                    save_jobs(remaining_jobs)
                    
            for j in to_fire:
                _notify(f"[REMINDER ALERT - ID {j['id']}] {j['task']}")

    threading.Thread(target=loop, daemon=True).start()
