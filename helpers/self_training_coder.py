"""
helpers/self_training_coder.py - Autonomous Self-Training & Self-Play Coding Pipeline for Gemma V6.
Enables Gemma to autonomously generate coding challenges, write solutions, test them in a deterministic
Python subprocess evaluator, self-debug failures, and collect a corpus for an external trainer.
"""

import os
import sys
import ast
import json
import time
import re
import subprocess
import tempfile
import threading
import logging
import math
from dataclasses import dataclass, asdict
from typing import List, Dict, Optional, Tuple

# Ensure V6 root is on sys.path
script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

from helpers import lora_manager
from helpers.execution_policy import require_host_execution, ExecutionDisabledError

logger = logging.getLogger(__name__)

# ANSI Color codes for rich CLI telemetry
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"


@dataclass
class CodingTask:
    id: str
    category: str
    title: str
    instruction: str
    test_requirements: str
    initial_prompt: str


@dataclass
class VerificationResult:
    passed: bool
    ast_valid: bool
    runtime_exit_code: int
    error_type: Optional[str]
    error_message: Optional[str]
    stdout: str
    execution_time_sec: float


class CodeSandbox:
    """
    Syntax checking and opt-in host subprocess evaluation of generated code.
    Timeouts do not restrict filesystem or network access or descendant processes.
    """

    @staticmethod
    def verify_syntax(code_str: str) -> Tuple[bool, Optional[str], Optional[int]]:
        """Static AST syntax check without executing the code."""
        try:
            ast.parse(code_str)
            return True, None, None
        except SyntaxError as e:
            msg = f"SyntaxError at line {e.lineno}: {e.msg}"
            if e.text:
                msg += f" (code: {repr(e.text.strip())})"
            return False, msg, e.lineno
        except Exception as e:
            return False, f"AST Parse Error: {e}", None

    @classmethod
    def execute_code(cls, code_str: str, timeout_sec: float = 8.0) -> VerificationResult:
        """
        Executes Python code on the host after explicit opt-in, with a timeout.
        """
        # Step 1: Pre-execution AST check
        ast_ok, ast_err, _ = cls.verify_syntax(code_str)
        if not ast_ok:
            return VerificationResult(
                passed=False,
                ast_valid=False,
                runtime_exit_code=-1,
                error_type="SyntaxError",
                error_message=ast_err,
                stdout="",
                execution_time_sec=0.0
            )

        try:
            require_host_execution()
        except ExecutionDisabledError as exc:
            return VerificationResult(False, True, -1, "ExecutionDisabledError",
                                      str(exc), "", 0.0)

        # Step 2: Write a temporary script (not a security boundary)
        start_time = time.time()
        temp_fd, temp_path = tempfile.mkstemp(suffix=".py", prefix="selftrain_")
        try:
            with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
                f.write(code_str)

            env = os.environ.copy()
            env["SDL_VIDEODRIVER"] = "dummy"  # Allow headless Pygame tests

            proc = subprocess.run(
                [sys.executable, temp_path],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=env
            )
            exec_duration = time.time() - start_time

            if proc.returncode == 0:
                return VerificationResult(
                    passed=True,
                    ast_valid=True,
                    runtime_exit_code=0,
                    error_type=None,
                    error_message=None,
                    stdout=proc.stdout.strip(),
                    execution_time_sec=round(exec_duration, 4)
                )
            else:
                err_lines = proc.stderr.strip().splitlines()
                last_err = err_lines[-1] if err_lines else "Unknown Runtime Exception"
                return VerificationResult(
                    passed=False,
                    ast_valid=True,
                    runtime_exit_code=proc.returncode,
                    error_type="RuntimeError",
                    error_message=last_err + "\n" + "\n".join(err_lines[-4:]),
                    stdout=proc.stdout.strip(),
                    execution_time_sec=round(exec_duration, 4)
                )

        except subprocess.TimeoutExpired:
            return VerificationResult(
                passed=False,
                ast_valid=True,
                runtime_exit_code=-99,
                error_type="TimeoutExpired",
                error_message=f"Execution timed out after {timeout_sec}s (likely infinite loop)",
                stdout="",
                execution_time_sec=timeout_sec
            )
        except Exception as e:
            return VerificationResult(
                passed=False,
                ast_valid=True,
                runtime_exit_code=-1,
                error_type="ExecutionFailure",
                error_message=str(e),
                stdout="",
                execution_time_sec=time.time() - start_time
            )
        finally:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception:
                    pass


class ProblemPool:
    """
    Curated seed bank of diverse, self-verifiable programming challenges across multiple core domains.
    """

    SEEDS: List[CodingTask] = [
        CodingTask(
            id="algo_lru_cache",
            category="Data Structures",
            title="LRU Cache with Doubly Linked List",
            instruction=(
                "Implement an LRUCache class with capacity. Methods: get(key), put(key, value). "
                "All operations must run in O(1) average time complexity using a dictionary and doubly linked list."
            ),
            test_requirements="Include assert statements verifying eviction order, update of existing keys, and cache hit/miss behavior.",
            initial_prompt="Write a complete Python implementation of an LRU Cache with built-in test assertions at the bottom of the script."
        ),
        CodingTask(
            id="algo_sliding_window_max",
            category="Algorithms",
            title="Sliding Window Maximum",
            instruction=(
                "Write a function max_sliding_window(nums: list[int], k: int) -> list[int] that returns the maximum "
                "element in each sliding window of size k using a collections.deque in O(N) time."
            ),
            test_requirements="Include assert statements testing empty arrays, k=1, k=len(nums), all negative numbers, and decreasing sequences.",
            initial_prompt="Implement max_sliding_window with O(N) deque and self-contained test assertions."
        ),
        CodingTask(
            id="sys_atomic_writer",
            category="System Utilities",
            title="Atomic File Writer with Rollback",
            instruction=(
                "Implement an atomic_write(filepath, content) utility that writes content to a temporary file in the same directory "
                "first, calls fsync, and uses os.replace for atomic commit. If any error occurs, clean up the temp file."
            ),
            test_requirements="Include assert statements testing successful write, content match, and non-corruption if a write fails.",
            initial_prompt="Implement atomic file writing with error rollback and complete test assertions."
        ),
        CodingTask(
            id="game_state_machine",
            category="Pygame / Game Loops",
            title="Finite State Machine for Game States",
            instruction=(
                "Write an extensible GameStateMachine class managing states (MENU, PLAYING, PAUSED, GAME_OVER). "
                "Methods: transition_to(new_state), handle_event(event_name), update(dt). "
                "Include state transition validation (e.g. cannot transition directly from MENU to GAME_OVER)."
            ),
            test_requirements="Include assert statements verifying allowed transitions, illegal transition rejection (raising ValueError), and state hooks.",
            initial_prompt="Implement a robust Game State Machine with validation rules and full test assertions."
        ),
        CodingTask(
            id="tool_json_patcher",
            category="Tool Use & Data",
            title="RFC 6902 JSON Patch Engine",
            instruction=(
                "Implement a lightweight json_patch(target: dict, operations: list[dict]) -> dict supporting 'add', 'remove', and 'replace'. "
                "Support nested path traversal like '/a/b/c'. Raise KeyError/IndexError gracefully on invalid paths."
            ),
            test_requirements="Include assert statements verifying add, remove, replace on nested dictionaries and arrays.",
            initial_prompt="Write a complete Python JSON Patch function with thorough test assertions."
        ),
        CodingTask(
            id="algo_trie_prefix",
            category="Data Structures",
            title="Prefix Trie with Autocomplete",
            instruction=(
                "Implement a Trie class supporting insert(word), search(word), starts_with(prefix), and autocomplete(prefix, max_results=5). "
                "Must handle lowercase English letters cleanly."
            ),
            test_requirements="Include assert statements verifying exact match, non-match, prefix presence, and autocomplete suggestions.",
            initial_prompt="Implement a Prefix Trie with Autocomplete and complete test assertions."
        ),
        CodingTask(
            id="sys_rate_limiter",
            category="System Utilities",
            title="Token Bucket Rate Limiter",
            instruction=(
                "Implement a TokenBucketRateLimiter(rate: float, capacity: float) class with an acquire(tokens=1) -> bool method "
                "that correctly refills tokens based on elapsed monotonic time."
            ),
            test_requirements="Include assert statements verifying immediate consumption up to capacity, rejection when empty, and refill over simulated time.",
            initial_prompt="Implement a Token Bucket Rate Limiter with elapsed time simulation and test assertions."
        ),
        CodingTask(
            id="algo_interval_tree",
            category="Algorithms",
            title="Merge Overlapping Intervals",
            instruction=(
                "Write a function merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]] that merges "
                "all overlapping intervals into disjoint sorted intervals."
            ),
            test_requirements="Include assert statements for empty input, disjoint intervals, completely overlapping intervals, and unsorted inputs.",
            initial_prompt="Implement merge_intervals in Python with sorting and thorough test assertions."
        )
    ]

    @classmethod
    def get_seed(cls, index: int = None) -> CodingTask:
        if index is not None:
            return cls.SEEDS[index % len(cls.SEEDS)]
        import random
        return random.choice(cls.SEEDS)


class SelfTrainingEngine:
    """
    Autonomous Rejection Sampling & Reflective Self-Training Engine.
    Coordinates draft generation, code execution in sandbox, self-debugging on failure,
    corpus recording, and micro-LoRA synthesis.
    """

    def __init__(self, llm_instance=None, trainer=None, data_dir=None):
        self._llm = llm_instance
        # Callable(samples, rank=..., alpha=...) -> learned GGUF-named weight dict.
        # llama.cpp inference itself supplies no gradient-training implementation.
        self.trainer = trainer
        self._lock = threading.RLock()
        self.sandbox = CodeSandbox()
        self.lora_mgr = lora_manager.lora_manager

        # Storage paths
        self.data_dir = data_dir or os.path.join(project_dir, "data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.corpus_path = os.path.join(self.data_dir, "self_code_corpus.jsonl")
        self.dpo_path = os.path.join(self.data_dir, "self_code_dpo.jsonl")
        self.stats_path = os.path.join(self.data_dir, "self_training_stats.json")

        self.stats = self._load_stats()

    def attach_llm(self, llm_instance):
        with self._lock:
            self._llm = llm_instance

    def _load_stats(self) -> dict:
        if os.path.exists(self.stats_path):
            try:
                with open(self.stats_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Could not load self-training stats from %s: %s", self.stats_path, exc)
        return {
            "total_attempted": 0,
            "total_passed": 0,
            "first_draft_pass": 0,
            "self_debug_repaired": 0,
            "failed": 0,
            "corpus_samples": 0,
            "dpo_pairs": 0,
            "syntax_accuracy_pct": 0.0,
            "overall_pass_pct": 0.0,
            "last_training_time": None
        }

    def _save_stats(self):
        try:
            with open(self.stats_path, "w", encoding="utf-8") as f:
                json.dump(self.stats, f, indent=4)
        except OSError as exc:
            logger.error("Could not save self-training stats to %s: %s", self.stats_path, exc)

    @staticmethod
    def extract_python_code(raw_output: str) -> str:
        """Extracts clean Python code from markdown code blocks or raw text, robust against nested/unclosed fences."""
        if not raw_output or not raw_output.strip():
            return ""

        fence = "```"
        if fence in raw_output:
            first_idx = raw_output.find(fence)
            last_idx = raw_output.rfind(fence)
            if last_idx > first_idx:
                inner = raw_output[first_idx:last_idx]
            else:
                inner = raw_output[first_idx + 3:]
            lines = inner.splitlines()
            code_lines = [
                line for line in lines
                if not line.strip().startswith(fence) and line.strip().lower() not in ("python", "py")
            ]
            code = "\n".join(code_lines).strip()
            if code:
                return code

        # Fallback to direct lines without fences
        lines = [l for l in raw_output.splitlines() if not l.strip().startswith(fence)]
        return "\n".join(lines).strip()

    def _generate_llm(self, prompt: str, temperature: float = 0.2, max_tokens: int = 2048) -> str:
        """Generates text from the attached Llama model instance."""
        if self._llm is None:
            raise RuntimeError("Base LLM instance is not attached to SelfTrainingEngine.")

        messages = [
            {
                "role": "system",
                "content": (
                    "You are an Elite AI Python Systems Architect. You write robust, modular, production-grade Python code. "
                    "Always output clean, self-contained Python scripts. "
                    "At the bottom of your code, include executable assert statements that verify all logic under test. "
                    "Ensure indentation, syntax, and types are 100% correct."
                )
            },
            {"role": "user", "content": prompt}
        ]

        # Use create_chat_completion with fallback to __call__
        if hasattr(self._llm, "create_chat_completion"):
            resp = self._llm.create_chat_completion(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens
            )
            return resp["choices"][0]["message"]["content"]
        else:
            resp = self._llm(prompt, temperature=temperature, max_tokens=max_tokens)
            return resp["choices"][0]["text"]

    def run_training_cycle(
        self,
        task: CodingTask,
        temperature: float = 0.25,
        max_repairs: int = 2,
        verbose: bool = True
    ) -> Dict:
        """
        Executes a complete self-training cycle on a given CodingTask:
        1. Draft Generation
        2. Sandbox Verification
        3. Reflective Self-Debugging on failure
        4. Dataset Recording (Corpus + DPO)
        """
        require_host_execution()  # Refuse before generation, retries, or stats mutation.
        self.stats["total_attempted"] += 1
        result_record = {
            "task_id": task.id,
            "title": task.title,
            "passed": False,
            "drafts_count": 0,
            "repaired": False,
            "execution_time_sec": 0.0
        }

        if verbose:
            print(f"\n{COLOR_CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━{COLOR_RESET}")
            print(f"{COLOR_BOLD}[Self-Training Task]{COLOR_RESET} {task.title} ({COLOR_YELLOW}{task.category}{COLOR_RESET})")
            print(f"{COLOR_GRAY}{task.instruction[:100]}...{COLOR_RESET}")

        # Step 1: Generate initial draft
        prompt = (
            f"TASK: {task.instruction}\n\n"
            f"REQUIREMENTS:\n{task.test_requirements}\n\n"
            "Provide the complete Python code enclosed in ```python ... ``` with runnable assertions at the bottom."
        )

        initial_raw = self._generate_llm(prompt, temperature=temperature)
        initial_code = self.extract_python_code(initial_raw)
        result_record["drafts_count"] += 1

        # Step 2: Test Draft 1 in Sandbox
        verif = self.sandbox.execute_code(initial_code)

        if verif.passed:
            if verbose:
                print(f"  {COLOR_GREEN}✓ Draft 1 PASSED{COLOR_RESET} (AST Valid, Exit Code 0 in {verif.execution_time_sec}s)")
            self.stats["total_passed"] += 1
            self.stats["first_draft_pass"] += 1
            result_record["passed"] = True
            result_record["execution_time_sec"] = verif.execution_time_sec

            # Save to verified corpus
            self._record_corpus(task, initial_code, verif.execution_time_sec)

        else:
            # Failed initial draft -> Record as rejected for DPO
            failed_draft = initial_code
            if verbose:
                print(f"  {COLOR_RED}✗ Draft 1 FAILED ({verif.error_type}): {verif.error_message}{COLOR_RESET}")
                print(f"  {COLOR_MAGENTA}⚡ Initiating Reflective Self-Debugging Loop...{COLOR_RESET}")

            current_code = initial_code
            current_verif = verif
            repaired_successfully = False

            # Step 3: Self-Correction Loop (Critique & Repair)
            for attempt in range(1, max_repairs + 1):
                repair_prompt = (
                    f"Your previous Python implementation failed execution with the following error:\n\n"
                    f"ERROR TYPE: {current_verif.error_type}\n"
                    f"TRACEBACK / DETAILS:\n{current_verif.error_message}\n\n"
                    f"PREVIOUS CODE:\n```python\n{current_code}\n```\n\n"
                    "INSTRUCTIONS: Analyze what caused the error (e.g. unexpected indent, off-by-one, failed assertion). "
                    "Provide the complete, corrected Python script in ```python ... ``` with all imports, classes, and test assertions fixed."
                )

                repaired_raw = self._generate_llm(repair_prompt, temperature=0.15)
                repaired_code = self.extract_python_code(repaired_raw)
                result_record["drafts_count"] += 1

                current_verif = self.sandbox.execute_code(repaired_code)
                if current_verif.passed:
                    if verbose:
                        print(f"  {COLOR_GREEN}✓ Repair Attempt {attempt} SUCCEEDED!{COLOR_RESET} (Resolved {verif.error_type} in {current_verif.execution_time_sec}s)")
                    repaired_successfully = True
                    self.stats["total_passed"] += 1
                    self.stats["self_debug_repaired"] += 1
                    result_record["passed"] = True
                    result_record["repaired"] = True
                    result_record["execution_time_sec"] = current_verif.execution_time_sec

                    # Record verified passing code to corpus
                    self._record_corpus(task, repaired_code, current_verif.execution_time_sec)

                    # Record DPO Pair: Chosen = Repaired, Rejected = Initial Broken Draft
                    self._record_dpo(task, prompt, repaired_code, failed_draft)
                    break
                else:
                    if verbose:
                        print(f"  {COLOR_YELLOW}⚠ Repair Attempt {attempt} still failed: {current_verif.error_type}{COLOR_RESET}")
                    current_code = repaired_code

            if not repaired_successfully:
                self.stats["failed"] += 1
                if verbose:
                    print(f"  {COLOR_RED}✗ Task exhausted repair attempts without passing.{COLOR_RESET}")

        # Update telemetry percentages
        total = self.stats["total_attempted"]
        passed = self.stats["total_passed"]
        self.stats["overall_pass_pct"] = round((passed / total) * 100, 1) if total > 0 else 0.0
        self.stats["last_training_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._save_stats()

        return result_record

    def _record_corpus(self, task: CodingTask, code: str, exec_time: float):
        """Appends verified passing code sample to JSONL corpus."""
        entry = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "task_id": task.id,
            "category": task.category,
            "title": task.title,
            "instruction": task.instruction,
            "verified_code": code,
            "execution_time_sec": exec_time,
            "ast_validated": True
        }
        with open(self.corpus_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        self.stats["corpus_samples"] += 1

    def _record_dpo(self, task: CodingTask, prompt: str, chosen: str, rejected: str):
        """Appends self-debugged DPO pair to JSONL dataset."""
        entry = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "task_id": task.id,
            "category": task.category,
            "prompt": prompt,
            "chosen": chosen,
            "rejected": rejected
        }
        with open(self.dpo_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        self.stats["dpo_pairs"] += 1

    def synthesize_lora_from_corpus(self, rank: int = 16, alpha: float = 32.0) -> Tuple[bool, str]:
        """Export an external trainer's learned weights; never auto-activate them.

        Export success is not evidence of behavioral improvement. Evaluate on
        independent held-out tasks before explicitly loading the resulting adapter.
        """
        if self.trainer is None:
            return False, "Training unavailable: no corpus trainer configured; no adapter created or activated."
        if (not isinstance(rank, int) or isinstance(rank, bool) or rank <= 0 or
                not isinstance(alpha, (int, float)) or not math.isfinite(alpha) or alpha <= 0):
            return False, "Training requires positive rank and finite positive alpha."
        adapter_path = os.path.join(self.lora_mgr.adapters_dir, "self_coder_lora.gguf")

        # Target middle and upper attention and MLP projections
        target_layers = [6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
        target_projections = ["attn_q", "attn_k", "attn_v", "attn_output"]

        try:
            with open(self.corpus_path, encoding="utf-8") as corpus:
                samples = [json.loads(line) for line in corpus if line.strip()]
            if not samples or any(not isinstance(s, dict) or s.get("ast_validated") is not True
                                  or not isinstance(s.get("instruction"), str) or not s["instruction"].strip()
                                  or not isinstance(s.get("verified_code"), str) or not s["verified_code"].strip()
                                  or not CodeSandbox.verify_syntax(s["verified_code"])[0]
                                  for s in samples):
                return False, "Training requires a non-empty verified corpus."
            weights = self.trainer(samples, rank=rank, alpha=alpha)
            if not weights:
                return False, "Trainer returned no learned weights; no adapter created."
            ok = self.lora_mgr.create_micro_lora(
                output_path=adapter_path,
                rank=rank,
                alpha=alpha,
                layers=target_layers,
                target_projections=target_projections,
                init_weights=weights,
                require_nonzero_update=True
            )
            if not ok:
                return False, "Failed to create GGUF LoRA adapter via lora_manager."

            return True, "Exported self_coder_lora.gguf; behavioral improvement unverified, adapter not activated."
        except Exception as e:
            return False, f"Error synthesizing self-coder LoRA: {e}"


# Global singleton instances
self_training_engine = SelfTrainingEngine()


class IdleSelfTrainer:
    """
    Background daemon that monitors user inactivity.
    If the user has not interacted for 30 minutes, it automatically initiates
    background self-training problem cycles using idle GPU resources.
    Checks user activity between cycles; ongoing generation/execution is not interrupted.
    """

    def __init__(self, engine: SelfTrainingEngine = None, idle_threshold_sec: int = 1800):
        self.engine = engine or self_training_engine
        self.idle_threshold_sec = idle_threshold_sec  # Default 30 mins = 1800s
        self.last_user_activity = time.time()
        self.is_enabled = False  # Corpus generation executes code; enable explicitly.
        self.is_training_active = False
        self._stop_event = threading.Event()
        self._daemon_thread = None
        self._lock = threading.RLock()
        self.pool = ProblemPool()

        # Telemetry for welcome-back recap
        self.away_cycles_completed = 0
        self.away_cycles_passed = 0
        self.away_cycles_repaired = 0
        self.away_start_time = None

    def notify_user_activity(self) -> Optional[str]:
        """
        Called when user sends input. Resets inactivity timer.
        If idle training was running, returns a welcome-back briefing.
        """
        with self._lock:
            self.last_user_activity = time.time()
            if self.away_cycles_completed > 0:
                self.is_training_active = False
                completed = self.away_cycles_completed
                passed = self.away_cycles_passed
                repaired = self.away_cycles_repaired

                # Reset counters
                self.away_cycles_completed = 0
                self.away_cycles_passed = 0
                self.away_cycles_repaired = 0
                self.away_start_time = None

                return (
                    f"While you were away, I ran {completed} autonomous self-training cycle(s) in the background. "
                    f"{passed}/{completed} passed generated tests ({repaired} self-repaired), "
                    f"and recorded corpus samples. Adapter improvement has not been verified."
                )
            self.is_training_active = False
            return None

    def start_idle_daemon(self, idle_threshold_sec: int = 1800):
        """Starts background idle monitor thread."""
        with self._lock:
            self.idle_threshold_sec = idle_threshold_sec
            self.last_user_activity = time.time()
            if self._daemon_thread is not None and self._daemon_thread.is_alive():
                return

            self._stop_event.clear()
            self._daemon_thread = threading.Thread(
                target=self._idle_worker_loop,
                daemon=True,
                name="IdleSelfTrainingDaemon"
            )
            self._daemon_thread.start()

    def stop_idle_daemon(self):
        """Stops background idle monitor."""
        self._stop_event.set()

    def _idle_worker_loop(self):
        """Main background loop monitoring inactivity."""
        cycle_idx = 0
        while not self._stop_event.is_set():
            time.sleep(5.0)  # Check every 5 seconds

            if not self.is_enabled:
                continue

            idle_duration = time.time() - self.last_user_activity
            if idle_duration >= self.idle_threshold_sec:
                # User has been idle for >= threshold!
                if self.engine._llm is None:
                    continue

                with self._lock:
                    self.is_training_active = True
                    if self.away_start_time is None:
                        self.away_start_time = time.time()

                # Pick a challenge from problem pool
                task = self.pool.get_seed(cycle_idx)
                cycle_idx += 1

                try:
                    # Run 1 cycle quietly in background
                    res = self.engine.run_training_cycle(
                        task=task,
                        temperature=0.25,
                        max_repairs=2,
                        verbose=False
                    )

                    with self._lock:
                        self.away_cycles_completed += 1
                        if res.get("passed"):
                            self.away_cycles_passed += 1
                            if res.get("repaired"):
                                self.away_cycles_repaired += 1

                        # Every 3 passed cycles, refresh LoRA
                        if self.away_cycles_passed > 0 and self.away_cycles_passed % 3 == 0:
                            self.engine.synthesize_lora_from_corpus(rank=16, alpha=32.0)

                except Exception as exc:
                    logger.warning("Idle corpus cycle failed: %s", exc)

                # Gentle 15s cooldown between problems so GPU stays cool
                for _ in range(15):
                    if self._stop_event.is_set():
                        break
                    # If user returned during cooldown, exit immediately
                    if time.time() - self.last_user_activity < self.idle_threshold_sec:
                        with self._lock:
                            self.is_training_active = False
                        break
                    time.sleep(1.0)


idle_trainer = IdleSelfTrainer()

