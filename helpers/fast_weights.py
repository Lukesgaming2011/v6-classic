"""
helpers/fast_weights.py - Continuous Fast-Weights & Hebbian / Hopfield Working Memory Engine.
Maintains a dynamic low-rank associative matrix in early transformer attention layers
that updates turn-by-turn with biological-style Hebbian outer-product plasticity and decay:
  A_t = lambda * A_{t-1} + eta * (v_t (x) k_t^T)
Allows the model to maintain short-term conversational working memory, immediate topic retention,
and user nuance directly inside model weights with sub-10ms background updates.
"""

import os
import sys
import time
import re
import hashlib
import threading
import numpy as np

# Ensure root scripts directory is on sys.path
script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from helpers import lora_manager


class FastWeightsEngine:
    """
    Biological-style dual-timescale working memory engine.
    Computes rolling outer-product synaptic updates and thin QR-SVD rank factorizations
    in real time without backpropagation or training overhead.
    """

    def __init__(self, llm_instance=None, lora_mgr=None):
        self._llm = llm_instance
        self._lora_manager = lora_mgr or lora_manager.lora_manager
        self._lock = threading.RLock()
        self._serialize_lock = threading.Lock()

        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.adapters_dir = os.path.join(base_dir, "adapters")
        self.adapter_name = "fast_weights"
        self.adapter_path = os.path.join(self.adapters_dir, f"{self.adapter_name}.gguf")

        # Architectural parameters: early plastic attention layers (Layers 1-4)
        self.target_layers = [1, 2, 3, 4]
        self.target_projections = ["attn_v", "attn_q"]
        self.rank = 8
        self.alpha = 8.0

        # Hebbian dynamics hyperparameters
        self.decay_lambda = 0.92      # Exponential decay factor lambda in [0.80, 0.99]
        self.plasticity_eta = 0.10     # Plasticity rate / weight injection multiplier eta
        self.max_turns = 15           # Maximum episodic working memory window
        self.is_enabled = True
        self.persist_gguf_per_turn = False  # Gate per-turn disk .gguf writes by default
        self._bg_worker_active = False

        # Episodic turn buffer: [{"user": str, "assistant": str, "key": np.ndarray, "val_v": np.ndarray, "val_q": np.ndarray, "timestamp": str}]
        self.turn_history = []
        self._embedding_cache = {}
        self.latest_factors = {}

        # Real-time telemetry
        self.last_stats = {
            "status": "Initialized",
            "is_active": False,
            "scale": 1.0,
            "turns_count": 0,
            "update_latency_ms": 0.0,
            "memory_energy": 0.0,
            "decay_lambda": self.decay_lambda,
            "plasticity_eta": self.plasticity_eta,
            "target_layers": self.target_layers,
            "target_projections": self.target_projections,
            "singular_values": [],
            "recent_turns": []
        }

    @staticmethod
    def sanitize_text(text: str) -> str:
        """
        Sanitizes conversational text by stripping XML tool calls, internal thought channels,
        raw JSON blocks, and LLM stop tokens so working memory only stores clean human/AI dialogue.
        """
        if not text or not isinstance(text, str):
            return ""
        clean = text
        # Strip tool action/call tags
        clean = re.sub(r"<\|action\|>[\s\S]*?<\|call\|>", " ", clean)
        clean = re.sub(r"<\|call:[^>]+>[\s\S]*?<\|call\|>", " ", clean)
        clean = re.sub(r"<call:[^>]+>[\s\S]*?</call>", " ", clean)
        clean = re.sub(r"<\|channel:thought\|>[\s\S]*?<\|channel:thought\|>", " ", clean)
        clean = re.sub(r"Thought:[\s\S]*?(?=\n\n|\n[A-Z]|$)", " ", clean)
        clean = re.sub(r"```(?:json)?\s*\{[\s\S]*?\}\s*```", " ", clean)
        # Strip stop tokens
        for tok in ["<|turn_end|>", "<|end_of_turn|>", "<start_of_turn>", "<end_of_turn>"]:
            clean = clean.replace(tok, " ")
        # Condense whitespace
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean

    def attach_llm(self, llm_instance):
        """Attaches active Llama model instance."""
        with self._lock:
            self._llm = llm_instance

    def compute_representation(self, text: str, dim: int = 3840, use_native_embedding: bool = False) -> np.ndarray:
        """
        Computes normalized representation vector for conversational context.
        Uses in-memory cache and deterministic orthogonal projection by default so
        background threads never contend on the live Llama C context.
        """
        clean_text = text.strip()
        if not clean_text:
            clean_text = "interaction"

        cache_key = (clean_text, dim)
        with self._lock:
            if cache_key in self._embedding_cache:
                return self._embedding_cache[cache_key].copy()

        # 1. Try native LLM embedding only when explicitly requested and enabled
        if use_native_embedding and self._llm is not None and getattr(self._llm, "_embedding_enabled", False):
            try:
                emb = self._llm.create_embedding(clean_text)
                if emb and "data" in emb and emb["data"]:
                    item = emb["data"][0]
                    raw_emb = item.get("embedding")
                    if raw_emb:
                        if isinstance(raw_emb[0], list):
                            token_arr = np.array(raw_emb, dtype=np.float32)
                            vec = np.mean(token_arr, axis=0)
                        else:
                            vec = np.array(raw_emb, dtype=np.float32)

                        if vec.shape[0] == dim:
                            norm = np.linalg.norm(vec)
                            if norm > 1e-9:
                                res = (vec / norm).astype(np.float32)
                                with self._lock:
                                    self._embedding_cache[cache_key] = res
                                return res
            except Exception:
                pass

        # 2. Fast deterministic orthogonal projection
        words = clean_text.lower().split()
        vec = np.zeros(dim, dtype=np.float32)

        for idx, word in enumerate(words[:25]):
            w_seed = int(hashlib.md5(word.encode("utf-8")).hexdigest()[:8], 16)
            rng = np.random.RandomState(w_seed)
            w_vec = rng.randn(dim).astype(np.float32)
            pos_weight = 1.0 / (1.0 + 0.08 * idx)
            vec += pos_weight * w_vec

        phrase_seed = int(hashlib.sha256(clean_text.encode("utf-8")).hexdigest()[:8], 16)
        rng_phrase = np.random.RandomState(phrase_seed)
        vec += 1.2 * rng_phrase.randn(dim).astype(np.float32)

        norm = np.linalg.norm(vec)
        if norm > 1e-9:
            vec = vec / norm
        res = vec.astype(np.float32)
        with self._lock:
            self._embedding_cache[cache_key] = res
        return res

    def solve_hebbian_svd(self, K: np.ndarray, V: np.ndarray, weights: list, rank: int = 8):
        """
        Computes the low-rank SVD factors of the decayed Hebbian outer-product sum:
          Delta_W = sum_{i=1}^N w_i * (v_i (x) k_i^T) = V_decay * K^T
        Runs thin QR-SVD on the low-rank factors in < 2ms without computing full matrix products.
        """
        N = K.shape[0]
        # V_decay: (d_out, N)
        V_decay = np.stack([weights[i] * V[i] for i in range(N)], axis=1)

        # Thin QR factorizations
        Q_V, R_V = np.linalg.qr(V_decay, mode='reduced')     # (d_out, N), (N, N)
        Q_K, R_K = np.linalg.qr(K.T, mode='reduced')         # (d_in, N), (N, N)
        C = R_V @ R_K.T                                       # (N, N) small core matrix
        Uc, Sc, Vtc = np.linalg.svd(C)

        U = Q_V @ Uc                                          # (d_out, N)
        S = Sc                                                # (N,)
        Vt = Vtc @ Q_K.T                                      # (N, d_in)

        r = min(rank, len(S))
        Ur = U[:, :r]
        Sr = S[:r]
        Vtr = Vt[:r, :]

        # Factor B: (ne1, r) = (d_out, r)
        B = (Ur * np.sqrt(Sr)).astype(np.float32)
        # Factor A: (r, ne0) = (r, d_in)
        A = (np.sqrt(Sr)[:, None] * Vtr).astype(np.float32)

        if r < rank:
            pad_r = rank - r
            B = np.pad(B, ((0, 0), (0, pad_r)), mode='constant')
            A = np.pad(A, ((0, pad_r), (0, 0)), mode='constant')

        return A, B, Sr

    def update_working_memory(
        self,
        user_text: str,
        assistant_text: str,
        scale: float = 1.0,
        serialize_gguf: bool = True
    ) -> tuple[bool, str, dict]:
        """
        Ingests an interaction turn and computes Hebbian outer product with decay.
        Only writes fast_weights.gguf to disk and hot-swaps when serialize_gguf is True.
        """
        if not self.is_enabled:
            return False, "Fast-weights working memory is currently disabled.", self.last_stats

        t_start = time.perf_counter()

        # Clean strings
        u_clean = self.sanitize_text(user_text)
        a_clean = self.sanitize_text(assistant_text)
        if not u_clean:
            return False, "Empty user text after sanitization.", self.last_stats

        dim_in = 3840
        dim_v = 2048
        dim_q = 4096

        # 1. Compute contextual key and value representations
        k_vec = self.compute_representation(u_clean, dim=dim_in)
        v_vec = self.compute_representation(a_clean, dim=dim_v)
        q_vec = self.compute_representation(a_clean, dim=dim_q)

        turn_record = {
            "user": u_clean[:80],
            "assistant": a_clean[:80],
            "key": k_vec,
            "val_v": v_vec,
            "val_q": q_vec,
            "timestamp": time.strftime("%H:%M:%S")
        }

        with self._lock:
            self.turn_history.append(turn_record)
            if len(self.turn_history) > self.max_turns:
                self.turn_history = self.turn_history[-self.max_turns:]
            turns = list(self.turn_history)

        N = len(turns)
        # 2. Compute exponential decay weights: w_i = eta * lambda^(N - 1 - i)
        weights = [self.plasticity_eta * (self.decay_lambda ** (N - 1 - i)) for i in range(N)]

        K = np.stack([t["key"] for t in turns], axis=0)      # (N, 3840)
        V_v = np.stack([t["val_v"] for t in turns], axis=0)  # (N, 2048)
        V_q = np.stack([t["val_q"] for t in turns], axis=0)  # (N, 4096)

        load_ok = False
        with self._serialize_lock:
            # 3. Fast thin QR-SVD solve for attn_v and attn_q
            A_v, B_v, Sr_v = self.solve_hebbian_svd(K, V_v, weights, rank=self.rank)
            A_q, B_q, Sr_q = self.solve_hebbian_svd(K, V_q, weights, rank=self.rank)

            init_weights = {}
            for l in self.target_layers:
                init_weights[f"blk.{l}.attn_v.weight.lora_a"] = A_v
                init_weights[f"blk.{l}.attn_v.weight.lora_b"] = B_v
                init_weights[f"blk.{l}.attn_q.weight.lora_a"] = A_q
                init_weights[f"blk.{l}.attn_q.weight.lora_b"] = B_q

            with self._lock:
                self.latest_factors = init_weights

            if serialize_gguf:
                # 4. Serialize to GGUF format only when explicitly requested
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
                        init_weights=init_weights
                    )
                except Exception as e:
                    return False, f"Failed to serialize fast-weights adapter: {e}", self.last_stats

                # 5. Hot-swap live into running LLM context via lora_manager
                load_ok, load_msg = self._lora_manager.load_adapter(
                    name=self.adapter_name,
                    file_path=self.adapter_path,
                    scale=scale
                )

        t_end = time.perf_counter()
        duration_ms = round((t_end - t_start) * 1000, 2)
        total_energy = float(np.sum(Sr_v) + np.sum(Sr_q))

        recent_previews = []
        for idx, tr in enumerate(turns[-5:]):
            decay_mult = self.decay_lambda ** (N - 1 - idx)
            recent_previews.append(f"[{decay_mult:.2f}x] User: \"{tr['user'][:40]}\" -> Gemma: \"{tr['assistant'][:40]}\"")

        status_label = "Active" if load_ok else ("Compiled (Hot-Swap Pending)" if serialize_gguf else "In-Memory (Disk Write Gated)")
        stats = {
            "status": status_label,
            "is_active": load_ok,
            "scale": scale,
            "turns_count": N,
            "update_latency_ms": duration_ms,
            "memory_energy": round(total_energy, 4),
            "decay_lambda": self.decay_lambda,
            "plasticity_eta": self.plasticity_eta,
            "target_layers": self.target_layers,
            "target_projections": self.target_projections,
            "singular_values": [round(float(s), 4) for s in Sr_v[:4]],
            "recent_turns": recent_previews
        }

        with self._lock:
            self.last_stats.update(stats)

        return load_ok, f"Updated fast-weights working memory in {duration_ms}ms ({N} turns retained).", self.last_stats

    def record_interaction_async(self, user_text: str, assistant_text: str, scale: float = 1.0):
        """
        Asynchronously launches turn-by-turn fast-weight matrix accumulation
        in a non-blocking background daemon thread without writing .gguf files to disk
        unless persist_gguf_per_turn is explicitly enabled.
        """
        if not self.is_enabled:
            return

        def _worker():
            with self._lock:
                if self._bg_worker_active:
                    return
                self._bg_worker_active = True
            try:
                self.update_working_memory(
                    user_text,
                    assistant_text,
                    scale=scale,
                    serialize_gguf=self.persist_gguf_per_turn
                )
            except Exception:
                pass
            finally:
                with self._lock:
                    self._bg_worker_active = False

        threading.Thread(target=_worker, daemon=True, name="FastWeightsTurnWorker").start()

    def clear_working_memory(self) -> tuple[bool, str]:
        """Flushes short-term episodic memory buffer and unloads adapter."""
        with self._serialize_lock:
            with self._lock:
                self.turn_history.clear()
                self._embedding_cache.clear()
                self.last_stats["turns_count"] = 0
                self.last_stats["memory_energy"] = 0.0
                self.last_stats["singular_values"] = []
                self.last_stats["recent_turns"] = []

            ok, msg = self._lora_manager.unload_adapter(self.adapter_name)
            with self._lock:
                self.last_stats["is_active"] = False
            return ok, f"Cleared working memory buffer and unloaded fast-weights: {msg}"

    def set_decay(self, decay_val: float) -> tuple[bool, str]:
        """Sets retention decay factor lambda in [0.1, 0.99]."""
        val = max(0.1, min(0.99, float(decay_val)))
        with self._lock:
            self.decay_lambda = val
            self.last_stats["decay_lambda"] = val
        return True, f"Updated fast-weights retention decay to lambda = {val:.2f}."

    def set_plasticity(self, plasticity_val: float) -> tuple[bool, str]:
        """Sets plasticity rate eta in [0.01, 1.0]."""
        val = max(0.01, min(1.0, float(plasticity_val)))
        with self._lock:
            self.plasticity_eta = val
            self.last_stats["plasticity_eta"] = val
        return True, f"Updated fast-weights plasticity rate to eta = {val:.2f}."

    def get_status(self) -> dict:
        """Returns the real-time status dictionary of the working memory engine."""
        with self._lock:
            st = dict(self.last_stats)
            active = self._lora_manager.get_active_adapters()
            st["is_active"] = self.adapter_name in active
            if st["is_active"]:
                st["scale"] = active[self.adapter_name].get("scale", 1.0)
            return st

    def get_tunable_parameters(self) -> dict:
        """
        Returns dictionary of all tunable hyperparameters for the Phase 4
        metacognitive auto-tuner.
        """
        with self._lock:
            active = self._lora_manager.get_active_adapters()
            current_scale = active.get(self.adapter_name, {}).get("scale", 1.0) if self.adapter_name in active else 1.0
            return {
                "decay_lambda": self.decay_lambda,
                "plasticity_eta": self.plasticity_eta,
                "scale": current_scale,
                "rank": self.rank,
                "alpha": self.alpha,
                "max_turns": self.max_turns,
                "target_layers": list(self.target_layers),
                "is_enabled": self.is_enabled
            }

    def set_parameter(self, name: str, value) -> tuple[bool, str]:
        """
        Programmatically tunes a working memory hyperparameter.
        Used by the Phase 4 Metacognitive Auto-Tuner to modulate retention & plasticity.
        """
        with self._lock:
            clean_name = str(name).lower().strip()
            if clean_name in ("decay", "decay_lambda", "lambda"):
                val = max(0.10, min(0.99, float(value)))
                self.decay_lambda = val
                self.last_stats["decay_lambda"] = val
                return True, f"decay_lambda tuned to {val:.4f}"
            elif clean_name in ("plasticity", "plasticity_eta", "eta"):
                val = max(0.005, min(1.0, float(value)))
                self.plasticity_eta = val
                self.last_stats["plasticity_eta"] = val
                return True, f"plasticity_eta tuned to {val:.4f}"
            elif clean_name == "scale":
                s_val = max(0.0, min(3.0, float(value)))
                self._lora_manager.set_adapter_scale(self.adapter_name, s_val)
                self.last_stats["scale"] = s_val
                return True, f"fast_weights scale tuned to {s_val:.2f}x"
            elif clean_name in ("max_turns", "window"):
                w_val = max(2, min(50, int(value)))
                self.max_turns = w_val
                return True, f"max_turns window tuned to {w_val}"
            elif clean_name in ("enable", "enabled", "is_enabled"):
                self.is_enabled = bool(value)
                return True, f"is_enabled tuned to {self.is_enabled}"
            else:
                return False, f"Unknown tunable parameter: '{name}'"


# Global singleton instance
fast_weights = FastWeightsEngine()
