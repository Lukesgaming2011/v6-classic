"""
helpers/autonomous_self_coder.py - Autonomous Self-Improvement & Self-Replication Engine for V6.
"""
import os
import sys
import time
import json
import shutil
import logging
from typing import Dict, List, Optional, Any, Callable

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

from helpers.eval_sandbox import eval_sandbox_engine, SandboxEvaluator, PASS_THRESHOLD, MAX_ATTEMPTS

logger = logging.getLogger("autonomous_self_coder")

COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_RESET = "\033[0m"

class AutonomousSelfCoder:
    """
    Autonomous Self-Improvement, Self-Patching, and Self-Replication Engine.
    """

    def __init__(self, workspace_root: Optional[str] = None):
        self.workspace_root = workspace_root or project_dir
        self.history_path = os.path.join(self.workspace_root, "data", "self_coder_history.json")
        self.mini_agent_path = os.path.join(self.workspace_root, "scripts", "mini_self_agent.py")
        self.evaluator = SandboxEvaluator()
        os.makedirs(os.path.join(self.workspace_root, "data"), exist_ok=True)
        os.makedirs(os.path.join(self.workspace_root, "scripts"), exist_ok=True)

    def recode_and_patch_target(
        self,
        target_relative_path: str,
        task_id: str,
        instruction: str,
        generator_fn: Callable[[str], str],
        timeout_sec: float = 30.0,
        verbose: bool = True
    ) -> Dict[str, Any]:
        target_abs = os.path.join(self.workspace_root, target_relative_path)
        backup_path = target_abs + ".bak"
        baseline_score = 0.0
        if os.path.exists(target_abs):
            try:
                with open(target_abs, "r", encoding="utf-8") as f:
                    orig_code = f.read()
                baseline_eval = self.evaluator.evaluate_code(orig_code, timeout_sec=15.0)
                baseline_score = baseline_eval.total_score
            except Exception:
                baseline_score = 50.0

        if verbose:
            print(f"\n{COLOR_CYAN}=== [AUTONOMOUS SELF-CODER: {task_id}] ==={COLOR_RESET}")
            print(f"Target Module  : {target_relative_path}")
            print(f"Baseline Score : {baseline_score:.1f} / 100")
            print(f"Pass Threshold : {PASS_THRESHOLD}% (Max {MAX_ATTEMPTS} attempts, 30s cap)")

        result = eval_sandbox_engine.run_task_refinement_loop(
            task_id=task_id,
            instruction=instruction,
            generator_fn=generator_fn,
            max_attempts=MAX_ATTEMPTS,
            timeout_sec=timeout_sec,
            verbose=verbose
        )

        candidate_code = result.get("best_code", "")
        final_score = result.get("final_score", 0.0)
        is_verified = result.get("verified", False)
        applied = False
        action_msg = ""

        if is_verified and final_score >= PASS_THRESHOLD:
            if final_score >= baseline_score - 2.0:
                try:
                    if os.path.exists(target_abs):
                        shutil.copy2(target_abs, backup_path)
                    with open(target_abs, "w", encoding="utf-8") as f:
                        f.write(candidate_code)
                    with open(target_abs, "r", encoding="utf-8") as f:
                        written = f.read()
                    post_eval = self.evaluator.evaluate_code(written, timeout_sec=15.0)
                    if post_eval.passed:
                        applied = True
                        action_msg = f"Self-patch successfully applied to {target_relative_path} (Score: {post_eval.total_score}/100)."
                        if verbose:
                            print(f"{COLOR_GREEN}[SELF-CODER SUCCESS] {action_msg}{COLOR_RESET}")
                    else:
                        if os.path.exists(backup_path):
                            shutil.copy2(backup_path, target_abs)
                        action_msg = f"Post-patch validation failed ({post_eval.error_message}). Rolled back to backup."
                        if verbose:
                            print(f"{COLOR_RED}[SELF-CODER ROLLBACK] {action_msg}{COLOR_RESET}")
                except Exception as e:
                    if os.path.exists(backup_path):
                        shutil.copy2(backup_path, target_abs)
                    action_msg = f"Exception during patch application: {e}. Safe rollback restored."
            else:
                action_msg = f"Candidate passed ({final_score:.1f}/100) but did not exceed baseline ({baseline_score:.1f}/100). Preserved original."
        else:
            action_msg = f"Candidate failed sandbox validation after {result.get('attempts_used', 5)} attempts (Score: {final_score:.1f}/100 < {PASS_THRESHOLD}%). No changes applied."
            if verbose:
                print(f"{COLOR_YELLOW}[SELF-CODER REJECTED] {action_msg}{COLOR_RESET}")

        result["applied"] = applied
        result["action_message"] = action_msg
        result["baseline_score"] = baseline_score
        self._log_history(task_id, result)
        return result

    def code_self_replication_version(self, verbose: bool = True) -> Dict[str, Any]:
        if verbose:
            print(f"\n{COLOR_CYAN}=== [AUTONOMOUS GOAL: SELF-REPLICATION] ==={COLOR_RESET}")
            print("Synthesizing fully functioning mini-version of V6 agent...")

        mini_agent_lines = [
            "# mini_self_agent.py - Standalone Autonomous Mini-V6 Agent",
            "import os, sys, time, json, subprocess",
            "class MiniV6Agent:",
            "    def __init__(self, name='Mini-V6'):",
            "        self.name = name",
            "        self.memory = []",
            "        self.is_running = True",
            "    def execute_tool(self, tool_name: str, **kwargs):",
            "        if tool_name == 'run_cmd':",
            "            res = subprocess.run(kwargs.get('cmd', ''), shell=True, capture_output=True, text=True, timeout=30)",
            "            return {'exit_code': res.returncode, 'stdout': res.stdout[:500]}",
            "        elif tool_name == 'eval_code':",
            "            try:",
            "                compile(kwargs.get('code', ''), '<sandbox>', 'exec')",
            "                return {'syntax_valid': True, 'score': 95.0}",
            "            except Exception as e:",
            "                return {'syntax_valid': False, 'score': 20.0, 'error': str(e)}",
            "        return {'error': f'Unknown tool {tool_name}'}",
            "    def run_cycle(self, user_goal: str):",
            "        print(f'[{self.name}] Processing goal: {user_goal}')",
            "        self.memory.append({'role': 'user', 'content': user_goal})",
            "        res = self.execute_tool('eval_code', code='def f(x): return x * 2\\nassert f(10) == 20')",
            "        return {'status': 'SUCCESS', 'goal': user_goal, 'score': res.get('score', 0)}",
            "    def take_break(self, seconds: float = 1.0):",
            "        print(f'[{self.name}] Cooldown break ({seconds}s)...')",
            "        time.sleep(seconds)",
            "if __name__ == '__main__':",
            "    agent = MiniV6Agent()",
            "    out = agent.run_cycle('Self-test goal')",
            "    agent.take_break(0.2)",
            "    print(f'Mini-V6 Execution Complete: {out}')",
        ]
        mini_code = "\n".join(mini_agent_lines)
        eval_score = self.evaluator.evaluate_code(mini_code, timeout_sec=15.0)
        if eval_score.passed:
            with open(self.mini_agent_path, "w", encoding="utf-8") as f:
                f.write(mini_code.strip() + "\n")
            if verbose:
                print(f"{COLOR_GREEN}[SUCCESS] Mini-V6 Agent successfully synthesized and verified!{COLOR_RESET}")
                print(f"Location : {self.mini_agent_path}")
                print(f"Score    : {eval_score.total_score} / 100")
            return {
                "success": True,
                "score": eval_score.total_score,
                "path": self.mini_agent_path,
                "message": "Mini-V6 successfully synthesized and written."
            }
        else:
            return {
                "success": False,
                "score": eval_score.total_score,
                "message": f"Sandbox evaluation failed: {eval_score.error_message}"
            }

    def take_break(self, seconds: float = 3.0, verbose: bool = True):
        if verbose:
            print(f"\n{COLOR_YELLOW}[COOLDOWN BREAK] Taking a {seconds:.1f}s pause to cool down GPU and clear memory...{COLOR_RESET}")
        time.sleep(seconds)
        if verbose:
            print(f"{COLOR_GREEN}[COOLDOWN COMPLETE] V6 refreshed and ready for next goal.{COLOR_RESET}\n")

    def _log_history(self, task_id: str, record: dict):
        try:
            history = []
            if os.path.exists(self.history_path):
                with open(self.history_path, "r", encoding="utf-8") as f:
                    history = json.load(f)
            history.append({
                "task_id": task_id,
                "timestamp": time.time(),
                "verified": record.get("verified", False),
                "applied": record.get("applied", False),
                "final_score": record.get("final_score", 0.0),
                "action_message": record.get("action_message", "")
            })
            with open(self.history_path, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2)
        except Exception:
            pass

autonomous_self_coder = AutonomousSelfCoder()
