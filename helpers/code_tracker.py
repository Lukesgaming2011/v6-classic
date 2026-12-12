"""
helpers/code_tracker.py - Generated Source Code Extraction, Validation & Auto-Logging.

Handles:
- Extracting multi-line programming blocks from assistant responses
- AST syntax validation for Python files prior to saving
- Automatic destination path detection (from user query or persistent last file)
- Seamless logging into self-training corpus / scratch workspace
"""

import os
import re
import ast
import time
import shutil
import glob
import textwrap
from typing import Optional, Tuple

LAST_CODING_FILE = None

def repair_python_code(code: str) -> Tuple[bool, str, Optional[str]]:
    """
    Validates Python syntax via AST and automatically repairs common LLM glitches
    (accidental outer indentations, leaked markdown banners/fences, trailing incomplete lines).
    Returns: (is_valid: bool, repaired_code: str, error_msg: Optional[str])
    """
    if not code or not code.strip():
        return False, code, "Empty code"

    # 1. Fast path: check valid syntax as-is
    try:
        ast.parse(code)
        return True, code, None
    except SyntaxError as e:
        first_err = str(e)

    # 2. Strip leading markdown or commentary leaked into code block
    lines = code.splitlines()
    while lines and (
        lines[0].strip().startswith("```") or
        lines[0].strip().lower().startswith(("here is", "here's", "sure", "python\n", "#!/usr/bin/env python\n```"))
    ):
        lines.pop(0)

    while lines and lines[-1].strip().startswith("```"):
        lines.pop()

    candidate = "\n".join(lines)
    try:
        ast.parse(candidate)
        return True, candidate, None
    except SyntaxError:
        pass

    # 3. Deduce and strip uniform outer indentation (textwrap.dedent)
    dedented = textwrap.dedent(candidate)
    try:
        ast.parse(dedented)
        return True, dedented, None
    except SyntaxError:
        pass

    # 4. If code ends with an abrupt truncated line (common on token cut-offs), test trimming last line
    if len(lines) > 5:
        trimmed = "\n".join(lines[:-1])
        try:
            ast.parse(trimmed)
            return True, trimmed, None
        except SyntaxError:
            pass

    return False, code, first_err

def save_code_block_interaction(reply: str, user_query: str, script_dir: str = None, silent: bool = False) -> Optional[str]:
    """
    Parses code blocks from assistant replies, validates syntax, and saves to file.
    Returns: file_path if saved, else None.
    """
    global LAST_CODING_FILE
    if not reply or "```" not in reply:
        return None

    blocks = re.findall(r"```(\w+)?\s*(.*?)\s*```", reply, re.DOTALL)
    if not blocks:
        return None

    non_programming = ("bash", "sh", "cmd", "powershell", "shell", "text", "")
    programming_blocks = [b for b in blocks if (b[0] or "").lower() not in non_programming]

    if programming_blocks:
        selected_lang, selected_code = max(programming_blocks, key=lambda b: len(b[1]))
    else:
        selected_lang, selected_code = max(blocks, key=lambda b: len(b[1]))

    if len(selected_code.strip().splitlines()) < 4:
        return None

    lang = (selected_lang or "").lower()
    lang_map = {
        "python": ".py", "py": ".py",
        "javascript": ".js", "js": ".js",
        "typescript": ".ts", "ts": ".ts",
        "html": ".html", "htm": ".html",
        "css": ".css", "json": ".json",
        "c": ".c", "cpp": ".cpp", "c++": ".cpp",
        "csharp": ".cs", "cs": ".cs",
        "rust": ".rs", "rs": ".rs",
        "go": ".go", "golang": ".go"
    }
    ext = lang_map.get(lang, ".txt")

    if not script_dir:
        script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    file_path = None

    # Check for explicit file path or filename in user_query
    path_matches = re.findall(r'([A-Za-z]:\\[^\s"\'<>|]+(?:\.[a-zA-Z0-9_]+)|\b[a-zA-Z0-9_\-./\\]+\.(?:py|js|ts|html|css|json|txt|cpp|c|cs|rs|go|sh|bat|ps1)\b)', user_query)
    if path_matches:
        cand = path_matches[0].strip()
        if os.path.isabs(cand):
            file_path = cand
        else:
            file_path = os.path.join(script_dir, cand)

    if not file_path:
        if LAST_CODING_FILE and os.path.exists(LAST_CODING_FILE):
            if LAST_CODING_FILE.endswith(ext) or "snake" in LAST_CODING_FILE.lower():
                file_path = LAST_CODING_FILE
        if not file_path:
            default_name = f"output{ext}"
            if "snake" in reply.lower() or "snake" in user_query.lower():
                default_name = f"snake_game{ext}"
            file_path = os.path.join(script_dir, default_name)

    # Pre-validate AST syntax and auto-repair if saving Python code
    if file_path.endswith(".py"):
        valid, repaired_code, err = repair_python_code(selected_code)
        if valid:
            if repaired_code != selected_code and not silent:
                print(f"\n\033[33m[System: Python code block syntax automatically repaired and validated via AST.]\033[0m")
            selected_code = repaired_code
        else:
            # Syntax is irreparably invalid: do NOT overwrite the target file!
            draft_path = f"{file_path}.draft.py"
            try:
                os.makedirs(os.path.dirname(os.path.abspath(draft_path)), exist_ok=True)
                with open(draft_path, "w", encoding="utf-8") as f:
                    f.write(selected_code)
                if not silent:
                    print(f"\n\033[31m[System: Python SyntaxError ({err}). Target file preserved; invalid draft isolated at '{draft_path}']\033[0m")
            except Exception:
                if not silent:
                    print(f"\n\033[31m[System: Python SyntaxError ({err}). Overwrite aborted to prevent file corruption.]\033[0m")
            return None

    # Save automatic backup snapshot if overwriting existing file
    if os.path.exists(file_path):
        try:
            hist_dir = os.path.join(os.path.dirname(os.path.abspath(file_path)), ".code_history")
            os.makedirs(hist_dir, exist_ok=True)
            base_fname = os.path.basename(file_path)
            ts = time.strftime("%Y%m%d_%H%M%S")
            backup_fname = f"{base_fname}.{ts}.bak"
            shutil.copy2(file_path, os.path.join(hist_dir, backup_fname))
            # Prune to keep 10 newest backups per file
            existing_backups = sorted(glob.glob(os.path.join(hist_dir, f"{base_fname}.*.bak")))
            if len(existing_backups) > 10:
                for old in existing_backups[:-10]:
                    try: os.remove(old)
                    except Exception: pass
        except Exception:
            pass

    try:
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(selected_code)
        LAST_CODING_FILE = file_path
        if not silent:
            print(f"\n\033[32m[System: Successfully saved code block to '{file_path}']\033[0m")
        return file_path
    except Exception as e:
        if not silent:
            print(f"\n\033[31m[System: Failed to save code block: {e}]\033[0m")
        return None

def rollback_file(file_path: Optional[str] = None, script_dir: Optional[str] = None) -> Tuple[bool, str]:
    """
    Rolls back the target file (or LAST_CODING_FILE) to its most recent .bak snapshot in .code_history.
    Returns: (success: bool, message: str)
    """
    global LAST_CODING_FILE
    target = file_path or LAST_CODING_FILE
    if not target and script_dir:
        cand = os.path.join(script_dir, "output.py")
        if os.path.exists(cand):
            target = cand

    if not target or not os.path.exists(target):
        return False, f"No target file found to roll back (target='{target}')."

    hist_dir = os.path.join(os.path.dirname(os.path.abspath(target)), ".code_history")
    base_fname = os.path.basename(target)
    backups = sorted(glob.glob(os.path.join(hist_dir, f"{base_fname}.*.bak")))
    if not backups:
        return False, f"No previous revision snapshots found for '{base_fname}' in .code_history."

    latest_bak = backups[-1]
    try:
        shutil.copy2(latest_bak, target)
        os.remove(latest_bak)
        return True, f"Successfully rolled back '{base_fname}' to snapshot '{os.path.basename(latest_bak)}'."
    except Exception as e:
        return False, f"Failed to restore backup: {e}"
