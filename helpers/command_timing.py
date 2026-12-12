"""Per-command timestamps, without timing the user's typing or logging inputs."""
from contextvars import ContextVar
import time

active = ContextVar("v6_command_timing", default=None)

def mark(stage):
    record = active.get()
    if record is not None:
        record["events"].append({"stage": stage, "ms": round((time.perf_counter()-record["received"])*1000, 2)})

def format_timing(record):
    events = record["events"]
    dispatch = next((e["ms"] for e in events if e["stage"] == "executor_start"), None)
    sends = [e["ms"] for e in events if e["stage"] == "player_send"]
    parts = [f"input → tool {dispatch:.0f}ms"] if dispatch is not None else []
    if sends: parts.append(f"input → player command launch {sends[-1]:.0f}ms")
    parts.append(f"total {record['total_ms']:.0f}ms")
    return "[Command timing: " + " | ".join(parts) + "]"
