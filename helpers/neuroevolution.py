"""
helpers/neuroevolution.py - Gradient-Free Neuroevolutionary Micro-Adapter Optimization Engine.
Maintains a dynamic evolutionary micro-adapter (adapters/evolved_policy.gguf) in mid-range
transformer attention layers [7, 8, 9, 10] that continuously evolves weights at runtime
using bounded Natural Evolution Strategies (NES) / CMA-style micro-perturbations.
Evaluates multi-objective fitness based on conversational coherence, tool success rate,
and user sentiment, accepting beneficial mutations and automatically reverting regressions.
"""

import os
import sys
import time
import threading
import numpy as np

# Ensure root scripts directory is on sys.path
script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from helpers import lora_manager


class NeuroevolutionEngine:
    """
    Continuous runtime weight evolution via bounded micro-perturbations.
    Optimizes micro-adapter weights without gradients or backpropagation.
    """

    def __init__(self, llm_instance=None, lora_mgr=None):
        self._llm = llm_instance
        self._lora_manager = lora_mgr or lora_manager.lora_manager
        self._lock = threading.RLock()
        self._serialize_lock = threading.Lock()

        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.adapters_dir = os.path.join(base_dir, "adapters")
        self.adapter_name = "evolved_policy"
        self.adapter_path = os.path.join(self.adapters_dir, f"{self.adapter_name}.gguf")

        # Architectural parameters: mid-range attention layers (distinct from fast_weights and ROME)
        self.target_layers = [7, 8, 9, 10]
        self.target_projections = ["attn_v", "attn_q"]
        self.rank = 4
        self.alpha = 8.0

        # Evolutionary hyperparameters
        self.mutation_rate_sigma = 0.008   # Perturbation magnitude
        self.max_perturbation = 0.025      # Hard safety ceiling on weight deltas
        self.weight_decay = 0.0005         # Soft L2 regularization to prevent drift
        self.is_enabled = True
        self.persist_gguf_per_turn = False  # Gate per-turn disk .gguf writes by default

        # Weight matrices state: {tensor_name: np.ndarray}
        self.best_weights = {}
        self.candidate_weights = {}
        self.active_weights = {}

        # Evolutionary tracking
        self.generation = 0
        self.best_fitness = 0.500
        self.current_fitness = 0.500
        self.evaluations_count = 0
        self.accepted_mutations = 0
        self.reverted_mutations = 0
        self.fitness_history = []

        # Real-time telemetry
        self.last_stats = {
            "status": "Initialized",
            "is_active": False,
            "scale": 1.0,
            "generation": 0,
            "best_fitness": round(self.best_fitness, 4),
            "current_fitness": round(self.current_fitness, 4),
            "evaluations": 0,
            "win_rate_pct": 0.0,
            "sigma": self.mutation_rate_sigma,
            "target_layers": self.target_layers,
            "recent_events": []
        }

        self._initialize_baseline_weights()

    def attach_llm(self, llm_instance):
        """Attaches active Llama model instance."""
        with self._lock:
            self._llm = llm_instance

    def _initialize_baseline_weights(self):
        """Initializes zeroed / near-zero baseline low-rank weights."""
        dim_in = 3840
        dim_v = 2048
        dim_q = 4096

        rng = np.random.RandomState(1337)
        weights = {}

        for l in self.target_layers:
            # attn_v: lora_a (rank x dim_in), lora_b (dim_v x rank)
            weights[f"blk.{l}.attn_v.weight.lora_a"] = (rng.randn(self.rank, dim_in).astype(np.float32) * 0.001)
            weights[f"blk.{l}.attn_v.weight.lora_b"] = np.zeros((dim_v, self.rank), dtype=np.float32)

            # attn_q: lora_a (rank x dim_in), lora_b (dim_q x rank)
            weights[f"blk.{l}.attn_q.weight.lora_a"] = (rng.randn(self.rank, dim_in).astype(np.float32) * 0.001)
            weights[f"blk.{l}.attn_q.weight.lora_b"] = np.zeros((dim_q, self.rank), dtype=np.float32)

        self.best_weights = {k: v.copy() for k, v in weights.items()}
        self.active_weights = {k: v.copy() for k, v in weights.items()}

    def generate_candidate_mutation(self, sigma: float = None) -> dict:
        """
        Generates a bounded candidate mutation delta from the current best weights:
          W_cand = (1 - decay) * W_best + sigma * N(0, I)
        """
        if sigma is None:
            sigma = self.mutation_rate_sigma

        with self._lock:
            cand = {}
            for name, w in self.best_weights.items():
                # Apply gentle weight decay toward 0
                w_decayed = w * (1.0 - self.weight_decay)

                # Generate Gaussian perturbation
                noise = np.random.randn(*w.shape).astype(np.float32) * sigma
                new_w = w_decayed + noise

                # Enforce strict safety clamping to prevent model divergence
                new_w = np.clip(new_w, -self.max_perturbation, self.max_perturbation)
                cand[name] = new_w

            self.candidate_weights = cand
            return cand

    def compile_and_load_policy(self, weights: dict = None, scale: float = 1.0) -> tuple[bool, str]:
        """
        Compiles the candidate/active weights into adapters/evolved_policy.gguf
        and hot-swaps it into active model context.
        """
        with self._serialize_lock:
            with self._lock:
                if weights is None:
                    weights = self.candidate_weights or self.active_weights
                target_w = {k: v.copy() for k, v in weights.items()}

            v6_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            base_model_path = os.path.join(v6_dir, "gemma-4-12b-it-Q4_K_M.gguf")

            try:
                lora_manager.DynamicLoRAManager.create_micro_lora(
                    output_path=self.adapter_path,
                    architecture="gemma4",
                    rank=self.rank,
                    alpha=self.alpha,
                    layers=self.target_layers,
                    target_projections=self.target_projections,
                    base_model_path=base_model_path,
                    init_weights=target_w
                )
            except Exception as e:
                return False, f"Failed to compile evolved_policy.gguf: {e}"

            load_ok, msg = self._lora_manager.load_adapter(
                name=self.adapter_name,
                file_path=self.adapter_path,
                scale=scale
            )

            with self._lock:
                self.active_weights = target_w
                self.last_stats["is_active"] = load_ok
                self.last_stats["scale"] = scale
                if load_ok:
                    self.last_stats["status"] = "Active in VRAM"

            return load_ok, msg

    def compute_turn_fitness(self, signals: dict) -> float:
        """
        Evaluates multi-objective fitness reward F in [0.0, 1.0]:
          F = 0.4 * R_tool + 0.3 * R_sentiment + 0.2 * R_brevity + 0.1 * R_speed
        """
        # 1. Tool execution reward: +1.0 for success, 0.5 for no tools needed, 0.0 for crash
        tool_status = signals.get("tool_status", "none")
        if tool_status == "success":
            r_tool = 1.0
        elif tool_status == "failure":
            r_tool = 0.0
        else:
            r_tool = 0.7  # Clean conversational turn

        # 2. User sentiment reward: mapped from [-1.0, 1.0] to [0.0, 1.0]
        user_sentiment = float(signals.get("user_sentiment", 0.0))
        r_sentiment = max(0.0, min(1.0, (user_sentiment + 1.0) / 2.0))

        # 3. Response brevity/coherence reward: penalize run-on/loop outputs
        token_count = int(signals.get("token_count", 50))
        if 10 <= token_count <= 250:
            r_brevity = 1.0
        elif token_count < 10:
            r_brevity = 0.6
        else:
            # Exponentially penalize excessive run-on length > 400 tokens
            r_brevity = max(0.2, 1.0 - (token_count - 250) / 500.0)

        # 4. Latency / TTFT reward
        ttft_s = float(signals.get("ttft_seconds", 0.3))
        if ttft_s < 0.25:
            r_speed = 1.0
        elif ttft_s < 0.8:
            r_speed = 0.8
        else:
            r_speed = 0.5

        raw_f = 0.40 * r_tool + 0.30 * r_sentiment + 0.20 * r_brevity + 0.10 * r_speed
        return round(float(raw_f), 4)

    def evaluate_and_step(self, signals: dict = None, serialize_gguf: bool = None, **kwargs) -> tuple[bool, str]:
        """
        Evaluates candidate fitness against baseline, commits or reverts,
        and advances to the next mutation generation in memory.
        Only writes evolved_policy.gguf to disk when serialize_gguf or persist_gguf_per_turn is True.
        """
        if not self.is_enabled:
            return False, "Neuroevolution is currently disabled."

        if signals is None:
            tool_rate = float(kwargs.get("tool_success_rate", 1.0))
            conv_score = float(kwargs.get("conversation_score", 0.5))
            signals = {
                "tool_status": "success" if tool_rate >= 0.5 else "failure",
                "user_sentiment": max(-1.0, min(1.0, (conv_score - 0.5) * 2.0)),
                "token_count": int(kwargs.get("token_count", 80)),
                "ttft_seconds": float(kwargs.get("ttft_seconds", 0.25))
            }

        fitness = self.compute_turn_fitness(signals)

        with self._lock:
            self.evaluations_count += 1
            self.generation += 1
            self.current_fitness = fitness
            self.fitness_history.append(fitness)
            if len(self.fitness_history) > 50:
                self.fitness_history = self.fitness_history[-50:]

            # Selection decision
            improved = fitness >= self.best_fitness

            if improved:
                # Accept mutation
                self.accepted_mutations += 1
                delta_f = fitness - self.best_fitness
                self.best_fitness = fitness
                if self.candidate_weights:
                    self.best_weights = {k: v.copy() for k, v in self.candidate_weights.items()}
                event = f"[Gen {self.generation}] ACCEPTED mutation (+{delta_f:.4f} fitness -> {fitness:.4f})"
                msg = f"Accepted evolutionary mutation (Fitness: {fitness:.4f})"
            else:
                # Revert to best weights
                self.reverted_mutations += 1
                self.candidate_weights = {k: v.copy() for k, v in self.best_weights.items()}
                event = f"[Gen {self.generation}] REVERTED regression (Fitness: {fitness:.4f} < {self.best_fitness:.4f})"
                msg = f"Reverted evolutionary regression (Fitness: {fitness:.4f})"

            recent = self.last_stats.get("recent_events", [])
            recent.append(event)
            if len(recent) > 6:
                recent = recent[-6:]

            total_decisions = self.accepted_mutations + self.reverted_mutations
            win_rate = round((self.accepted_mutations / total_decisions) * 100, 1) if total_decisions > 0 else 0.0

            self.last_stats.update({
                "generation": self.generation,
                "best_fitness": round(self.best_fitness, 4),
                "current_fitness": round(self.current_fitness, 4),
                "evaluations": self.evaluations_count,
                "win_rate_pct": win_rate,
                "recent_events": recent
            })

            # Generate next generation candidate in memory
            self.generate_candidate_mutation()
            self.active_weights = {k: v.copy() for k, v in (self.candidate_weights or self.best_weights).items()}

        should_serialize = self.persist_gguf_per_turn if serialize_gguf is None else bool(serialize_gguf)
        if should_serialize:
            self.compile_and_load_policy()
        return improved, msg

    def reset_evolution(self) -> tuple[bool, str]:
        """Resets evolutionary state back to clean baseline and unloads adapter."""
        with self._serialize_lock:
            with self._lock:
                self._initialize_baseline_weights()
                self.generation = 0
                self.best_fitness = 0.500
                self.current_fitness = 0.500
                self.evaluations_count = 0
                self.accepted_mutations = 0
                self.reverted_mutations = 0
                self.fitness_history.clear()
                self.last_stats.update({
                    "generation": 0,
                    "best_fitness": 0.500,
                    "current_fitness": 0.500,
                    "evaluations": 0,
                    "win_rate_pct": 0.0,
                    "recent_events": ["[Reset] Neuroevolutionary policy reset to baseline."]
                })

            ok, msg = self._lora_manager.unload_adapter(self.adapter_name)
            with self._lock:
                self.last_stats["is_active"] = False
                self.last_stats["status"] = "Reset to Baseline"
            return ok, f"Reset evolutionary policy: {msg}"

    def get_tunable_parameters(self) -> dict:
        """Returns tunable evolutionary hyperparameters."""
        with self._lock:
            return {
                "sigma": self.mutation_rate_sigma,
                "max_perturbation": self.max_perturbation,
                "weight_decay": self.weight_decay,
                "is_enabled": self.is_enabled,
                "scale": self.last_stats.get("scale", 1.0)
            }

    def set_parameter(self, name: str, value) -> tuple[bool, str]:
        """Tunes an evolutionary hyperparameter programmatically."""
        with self._lock:
            clean_name = str(name).lower().strip()
            if clean_name in ("sigma", "mutation_rate", "rate"):
                val = max(0.001, min(0.05, float(value)))
                self.mutation_rate_sigma = val
                self.last_stats["sigma"] = val
                return True, f"Mutation rate sigma set to {val:.4f}"
            elif clean_name in ("scale",):
                s_val = max(0.0, min(2.0, float(value)))
                self._lora_manager.set_adapter_scale(self.adapter_name, s_val)
                self.last_stats["scale"] = s_val
                return True, f"evolved_policy scale set to {s_val:.2f}x"
            elif clean_name in ("enabled", "enable", "is_enabled"):
                self.is_enabled = bool(value)
                return True, f"Neuroevolution is_enabled set to {self.is_enabled}"
            else:
                return False, f"Unknown parameter: '{name}'"

    def get_status(self) -> dict:
        """Returns real-time status dictionary."""
        with self._lock:
            st = dict(self.last_stats)
            active = self._lora_manager.get_active_adapters()
            st["is_active"] = self.adapter_name in active
            if st["is_active"]:
                st["scale"] = active[self.adapter_name].get("scale", 1.0)
            return st


# Global singleton instance
neuroevolution = NeuroevolutionEngine()
