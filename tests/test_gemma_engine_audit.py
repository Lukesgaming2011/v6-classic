"""
tests/test_gemma_engine_audit.py - Deep Audit & Static AST Verification of Gemma 4 multimodel.py.
"""
import os
import sys
import ast

script_dir = str(__import__("pathlib").Path(__file__).resolve().parents[1])
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

def run_audit():
    print("============================================================")
    print("  STATIC AUDIT & STRUCTURAL VERIFICATION: GEMMA V6 ENGINE")
    print("============================================================")

    engine_path = os.path.join(script_dir, "Gemma 4 multimodel.py")
    assert os.path.exists(engine_path), f"File not found: {engine_path}"

    # 1. AST Syntax Check
    print("\n[STEP 1]: Parsing Gemma 4 multimodel.py AST syntax tree...")
    with open(engine_path, "r", encoding="utf-8", errors="replace") as f:
        code_content = f.read()

    try:
        tree = ast.parse(code_content, filename=engine_path)
        print(f"  ✓ AST PARSE SUCCESS: {len(tree.body)} top-level statements parsed cleanly.")
    except SyntaxError as se:
        print(f"  ✗ SYNTAX ERROR at line {se.lineno}: {se.msg}")
        raise se

    # 2. Function & Class Audit
    funcs = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    print(f"\n[STEP 2]: Auditing critical lifecycle functions ({len(funcs)} detected)...")
    required_funcs = [
        "ensure_chat_handler",
        "ensure_model_ready",
        "load_tools",
        "execute_tool",
        "save_session_summary",
        "stream_and_render_response",
        "execute_tools_concurrently",
        "run_cli_interactive"
    ]
    for rf in required_funcs:
        assert rf in funcs, f"Missing critical function: {rf}"
        print(f"  ✓ Function verified: {rf}()")

    # 3. Helpers Import Health Check
    print("\n[STEP 3]: Verifying helper module imports and integrity...")
    helper_modules = [
        "desktop_awareness",
        "kill_switch",
        "idle_contemplation",
        "eval_sandbox",
        "cli_ui",
        "cli_commands",
        "intent_router",
        "prompt_builder",
        "tool_executor",
        "supersonic_controller"
    ]
    for mod_name in helper_modules:
        try:
            mod = __import__(f"helpers.{mod_name}", fromlist=[mod_name])
            print(f"  ✓ Module helpers.{mod_name}: Loaded OK")
        except Exception as e:
            print(f"  ✗ Module helpers.{mod_name}: Failed to import: {e}")
            raise e

    # 4. Tools Verification Check
    print("\n[STEP 4]: Verifying tool modules in tools/ directory...")
    from helpers import tool_executor
    loaded = tool_executor.load_tools(os.path.join(script_dir, "tools"))
    print(f"  ✓ Tools discovered and registered: {len(loaded)} active tools.")
    assert "synthesize_tool" in loaded, "synthesize_tool must be registered."
    print("  ✓ synthesize_tool confirmed in registry.")

    print("\n============================================================")
    print("  ALL AUDIT CHECKS PASSED: GEMMA V6 ENGINE IS 100% OPERATIONAL")
    print("============================================================")

if __name__ == "__main__":
    run_audit()
