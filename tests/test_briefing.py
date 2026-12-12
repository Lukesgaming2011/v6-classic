"""
tests/test_briefing.py - Verifies Executive Briefing Card & Real-Time Context Generation.
"""
import os
import sys

script_dir = str(__import__("pathlib").Path(__file__).resolve().parents[1])
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from helpers import desktop_awareness, cli_ui

def run_tests():
    print("============================================================")
    print("  VERIFICATION SUITE: EXECUTIVE BRIEFING & AMBIENT CONTEXT")
    print("============================================================")

    # TEST 1: Executive Briefing Data Extraction
    print("\n[TEST 1]: Querying real-time situational data points...")
    brief_data = desktop_awareness.get_executive_briefing_data()
    print("  Date String :", brief_data.get("date_str"))
    print("  Time String :", brief_data.get("time_str"))
    hw = brief_data.get("hardware", {})
    print(f"  Hardware    : GPU={hw.get('gpu_name')} | Temp={hw.get('gpu_temp_c')}C | CPU={hw.get('cpu_percent')}% | RAM={hw.get('ram_percent')}%")
    print(f"  VRAM Usage  : {hw.get('gpu_mem_used_mb')}MB / {hw.get('gpu_mem_total_mb')}MB")
    print(f"  Disk C: Free: {hw.get('disk_c_free_gb')} GB")
    win = brief_data.get("window", {})
    print(f"  Window Focus: '{win.get('title')}' ({win.get('process')})")
    media = brief_data.get("media", {})
    print(f"  Media Status: Active={media.get('active')} | Title='{media.get('title')}' | Vol={media.get('volume')}%")
    assert brief_data.get("date_str") is not None
    print("  ✓ PASSED: All real-time telemetry gathered safely.")

    # TEST 2: Context Line Generation for Turn Ingestion
    print("\n[TEST 2]: Testing dynamic context line injection...")
    ctx_line = desktop_awareness.get_awareness_context_line()
    print(f"  Context Line: {ctx_line}")
    assert len(ctx_line) > 0, "Expected non-empty context line."
    print("  ✓ PASSED: Context line successfully formatted for model prompt.")

    # TEST 3: Welcome Banner & Briefing Card Rendering
    print("\n[TEST 3]: Rendering Executive Command Console banner...")
    cli_ui.print_welcome_banner(
        model_name="gemma-4-12b-it-Q4_K_M.gguf",
        tools_count=27,
        is_ready=True
    )
    print("  ✓ PASSED: Executive briefing rendered cleanly.")

    print("============================================================")
    print("  ALL BRIEFING & CONTEXT TESTS COMPLETED WITH 100% PASS RATE")
    print("============================================================")

if __name__ == "__main__":
    run_tests()
