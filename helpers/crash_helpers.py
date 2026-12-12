import os
import sys
import traceback
import datetime
import platform

def record_crash(exctype, value, tb, script_dir, get_extra_context=None):
    """
    Enhanced crash logger that captures:
    - System environment (Python version, OS platform, CPU count, sys.argv)
    - Runtime context (active model, conversation history size, last prompt, memory status)
    - Full traceback and local variables for every frame in the call stack
    """
    logs_dir = os.path.join(script_dir, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    log_file = os.path.join(logs_dir, "crash_log.txt")
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")
    
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write("\n" + "="*80 + "\n")
            f.write(f"CRASH OCCURRED AT: {timestamp}\n")
            f.write(f"Python Version : {sys.version.split()[0]} ({platform.platform()})\n")
            f.write(f"Exception Type : {exctype.__name__}\n")
            f.write(f"Exception Value: {value}\n\n")
            
            f.write("SYSTEM ENVIRONMENT:\n")
            f.write(f"  CPU Cores    : {os.cpu_count()}\n")
            f.write(f"  Working Dir  : {os.getcwd()}\n")
            f.write(f"  CLI Args     : {sys.argv}\n\n")

            if get_extra_context and callable(get_extra_context):
                try:
                    ctx_info = get_extra_context()
                    if ctx_info and isinstance(ctx_info, dict):
                        f.write("RUNTIME CONTEXT & MODEL STATE:\n")
                        for k, v in ctx_info.items():
                            f.write(f"  {k:20s}: {v}\n")
                        f.write("\n")
                except Exception as ctx_err:
                    f.write(f"  [Failed to fetch extra context: {ctx_err}]\n\n")

            f.write("TRACEBACK:\n")
            try:
                if isinstance(value, BaseException):
                    traceback.print_exception(value, file=f)
                else:
                    traceback.print_exception(exctype, value, tb, file=f)
            except Exception:
                f.write("".join(traceback.format_exception(exctype, value, tb)))
            f.write("\nLOCAL VARIABLES PER STACK FRAME:\n")

            
            curr_tb = tb
            depth = 0
            while curr_tb is not None:
                frame = curr_tb.tb_frame
                func_name = frame.f_code.co_name
                file_name = os.path.basename(frame.f_code.co_filename)
                line_no = curr_tb.tb_lineno
                
                f.write(f"\n--- Frame #{depth}: {func_name}() in [{file_name}:{line_no}] ---\n")
                locals_dict = frame.f_locals
                if not locals_dict:
                    f.write("    (No local variables)\n")
                else:
                    for var_name, var_val in locals_dict.items():
                        if var_name.startswith("__"):
                            continue
                        try:
                            val_repr = repr(var_val)
                            if len(val_repr) > 300:
                                val_repr = val_repr[:300] + f"... [Truncated, len={len(val_repr)}]"
                        except Exception:
                            val_repr = "<Unprintable object>"
                        f.write(f"    {var_name:22s} = {val_repr}\n")
                curr_tb = curr_tb.tb_next
                depth += 1
                
            f.write("="*80 + "\n")

        # Trigger Sentinel Auto-Repair on crash event
        try:
            from helpers import sentinel_repair
            sentinel_repair.log_repair_action(f"Crash Handler Intercept: {exctype.__name__}: {value}", "CRASH_EVENT")
            sentinel_repair.run_full_diagnostics_and_repair()
        except Exception as repair_err:
            print(f"Sentinel Auto-Repair failure during crash handling: {repair_err}", file=sys.stderr)

    except Exception as e:
        print(f"Failed to write detailed crash log: {e}", file=sys.stderr)

