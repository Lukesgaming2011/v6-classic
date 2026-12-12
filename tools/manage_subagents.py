import json

name = "manage_subagents"
description = (
    "Start and inspect bounded read-only background workers. File workers list V6 source files, "
    "code workers read or check Python syntax, and research/browser workers read public information. "
    "A generic worker can analyze the supplied task text. Workers share the local model."
)
arguments = """\
  action: The action to perform. Options:
    spawn   - Spawn a read-only worker (requires 'role': generic_worker/file_worker/research_worker/code_worker/browser_worker, 'task': objective)
    status  - List all active and completed background subagents
    await   - Wait for a specific subagent to complete and return its result (requires 'target': subagent_id)
    get     - Get detailed status of a specific subagent (requires 'target': subagent_id)
  role: Subagent worker role (used by 'spawn'): file_worker, research_worker, code_worker, browser_worker.
  task: Subagent objective/task description (used by 'spawn').
  target: Subagent ID (used by 'await' and 'get').
"""

def execute(args: dict) -> str:
    action = args.get("action", "").strip().lower()
    role = args.get("role", "generic_worker").strip()
    task = args.get("task", args.get("query", "")).strip()
    target = args.get("target", args.get("subagent_id", "")).strip()

    try:
        from helpers import subagent_swarm

        if action == "spawn":
            if not task:
                return "Error: 'task' (objective description) is required to spawn a subagent."
            return subagent_swarm.swarm_manager.spawn_subagent(role, task)

        elif action in ("status", "list"):
            subagents = subagent_swarm.swarm_manager.list_subagents()
            if not subagents:
                return "No active or past subagents found."
            
            lines = [f"=== Active Subagent Swarm ({len(subagents)} Workers) ==="]
            for s in subagents:
                status_str = f"[{s['status']}]" if s['status'] != "COMPLETED" else "[COMPLETED]"
                lines.append(f"  * ID: {s['subagent_id']} | Role: {s['role']} | Status: {status_str} ({s['progress']})")

                lines.append(f"    Task: {s['task']}")
                if s['result']:
                    lines.append(f"    Result: {str(s['result'])[:200]}")
            return "\n".join(lines)

        elif action in ("await", "wait"):
            if not target:
                return "Error: 'target' (subagent_id) is required for await."
            return subagent_swarm.swarm_manager.await_subagent(target)

        elif action in ("get", "details"):
            if not target:
                return "Error: 'target' (subagent_id) is required for get."
            sub = subagent_swarm.swarm_manager.get_subagent(target)
            if not sub:
                return f"Error: Subagent '{target}' not found."
            return f"Subagent Details ({target}):\n{json.dumps(sub, indent=2)}"

        else:
            return f"Unknown manage_subagents action '{action}'. Options: spawn, status, await, get."

    except Exception as e:
        return f"Error executing manage_subagents action '{action}': {e}"
