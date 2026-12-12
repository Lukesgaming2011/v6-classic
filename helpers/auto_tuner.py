"""
helpers/auto_tuner.py - Self-Reflective Metacognitive Auto-Tuning Engine.
Monitors conversation telemetry, task domain, cognitive load, user sentiment, and model health.
Autonomously coordinates, balances, and tunes all underlying weight subsystems:
1. Micro-LoRA task adapter selection & scaling (helpers/lora_manager.py)
2. Continuous Fast-Weights Hebbian dynamics lambda and eta (helpers/fast_weights.py)
3. ROME surgical fact memory reinforcement (helpers/rome_rewriter.py)
4. Runtime Neuroevolutionary policy optimization (helpers/neuroevolution.py)
"""

import os
import sys
import time
import re
import threading

# Ensure root scripts directory is on sys.path
script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from helpers import lora_manager, fast_weights, rome_rewriter, neuroevolution


class MetacognitiveAutoTuner:
    """
    Autonomous metacognitive controller that reflects on conversation dynamics
    and dynamically optimizes the AI's internal model weights and hyperparameters.
    """

    def __init__(self, llm_instance=None):
        self._llm = llm_instance
        self._lock = threading.RLock()

        # Tuning configuration
        self.is_enabled = True
        self.tuning_mode = "auto"  # "auto", "conservative", "aggressive"
        self.min_interval_seconds = 0.5  # Throttle updates
        self.persist_gguf_per_turn = False  # Gate per-turn disk .gguf writes by default
        self._bg_worker_active = False
        self._last_tune_ts = 0.0

        # Subsystems
        self.lora_mgr = lora_manager.lora_manager
        self.fw_engine = fast_weights.fast_weights
        self.rome_engine = rome_rewriter.rome_rewriter
        self.evo_engine = neuroevolution.neuroevolution

        # Telemetry state
        self.last_turn_telemetry = {
            "domain": "General Dialogue",
            "cognitive_load": 0.35,
            "user_sentiment": 0.0,
            "confidence": 0.90,
            "timestamp": "N/A"
        }

        # Chronological audit log of self-reflective decisions
        self.reflection_log = []
        self.total_tuning_actions = 0

    def attach_llm(self, llm_instance):
        """Attaches active Llama model instance across all subsystems."""
        with self._lock:
            self._llm = llm_instance
            self.fw_engine.attach_llm(llm_instance)
            self.rome_engine.attach_llm(llm_instance)
            self.evo_engine.attach_llm(llm_instance)

    def detect_domain(self, user_text: str) -> tuple[str, float]:
        """
        Classifies interaction task domain and returns (domain_name, confidence).
        """
        txt = user_text.lower()

        # Domain 1: Coding & Software Architecture
        coding_signals = [
            "def ", "class ", "import ", "python", "script", "code", "bug", "error",
            "function", "algorithm", "loop", "api", "git", "traceback", "syntax",
            "refactor", "compile", "docker", "test_", "async", "await", "variable"
        ]
        coding_score = sum(1 for s in coding_signals if s in txt)
        if "```" in user_text:
            coding_score += 3
        if coding_score >= 2 or any(k in txt for k in ["python", "write code", "fix this code", "implement", "function"]):
            conf = min(0.98, 0.60 + coding_score * 0.10)
            return "Coding & Architecture", round(conf, 2)

        # Domain 2: Music & Supersonic Media
        music_signals = ["music", "song", "play", "track", "artist", "album", "lyrics", "volume", "playlist", "supersonic"]
        music_score = sum(1 for s in music_signals if s in txt)
        if music_score >= 1 and any(k in txt for k in ["song", "music", "play", "track", "artist"]):
            return "Music & Supersonic Media", 0.92

        # Domain 3: System Administration & Desktop Tools
        sys_signals = ["file", "directory", "folder", "disk", "gpu", "ram", "cpu", "transcode", "handbrake", "ffmpeg", "process", "kill"]
        if any(s in txt for s in sys_signals):
            return "System & Hardware Control", 0.85

        # Domain 4: STEM, Frontier Math & Physics
        stem_signals = [
            "math", "physics", "quantum", "theorem", "lemma", "proof", "matrix",
            "eigenvalue", "integral", "derivative", "homology", "algebra", "congruence",
            "mod ", "modulo", "group", "involution", "topology", "calculate", "solve",
            "equation", "formula", "werner", "spanning tree", "graph", "klein bottle"
        ]
        stem_score = sum(1 for s in stem_signals if s in txt)
        if stem_score >= 1 or any(k in txt for k in ["math", "theorem", "calculate", "solve", "prove", "integral", "quantum"]):
            conf = min(0.98, 0.65 + stem_score * 0.08)
            return "STEM - Frontier Math & Physics", round(conf, 2)

        # Domain 5: Factual & Knowledge Retrieval
        fact_signals = ["what is", "who is", "when did", "explain", "how does", "tell me about", "history of", "capital of"]
        if any(s in txt for s in fact_signals):
            return "Knowledge & Reasoning", 0.82

        # Domain 6: Casual Dialogue & Persona
        return "Conversational & Persona", 0.75

    def compute_cognitive_load(self, user_text: str, reply_text: str, tool_calls: list) -> float:
        """
        Computes estimated cognitive load score in [0.1, 1.0].
        Considers prompt token density, code syntax, tool invocations, and multi-step reasoning.
        """
        words = len(user_text.split())
        code_blocks = user_text.count("```") + reply_text.count("```")
        tool_count = len(tool_calls) if tool_calls else 0

        load = 0.20
        load += min(0.35, words * 0.006)
        load += min(0.30, code_blocks * 0.15)
        load += min(0.25, tool_count * 0.12)

        # STEM / symbolic mathematical complexity factor
        math_symbols = sum(1 for sym in ["\\", "=", "+", "*", "^", "≡", "∫", "∑", "√", "∈", "⊆", "mod", "group", "matrix", "tensor"] if sym in user_text.lower())
        if math_symbols >= 2:
            load += min(0.25, 0.06 * math_symbols)

        return round(max(0.10, min(1.0, load)), 2)

    def estimate_sentiment(self, user_text: str) -> float:
        """
        Estimates user sentiment in [-1.0, 1.0].
        Identifies positive confirmation vs negative corrections or frustration.
        """
        txt = user_text.lower().strip()

        positive_cues = ["great", "awesome", "perfect", "thanks", "thank you", "good job", "nice", "love it", "cool", "yes", "exactly"]
        negative_cues = ["no", "wrong", "that's wrong", "not what i asked", "stop", "failed", "broken", "bug", "doesn't work", "try again", "terrible", "bad"]

        pos_count = sum(1 for c in positive_cues if c in txt)
        neg_count = sum(1 for c in negative_cues if c in txt)

        net = pos_count - neg_count
        if net > 0:
            return round(min(1.0, 0.35 * net), 2)
        elif net < 0:
            return round(max(-1.0, 0.35 * net), 2)
        return 0.0

    def self_reflect_and_tune(
        self,
        user_input: str,
        assistant_reply: str,
        tool_calls: list = None,
        duration_ms: float = 0.0,
        serialize_gguf: bool = None
    ) -> dict:
        """
        Analyzes conversational telemetry and autonomously tunes all weight subsystems.
        """
        if not self.is_enabled:
            return {"status": "Disabled", "actions": []}

        should_serialize = self.persist_gguf_per_turn if serialize_gguf is None else bool(serialize_gguf)
        tool_calls = tool_calls or []
        t_now = time.strftime("%H:%M:%S")

        # 1. Telemetry Extraction
        domain, domain_conf = self.detect_domain(user_input)
        cog_load = self.compute_cognitive_load(user_input, assistant_reply, tool_calls)
        sentiment = self.estimate_sentiment(user_input)

        with self._lock:
            self.last_turn_telemetry = {
                "domain": domain,
                "domain_confidence": domain_conf,
                "cognitive_load": cog_load,
                "user_sentiment": sentiment,
                "timestamp": t_now
            }

        actions_taken = []

        # 2. Autonomous LoRA Adapter Arbitration
        available_loras = [a["name"] for a in self.lora_mgr.list_available_adapters()]
        active_loras = self.lora_mgr.get_active_adapters()
        allow_live_lora_swap = should_serialize

        if "Coding" in domain or "STEM" in domain:
            # Ramping coding_booster
            if "coding_booster" in available_loras:
                target_scale = 1.35 if self.tuning_mode != "conservative" else 1.15
                if self.tuning_mode == "aggressive":
                    target_scale = 1.50
                if "coding_booster" not in active_loras or active_loras["coding_booster"]["scale"] != target_scale:
                    if allow_live_lora_swap:
                        self.lora_mgr.load_adapter("coding_booster", scale=target_scale)
                    actions_taken.append(f"Scaled 'coding_booster' to {target_scale:.2f}x for technical code domain.")

            # Tone down persona to focus compute on reasoning
            if "persona_luke" in active_loras and active_loras["persona_luke"]["scale"] > 0.5:
                if allow_live_lora_swap:
                    self.lora_mgr.set_adapter_scale("persona_luke", 0.4)
                actions_taken.append("Throttled 'persona_luke' scale to 0.40x to minimize conversational distraction.")

        elif "Music" in domain or "Conversational" in domain:
            # Emphasize user persona & music taste
            if "persona_luke" in available_loras:
                target_scale = 1.10
                if "persona_luke" not in active_loras or active_loras["persona_luke"]["scale"] != target_scale:
                    if allow_live_lora_swap:
                        self.lora_mgr.load_adapter("persona_luke", scale=target_scale)
                    actions_taken.append(f"Engaged 'persona_luke' at {target_scale:.2f}x for personal music/dialogue context.")

            # Throttle coding booster when not coding
            if "coding_booster" in active_loras:
                if allow_live_lora_swap:
                    self.lora_mgr.set_adapter_scale("coding_booster", 0.0)
                actions_taken.append("Zeroed 'coding_booster' scale during non-coding discussion.")

        # 3. Autonomous Fast-Weights Hyperparameter Adaptation
        fw_params = self.fw_engine.get_tunable_parameters()
        curr_lambda = fw_params.get("decay_lambda", 0.92)
        curr_eta = fw_params.get("plasticity_eta", 0.10)

        if cog_load > 0.65:
            # High cognitive load: increase retention lambda so technical context doesn't fade
            target_lambda = 0.95
            target_eta = 0.08
            if abs(curr_lambda - target_lambda) > 0.01:
                self.fw_engine.set_parameter("decay", target_lambda)
                self.fw_engine.set_parameter("plasticity", target_eta)
                actions_taken.append(f"Deep context detected: Increased working memory retention lambda -> {target_lambda:.2f} (eta={target_eta:.2f}).")
        else:
            # Casual conversation: faster topic switching
            target_lambda = 0.88
            target_eta = 0.14
            if abs(curr_lambda - target_lambda) > 0.02:
                self.fw_engine.set_parameter("decay", target_lambda)
                self.fw_engine.set_parameter("plasticity", target_eta)
                actions_taken.append(f"Fluid conversation detected: Adjusted working memory lambda -> {target_lambda:.2f} (eta={target_eta:.2f}).")

        # 4. Autonomous ROME Memory Reinforcement
        if "Knowledge" in domain or "remember" in user_input.lower() or "preference" in user_input.lower():
            rome_status = self.rome_engine.get_status()
            if rome_status.get("is_active"):
                self.rome_engine.set_parameter("scale", 1.25)
                actions_taken.append("Reinforced ROME surgical memory patch scale to 1.25x.")

        # 5. Autonomous Neuroevolutionary Step (in-memory unless should_serialize is True)
        signals = {
            "tool_status": "success" if tool_calls else "conversational",
            "user_sentiment": sentiment,
            "token_count": len(assistant_reply.split()),
            "ttft_seconds": max(0.1, duration_ms / 1000.0)
        }
        evo_improved, evo_msg = self.evo_engine.evaluate_and_step(signals, serialize_gguf=should_serialize)
        actions_taken.append(f"Neuroevolution Step: {evo_msg}")

        # 6. Record Metacognitive Log Entry
        if actions_taken:
            with self._lock:
                self.total_tuning_actions += len(actions_taken)
                summary_entry = {
                    "timestamp": t_now,
                    "domain": domain,
                    "cognitive_load": cog_load,
                    "sentiment": sentiment,
                    "actions": actions_taken
                }
                self.reflection_log.append(summary_entry)
                if len(self.reflection_log) > 25:
                    self.reflection_log = self.reflection_log[-25:]

        return {
            "status": "Success",
            "domain": domain,
            "cognitive_load": cog_load,
            "sentiment": sentiment,
            "actions": actions_taken
        }

    def record_and_tune_async(
        self,
        user_input: str,
        assistant_reply: str,
        tool_calls: list = None,
        duration_ms: float = 0.0
    ):
        """
        Asynchronously triggers metacognitive reflection and in-memory hyperparameter
        tuning in background without writing .gguf files to disk on every turn.
        """
        if not self.is_enabled:
            return

        now = time.monotonic()
        with self._lock:
            if self._bg_worker_active or (now - self._last_tune_ts) < self.min_interval_seconds:
                return
            self._bg_worker_active = True
            self._last_tune_ts = now

        def _worker():
            try:
                self.self_reflect_and_tune(
                    user_input,
                    assistant_reply,
                    tool_calls,
                    duration_ms,
                    serialize_gguf=self.persist_gguf_per_turn
                )
            except Exception:
                pass
            finally:
                with self._lock:
                    self._bg_worker_active = False

        threading.Thread(target=_worker, daemon=True, name="MetacognitiveAutoTunerWorker").start()

    def set_mode(self, mode_str: str) -> tuple[bool, str]:
        """Sets tuning mode: 'auto', 'conservative', or 'aggressive'."""
        m = mode_str.lower().strip()
        if m in ("auto", "conservative", "aggressive"):
            with self._lock:
                self.tuning_mode = m
            return True, f"Metacognitive tuning mode set to '{m}'."
        return False, f"Invalid mode '{mode_str}'. Choose from 'auto', 'conservative', 'aggressive'."

    def toggle_enabled(self, state: bool = None) -> bool:
        """Toggles or sets the enabled state."""
        with self._lock:
            if state is None:
                self.is_enabled = not self.is_enabled
            else:
                self.is_enabled = bool(state)
            return self.is_enabled

    def get_status(self) -> dict:
        """Returns comprehensive status dictionary for terminal UI and dashboards."""
        with self._lock:
            active_loras = self.lora_mgr.get_active_adapters()
            fw_st = self.fw_engine.get_status()
            rome_st = self.rome_engine.get_status()
            evo_st = self.evo_engine.get_status()

            return {
                "is_enabled": self.is_enabled,
                "tuning_mode": self.tuning_mode,
                "telemetry": dict(self.last_turn_telemetry),
                "total_actions": self.total_tuning_actions,
                "recent_reflections": list(self.reflection_log[-4:]),
                "subsystems": {
                    "active_loras": active_loras,
                    "fast_weights": {
                        "is_active": fw_st.get("is_active", False),
                        "scale": fw_st.get("scale", 1.0),
                        "decay": fw_st.get("decay_lambda", 0.92),
                        "plasticity": fw_st.get("plasticity_eta", 0.10)
                    },
                    "rome": {
                        "is_active": rome_st.get("is_active", False),
                        "scale": rome_st.get("scale", 1.0),
                        "reg_lambda": rome_st.get("regularization_lambda", 0.0001)
                    },
                    "neuroevolution": {
                        "is_active": evo_st.get("is_active", False),
                        "generation": evo_st.get("generation", 0),
                        "best_fitness": evo_st.get("best_fitness", 0.5),
                        "current_fitness": evo_st.get("current_fitness", 0.5),
                        "win_rate_pct": evo_st.get("win_rate_pct", 0.0)
                    }
                }
            }


# Global singleton instance
auto_tuner = MetacognitiveAutoTuner()
