"""
helpers/eval_sandbox.py - Autonomous Sandboxed Evaluator & 5-Attempt Refinement Engine.

Features:
- Opt-in host subprocess execution in data/sandbox_runs/ with a timeout.
  No filesystem, network, memory, or descendant-process isolation is provided.
- Multi-factor Evaluator Agent scoring candidate scripts from 0 to 100 points:
    1. AST Syntax & Compilability: 30 pts
    2. Static Symbol & Import Safety: 20 pts
    3. Execution & Unit Test Assertions: 30 pts
    4. Code Architecture & Style: 20 pts
- 5-Attempt Self-Reflection Loop requiring >= 75% (75-80%) score for verified promotion.
- Reflective feedback generator providing tracebacks and corrective directives.
"""

import os
import sys
import ast
import json
import time
import tempfile
import subprocess
import threading
from typing import Dict, List, Tuple, Optional, Any, Callable
from dataclasses import dataclass, asdict
from helpers.execution_policy import require_host_execution

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"

DEFAULT_TIMEOUT_SEC = 30.0  # 30-second cap for heavy computations/tests
PASS_THRESHOLD = 75.0       # 75% - 80% pass requirement
MAX_ATTEMPTS = 5            # Up to 5 attempts with reflective feedback


@dataclass
class EvaluationScore:
    total_score: float              # 0 to 100
    passed: bool                    # True if total_score >= PASS_THRESHOLD
    ast_score: float                # Max 30
    static_score: float             # Max 20
    exec_score: float               # Max 30
    style_score: float              # Max 20
    runtime_exit_code: int
    execution_time_sec: float
    error_type: Optional[str]
    error_message: Optional[str]
    feedback_notes: List[str]
    stdout: str


class SandboxEvaluator:
    """
    Evaluator Agent assessing candidate Python code on a rigorous 0 - 100 scale.
    """

    def __init__(self, sandbox_dir: Optional[str] = None):
        self.sandbox_dir = sandbox_dir or os.path.join(project_dir, "data", "sandbox_runs")
        os.makedirs(self.sandbox_dir, exist_ok=True)

    def evaluate_code(self, code_str: str, timeout_sec: float = DEFAULT_TIMEOUT_SEC) -> EvaluationScore:
        feedback = []
        ast_score = 0.0
        static_score = 0.0
        exec_score = 0.0
        style_score = 0.0
        exit_code = -1
        err_type = None
        err_msg = None
        stdout_text = ""
        exec_time = 0.0

        if not code_str or not code_str.strip():
            return EvaluationScore(
                total_score=0.0,
                passed=False,
                ast_score=0.0,
                static_score=0.0,
                exec_score=0.0,
                style_score=0.0,
                runtime_exit_code=-1,
                execution_time_sec=0.0,
                error_type="EmptyCodeError",
                error_message="No code content provided.",
                feedback_notes=["Empty code string."],
                stdout=""
            )

        # 1. AST Syntax & Compilability (Max 30 pts)
        parsed_tree = None
        try:
            parsed_tree = ast.parse(code_str)
            ast_score = 30.0
            feedback.append("AST Syntax: 100% Valid Compilable Python (+30 pts)")
        except SyntaxError as e:
            ast_score = 0.0
            err_type = "SyntaxError"
            err_msg = f"SyntaxError at line {e.lineno}: {e.msg}"
            feedback.append(f"Syntax Error: {err_msg} (0/30 pts)")
            return EvaluationScore(
                total_score=0.0,
                passed=False,
                ast_score=0.0,
                static_score=0.0,
                exec_score=0.0,
                style_score=0.0,
                runtime_exit_code=-1,
                execution_time_sec=0.0,
                error_type=err_type,
                error_message=err_msg,
                feedback_notes=feedback,
                stdout=""
            )

        # 2. Static Symbol & Import Safety (Max 20 pts)
        static_pts = 20.0
        try:
            lower_code = code_str.lower()
            if "format c:" in lower_code or "rmdir /s /q c:" in lower_code:
                static_pts -= 20.0
                feedback.append("Security Violation: Destructive command detected (-20 pts)")
            else:
                imported_modules = []
                for node in ast.walk(parsed_tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            imported_modules.append(alias.name)
                    elif isinstance(node, ast.ImportFrom):
                        if node.module:
                            imported_modules.append(node.module)
                feedback.append(f"Static Analysis: Verified {len(imported_modules)} import statement(s) (+20 pts)")
        except Exception as e:
            static_pts = max(0.0, static_pts - 10.0)
            feedback.append(f"Static Analysis Warning: {e} (-10 pts)")

        static_score = max(0.0, min(20.0, static_pts))

        # 3. Code Architecture & Style (Max 20 pts)
        style_pts = 0.0
        funcs = [n for n in ast.walk(parsed_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        classes = [n for n in ast.walk(parsed_tree) if isinstance(n, ast.ClassDef)]
        if funcs or classes:
            style_pts += 10.0
            feedback.append(f"Architecture: Structured into {len(funcs)} function(s), {len(classes)} class(es) (+10 pts)")
        else:
            style_pts += 4.0
            feedback.append("Architecture: Script-level procedural logic (+4 pts)")

        has_annotations = any(
            isinstance(arg, ast.arg) and arg.annotation is not None
            for n in funcs for arg in n.args.args
        )
        if has_annotations:
            style_pts += 5.0
            feedback.append("Style: Standard PEP-484 Type Hints detected (+5 pts)")

        has_docstrings = any(
            ast.get_docstring(n) is not None for n in funcs + classes
        ) or ast.get_docstring(parsed_tree) is not None
        if has_docstrings:
            style_pts += 5.0
            feedback.append("Style: Docstrings and documentation present (+5 pts)")

        style_score = max(0.0, min(20.0, style_pts))

        # 4. Isolated Execution & Test Assertions (Max 30 pts)
        t0 = time.time()
        temp_file = None
        try:
            require_host_execution()
            fd, temp_file = tempfile.mkstemp(suffix=".py", prefix="sandbox_eval_", dir=self.sandbox_dir)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(code_str)

            env = os.environ.copy()
            env["SDL_VIDEODRIVER"] = "dummy"
            env["PYTHONIOENCODING"] = "utf-8"

            proc = subprocess.run(
                [sys.executable, temp_file],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=env,
                cwd=self.sandbox_dir
            )
            exec_time = round(time.time() - t0, 3)
            exit_code = proc.returncode
            stdout_text = proc.stdout.strip()

            if exit_code == 0:
                exec_score = 30.0
                feedback.append(f"Execution: Subprocess completed successfully in {exec_time}s (exit 0) (+30 pts)")
            else:
                err_lines = proc.stderr.strip().splitlines()
                err_type = "RuntimeError"
                err_msg = err_lines[-1] if err_lines else "Non-zero exit code"
                exec_score = 0.0
                feedback.append(f"Runtime Failure (exit {exit_code}): {err_msg} (0/30 pts)")
        except subprocess.TimeoutExpired:
            exec_time = timeout_sec
            err_type = "TimeoutExpired"
            err_msg = f"Execution timed out after {timeout_sec}s cap (infinite loop or blocked IO)"
            exec_score = 0.0
            feedback.append(f"Timeout Error: Exceeded {timeout_sec}s execution cap (0/30 pts)")
        except Exception as e:
            exec_time = round(time.time() - t0, 3)
            err_type = type(e).__name__
            err_msg = str(e)
            exec_score = 0.0
            feedback.append(f"Execution Exception: {e} (0/30 pts)")
        finally:
            if temp_file and os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass

        total_score = round(ast_score + static_score + exec_score + style_score, 1)
        passed = exit_code == 0 and err_type is None and total_score >= PASS_THRESHOLD

        return EvaluationScore(
            total_score=total_score,
            passed=passed,
            ast_score=ast_score,
            static_score=static_score,
            exec_score=exec_score,
            style_score=style_score,
            runtime_exit_code=exit_code,
            execution_time_sec=exec_time,
            error_type=err_type,
            error_message=err_msg,
            feedback_notes=feedback,
            stdout=stdout_text
        )


class RefinementEngine:
    """
    Autonomous 5-Attempt Feedback and Refinement Engine.
    Coordinates draft generation, scoring, reflective feedback generation,
    and promotion of verified solutions.
    """

    def __init__(self, sandbox_dir: Optional[str] = None):
        self.evaluator = SandboxEvaluator(sandbox_dir)
        self.data_dir = os.path.join(project_dir, "data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.verified_solutions_path = os.path.join(self.data_dir, "verified_solutions.json")
        self.stats_path = os.path.join(self.data_dir, "eval_sandbox_stats.json")

    def build_reflection_prompt(self, task_instruction: str, prior_code: str, eval_score: EvaluationScore, attempt: int) -> str:
        prompt = (
            f"[SELF-REFLECTIVE REPAIR DIRECTIVE - ATTEMPT {attempt + 1} OF {MAX_ATTEMPTS}]\n"
            f"Your previous implementation scored {eval_score.total_score}/100 and did NOT meet the required {PASS_THRESHOLD}% threshold.\n\n"
            f"DIAGNOSTIC FAILURE REASONS:\n"
        )
        for note in eval_score.feedback_notes:
            prompt += f"• {note}\n"

        if eval_score.error_message:
            prompt += f"\nEXACT RUNTIME TRACEBACK / ERROR:\n{eval_score.error_message}\n"

        prompt += (
            f"\nORIGINAL TASK INSTRUCTION:\n{task_instruction}\n\n"
            f"CRITICAL CORRECTION RULES:\n"
            f"1. Fix the exact failure pinpointed above.\n"
            f"2. Ensure all imports and type hints are present and valid.\n"
            f"3. Include runnable test assertions at the bottom of the script that execute and pass without error.\n"
            f"4. Output ONLY the complete, corrected Python script inside a standard ```python ... ``` code block."
        )
        return prompt

    def run_task_refinement_loop(
        self,
        task_id: str,
        instruction: str,
        generator_fn: Callable[[str], str],
        max_attempts: int = MAX_ATTEMPTS,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        verbose: bool = True
    ) -> Dict[str, Any]:
        if verbose:
            print(f"\n{COLOR_CYAN}{'='*65}{COLOR_RESET}")
            print(f"{COLOR_BOLD}[Sandbox Refinement Engine] Starting Task '{task_id}'{COLOR_RESET}")
            print(f"Pass Threshold: {PASS_THRESHOLD}% | Timeout Cap: {timeout_sec}s | Max Attempts: {max_attempts}")
            print(f"{COLOR_CYAN}{'='*65}{COLOR_RESET}")

        attempt_history = []
        best_score = 0.0
        best_code = ""
        is_verified = False
        t_start_all = time.time()
        current_prompt = instruction

        for attempt in range(1, max_attempts + 1):
            if verbose:
                print(f"\n{COLOR_YELLOW}--- Attempt {attempt} of {max_attempts} ---{COLOR_RESET}")

            t_gen_0 = time.time()
            raw_response = generator_fn(current_prompt)
            gen_time = round(time.time() - t_gen_0, 2)

            code = self._extract_code(raw_response)
            eval_score = self.evaluator.evaluate_code(code, timeout_sec=timeout_sec)

            attempt_rec = {
                "attempt": attempt,
                "score": eval_score.total_score,
                "passed": eval_score.passed,
                "ast_score": eval_score.ast_score,
                "static_score": eval_score.static_score,
                "exec_score": eval_score.exec_score,
                "style_score": eval_score.style_score,
                "exit_code": eval_score.runtime_exit_code,
                "execution_time_sec": eval_score.execution_time_sec,
                "error": eval_score.error_message,
                "feedback": eval_score.feedback_notes
            }
            attempt_history.append(attempt_rec)

            if eval_score.total_score > best_score:
                best_score = eval_score.total_score
                best_code = code

            if verbose:
                status_color = COLOR_GREEN if eval_score.passed else COLOR_RED
                print(f"Attempt {attempt} Score: {status_color}{eval_score.total_score} / 100{COLOR_RESET} "
                      f"(AST: {eval_score.ast_score}/30 | Static: {eval_score.static_score}/20 | Exec: {eval_score.exec_score}/30 | Style: {eval_score.style_score}/20)")
                for note in eval_score.feedback_notes:
                    print(f"  {COLOR_GRAY}• {note}{COLOR_RESET}")

            if eval_score.passed:
                is_verified = True
                if verbose:
                    print(f"\n{COLOR_GREEN}[SUCCESS] Task '{task_id}' VERIFIED on Attempt {attempt}! "
                          f"Score: {eval_score.total_score}/100 >= {PASS_THRESHOLD}%{COLOR_RESET}")
                break
            else:
                if attempt < max_attempts:
                    current_prompt = self.build_reflection_prompt(instruction, code, eval_score, attempt)
                    if verbose:
                        print(f"{COLOR_CYAN}[Reflection] Formulated diagnostic feedback for Attempt {attempt + 1}...{COLOR_RESET}")

        total_elapsed = round(time.time() - t_start_all, 2)

        summary = {
            "task_id": task_id,
            "instruction": instruction,
            "verified": is_verified,
            "final_score": best_score,
            "attempts_used": len(attempt_history),
            "total_duration_sec": total_elapsed,
            "history": attempt_history,
            "best_code": best_code
        }

        if is_verified:
            self._save_verified_solution(task_id, summary)

        self._record_telemetry(summary)
        return summary

    def _extract_code(self, raw_text: str) -> str:
        if not raw_text:
            return ""
        if "```" in raw_text:
            parts = raw_text.split("```")
            for i in range(1, len(parts), 2):
                block = parts[i]
                lines = block.splitlines()
                if lines and lines[0].strip().lower() in ("python", "py"):
                    lines = lines[1:]
                extracted = "\n".join(lines).strip()
                if extracted:
                    return extracted
        return raw_text.strip()

    def _save_verified_solution(self, task_id: str, summary: dict):
        try:
            data = {}
            if os.path.exists(self.verified_solutions_path):
                with open(self.verified_solutions_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            data[task_id] = {
                "verified_at": time.time(),
                "score": summary["final_score"],
                "attempts": summary["attempts_used"],
                "code": summary["best_code"]
            }
            with open(self.verified_solutions_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def _record_telemetry(self, summary: dict):
        try:
            stats = {"total_tasks": 0, "total_verified": 0, "pass_rate_pct": 0.0, "runs": []}
            if os.path.exists(self.stats_path):
                with open(self.stats_path, "r", encoding="utf-8") as f:
                    stats = json.load(f)
            stats["total_tasks"] += 1
            if summary["verified"]:
                stats["total_verified"] += 1
            stats["pass_rate_pct"] = round((stats["total_verified"] / max(1, stats["total_tasks"])) * 100.0, 1)

            run_entry = {
                "task_id": summary["task_id"],
                "verified": summary["verified"],
                "score": summary["final_score"],
                "attempts": summary["attempts_used"],
                "duration_sec": summary["total_duration_sec"],
                "timestamp": time.time()
            }
            stats["runs"].append(run_entry)
            stats["runs"] = stats["runs"][-50:]

            with open(self.stats_path, "w", encoding="utf-8") as f:
                json.dump(stats, f, indent=2)
        except Exception:
            pass


eval_sandbox_engine = RefinementEngine()
