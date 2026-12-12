"""
system_monitor.py - Proactive Hardware, Storage, GPU, and Transcode Telemetry Tool for V5 AI System.
Reports PC health, GPU temperatures, VRAM, mounted storage, and active background jobs.
"""

import os
import sys
import time
import shutil
import subprocess
import json

name = "system_monitor"
description = (
    "Monitors your PC's hardware health, GPU temperatures, VRAM usage, disk and NAS storage capacity, "
    "and active video transcoding/network transfer jobs. Use this when the user asks for PC stats, "
    "GPU status, storage space (e.g. on C: or Z:), or wants to know if renders/transcodes are running."
)

arguments = """\
  action: The monitoring action to execute. Options:
    stats             - Comprehensive PC telemetry (CPU, RAM, GPU temp/VRAM, Storage, Transcodes)
    gpu_status        - Detailed GPU metrics (temperature, VRAM utilization, power, model)
    storage_check     - Storage space and capacity across all local drives and NAS shares (C:, Z:, etc.)
    active_transcodes - Check active HandBrake, FFmpeg, or media encoding processes and their outputs
"""

def _get_gpu_info():
    """Extracts GPU telemetry using nvidia-smi with safe fallbacks."""
    try:
        cmd = [
            "nvidia-smi",
            "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
            "--format=csv,noheader,nounits"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
        if res.returncode == 0 and res.stdout.strip():
            lines = res.stdout.strip().splitlines()
            gpus = []
            for line in lines:
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 5:
                    name_str = parts[0]
                    temp = parts[1]
                    util = parts[2]
                    mem_used = parts[3]
                    mem_total = parts[4]
                    power = parts[5] if len(parts) > 5 else "N/A"
                    gpus.append({
                        "name": name_str,
                        "temp_c": temp,
                        "utilization": f"{util}%",
                        "vram_used_mb": mem_used,
                        "vram_total_mb": mem_total,
                        "vram_percent": f"{round((float(mem_used)/float(mem_total))*100, 1)}%",
                        "power_w": power
                    })
            return gpus
    except Exception:
        pass

    # Fallback to PyTorch CUDA if available
    try:
        import torch
        if torch.cuda.is_available():
            dev_name = torch.cuda.get_device_name(0)
            mem_alloc = round(torch.cuda.memory_allocated(0) / (1024 ** 2), 1)
            mem_res = round(torch.cuda.memory_reserved(0) / (1024 ** 2), 1)
            total = round(torch.cuda.get_device_properties(0).total_memory / (1024 ** 2), 1)
            return [{
                "name": dev_name,
                "temp_c": "N/A",
                "utilization": "Active",
                "vram_used_mb": mem_res,
                "vram_total_mb": total,
                "vram_percent": f"{round((mem_res / total) * 100, 1)}%",
                "power_w": "N/A"
            }]
    except Exception:
        pass

    return []

def _get_storage_info():
    """Inspect mounted storage available to this process."""
    import psutil

    drives_to_check = dict.fromkeys(part.mountpoint for part in psutil.disk_partitions(all=True) if part.fstype)
    storage_list = []
    
    for d in drives_to_check:
        if os.path.exists(d):
            try:
                usage = shutil.disk_usage(d)
                free_gb = round(usage.free / (1024 ** 3), 1)
                total_gb = round(usage.total / (1024 ** 3), 1)
                used_gb = round(usage.used / (1024 ** 3), 1)
                pct_used = round((usage.used / usage.total) * 100, 1)
                storage_list.append({
                    "drive": d,
                    "free_gb": free_gb,
                    "used_gb": used_gb,
                    "total_gb": total_gb,
                    "percent_used": f"{pct_used}%"
                })
            except Exception:
                pass
    return storage_list

def _get_active_transcodes_and_transfers():
    """Detects active HandBrakeCLI, FFmpeg, or media encoding operations."""
    active_jobs = []
    try:
        import psutil
        encoding_binaries = {"handbrakecli.exe", "handbrake.exe", "ffmpeg.exe", "ffprobe.exe", "makemkvcon.exe", "makemkvcon64.exe"}
        for proc in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info', 'create_time']):
            try:
                pname = proc.info['name'].lower()
                if pname in encoding_binaries:
                    mem_mb = round(proc.info['memory_info'].rss / (1024 * 1024), 1)
                    uptime_min = round((time.time() - proc.info['create_time']) / 60, 1)
                    active_jobs.append({
                        "process": proc.info['name'],
                        "pid": proc.info['pid'],
                        "ram_mb": mem_mb,
                        "running_time_min": uptime_min
                    })
            except Exception:
                pass
    except Exception:
        pass

    # Check network transfer manager
    transfers = []
    try:
        from helpers import network_transfer
        jobs = network_transfer.transfer_manager.list_jobs()
        for j in jobs:
            transfers.append(f"[{j.get('id')}] {j.get('type')}: {os.path.basename(j.get('source', ''))} -> {j.get('destination')} ({j.get('status')})")
    except Exception:
        pass

    return active_jobs, transfers

def execute(args: dict) -> str:
    """Executes the system_monitor tool."""
    action = str(args.get("action", "stats")).lower().strip()
    
    if action in ("gpu", "gpu_status"):
        gpus = _get_gpu_info()
        if not gpus:
            return "[System Monitor]: No dedicated NVIDIA CUDA GPU metrics available."
        lines = ["[GPU Telemetry]:"]
        for g in gpus:
            lines.append(f"  • {g['name']}: {g['temp_c']}°C | VRAM: {g['vram_used_mb']}/{g['vram_total_mb']} MB ({g['vram_percent']}) | Load: {g['utilization']} | Power: {g['power_w']}W")
        return "\n".join(lines)

    elif action in ("storage", "storage_check", "disks"):
        storage = _get_storage_info()
        if not storage:
            return "[System Monitor]: Unable to query disk storage."
        lines = ["[Drive & NAS Storage Telemetry]:"]
        for s in storage:
            lines.append(f"  • {s['drive']}: {s['free_gb']} GB Free / {s['total_gb']} GB Total ({s['percent_used']} used)")
        return "\n".join(lines)

    elif action in ("transcodes", "active_transcodes", "renders", "jobs"):
        encodes, transfers = _get_active_transcodes_and_transfers()
        lines = ["[Active Video Encoding & NAS Transfer Jobs]:"]
        if encodes:
            lines.append("  • Video Encoders Running:")
            for e in encodes:
                lines.append(f"    - {e['process']} (PID {e['pid']}) | Running: {e['running_time_min']}m | RAM: {e['ram_mb']}MB")
        else:
            lines.append("  • No active HandBrake / FFmpeg video encodes running.")
            
        if transfers:
            lines.append("  • Active Network Transfers:")
            for t in transfers:
                lines.append(f"    - {t}")
        else:
            lines.append("  • No active NAS file transfers in queue.")
        return "\n".join(lines)

    else:
        # Full Comprehensive PC Telemetry
        gpus = _get_gpu_info()
        storage = _get_storage_info()
        encodes, transfers = _get_active_transcodes_and_transfers()
        
        # CPU & RAM
        cpu_str = "N/A"
        ram_str = "N/A"
        try:
            import psutil
            cpu_str = f"{psutil.cpu_percent(interval=0.1)}%"
            vmem = psutil.virtual_memory()
            ram_str = f"{vmem.percent}% ({round(vmem.available / (1024**3), 1)} GB free)"
        except Exception:
            pass

        lines = [
            "=== Ambient System & Hardware Telemetry ===",
            f"  • CPU Load      : {cpu_str}",
            f"  • System RAM    : {ram_str}"
        ]

        if gpus:
            for g in gpus:
                lines.append(f"  • GPU ({g['name']}): {g['temp_c']}°C | VRAM: {g['vram_used_mb']}/{g['vram_total_mb']} MB ({g['vram_percent']}) | Load: {g['utilization']}")
        else:
            lines.append("  • GPU           : N/A")

        if storage:
            lines.append("  • Storage:")
            for s in storage:
                lines.append(f"    - {s['drive']}: {s['free_gb']} GB free of {s['total_gb']} GB")

        if encodes:
            lines.append(f"  • Active Transcodes : {len(encodes)} process(es) ({', '.join(e['process'] for e in encodes)})")
        else:
            lines.append("  • Active Transcodes : Idle (0 jobs)")

        if transfers:
            lines.append(f"  • NAS Transfers     : {len(transfers)} active job(s)")

        return "\n".join(lines)
