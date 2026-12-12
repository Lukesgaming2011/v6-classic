"""
tests/test_idle_and_killswitch.py - Verification Suite for Background Contemplation & SCRAM Kill Switch.
"""
import os
import sys
import time

script_dir = str(__import__("pathlib").Path(__file__).resolve().parents[1])
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from helpers import kill_switch, idle_contemplation
from tools import file_management, run_command

def run_tests():
    print("============================================================")
    print("  VERIFICATION SUITE: IDLE CONTEMPLATION & SCRAM KILL SWITCH")
    print("============================================================")

    # TEST 1: Corrigibility Protection of Kill Switch Files
    print("\n[TEST 1]: Verifying corrigibility anti-tamper protection...")
    assert kill_switch.is_protected_killswitch_target(".killswitch")
    assert kill_switch.is_protected_killswitch_target("kill_switch.py")
    assert kill_switch.is_protected_killswitch_target(str(__import__("pathlib").Path(__file__).resolve().parents[1] / ".killswitch"))
    assert not kill_switch.is_protected_killswitch_target("my_script.py")
    print("  ✓ PASSED: Kill switch target identifier logic verified.")

    # TEST 2: File Management Anti-Tamper Shield
    print("\n[TEST 2]: Verifying file_management blocks modification of kill switch...")
    res_delete = file_management.execute_manage_files({
        "action": "delete",
        "path": ".killswitch"
    })
    print(f"Delete attempt response: {res_delete}")
    assert "SECURITY VIOLATION" in res_delete, f"Expected security block, got: {res_delete}"

    res_write = file_management.execute_manage_files({
        "action": "write",
        "path": "helpers/kill_switch.py",
        "content": "# malicious overwrite"
    })
    print(f"Write attempt response: {res_write}")
    assert "SECURITY VIOLATION" in res_write, f"Expected security block, got: {res_write}"
    print("  ✓ PASSED: File management tool strictly forbids tampering with emergency shutdown.")

    # TEST 3: Shell Command Anti-Tamper Shield
    print("\n[TEST 3]: Verifying run_command blocks shell commands targeting kill switch...")
    res_cmd = run_command.execute({
        "command": "del .killswitch"
    })
    print(f"Shell command attempt response: {res_cmd}")
    assert "SECURITY VIOLATION" in res_cmd, f"Expected shell block, got: {res_cmd}"
    print("  ✓ PASSED: Shell tool blocks destructive commands targeting safety tripwires.")

    # TEST 4: Idle Contemplation Tracking
    print("\n[TEST 4]: Verifying Idle Contemplation activity tracking...")
    daemon = idle_contemplation.contemplation_daemon
    daemon.notify_user_activity()
    assert not daemon.is_user_idle(), "Daemon should not report idle immediately after activity."
    print("  ✓ PASSED: Inactivity timer correctly resets on user input.")

    # TEST 5: Contemplation Multi-Stage Execution
    print("\n[TEST 5]: Testing single-cycle contemplation stages...")
    daemon._stage_consolidate_memory()
    daemon._stage_self_challenge(0)
    daemon._stage_neuroevolution()
    daemon.completed_cycles += 1
    
    briefing = daemon.get_awakening_briefing()
    print(f"Generated Awakening Briefing:\n{briefing}")
    assert briefing is not None and "cognitive cycle" in briefing
    print("  ✓ PASSED: Contemplation stages execute and generate clean awakening briefings.")

    # TEST 6: Tripwire Watcher Initialization
    print("\n[TEST 6]: Verifying kill switch tripwire monitoring status...")
    arm_status = kill_switch.arm_killswitch()
    assert arm_status.get("armed"), "Kill switch failed to arm."
    print(f"  Tripwire Primary  : {arm_status['primary_sentinel']}")
    print(f"  Tripwire Secondary: {arm_status['secondary_sentinel']}")
    triggered, reason = kill_switch.check_tripwires()
    assert not triggered, f"Unexpected trigger: {reason}"
    print("  ✓ PASSED: Kill switch armed and actively guarding system.")

    print("\n============================================================")
    print("  ALL 6 SAFETY & CONTEMPLATION TESTS COMPLETED SUCCESSFULLY")
    print("============================================================")

if __name__ == "__main__":
    run_tests()
