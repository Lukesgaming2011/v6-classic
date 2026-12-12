import os
import sys
import re
import time
import subprocess
import threading
import shutil

# Default movies directory requested by user
DEFAULT_MOVIES_DIR = os.path.expanduser(r"~\Videos\Movies")
MAKEMKV_EXE = r"C:\Program Files (x86)\MakeMKV\makemkvcon64.exe"

# Background ripping state
_rip_lock = threading.Lock()
_active_rips = {}

class RipJob:
    def __init__(self, job_id, disc_id, output_dir):
        self.job_id = job_id
        self.disc_id = disc_id
        self.output_dir = output_dir
        self.status = "queued"  # queued, ripping, completed, failed
        self.progress_percent = 0
        self.current_title = ""
        self.output_files = []
        self.error_message = ""
        self.start_time = None
        self.end_time = None

def get_makemkv_executable():
    if os.path.exists(MAKEMKV_EXE):
        return MAKEMKV_EXE
    alt_paths = [
        r"C:\Program Files\MakeMKV\makemkvcon64.exe",
        r"C:\Program Files (x86)\MakeMKV\makemkvcon.exe",
        "makemkvcon64",
        "makemkvcon"
    ]
    for p in alt_paths:
        if os.path.exists(p) or shutil.which(p):
            return p
    return None

def list_drives():
    exe = get_makemkv_executable()
    if not exe:
        return "Error: MakeMKV CLI executable (makemkvcon64.exe) not found on system."

    try:
        cmd = [exe, "-r", "info", "disc:9999"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        lines = proc.stdout.splitlines()

        drives = []
        for line in lines:
            if line.startswith("DRV:"):
                parts = line.split(",", 6)
                if len(parts) >= 6:
                    drv_idx = parts[0].replace("DRV:", "").strip()
                    visible = parts[3].strip()
                    if visible != "0":
                        name = parts[4].strip('"')
                        disc_title = parts[5].strip('"')
                        drive_letter = parts[6].strip('"') if len(parts) > 6 else ""
                        drives.append({
                            "disc_index": f"disc:{drv_idx}",
                            "drive_letter": drive_letter,
                            "drive_name": name,
                            "disc_title": disc_title or "(Empty or No Title)"
                        })

        if not drives:
            return "No optical drives or media discs currently inserted."

        output = ["=== Optical Drives & Discs Detected ==="]
        for d in drives:
            output.append(f"💿 [{d['disc_index']}] Drive {d['drive_letter']} - {d['drive_name']}")
            output.append(f"   Disc Label: {d['disc_title']}")
        return "\n".join(output)
    except Exception as e:
        return f"Error scanning optical drives with MakeMKV: {e}"

def list_titles(disc_id="disc:0"):
    exe = get_makemkv_executable()
    if not exe:
        return "Error: MakeMKV CLI executable (makemkvcon64.exe) not found."

    try:
        cmd = [exe, "-r", "info", disc_id]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        lines = proc.stdout.splitlines()

        titles = []
        tcount = 0
        for line in lines:
            if line.startswith("TCOUNT:"):
                tcount = int(line.split(":")[1].strip())
            elif line.startswith("TINFO:"):
                parts = line.split(",", 3)
                if len(parts) == 4:
                    t_idx = parts[0].replace("TINFO:", "").strip()
                    attr_id = parts[1].strip()
                    val = parts[3].strip('"')
                    titles.append(f"Title #{t_idx} (Attribute {attr_id}): {val}")

        if not lines:
            return f"No title information returned for '{disc_id}'."

        return f"=== Disc Info for {disc_id} (Total Titles: {tcount}) ===\n" + "\n".join(lines[:25])
    except Exception as e:
        return f"Error reading disc titles for {disc_id}: {e}"

def _rip_worker(job):
    exe = get_makemkv_executable()
    job.start_time = time.time()
    job.status = "ripping"
    os.makedirs(job.output_dir, exist_ok=True)

    try:
        cmd = [exe, "-r", "--noscan", "mkv", job.disc_id, "all", job.output_dir]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        for line in proc.stdout:
            line_str = line.strip()
            if line_str.startswith("PRGV:"):
                parts = line_str.split(":")[1].split(",")
                if len(parts) >= 3:
                    try:
                        curr = float(parts[0])
                        max_val = float(parts[2])
                        if max_val > 0:
                            job.progress_percent = int((curr / max_val) * 100)
                    except Exception:
                        pass
            elif line_str.startswith("MSG:"):
                job.current_title = line_str

        proc.wait()

        if proc.returncode == 0:
            job.status = "completed"
            job.end_time = time.time()

            for f in os.listdir(job.output_dir):
                if f.endswith(".mkv"):
                    fp = os.path.join(job.output_dir, f)
                    if os.path.getmtime(fp) >= job.start_time:
                        job.output_files.append(fp)
        else:
            job.status = "failed"
            job.error_message = f"MakeMKV process exited with return code {proc.returncode}."
            job.end_time = time.time()

    except Exception as e:
        job.status = "failed"
        job.error_message = str(e)
        job.end_time = time.time()

def start_rip(disc_id="disc:0", output_dir=""):
    exe = get_makemkv_executable()
    if not exe:
        return "Error: MakeMKV CLI executable (makemkvcon64.exe) not found on system."

    out_dir = output_dir.strip() if output_dir else DEFAULT_MOVIES_DIR
    out_dir = os.path.abspath(os.path.expanduser(out_dir))

    job_id = f"rip_{int(time.time())}"
    job = RipJob(job_id, disc_id, out_dir)

    with _rip_lock:
        _active_rips[job_id] = job

    t = threading.Thread(target=_rip_worker, args=(job,), daemon=True)
    t.start()

    return (
        f"🎬 [Movie Ripping Started]\n"
        f"  Disc Target : {disc_id}\n"
        f"  Save Folder : {out_dir}\n"
        f"  Status      : Ripping in background thread... Use action 'status' to check progress."
    )

def get_status():
    with _rip_lock:
        if not _active_rips:
            return "No active or recent movie ripping jobs."

        lines = ["=== Movie Ripping Status ==="]
        for job_id, job in _active_rips.items():
            status_icon = "⏳" if job.status in ("queued", "ripping") else ("✅" if job.status == "completed" else "❌")
            lines.append(f"{status_icon} Job [{job_id}]: {job.disc_id} -> {job.output_dir}")
            lines.append(f"   Status: {job.status.capitalize()} | Progress: {job.progress_percent}%")
            if job.output_files:
                lines.append(f"   Output Files ({len(job.output_files)}): {', '.join([os.path.basename(f) for f in job.output_files])}")
            if job.error_message:
                lines.append(f"   Error: {job.error_message}")
        return "\n".join(lines)

def execute_rip_movie_disc(args):
    action = args.get("action", "list_drives").lower().strip()
    disc_id = args.get("disc_id", "").strip() or args.get("drive", "").strip() or "disc:0"
    output_dir = args.get("output_dir", "").strip() or args.get("destination", "").strip() or DEFAULT_MOVIES_DIR

    if action in ("list_drives", "drives", "list"):
        return list_drives()
    elif action in ("list_titles", "titles", "info"):
        return list_titles(disc_id)
    elif action in ("rip", "rip_movie", "convert"):
        return start_rip(disc_id=disc_id, output_dir=output_dir)
    elif action in ("status", "progress"):
        return get_status()
    else:
        return f"Error: Unknown action '{action}'. Supported actions: list_drives, list_titles, rip, status."

tools = {
    "rip_movie_disc": {
        "description": "Rips DVD/Blu-ray movie discs using MakeMKV CLI into high-quality MKV files.",
        "arguments": (
            "  action: Operation to perform (list_drives, list_titles, rip, status). Default is 'list_drives'.\n"
            "  disc_id: Disc target identifier (e.g. 'disc:0' for F:, 'disc:1' for H:). Default is 'disc:0'.\n"
            "  output_dir: Target folder to save MKV movies. Defaults to Videos\\Movies in your home folder."
        ),
        "execute": execute_rip_movie_disc
    }
}
