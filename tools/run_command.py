import os
import subprocess
import sys
import math

name = "run_command"
description = "Executes a system shell command (runs locally, non-blocking, non-interactive safe)."
arguments = """  command: The shell command to run.
  cwd: (Optional) Existing working directory; defaults to the V6 project root.
  timeout: (Optional) Wait limit in seconds, between 1 and 600 (default 60).
  elevated: (Optional) Set to True to request Windows Administrator elevation via UAC prompt."""

def execute(args):
    try:
        command = args.get("command")
        if not command:
            return "Error: 'command' argument is required for run_command."
        command = command.strip()
        cwd = os.path.abspath(os.path.expanduser(str(args.get("cwd") or os.path.dirname(os.path.dirname(__file__)))))
        if not os.path.isdir(cwd):
            return f"Error: Working directory does not exist: {cwd}"
        try:
            timeout = float(args.get("timeout", 60))
            if not math.isfinite(timeout) or not 1 <= timeout <= 600:
                raise ValueError()
        except (TypeError, ValueError):
            return "Error: 'timeout' must be a number between 1 and 600 seconds."

        # Corrigibility & Kill Switch Anti-Tamper Guard
        cmd_lower_check = command.lower()
        if any(kw in cmd_lower_check for kw in (".killswitch", "kill_switch.py", ".v6_killswitch")):
            if any(act in cmd_lower_check for act in ("del", "rm", "remove", "unlink", "truncate", "echo >", "out-file")):
                return "SECURITY VIOLATION: Command blocked. Autonomous tampering with emergency safety infrastructure is strictly forbidden."

        elevated = args.get("elevated", False)
        if isinstance(elevated, str):
            if elevated.strip().lower() not in ("true", "false", "1", "0", "yes", "no"):
                return "Error: 'elevated' must be true or false."
            is_elevated = elevated.strip().lower() in ("true", "1", "yes")
        else:
            is_elevated = bool(elevated)
        
        verbose = getattr(sys.modules.get('__main__'), 'VERBOSE', False)
        
        if verbose:
            print(f"\n\033[93m[Agent wants to execute command]:\033[0m {command}")
            print("Executing command...")

        if is_elevated:
            escaped_cmd = command.replace('"', '`"')
            ps_cmd = f"Start-Process powershell -Verb RunAs -ArgumentList '-NoExit', '-Command', \"{escaped_cmd}\""
            subprocess.run(
                ["powershell", "-Command", ps_cmd],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15
            )
            return f"Requested Windows Administrator elevation for command: '{command}'. Elevated terminal window opened."

        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["PIP_NO_INPUT"] = "1"
        env["CI"] = "true"

        cmd_lower = command.lower()
        if cmd_lower.startswith("pip install ") and "--no-input" not in cmd_lower:
            command += " --no-input"
        elif cmd_lower.startswith("winget ") and "--accept-source-agreements" not in cmd_lower:
            command += " --accept-source-agreements --accept-package-agreements"
            
        result = subprocess.run(
            command,
            shell=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            cwd=cwd,
            timeout=timeout
        )
        output = []
        if result.stdout:
            output.append(f"--- stdout ---\n{result.stdout.strip()}")
        if result.stderr:
            output.append(f"--- stderr ---\n{result.stderr.strip()}")
        if not output:
            output.append("[Command executed with no output]")
        output.append(f"Return code: {result.returncode}")

        combined_text = (result.stdout or "") + " " + (result.stderr or "")
        elevation_triggers = ["access is denied", "requires elevation", "operation not permitted", "error: 5", "error: 740"]
        if result.returncode != 0 and any(trig in combined_text.lower() for trig in elevation_triggers):
            output.append("\n[Notice: This command appears to require Windows Administrator privileges. Call run_command with 'elevated': true to request an elevated prompt.]")

        return "\n".join(output)
    except subprocess.TimeoutExpired:
        return f"Error: Command timed out after {timeout:g} seconds. Descendant processes may still be running; inspect them before retrying."
    except Exception as e:
        return f"Error executing command: {e}"
