"""
helpers/project_copilot.py - Dual-Agent Background Project Execution Engine for Gemma V6.
Coordinates between:
1. The "Smart Boy" (12B Lead Architect & Heavy Coder) running in an autonomous background thread.
2. The "Companion Agent" (Fast Interactive Co-Pilot) keeping the live terminal chat active and responsive,
   answering questions, giving live progress reports, relaying user notes to the Smart Boy, and controlling tools.
"""

import os
import sys
import time
import threading
import uuid
import json
import re
import traceback
from typing import List, Dict, Optional, Tuple, Callable

# Ensure root scripts directory is on sys.path
script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

# ANSI Colors
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"

# Collaborative Preemption: Allows interactive user CLI queries to preempt background workers
USER_INTERACTIVE_PREEMPTION = threading.Event()

def notify_user_active():
    """Signals that user is actively executing a foreground turn. Background workers pause to yield GPU."""
    USER_INTERACTIVE_PREEMPTION.set()

def notify_user_idle():
    """Signals that foreground turn is complete. Background workers resume."""
    USER_INTERACTIVE_PREEMPTION.clear()

class ProjectStatusBoard:
    """
    Thread-safe shared state hub between the Smart Boy and the Companion Agent.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self.active_project_id: Optional[str] = None
        self.goal_description: str = ""
        self.status: str = "IDLE"  # IDLE, PLANNING, BUILDING, TESTING, REPAIRING, COMPLETED, FAILED, CANCELLED
        self.current_step: int = 0
        self.total_estimated_steps: int = 6
        self.current_action: str = "Idle"
        self.progress_pct: int = 0
        self.start_time: Optional[float] = None
        self.end_time: Optional[float] = None
        self.files_modified: List[str] = []
        self.latest_thought: str = ""
        self.inbox_notes: List[Dict[str, str]] = []  # User guidance injected mid-task
        self.final_result: Optional[str] = None
        self.error: Optional[str] = None
        self.callbacks: List[Callable] = []

    def start_project(self, goal: str, estimated_steps: int = 6) -> str:
        with self._lock:
            self.active_project_id = f"proj_{uuid.uuid4().hex[:6]}"
            self.goal_description = goal.strip()
            self.status = "PLANNING"
            self.current_step = 0
            self.total_estimated_steps = estimated_steps
            self.current_action = "Initializing architecture and task plan..."
            self.progress_pct = 5
            self.start_time = time.time()
            self.end_time = None
            self.files_modified = []
            self.latest_thought = "Analyzing user goals, project dependencies, and file structures..."
            self.inbox_notes = []
            self.final_result = None
            self.error = None
            return self.active_project_id

    def update_step(self, step_num: int, action: str, thought: str = "", progress_pct: int = None, status: str = None):
        with self._lock:
            self.current_step = step_num
            self.current_action = action
            if status:
                self.status = status
            if thought:
                self.latest_thought = thought
            if progress_pct is not None:
                self.progress_pct = min(99, max(5, progress_pct))
            else:
                self.progress_pct = min(95, max(5, int((step_num / max(1, self.total_estimated_steps)) * 100)))

    def record_file_touch(self, file_path: str):
        with self._lock:
            base = os.path.basename(file_path)
            if base not in self.files_modified:
                self.files_modified.append(base)

    def inject_user_note(self, note: str):
        with self._lock:
            self.inbox_notes.append({
                "timestamp": time.strftime("%H:%M:%S"),
                "note": note.strip()
            })

    def pop_inbox_notes(self) -> List[str]:
        with self._lock:
            notes = [n["note"] for n in self.inbox_notes]
            self.inbox_notes.clear()
            return notes

    def mark_completed(self, final_result: str):
        with self._lock:
            self.status = "COMPLETED"
            self.progress_pct = 100
            self.current_action = "All tasks completed successfully."
            self.final_result = final_result
            self.end_time = time.time()
            self._notify_callbacks("COMPLETED")

    def mark_failed(self, error_msg: str):
        with self._lock:
            self.status = "FAILED"
            self.error = error_msg
            self.end_time = time.time()
            self._notify_callbacks("FAILED")

    def cancel(self):
        with self._lock:
            self.status = "CANCELLED"
            self.current_action = "Project execution stopped by user."
            self.end_time = time.time()
            self._notify_callbacks("CANCELLED")

    def is_active(self) -> bool:
        with self._lock:
            return self.status in ("PLANNING", "BUILDING", "TESTING", "REPAIRING")

    def format_status_text(self) -> str:
        with self._lock:
            if not self.is_active():
                if self.status == "COMPLETED":
                    dur = round(self.end_time - self.start_time, 1) if self.start_time and self.end_time else 0
                    files = f" Files: {', '.join(self.files_modified)}." if self.files_modified else ""
                    return f"The Smart Boy finished '{self.goal_description}' in {dur}s.{files}"
                return "The Smart Boy is currently idle. No background project is running."

            elapsed = int(time.time() - self.start_time)
            files = f" | Files touched: {', '.join(self.files_modified)}" if self.files_modified else ""
            notes_alert = f" ({len(self.inbox_notes)} note(s) queued for him)" if self.inbox_notes else ""

            return (
                f"The Smart Boy is currently working on: '{self.goal_description}' ({self.progress_pct}% complete, {elapsed}s elapsed).\n"
                f"  • Status: {self.status} (Step {self.current_step}/{self.total_estimated_steps})\n"
                f"  • Current Action: {self.current_action}{files}{notes_alert}"
            )

    def _notify_callbacks(self, event: str):
        for cb in self.callbacks:
            try:
                cb(self, event)
            except Exception:
                pass


class SmartBoyWorker:
    """
    Autonomous background worker running the 12B model for heavy multi-step tasks.
    """

    def __init__(self, board: ProjectStatusBoard, llm_instance=None, tool_runner: Callable = None):
        self.board = board
        self.llm = llm_instance
        self.tool_runner = tool_runner
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.RLock()

    def attach_llm(self, llm_instance):
        with self._lock:
            self.llm = llm_instance

    def attach_tool_runner(self, runner: Callable):
        with self._lock:
            self.tool_runner = runner

    def launch_project(self, goal: str, context_history: List[Dict] = None) -> str:
        """Starts the Smart Boy in a background daemon thread."""
        with self._lock:
            if self.board.is_active():
                return f"Smart Boy is already busy on: '{self.board.goal_description}'"

            self._stop_event.clear()
            project_id = self.board.start_project(goal)

            self._worker_thread = threading.Thread(
                target=self._run_autonomous_project,
                args=(goal, context_history or []),
                daemon=True,
                name=f"SmartBoyWorker-{project_id}"
            )
            self._worker_thread.start()
            return project_id

    def launch_coding_task(
        self,
        user_query: str,
        messages: List[Dict],
        llm=None,
        routing_cfg: dict = None,
        save_fn: Callable = None,
        on_complete: Callable = None,
        on_progress: Callable = None,
        on_preview: Callable = None
    ) -> str:
        """Starts an asynchronous code generation turn in the background."""
        with self._lock:
            if self.board.is_active():
                return f"Smart Boy is already busy on: '{self.board.goal_description}'"

            self.last_verification = None
            self.last_response_metrics = None
            def progress(stage):
                if on_progress:
                    try:on_progress(stage)
                    except Exception:pass
            def emit_preview(text):
                if on_preview:
                    try:on_preview(text)
                    except Exception:pass
            self._stop_event.clear()
            project_id = self.board.start_project(f"Coding task: {user_query.strip()[:50]}")

            def _run_coding():
                progress('Writing code')
                self.board.update_step(1, "Generating code architecture...", status="BUILDING", progress_pct=25)
                reply = ""
                try:
                    stop_tokens = ["<end_of_turn>", "<|im_end|>", "<|tool_call_end|>", "<tool_call|>", "<|im_start|>"]
                    target_llm = llm or self.llm
                    if target_llm is None:
                        self.board.mark_failed("LLM instance is not available.")
                        if on_complete:
                            on_complete("Error: LLM not available", None)
                        return

                    cfg = routing_cfg or {}
                    max_toks = cfg.get("max_tokens")
                    temp = cfg.get("temperature", 0.2)
                    min_p = cfg.get("min_p", 0.05)

                    if hasattr(target_llm, "create_chat_completion"):
                        import time
                        from helpers.response_metrics import decode_snapshot,response_metrics
                        inference_start=time.perf_counter();first_response=None;first_decode=None
                        from helpers.mtp_backend import MtpStreamInterrupted
                        for attempt in range(2):
                            reply = ""
                            emit_preview(reply)
                            first_response=None;first_decode=None
                            try:
                                gen = target_llm.create_chat_completion(
                                    messages=messages, max_tokens=max_toks, temperature=temp,
                                    repeat_penalty=1.05, min_p=min_p, stop=stop_tokens, stream=True)
                                for chunk in gen:
                                    if self._stop_event.is_set():
                                        self.board.cancel()
                                        progress('Cancelled')
                                        gen.close()
                                        return
                                    content=chunk["choices"][0].get("delta", {}).get("content", "") or ""
                                    if content and first_response is None:
                                        first_response=time.perf_counter();first_decode=decode_snapshot(target_llm)
                                    reply += content
                                    if content:emit_preview(reply)
                                break
                            except MtpStreamInterrupted:
                                if attempt:raise
                                # Nothing has been saved/executed; discard the partial code.
                                self.board.update_step(1, "Retrying with original engine...", status="BUILDING", progress_pct=25)
                                progress('Retrying generation')
                        self.last_response_metrics=response_metrics(inference_start,first_response,time.perf_counter(),first_decode,decode_snapshot(target_llm))
                    else:
                        reply = str(target_llm(messages[-1]["content"], max_tokens=1500, temperature=temp))
                        emit_preview(reply)

                    for stop in stop_tokens:
                        reply = reply.replace(stop, "")
                    reply = reply.strip()
                    if not reply:
                        raise RuntimeError("Model returned an empty coding response; please retry.")

                    saved_path = None
                    if save_fn:
                        progress('Saving code')
                        try:
                            saved_path = save_fn(reply, user_query, silent=True)
                        except Exception:
                            saved_path = None

                    if saved_path:
                        self.board.record_file_touch(saved_path)
                        if str(saved_path).lower().endswith('.py'):
                            progress('Checking Python syntax')
                            try:
                                from helpers.code_verification import verify
                                self.last_verification = verify(saved_path)
                            except (OSError, ValueError) as exc:
                                self.last_verification = {'syntax_checked': False,
                                    'behavior_tested': False, 'error': str(exc)}

                    from helpers.coding_output import ground_verification_status
                    reply=ground_verification_status(reply,self.last_verification)
                    self.board.mark_completed(reply)

                    if on_complete:
                        on_complete(reply, saved_path)

                except Exception as ex:
                    self.board.mark_failed(str(ex))
                    if on_complete:
                        on_complete(f"Error: {ex}", None)

            self._worker_thread = threading.Thread(
                target=_run_coding,
                daemon=True,
                name=f"SmartBoyCodingWorker-{project_id}"
            )
            self._worker_thread.start()
            return project_id

    def cancel_active_project(self):
        """Cancels running project gracefully."""
        self._stop_event.set()
        self.board.cancel()

    def _run_autonomous_project(self, goal: str, initial_context: List[Dict]):
        """Background execution loop for multi-step projects."""
        try:
            from helpers import agentic_loop
        except Exception:
            agentic_loop = None

        max_steps = 15
        step = 0

        # Initial prompt for Smart Boy
        messages = [
            {
                "role": "system",
                "content": (
                    "You are the 'Smart Boy' - Lead Autonomous Software Architect & Systems Engineer. "
                    "You are executing a project in the background while the user continues chatting with the front-desk agent. "
                    "Use a Thought -> Action -> Observation loop with available tools to complete the goal step-by-step. "
                    "Write robust, complete, and syntactically clean code. "
                    "When finished, summarize your completed architecture and files in your final message."
                )
            },
            {
                "role": "user",
                "content": f"AUTONOMOUS PROJECT OBJECTIVE: {goal}\n\nExecute all necessary steps to complete this project."
            }
        ]

        self.board.update_step(1, "Planning project breakdown and architecture...", status="BUILDING", progress_pct=10)

        while step < max_steps and not self._stop_event.is_set():
            step += 1

            # Ingest user notes mid-flight if any
            inbox = self.board.pop_inbox_notes()
            if inbox:
                notes_text = "\n".join([f"- {n}" for n in inbox])
                messages.append({
                    "role": "user",
                    "content": f"[USER GUIDANCE INJECTED MID-TASK]:\nThe user requested the following adjustments:\n{notes_text}\nIncorporate these immediately into your current plan."
                })
                self.board.update_step(step, f"Incorporated user note: {inbox[-1]}", thought="Adjusting architecture to user note")

            # Check for cancellation
            if self._stop_event.is_set():
                break

            # Generate step reasoning & tool calls
            if self.llm is None:
                self.board.mark_failed("LLM instance is not available to Smart Boy worker.")
                return

            try:
                # LLM Call
                if hasattr(self.llm, "create_chat_completion"):
                    resp = self.llm.create_chat_completion(
                        messages=messages,
                        temperature=0.2,
                        max_tokens=1500
                    )
                    reply = resp["choices"][0]["message"]["content"]
                else:
                    reply = str(self.llm(messages[-1]["content"], max_tokens=1000, temperature=0.2))

                messages.append({"role": "assistant", "content": reply})

                # Extract tool call
                tool_call_match = re.search(r"<<TOOL:(\w+)>>\s*([\s\S]*?)<<END_TOOL>>", reply)

                if not tool_call_match:
                    # No tool call = Smart boy completed his task and provided final report!
                    self.board.mark_completed(reply)
                    return

                t_name = tool_call_match.group(1).strip()
                t_args_raw = tool_call_match.group(2).strip()

                # Parse arguments
                t_args = {}
                for line in t_args_raw.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        t_args[k.strip()] = v.strip()

                # Record file touches
                if "path" in t_args:
                    self.board.record_file_touch(t_args["path"])

                # Update board status
                act_desc = f"Executing {t_name} ({t_args.get('action', t_args.get('target', ''))})"
                pct = min(95, int(15 + (step / max_steps) * 80))
                self.board.update_step(step, act_desc, thought=reply[:120], progress_pct=pct, status="BUILDING")

                # Execute tool if runner attached
                observation = ""
                if self.tool_runner:
                    try:
                        observation = self.tool_runner(t_name, t_args)
                    except Exception as ex:
                        observation = f"Tool execution error: {ex}"
                else:
                    observation = f"Simulated success for {t_name}."

                messages.append({"role": "user", "content": f"OBSERVATION:\n{observation}"})

            except Exception as e:
                self.board.update_step(step, f"Encountered error: {e}", status="REPAIRING")
                time.sleep(1.0)

        if not self._stop_event.is_set():
            self.board.mark_completed("Smart Boy finished executing all autonomous project steps.")


class CompanionAgent:
    """
    Fast interactive chat co-pilot that answers the user while the Smart Boy is working.
    """

    def __init__(self, board: ProjectStatusBoard, worker: SmartBoyWorker):
        self.board = board
        self.worker = worker
        self._companion_llm = None
        self._llm_lock = threading.Lock()
        self._llm_tried = False

    def _ensure_companion_llm(self):
        if self._companion_llm is not None:
            return self._companion_llm
        try:
            from helpers.subconscious_engine import get_shared_2b_cpu_model, _SHARED_2B_LOCK
            self._companion_llm = get_shared_2b_cpu_model()
            self._llm_lock = _SHARED_2B_LOCK
        except Exception:
            self._companion_llm = None
        return self._companion_llm

    def is_project_query(self, text: str) -> bool:
        """Determines if the user's message is asking about or directing the Smart Boy."""
        txt = text.lower().strip()
        signals = [
            "how's it going", "how is it going", "how is the project", "what's he doing",
            "what is he doing", "check on him", "status", "progress", "smart boy",
            "tell him", "also add", "make sure he", "make sure it", "cancel project",
            "stop the project", "stop project", "abort", "cancel goal"
        ]
        return any(s in txt for s in signals)

    def handle_project_query(self, text: str) -> str:
        """Responds to project status queries or relays user instructions."""
        txt = text.lower().strip()

        # Cancellation
        if any(w in txt for w in ["cancel", "stop project", "abort", "kill project"]):
            if self.board.is_active():
                self.worker.cancel_active_project()
                return "I've instructed the Smart Boy to halt the project immediately. He has stopped."
            return "There is no background project currently running."

        # Relaying notes / user steering to Smart Boy
        if any(txt.startswith(p) for p in ["tell him to", "tell him", "also add", "make sure he", "make sure it"]):
            if self.board.is_active():
                clean_note = text
                for p in ["tell him to", "tell him", "also add", "make sure he", "make sure it"]:
                    if txt.startswith(p):
                        clean_note = text[len(p):].strip()
                        break
                self.board.inject_user_note(clean_note)
                return f"Got it! I passed your note to the Smart Boy for his next step: *'{clean_note}'*. He's working on it!"
            return "The Smart Boy isn't running a project right now. Want me to start one for you?"

        # General status inquiry
        return self.board.format_status_text()

    def handle_user_message(self, text: str, messages_history: List[Dict] = None) -> Tuple[str, float, int]:
        """
        Handles ANY user message while the background worker is active.
        Returns: (reply_text, elapsed_seconds, token_count)
        """
        t0 = time.time()
        
        # 1. Project steering / status / notes / cancellation
        if self.is_project_query(text):
            reply = self.handle_project_query(text)
            elapsed = max(0.01, time.time() - t0)
            return reply, elapsed, len(reply.split())

        # 2. Tool commands
        txt_lower = text.lower().strip()
        if any(m in txt_lower for m in ["play music", "play song", "stop music", "pause music"]):
            if self.worker.tool_runner:
                try:
                    res = self.worker.tool_runner("play_music", {"action": "play"})
                    elapsed = max(0.01, time.time() - t0)
                    return f"[Music] {res}", elapsed, 10
                except Exception:
                    pass

        # 3. Dynamic LLM response via 2B model on CPU
        companion_llm = self._ensure_companion_llm()
        if companion_llm is not None:
            try:
                goal_desc = self.board.goal_description or "your coding task"
                sys_prompt = (
                    "You are Gemma, chatting with the user. Your main model is busy in the "
                    f"background writing code for: '{goal_desc}'. Reply directly to what the user "
                    "just said, using the recent conversation for context. Be casual and concise "
                    "(1-2 short sentences). Do not open with a greeting unless they greeted you. "
                    "If they ask about the coding task, say it is still in progress."
                )
                from helpers.inference_guard import install_context_guard
                install_context_guard(companion_llm)
                with self._llm_lock:
                    resp = companion_llm.create_chat_completion(
                        messages=[{"role": "system", "content": sys_prompt}]
                        + self._recent_turns(messages_history)
                        + [{"role": "user", "content": text}],
                        temperature=0.6,
                        max_tokens=80,
                        stop=["<|im_end|>", "<end_of_turn>", "User:", "\n\n"]
                    )
                reply = resp["choices"][0]["message"]["content"].strip()
                elapsed = max(0.01, time.time() - t0)
                tok_cnt = resp.get("usage", {}).get("completion_tokens", len(reply.split()))
                return reply, elapsed, tok_cnt
            except Exception:
                pass

        # 4. Instant Persona Fallback
        reply = self._persona_reply(text)
        elapsed = max(0.01, time.time() - t0)
        return reply, elapsed, len(reply.split())

    @staticmethod
    def _recent_turns(messages_history, limit: int = 6, max_chars: int = 400) -> List[Dict]:
        """Last few plain user/assistant turns, metadata-stripped, for the 2K-context companion."""
        turns = []
        for m in reversed(messages_history or []):
            role, content = m.get("role"), m.get("content")
            if role not in ("user", "assistant") or not isinstance(content, str):
                continue
            if content.startswith("<<OBSERVATION") or "<<TOOL:" in content:
                continue
            # User turns carry a '[System Metadata ...]' prefix; keep only the typed text.
            if role == "user" and content.startswith("[System Metadata"):
                content = content.split("\n\n")[-1]
            content = content.strip()
            if not content:
                continue
            turns.append({"role": role, "content": content[:max_chars]})
            if len(turns) >= limit:
                break
        turns.reverse()
        # Chat templates require alternating roles starting with user.
        cleaned = []
        for t in turns:
            if cleaned and cleaned[-1]["role"] == t["role"]:
                cleaned[-1] = t
            else:
                cleaned.append(t)
        while cleaned and cleaned[0]["role"] != "user":
            cleaned.pop(0)
        if cleaned and cleaned[-1]["role"] == "user":
            cleaned.pop()
        return cleaned

    def _persona_reply(self, text: str) -> str:
        txt = text.lower().strip()
        goal = self.board.goal_description or "your coding task"
        if any(txt.startswith(g) for g in ["hi", "hey", "hello", "yo", "sup", "howdy"]):
            return "Hey! I'm working on your code in the background. What's on your mind?"
        elif "how are you" in txt:
            return "I'm doing great! Focusing on writing clean code for you in the background while keeping you company. How are you holding up?"
        elif any(q in txt for q in ["what are you doing", "what r u doing", "what are u doing"]):
            return f"I'm currently writing {goal} for you in the background. Feel free to chat with me or tell me if you want any specific features!"
        elif "joke" in txt:
            return "Why do Python programmers prefer dark mode? Because light attracts bugs! :)"
        elif "thanks" in txt or "thank you" in txt:
            return "You're welcome!"
        else:
            return f"I'm building {goal} in the background. Let me know if you want to adjust anything."


# Shared singletons
project_board = ProjectStatusBoard()
smart_boy_worker = SmartBoyWorker(project_board)
companion_agent = CompanionAgent(project_board, smart_boy_worker)
