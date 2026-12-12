import os
import sys

# Add repository root to sys.path
script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if script_dir not in sys.path:
    sys.path.append(script_dir)

from helpers import network_transfer

def execute_network_transfer(args):
    action = args.get("action", "move").lower().strip()
    source = args.get("source", "").strip() or args.get("path", "").strip()
    destination = args.get("destination", "").strip() or args.get("target", "").strip()

    source = source[1:-1].strip() if len(source) >= 2 and source[0] == source[-1] and source[0] in "\"'" else source
    destination = destination[1:-1].strip() if len(destination) >= 2 and destination[0] == destination[-1] and destination[0] in "\"'" else destination

    if action in ("move", "copy", "move_to_network", "copy_to_network"):
        if not source:
            return "Error: 'source' (file/folder path) is required for network transfer."
        
        act = "move" if "move" in action else "copy"
        job_id, msg = network_transfer.transfer_manager.submit_transfer(source, destination, action=act)
        if not job_id:
            return msg
        return f"✅ [Network Transfer Started] Job {job_id}. {msg}\nFiles are verified before source cleanup."

    elif action in ("status", "list"):
        jobs = network_transfer.transfer_manager.get_all_jobs()
        if not jobs:
            return "No background network transfers currently running or queued."

        lines = ["=== Background Network Transfers ==="]
        for j in jobs:
            status_symbol = "⏳" if j.status in ("queued", "transferring", "verifying") else ("✅" if j.status == "completed" else "❌")
            pct = int((j.transferred_bytes / j.total_bytes) * 100) if j.total_bytes > 0 else 0
            lines.append(f"{status_symbol} Job [{j.job_id}]: {os.path.basename(j.source)} -> {j.destination}")
            lines.append(f"   Status: {j.status.capitalize()} | Progress: {pct}% ({j.files_completed}/{j.files_total} files)")
            if j.status == "transferring":
                lines.append(f"   Speed: {j.speed_mbps:.1f} MB/s | Current file: {j.current_file}")
            elif j.status == "failed":
                lines.append(f"   Error: {j.error_message}")
        return "\n".join(lines)

    elif action in ("cancel", "stop"):
        job_id = args.get("job_id")
        if job_id:
            if network_transfer.transfer_manager.cancel(job_id):
                return f"Cancel requested for network transfer {job_id}."
            return f"Error: Network transfer {job_id} was not found."
        network_transfer.transfer_manager.cancel_all()
        return "⚠️ Cancel requested for all active network transfers."

    else:
        return f"Error: Unknown action '{action}'. Supported actions: move, copy, status, cancel."

tools = {
    "network_transfer": {
        "description": "Transfers (moves or copies) files/folders to network storage (e.g. Z:\\ or \\\\nas.example\\media) safely in the background with atomic verification, failsafes, and live progress display.",
        "arguments": (
            "  action: The transfer operation (move, copy, status, cancel). Default is 'move'.\n"
            "  job_id: Cancel only this transfer when supplied. Without a job_id, cancel all active transfers.\n"
            "  source: Local file or folder path to transfer.\n"
            "  destination: Network storage path (e.g. Z:\\Videos or \\\\nas.example\\media). If omitted, uses paths.network_dir from local config."
        ),
        "execute": execute_network_transfer
    }
}
