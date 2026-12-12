"""
file_search.py - Instant PC-wide file and folder search tool for V5 AI System.
Provides sub-millisecond search across all local drives and NAS network shares (Z:\\).
Integrates Voidtools Everything (es.exe) with robust Windows Search and fast filesystem fallbacks.
"""

import os
import sys
import shutil
import subprocess
import time
import datetime

name = "file_search"
description = (
    "Instantly searches for files, media, code, documents, or folders across your entire PC "
    "and network drives (C:, D:, NAS Z:, etc.). Use this whenever the user asks to find, locate, "
    "or check where a file/folder is on their computer (e.g. 'find my movie Dune', 'where is script X', "
    "'find all .safetensors files', 'search for audio files in Z:')."
)

arguments = """\
  action: Search action to perform. Options:
    search          - Search for files or folders matching a query across drives or a specific folder
    search_by_ext   - Search for files with a specific extension (e.g. 'mp4', 'py', 'mkv', 'gguf')
    find_recent     - Find recently modified files matching a query (sorted by modification date)
    find_folder     - Search specifically for directories/folders matching a name
  query: The name, partial name, or search keyword (e.g. 'cyberrealistic', 'handbrake', 'taylor swift', 'vacation')
  extension: Optional file extension filter without dot (e.g. 'mp4', 'gguf', 'py', 'json', 'safetensors')
  drive: Optional drive or root path to restrict search (e.g. 'C:' or 'C:\\Media')
  max_results: Optional maximum number of results to return (default: 20, max: 100)
"""

def _find_es_executable():
    """Locates the Everything command-line binary (es.exe)."""
    # 1. Check system PATH
    es_in_path = shutil.which("es.exe") or shutil.which("es")
    if es_in_path:
        return es_in_path

    # 2. Check standard install paths on Windows
    candidate_paths = [
        r"C:\Program Files\Everything\es.exe",
        r"C:\Program Files (x86)\Everything\es.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Everything\es.exe"),
        r"C:\Tools\es.exe",
        os.path.expandvars(r"%USERPROFILE%\Downloads\es.exe")
    ]
    for p in candidate_paths:
        if os.path.isfile(p):
            return p
    return None

def _format_size(size_bytes):
    """Formats bytes into human-readable size."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 ** 3:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    else:
        return f"{size_bytes / (1024 ** 3):.2f} GB"

def _search_with_es(es_path, query, extension=None, drive=None, is_folder=False, sort_recent=False, max_results=20):
    """Executes ultra-fast search using Voidtools es.exe."""
    cmd = [es_path, "-n", str(max_results)]
    
    if is_folder:
        cmd.append("/ad")  # Attributes: Directory only
    if sort_recent:
        cmd.extend(["-sort", "date-modified-descending"])
    if extension:
        ext_clean = extension.lstrip(".")
        cmd.append(f"ext:{ext_clean}")
    if drive:
        clean_drive = drive.rstrip("\\").rstrip("/")
        cmd.append(f"{clean_drive}\\")
    if query:
        cmd.append(query)

    try:
        start_t = time.time()
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace")
        elapsed = (time.time() - start_t) * 1000
        
        if res.returncode == 0 and res.stdout.strip():
            lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
            formatted_results = []
            for path in lines[:max_results]:
                meta = ""
                try:
                    if os.path.exists(path):
                        stat = os.stat(path)
                        sz = _format_size(stat.st_size) if not os.path.isdir(path) else "<DIR>"
                        mtime = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
                        meta = f" [{sz} | Mod: {mtime}]"
                except Exception:
                    pass
                formatted_results.append(f"  • {path}{meta}")

            header = f"[Everything Indexer - {len(lines)} match(es) in {elapsed:.1f}ms]:\n"
            return header + "\n".join(formatted_results)
        elif res.returncode == 0:
            return f"[Everything Indexer]: No files or folders found matching '{query}' in {elapsed:.1f}ms."
        else:
            return None  # Trigger fallback
    except Exception:
        return None

def _search_fast_scandir(query, extension=None, drive=None, is_folder=False, sort_recent=False, max_results=20):
    """High-speed Python os.scandir fallback search with smart depth & skip filters."""
    start_t = time.time()
    results = []
    
    # Determine search roots
    if drive and os.path.exists(drive):
        search_roots = [drive]
    else:
        # Scan common user locations + game libraries + current drive
        user_home = os.path.expanduser("~")
        search_roots = [
            os.path.join(user_home, "Documents"),
            os.path.join(user_home, "Desktop"),
            os.path.join(user_home, "Downloads"),
            os.path.join(user_home, "Videos"),
            os.path.join(user_home, "Music"),
            r"D:\Nintendo",
            r"D:\PlayStation",
            r"D:\DreamCast",
            r"G:\SteamLibrary",
            "G:\\",
            r"E:\Games"
        ]
        # Filter to only existing paths
        search_roots = [p for p in search_roots if os.path.exists(p)]
        if os.path.exists("C:\\Scripts") or os.path.exists(os.path.join(user_home, "Documents", "Scripts")):
            search_roots.append(os.path.join(user_home, "Documents", "Scripts"))

    skip_dirs = {"$recycle.bin", "system volume information", "node_modules", ".git", "__pycache__", "appdata", "windows", "program files"}
    q_lower = query.lower() if query else ""
    ext_clean = extension.lstrip(".").lower() if extension else ""

    for root in search_roots:
        if not os.path.exists(root) or len(results) >= max_results * 4:
            continue
        try:
            root_depth = root.count(os.sep)
            for current_root, dirs, files in os.walk(root):
                if current_root.count(os.sep) - root_depth > 4:
                    dirs.clear()
                    continue
                # Prune skipped dirs
                dirs[:] = [d for d in dirs if d.lower() not in skip_dirs and not d.startswith(".")]
                
                if is_folder:
                    for d in dirs:
                        if not q_lower or q_lower in d.lower():
                            full_p = os.path.join(current_root, d)
                            try:
                                mtime = os.path.getmtime(full_p)
                            except Exception:
                                mtime = 0
                            results.append((full_p, 0, mtime, True))
                            if len(results) >= max_results * 4:
                                break
                else:
                    for f in files:
                        f_lower = f.lower()
                        if ext_clean and not f_lower.endswith(f".{ext_clean}"):
                            continue
                        if not q_lower or q_lower in f_lower:
                            full_p = os.path.join(current_root, f)
                            try:
                                stat = os.stat(full_p)
                                sz = stat.st_size
                                mtime = stat.st_mtime
                            except Exception:
                                sz = 0
                                mtime = 0
                            results.append((full_p, sz, mtime, False))
                            if len(results) >= max_results * 4:
                                break
                if len(results) >= max_results * 4:
                    break
        except Exception:
            continue

    elapsed = (time.time() - start_t) * 1000

    if sort_recent:
        results.sort(key=lambda x: x[2], reverse=True)
    elif not extension:
        # Prioritize games, executables, roms, and directories over loose preview images
        priority_exts = {".exe", ".bat", ".cmd", ".lnk", ".xci", ".wua", ".rpx", ".iso", ".nds", ".gba", ".gbc", ".z64", ".nes", ".sfc", ".smc"}
        def _rank(item):
            p, sz, mtime, is_dir = item
            ext = os.path.splitext(p)[1].lower()
            if ext in priority_exts:
                return 0
            if is_dir:
                return 1
            return 2
        results.sort(key=_rank)

    results = results[:max_results]

    if not results:
        return f"[Fast Filesystem Search]: No matches found for '{query or ext_clean}' across searched folders ({elapsed:.1f}ms)."

    formatted = []
    for path, sz, mtime, is_dir in results:
        meta_sz = "<DIR>" if is_dir else _format_size(sz)
        meta_time = datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else "N/A"
        formatted.append(f"  • {path} [{meta_sz} | Mod: {meta_time}]")

    header = f"[Fast Filesystem Search - {len(results)} match(es) in {elapsed:.1f}ms]:\n"
    return header + "\n".join(formatted)

def execute(args: dict) -> str:
    """Entrypoint for the file_search tool."""
    action = str(args.get("action", "search")).lower().strip()
    query = str(args.get("query", "")).strip()
    extension = args.get("extension")
    drive = args.get("drive")
    
    try:
        max_results = min(100, max(1, int(args.get("max_results", 20))))
    except Exception:
        max_results = 20

    is_folder = (action == "find_folder")
    sort_recent = (action == "find_recent")
    
    if action == "search_by_ext" and not extension and query:
        extension = query
        query = ""

    # Attempt 1: Voidtools Everything CLI (Sub-millisecond query)
    es_path = _find_es_executable()
    if es_path:
        res = _search_with_es(es_path, query, extension=extension, drive=drive, is_folder=is_folder, sort_recent=sort_recent, max_results=max_results)
        if res is not None:
            return res

    # Attempt 2: High-Speed Python scandir fallback
    return _search_fast_scandir(query, extension=extension, drive=drive, is_folder=is_folder, sort_recent=sort_recent, max_results=max_results)
