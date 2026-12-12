"""
tests/test_synthesize_tool.py - Verification Suite for Dynamic Tool Synthesis & Sandboxing.
"""
import os
import sys
import time

script_dir = str(__import__("pathlib").Path(__file__).resolve().parents[1])
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from tools import synthesize_tool

def run_tests():
    print("============================================================")
    print("  VERIFICATION SUITE: AUTONOMOUS TOOL SYNTHESIZER")
    print("============================================================")

    # TEST 1: Rejection on Syntax Error
    print("\n[TEST 1]: Verifying rejection of malformed Python syntax...")
    bad_code = "def execute(args):\n    return 'unclosed string"
    res1 = synthesize_tool.execute({
        "action": "create",
        "tool_name": "bad_syntax_tool",
        "description": "Invalid tool with broken syntax.",
        "code": bad_code
    })
    print(f"Result snippet: {res1[:100]}...")
    assert "SyntaxError" in res1 or "REJECTED" in res1, f"Expected SyntaxError rejection, got: {res1}"
    print("  ✓ PASSED: Malformed code rejected safely before file system or runtime touch.")

    # TEST 2: Rejection on Failing Runtime Sandbox Assertions
    print("\n[TEST 2]: Verifying rejection when sandbox test assertions fail...")
    failing_code = """
def execute(args):
    return 'value'
"""
    failing_test = "assert False, 'Deliberate test failure'"
    res2 = synthesize_tool.execute({
        "action": "create",
        "tool_name": "failing_assert_tool",
        "description": "Tool that fails assertion.",
        "code": failing_code,
        "test_code": failing_test
    })
    print(f"Result snippet: {res2[:120]}...")
    assert "REJECTED" in res2 or "Error" in res2, f"Expected sandbox rejection, got: {res2}"
    print("  ✓ PASSED: Code failing unit assertions correctly blocked by sandbox.")

    # TEST 3: Synthesis, Sandbox Validation & Hot-Loading of a Valid Tool
    print("\n[TEST 3]: Synthesizing valid 'math_stats_calculator' tool...")
    valid_code = """
import math
import statistics

def execute(args: dict) -> str:
    nums = args.get("numbers", [1, 2, 3, 4, 5])
    if not isinstance(nums, list) or not nums:
        return "Error: 'numbers' list required."
    mean_val = statistics.mean(nums)
    stdev_val = statistics.stdev(nums) if len(nums) > 1 else 0.0
    return f"Count: {len(nums)}, Mean: {mean_val:.2f}, Stdev: {stdev_val:.2f}"
"""
    valid_test = """
res = execute({"numbers": [10, 20, 30, 40, 50]})
assert "Mean: 30.00" in res, f"Unexpected calculation: {res}"
print("All internal test assertions passed cleanly.")
"""
    res3 = synthesize_tool.execute({
        "action": "create",
        "tool_name": "math_stats_calculator",
        "description": "Calculates mean and standard deviation for a list of numbers.",
        "arguments": "  numbers: List of numeric values to analyze.",
        "code": valid_code,
        "test_code": valid_test
    })
    print(res3)
    assert "[TOOL SYNTHESIS SUCCESS]" in res3, f"Tool creation failed: {res3}"
    print("  ✓ PASSED: Valid tool synthesized, sandbox-verified, and hot-loaded.")

    # TEST 4: Listing Synthesized Tools
    print("\n[TEST 4]: Listing synthesized tools registry...")
    res4 = synthesize_tool.execute({"action": "list"})
    print(res4)
    assert "math_stats_calculator" in res4, "Expected math_stats_calculator in tool list"
    print("  ✓ PASSED: Tool registered in dynamic registry and skill library.")

    # TEST 5: Direct Invocation of the Hot-Loaded Tool
    print("\n[TEST 5]: Directly invoking synthesized tool in-process...")
    from tools import math_stats_calculator
    calc_res = math_stats_calculator.execute({"numbers": [5, 15, 25, 35, 45]})
    print(f"Tool execution result: '{calc_res}'")
    assert "Mean: 25.00" in calc_res, f"Unexpected tool output: {calc_res}"
    print("  ✓ PASSED: Synthesized tool immediately functional and executable in memory.")

    # TEST 6: Tool Inspection and Re-Testing
    print("\n[TEST 6]: Inspecting and re-testing synthesized tool...")
    res6 = synthesize_tool.execute({"action": "inspect", "tool_name": "math_stats_calculator"})
    assert "Tool Inspection: math_stats_calculator" in res6, f"Inspection failed: {res6}"
    res6_test = synthesize_tool.execute({"action": "test", "tool_name": "math_stats_calculator"})
    assert "PASSED" in res6_test or "Score" in res6_test, f"Re-test failed: {res6_test}"
    print("  ✓ PASSED: Tool inspection and re-test successful.")

    # TEST 7: Safe Deprecation and Archival
    print("\n[TEST 7]: Deprecating and archiving test tool...")
    res7 = synthesize_tool.execute({"action": "deprecate", "tool_name": "math_stats_calculator"})
    print(res7)
    assert "Successfully deprecated" in res7, f"Deprecation failed: {res7}"
    print("  ✓ PASSED: Tool safely archived without leaving orphaned files.")

    print("\n============================================================")
    print("  ALL 7 TOOL SYNTHESIS TESTS COMPLETED WITH 100% PASS RATE")
    print("============================================================")

if __name__ == "__main__":
    run_tests()
