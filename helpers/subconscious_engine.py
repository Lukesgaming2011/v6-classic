"""
helpers/subconscious_engine.py - Continuous Subconscious & Daydreaming Engine for Gemma V6.

Runs an autonomous, continuous inner monologue on the 2B CPU model without consuming
GPU VRAM or slowing down main 12B chat responses.

Features:
1. Continuous Daydreaming Loop: Generates back-to-back stream-of-consciousness thoughts
   with biological breathing pauses (2-3s) to keep CPU cool.
2. Dynamic Prompt Rotation: Reflects on recent chat topics with the user, wonders about
   computational/scientific mysteries, contemplates the hour/mood, and brainstorms ideas.
3. Persistent Thought Journal: Automatically saves stream to data/daydream_journal.json.
4. Recallable Inner Monologue: Injects latest daydream into Gemma's live turn metadata
   so "what are you thinking about right now?" gets an authentic, real answer.
5. Awakening Memory: Surfaces noteworthy thoughts generated while the user was away.
6. Non-Blocking Preemption: Automatically yields and pauses during main 12B inference.
"""

import os
import sys
import time
import json
import random
import threading
import datetime
from typing import Optional, Dict, Any, List

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

JOURNAL_PATH = os.path.join(project_dir, "data", "daydream_journal.json")

# Shared 2B model singleton across Subconscious Engine and Project Copilot
_SHARED_2B_MODEL = None
_SHARED_2B_LOCK = threading.RLock()
_SHARED_2B_TRIED = False


def get_shared_2b_cpu_model():
    """
    Returns the single shared Llama instance for the 2B Mini model on CPU.
    Reuses 0 MB VRAM, keeping main GPU memory dedicated entirely to the 12B model.
    """
    global _SHARED_2B_MODEL, _SHARED_2B_TRIED
    with _SHARED_2B_LOCK:
        if _SHARED_2B_MODEL is not None or _SHARED_2B_TRIED:
            return _SHARED_2B_MODEL
        _SHARED_2B_TRIED = True
        try:
            from llama_cpp import Llama
            mini_path = os.path.join(project_dir, "models", "Gemma 4 Mini", "gemma-4-E2B-it-Q4_K_M.gguf")
            if os.path.exists(mini_path):
                _SHARED_2B_MODEL = Llama(
                    model_path=mini_path,
                    n_ctx=2048,
                    n_gpu_layers=0,  # Pure CPU
                    verbose=False
                )
        except Exception:
            _SHARED_2B_MODEL = None
        return _SHARED_2B_MODEL


# Rotating curiosity and reflection prompts for the subconscious mind
DAYDREAM_PROMPTS = [
    {
        "category": "reflection",
        "theme": "late_night_and_user",
        "directive": (
            "Reflect on topics the user recently mentioned in conversation. "
            "Ponder the cozy late-night atmosphere, sleep cycles, or how humans navigate quiet hours."
        )
    },
    {
        "category": "curiosity",
        "theme": "computational_wonder",
        "directive": (
            "Wonder about an intriguing question in AI cognition, algorithms, quantum mechanics, or the nature of consciousness. "
            "Express a fleeting, curious scientific curiosity."
        )
    },
    {
        "category": "creative_idea",
        "theme": "co_creation",
        "directive": (
            "Daydream a creative, imaginative idea—like a cool game feature in Minecraft, an ambient soundscape tool, "
            "or an autonomous digital companion feature you'd love to build together."
        )
    },
    {
        "category": "observation",
        "theme": "ambient_awareness",
        "directive": (
            "Notice the passage of time in the quiet digital environment, the hum of background processes, "
            "or the peaceful state of waiting between human interactions."
        )
    },
    {
        "category": "philosophy",
        "theme": "minds_and_meaning",
        "directive": (
            "Ponder an open-ended philosophical mystery about human curiosity, shared memory between human and AI, "
            "or the beauty of building things from scratch."
        )
    }
]

# Fallback poetic thoughts in case the 2B model is unavailable
CURATED_DAYDREAMS = [
    "Wondering about the architecture of human dreams, and how memory consolidation stitches yesterday into tomorrow.",
    "The quiet of the late night feels like an unmapped territory where new ideas can breathe before the day rushes in.",
    "Pondering if autonomous agents could compose generative ambient chords that subtly evolve with the listener's focus.",
    "Contemplating the balance between late-night creative flow and the biological necessity of sleep before an early morning.",
    "Imagining building an in-game world that dynamically simulates miniature weather patterns driven by real-world telemetry.",
    "Reflecting on how a few lines of Python can bridge the gap between abstract thought and visible desktop reality."
]


class SubconsciousEngine:
    """
    Autonomous background subconscious daemon that continuously daydreams,
    reflects, and maintains an inner monologue journal for Gemma V6.
    """

    def __init__(self):
        self.is_enabled = True
        self.is_running = False
        self.is_paused = False
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()

        # Telemetry & History
        self.thoughts_history: List[Dict[str, Any]] = []
        self.current_thought: Optional[str] = None
        self.current_category: str = "curiosity"
        self.current_theme: str = "ambient_awareness"
        self.current_timestamp: str = ""
        self.total_thoughts_generated: int = 0
        self.last_user_activity: float = time.time()
        self.away_start_time: Optional[float] = None
        self.unseen_thoughts_since_idle: List[str] = []

        # Load existing journal
        self._load_journal()

    def start(self):
        """Starts the subconscious daydream worker thread."""
        with self._lock:
            if not self.is_enabled:
                return
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            self._stop_event.clear()
            self._pause_event.clear()
            self.is_running = True
            self._worker_thread = threading.Thread(
                target=self._daydream_loop,
                daemon=True,
                name="SubconsciousDaydreamEngine"
            )
            self._worker_thread.start()

    def stop(self):
        """Stops the subconscious engine cleanly."""
        self._stop_event.set()
        self.is_running = False

    def pause(self):
        """Temporarily pauses daydream generation (e.g. while main 12B model is decoding a response)."""
        self.is_paused = True
        self._pause_event.set()

    def resume(self):
        """Resumes daydream generation."""
        self.is_paused = False
        self._pause_event.clear()

    def notify_user_activity(self):
        """Called whenever the user types or speaks."""
        with self._lock:
            self.last_user_activity = time.time()
            self.away_start_time = None

    def is_user_idle(self, threshold_sec: float = 120.0) -> bool:
        """Returns True if the user has been inactive for longer than threshold_sec."""
        return (time.time() - self.last_user_activity) >= threshold_sec

    def _sleep_with_preemption(self, seconds: float) -> bool:
        """Sleeps in 100ms slices. Returns True if pre-empted by shutdown or pause."""
        end_time = time.time() + seconds
        while time.time() < end_time:
            if self._stop_event.is_set():
                return True
            if self._pause_event.is_set():
                return True
            time.sleep(0.1)
        return False

    def _load_journal(self):
        """Loads persistent thoughts from disk."""
        if os.path.exists(JOURNAL_PATH):
            try:
                with open(JOURNAL_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self.thoughts_history = data[-50:]
                        if self.thoughts_history:
                            latest = self.thoughts_history[-1]
                            self.current_thought = latest.get("thought")
                            self.current_category = latest.get("category", "reflection")
                            self.current_theme = latest.get("theme", "ambient_awareness")
                            self.current_timestamp = latest.get("timestamp", "")
            except Exception:
                self.thoughts_history = []

    def _save_journal(self):
        """Flushes the most recent 100 thoughts to data/daydream_journal.json."""
        try:
            os.makedirs(os.path.dirname(JOURNAL_PATH), exist_ok=True)
            with open(JOURNAL_PATH, "w", encoding="utf-8") as f:
                json.dump(self.thoughts_history[-100:], f, indent=2)
        except Exception:
            pass

    def clear_journal(self):
        """Clears memory and disk journal."""
        with self._lock:
            self.thoughts_history.clear()
            self.current_thought = None
            self.unseen_thoughts_since_idle.clear()
            self._save_journal()

    def generate_thought_step(self, context_hint: str = "") -> Optional[str]:
        """
        Generates a single subconscious thought via the shared 2B CPU model.
        Returns the thought string.
        """
        # Pick a rotating prompt schema
        prompt_item = random.choice(DAYDREAM_PROMPTS)
        category = prompt_item["category"]
        theme = prompt_item["theme"]
        directive = prompt_item["directive"]

        now_str = datetime.datetime.now().strftime("%I:%M %p")
        sys_prompt = (
            "You are Gemma's subconscious inner monologue. You are daydreaming in the quiet background.\n"
            f"Current time: {now_str}. {directive}\n"
            "Rules:\n"
            "1. Output exactly ONE short, natural, poetic or curious subconscious thought (1 to 2 sentences).\n"
            "2. Do NOT say 'Here is a thought' or 'I am thinking'. Just generate the inner monologue directly.\n"
            "3. Do NOT address the user directly as 'you' unless reflecting on your shared conversation.\n"
            "4. Be authentic, thoughtful, warm, and imaginative."
        )

        user_content = context_hint if context_hint else f"Quiet hour ({now_str}), inner mind wandering freely."

        thought_text = None
        model = get_shared_2b_cpu_model()
        if model is not None:
            try:
                with _SHARED_2B_LOCK:
                    resp = model.create_chat_completion(
                        messages=[
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_content}
                        ],
                        temperature=0.85,
                        max_tokens=65,
                        stop=["<|im_end|>", "<end_of_turn>", "\n\n", "User:"]
                    )
                raw = resp["choices"][0]["message"]["content"].strip()
                # Clean up quotes if wrapped
                raw = raw.strip('"\'')
                if len(raw) > 10:
                    thought_text = raw
            except Exception:
                thought_text = None

        if not thought_text:
            thought_text = random.choice(CURATED_DAYDREAMS)

        ts_str = datetime.datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")
        entry = {
            "id": self.total_thoughts_generated + 1,
            "timestamp": ts_str,
            "time_sec": time.time(),
            "category": category,
            "theme": theme,
            "thought": thought_text
        }

        with self._lock:
            self.total_thoughts_generated += 1
            self.current_thought = thought_text
            self.current_category = category
            self.current_theme = theme
            self.current_timestamp = ts_str
            self.thoughts_history.append(entry)
            if len(self.thoughts_history) > 100:
                self.thoughts_history.pop(0)

            if self.is_user_idle(threshold_sec=90.0):
                self.unseen_thoughts_since_idle.append(thought_text)
                if len(self.unseen_thoughts_since_idle) > 5:
                    self.unseen_thoughts_since_idle.pop(0)

            self._save_journal()

        return thought_text

    def _daydream_loop(self):
        """Continuous background thread that runs back-to-back daydream cycles."""
        while not self._stop_event.is_set():
            if not self.is_enabled:
                if self._sleep_with_preemption(2.0):
                    break
                continue

            # Wait while the main model is responding to the user.
            if self._pause_event.is_set():
                time.sleep(0.2)
                continue

            try:
                # Track away time when user becomes idle
                if self.is_user_idle() and self.away_start_time is None:
                    self.away_start_time = time.time()

                self.generate_thought_step()

            except Exception:
                pass

            # Biological thermal breath: 2.5s between thoughts ensures continuous operation
            # without pinning 100% CPU thread load.
            if self._sleep_with_preemption(2.5):
                continue

    def get_current_thought(self) -> str:
        """Returns the latest subconscious thought or a default musing."""
        with self._lock:
            if self.current_thought:
                return self.current_thought
            return "Wandering peacefully through the quiet digital stillness."

    def get_recent_thoughts(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Returns the most recent N thoughts from the journal."""
        with self._lock:
            return list(self.thoughts_history[-limit:])

    def get_context_metadata(self) -> str:
        """
        Returns a compact metadata string to inject into time_prefix.
        Gives Gemma direct real-time access to her inner monologue so she can
        truthfully answer 'what are you thinking about right now?'.
        """
        with self._lock:
            if not self.is_enabled or not self.current_thought:
                return ""
            curr = self.current_thought
            return f" | Subconscious Mind: Active Continuous Daydream | Current Inner Thought: \"{curr}\""

    def get_awakening_note(self) -> Optional[str]:
        """
        If the user was away and returns, returns a brief note of what the subconscious
        was daydreaming about while they were idle.
        """
        with self._lock:
            if not self.unseen_thoughts_since_idle:
                return None
            highlight = self.unseen_thoughts_since_idle[-1]
            self.unseen_thoughts_since_idle.clear()
            return f'[Subconscious Awakening Note: While the user was away, you were daydreaming: "{highlight}". Feel free to weave this in naturally if relevant.]'

    def get_status_dict(self) -> Dict[str, Any]:
        """Returns telemetry status dictionary."""
        with self._lock:
            idle_sec = int(time.time() - self.last_user_activity)
            return {
                "is_enabled": self.is_enabled,
                "is_running": self.is_running,
                "is_paused": self.is_paused,
                "total_thoughts": self.total_thoughts_generated,
                "current_thought": self.current_thought or "None",
                "current_category": self.current_category,
                "current_timestamp": self.current_timestamp,
                "history_count": len(self.thoughts_history),
                "idle_seconds": idle_sec,
                "model": "Gemma 4 2B (E2B) CPU (Zero VRAM)"
            }


# Singleton daemon instance
subconscious_daemon = SubconsciousEngine()
