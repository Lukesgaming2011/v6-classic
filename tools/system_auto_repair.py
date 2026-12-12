import os
import sys
import json

# Add parent directory so helpers can be imported seamlessly
script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.append(project_dir)

from helpers import sentinel_repair

name = "system_auto_repair"
description = "Runs the Proactive System Auto-Repair Sentinel to inspect system health, code syntax, JSON state files, memory leaks, resource deadlocks, and execute self-healing repairs."
arguments = """  mode: Optional mode - 'full' (scan & repair all, default), 'diagnose' (read-only audit), 'repair_json' (fix corrupted data), 'clean_memory' (flush GC and stale temp files)."""

def execute(args):
    mode = args.get("mode", "full").strip().lower() if args else "full"

    if mode == "diagnose":
        diag = sentinel_repair.SentinelDiagnosticEngine()
        syntax_res = diag.check_code_syntax()
        json_res = diag.check_json_integrity()
        model_res = diag.check_model_files()
        res_health = diag.check_resource_health()
        crash_res = diag.check_crash_logs()

        summary = {
            "mode": "diagnose (read-only)",
            "code_syntax_status": syntax_res["status"],
            "syntax_issues_count": len(syntax_res["issues"]),
            "syntax_issues": syntax_res["issues"],
            "json_state_status": json_res,
            "models": model_res,
            "resources": res_health,
            "crashes": crash_res
        }
        return json.dumps(summary, indent=2)

    elif mode == "repair_json":
        repair = sentinel_repair.SentinelAutoRepairEngine()
        diag = sentinel_repair.SentinelDiagnosticEngine()
        json_res = diag.check_json_integrity()
        actions = []
        for jitem in json_res:
            if jitem["status"] in ("CORRUPTED", "MISSING"):
                ok, msg = repair.repair_corrupted_json(jitem["file"], jitem.get("error", ""))
                actions.append(msg)
            else:
                actions.append(f"{jitem['name']}: Already Healthy (OK)")
        return "JSON Auto-Repair Summary:\n" + "\n".join(actions)

    elif mode == "clean_memory":
        repair = sentinel_repair.SentinelAutoRepairEngine()
        actions = repair.repair_stale_locks_and_memory()
        return "Memory & Resource Sanitization Summary:\n" + "\n".join(actions)

    else:
        # Full scan and repair
        report = sentinel_repair.run_full_diagnostics_and_repair()
        output_lines = [
            f"=== Proactive Auto-Repair Sentinel Report ===",
            f"Timestamp    : {report['timestamp']}",
            f"Health Score : {report['health_score']}/100 ({report['status']})",
            f"Syntax Status: Scanned {report['code_syntax']['scanned']} files, {len(report['code_syntax']['issues'])} issue(s)",
            f"Resource RAM : {report['resources'].get('ram_percent', 'N/A')}% (API Server Online: {report['resources'].get('api_server_active')})",
            f"Crash Log    : {report['crashes'].get('crash_count', 0)} total crash event(s) logged",
        ]

        if report["code_syntax"]["issues"]:
            output_lines.append("\n[Detected Syntax Issues]:")
            for err in report["code_syntax"]["issues"]:
                output_lines.append(f"  - {err['rel_path']}:{err['line']} -> {err['error']}")

        if report["repairs_executed"]:
            output_lines.append("\n[Auto-Repairs Executed]:")
            for rep in report["repairs_executed"]:
                output_lines.append(f"  [OK] {rep}")
        else:
            output_lines.append("\nNo auto-repairs required. System is fully operational and healthy.")


        return "\n".join(output_lines)
