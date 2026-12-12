import os
import sys
import ast
import traceback
import datetime
import importlib.util

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
tools_dir = os.path.join(project_dir, "tools")

if project_dir not in sys.path:
    sys.path.append(project_dir)

from helpers import live_reloader
from helpers import sentinel_repair

def validate_python_code(code_string: str, filepath: str = "<patch>"):
    """
    Validates Python code syntax using ast.parse.
    Returns (is_valid, error_message, line_number)
    """
    try:
        ast.parse(code_string, filename=filepath)
        return True, "", 0
    except SyntaxError as se:
        return False, f"SyntaxError: {se.msg}", se.lineno or 0
    except Exception as e:
        return False, f"ParseError: {e}", 0

def apply_tool_patch(tool_name: str, patched_code: str):
    """
    Validates patched code with AST, writes to tool file, and hot-reloads via live_reloader.
    """
    target_file = os.path.join(tools_dir, f"{tool_name}.py")
    if not os.path.exists(target_file):
        # Also check if tool_name is full filename
        if not tool_name.endswith(".py"):
            target_file = os.path.join(tools_dir, tool_name)

    if not os.path.exists(target_file):
        msg = f"Auto-Patcher Error: Tool file '{tool_name}' not found at {target_file}"
        sentinel_repair.log_repair_action("Auto-Patch Attempt", "FAILED", msg)
        return False, msg

    # Validate AST syntax before modifying disk
    is_valid, err_msg, line_no = validate_python_code(patched_code, target_file)
    if not is_valid:
        msg = f"AST Validation Failed for '{tool_name}': {err_msg} at line {line_no}"
        sentinel_repair.log_repair_action("Auto-Patch Rejected", "BLOCKED", msg)
        return False, msg

    # Create timestamped backup before patching
    backup_file = f"{target_file}.bak_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    try:
        with open(target_file, "r", encoding="utf-8") as f:
            original_code = f.read()
        with open(backup_file, "w", encoding="utf-8") as f:
            f.write(original_code)
    except Exception as e:
        sentinel_repair.log_repair_action("Auto-Patch Backup Error", "WARNING", str(e))

    # Save patched code
    try:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(patched_code)

        # Trigger live reload
        live_reloader._reload_modified_file(target_file)
        sentinel_repair.log_repair_action(f"Successfully auto-patched tool '{tool_name}'", "SUCCESS", f"Backup: {os.path.basename(backup_file)}")
        return True, f"Successfully patched and hot-reloaded tool '{tool_name}'."
    except Exception as e:
        msg = f"Failed to write patch to '{tool_name}': {e}"
        sentinel_repair.log_repair_action("Auto-Patch Write Error", "FAILED", msg)
        return False, msg
