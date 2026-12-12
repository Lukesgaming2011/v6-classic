"""
helpers/rome_rewriter.py - Experimental low-rank algebra and adapter export.
Hash vectors and pooled embeddings are not calibrated layer activations. This
experiment does not implement or validate factual recall improvement via ROME.
"""

import os
import sys
import time
import json
import hashlib
import threading
import numpy as np

# Ensure root scripts directory is on sys.path
script_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if script_dir not in sys.path:
    sys.path.insert(0, script_dir)

from helpers import lora_manager

try:
    from helpers import memory_helpers
except Exception:
    memory_helpers = None


class ROMESurgicalRewriter:
    """
    Experimental closed-form low-rank update and adapter export engine.
    Its representations are not calibrated ROME/MEMIT layer activations.
    """

    def __init__(self, llm_instance=None, lora_mgr=None):
        self._llm = llm_instance
        self._lora_manager = lora_mgr or lora_manager.lora_manager
        self._lock = threading.RLock()

        # Storage & directories
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.adapters_dir = os.path.join(base_dir, "adapters")
        self.memory_file = os.path.join(base_dir, "helpers", "memory.json")
        self.patch_name = "memory_patch"
        self.patch_path = os.path.join(self.adapters_dir, f"{self.patch_name}.gguf")

        # Architectural default hyperparameters (targeting Gemma 4 attention layers)
        # Layers 14, 15, 16, 18, 19, 20 are mid-to-high semantic layers with verified attn_v/attn_q
        self.default_layers = [14, 15, 16, 18, 19, 20]
        self.default_projections = ["attn_v", "attn_q"]
        self.rank = 8
        self.alpha = 8.0
        self.reg_lambda = 1e-4

        # In-memory store of surgically injected custom facts
        self.custom_facts = []
        self._embedding_cache = {}

        # Last compilation diagnostics
        self.last_stats = {
            "status": "Uncompiled",
            "compiled_at": "N/A",
            "compile_duration_ms": 0.0,
            "facts_count": 0,
            "condition_number": 0.0,
            "reconstruction_error": 0.0,
            "target_layers": self.default_layers,
            "target_projections": self.default_projections,
            "adapter_path": self.patch_path,
            "is_active": False,
            "scale": 1.0,
            "recent_facts": []
        }

    def attach_llm(self, llm_instance):
        """Attaches active Llama model instance."""
        with self._lock:
            self._llm = llm_instance

    def compute_representation(self, text: str, dim: int = 3840) -> np.ndarray:
        """
        Computes representation vector for a subject or target concept.
        Prefers pooled model embeddings; falls back to synthetic hash vectors.
        Neither source establishes the layer activations required for factual editing.
        """
        clean_text = text.strip()
        if not clean_text:
            clean_text = "default_fact"

        cache_key = (clean_text, dim)
        with self._lock:
            if cache_key in self._embedding_cache:
                return self._embedding_cache[cache_key].copy()

        # 1. Try native model embedding extraction if llm is attached
        if self._llm is not None:
            try:
                emb = self._llm.create_embedding(clean_text)
                if emb and "data" in emb and emb["data"]:
                    item = emb["data"][0]
                    raw_emb = item.get("embedding")
                    if raw_emb:
                        # Could be list of token vectors or single vector
                        if isinstance(raw_emb[0], list):
                            # Mean pool across token hidden states
                            token_arr = np.array(raw_emb, dtype=np.float32)
                            vec = np.mean(token_arr, axis=0)
                        else:
                            vec = np.array(raw_emb, dtype=np.float32)

                        if vec.shape[0] == dim:
                            norm = np.linalg.norm(vec)
                            if norm > 1e-9:
                                res_vec = (vec / norm).astype(np.float32)
                                with self._lock:
                                    self._embedding_cache[cache_key] = res_vec
                                return res_vec
            except Exception:
                pass

        # 2. Synthetic hash-vector fallback for algebra experiments only
        # Hashes n-grams and tokens into a stable orthogonal unit sphere
        words = clean_text.lower().split()
        vec = np.zeros(dim, dtype=np.float32)

        for w_idx, word in enumerate(words):
            # Deterministic word seed
            w_seed = int(hashlib.md5(word.encode("utf-8")).hexdigest()[:8], 16)
            rng = np.random.RandomState(w_seed)
            w_vec = rng.randn(dim).astype(np.float32)
            # Position-weighted sum
            pos_weight = 1.0 / (1.0 + 0.1 * w_idx)
            vec += pos_weight * w_vec

        # Also encode whole phrase hash
        phrase_seed = int(hashlib.sha256(clean_text.encode("utf-8")).hexdigest()[:8], 16)
        rng_phrase = np.random.RandomState(phrase_seed)
        vec += 1.5 * rng_phrase.randn(dim).astype(np.float32)

        norm = np.linalg.norm(vec)
        if norm > 1e-9:
            vec = vec / norm
        res_vec = vec.astype(np.float32)
        with self._lock:
            self._embedding_cache[cache_key] = res_vec
        return res_vec

    def solve_memit(self, keys: np.ndarray, deltas: np.ndarray, rank: int = 8, reg_lambda: float = 1e-4):
        """
        Solves the regularized closed-form MEMIT / ROME objective:
          Delta_W * K^T = Delta^T
          Delta_W = Delta^T * (K * K^T + lambda * I_M)^-1 * K
        Then decomposes Delta_W into low-rank factors B (d_out x r) and A (r x d_in) via truncated SVD.
        """
        M = keys.shape[0]
        d_in = keys.shape[1]
        d_out = deltas.shape[1]

        # Normalize keys and deltas
        key_norms = np.linalg.norm(keys, axis=1, keepdims=True) + 1e-9
        K = (keys / key_norms).astype(np.float64)

        delta_norms = np.linalg.norm(deltas, axis=1, keepdims=True) + 1e-9
        D = (deltas / delta_norms).astype(np.float64)

        # Dual formulation Gram matrix (M x M)
        G = K @ K.T + reg_lambda * np.eye(M, dtype=np.float64)
        cond_num = float(np.linalg.cond(G))

        inv_G = np.linalg.inv(G)
        # Z: shape (d_out, M)
        Z = D.T @ inv_G

        # Fast thin QR-SVD: computes exact truncated SVD in O(M^2 * d) instead of O(d_out * d_in * min(d_out, d_in))
        Q_Z, R_Z = np.linalg.qr(Z, mode='reduced')     # (d_out, M), (M, M)
        Q_K, R_K = np.linalg.qr(K.T, mode='reduced')   # (d_in, M), (M, M)
        C = R_Z @ R_K.T                                 # (M, M)
        Uc, Sc, Vtc = np.linalg.svd(C)                  # Fast SVD on small M x M matrix

        U = Q_Z @ Uc                                    # (d_out, M)
        S = Sc                                          # (M,)
        Vt = Vtc @ Q_K.T                                # (M, d_in)

        # Exact prediction and reconstruction error
        pred = (U * S) @ (Vt @ K.T)
        recon_err = float(np.linalg.norm(pred - D.T) / max(1, M))

        r = min(rank, len(S))
        Ur = U[:, :r]
        Sr = S[:r]
        Vtr = Vt[:r, :]

        # Factor B: (ne1, r) = (d_out, r)
        B = (Ur * np.sqrt(Sr)).astype(np.float32)
        # Factor A: (r, ne0) = (r, d_in)
        A = (np.sqrt(Sr)[:, None] * Vtr).astype(np.float32)

        # Pad rank if r < rank
        if r < rank:
            pad_r = rank - r
            B = np.pad(B, ((0, 0), (0, pad_r)), mode='constant')
            A = np.pad(A, ((0, pad_r), (0, 0)), mode='constant')

        return A, B, cond_num, recon_err

    def extract_facts_from_memory(self) -> list:
        """
        Extracts factual associations from helpers/memory.json and user profile.
        Returns list of dicts: [{"subject": ..., "association": ..., "source": ...}]
        """
        facts = []

        if os.path.exists(self.memory_file):
            try:
                with open(self.memory_file, "r", encoding="utf-8") as f:
                    data = json.load(f)

                # 1. User facts
                for uf in data.get("user_facts", []):
                    if isinstance(uf, str) and uf.strip():
                        # Extract subject prefix if available
                        clean = uf.strip()
                        if "is" in clean:
                            subj = clean.split("is")[0].strip()
                        elif " " in clean:
                            subj = " ".join(clean.split()[:4])
                        else:
                            subj = clean
                        facts.append({"subject": subj, "association": clean, "source": "user_facts"})

                # 2. Preferences
                for pref in data.get("preferences", []):
                    if isinstance(pref, str) and pref.strip():
                        facts.append({"subject": "User preference", "association": pref.strip(), "source": "preferences"})

                # 3. Learnings
                for lr in data.get("learnings", []):
                    if isinstance(lr, dict):
                        prob = lr.get("problem", "")
                        sol = lr.get("solution", "")
                        if prob and sol:
                            facts.append({"subject": prob[:60], "association": sol[:120], "source": "learnings"})

                # 4. User profile
                uprof = data.get("user_profile", {})
                if isinstance(uprof, dict):
                    for pf in uprof.get("facts", []):
                        if isinstance(pf, str) and pf.strip() and pf != "TEST_DUMMY_FACT":
                            facts.append({"subject": "User profile", "association": pf.strip(), "source": "user_profile"})
            except Exception:
                pass

        # 5. Append runtime custom injected facts
        for cf in self.custom_facts:
            facts.append(cf)

        return facts

    def compile_memory_patch(
        self,
        facts: list = None,
        output_path: str = None,
        layers: list = None,
        projections: list = None,
        rank: int = None,
        alpha: float = None
    ) -> tuple[bool, str, dict]:
        """
        Compiles all extracted facts into the dynamic GGUF LoRA adapter (memory_patch.gguf).
        Directly populates lora_a and lora_b weights using ROME/MEMIT closed-form matrices.
        """
        t_start = time.perf_counter()
        if os.environ.get("V6_ALLOW_EXPERIMENTAL_WEIGHT_EDITS") != "1":
            return False, ("Experimental weight editing disabled. Set "
                           "V6_ALLOW_EXPERIMENTAL_WEIGHT_EDITS=1 to opt in; "
                           "factual recall improvement is unverified."), {}

        if output_path is None:
            output_path = self.patch_path
        if layers is None:
            layers = self.default_layers
        if projections is None:
            projections = self.default_projections
        if rank is None:
            rank = self.rank
        if alpha is None:
            alpha = self.alpha

        if facts is None:
            facts = self.extract_facts_from_memory()

        if not facts:
            return False, "No facts found to compile into weights.", {}

        # 1. Compute representation vectors for all facts
        dim_in = 3840
        # Gemma 4 projection dimensions
        proj_dim_map = {
            "attn_v": 2048,
            "attn_k": 2048,
            "attn_q": 4096,
            "attn_output": 3840,
        }

        keys = []
        target_texts = []
        for item in facts:
            s = item.get("subject", "")
            a = item.get("association", "")
            keys.append(self.compute_representation(s, dim=dim_in))
            target_texts.append(a)

        K = np.stack(keys, axis=0)  # Shape (M, 3840)

        # 2. Compute Delta_W and SVD factors (A, B) for each target projection
        init_weights = {}
        total_cond = 0.0
        total_recon = 0.0
        solves_count = 0

        for proj in projections:
            d_out = proj_dim_map.get(proj, 2048)
            deltas = []
            for t_text in target_texts:
                # Target vector representation
                t_vec = self.compute_representation(t_text, dim=max(dim_in, d_out))
                deltas.append(t_vec[:d_out])
            D = np.stack(deltas, axis=0)  # Shape (M, d_out)

            # Algebraic closed-form solver
            A, B, cond_num, recon_err = self.solve_memit(
                K, D, rank=rank, reg_lambda=self.reg_lambda
            )
            total_cond += cond_num
            total_recon += recon_err
            solves_count += 1

            for layer_idx in layers:
                tensor_name = f"blk.{layer_idx}.{proj}.weight"
                init_weights[f"{tensor_name}.lora_a"] = A
                init_weights[f"{tensor_name}.lora_b"] = B

        avg_cond = total_cond / max(1, solves_count)
        avg_recon = total_recon / max(1, solves_count)

        # 3. Compile directly to GGUF format
        v6_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        base_model_path = os.path.join(v6_dir, "gemma-4-12b-it-Q4_K_M.gguf")

        try:
            ok = lora_manager.DynamicLoRAManager.create_micro_lora(
                output_path=output_path,
                architecture="gemma4",
                rank=rank,
                alpha=alpha,
                layers=layers,
                target_projections=projections,
                base_model_path=base_model_path,
                init_weights=init_weights
            )
        except Exception as e:
            return False, f"Failed to compile GGUF adapter: {e}", {}

        t_end = time.perf_counter()
        duration_ms = round((t_end - t_start) * 1000, 2)

        stats = {
            "status": "Experimental export; behavior unverified",
            "behavior_verified": False,
            "representation_source": "pooled embeddings or synthetic hash vectors",
            "compiled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "compile_duration_ms": duration_ms,
            "facts_count": len(facts),
            "condition_number": round(avg_cond, 2),
            "reconstruction_error": float(f"{avg_recon:.6f}"),
            "target_layers": layers,
            "target_projections": projections,
            "adapter_path": output_path,
            "is_active": self.patch_name in self._lora_manager.get_active_adapters(),
            "scale": 1.0,
            "recent_facts": [f.get("association", "") for f in facts[-5:]]
        }

        with self._lock:
            self.last_stats.update(stats)

        return True, f"Exported experimental adapter in {duration_ms}ms ({len(facts)} inputs); factual recall unverified.", stats

    def sync_memory_to_weights(self, scale: float = 1.0) -> tuple[bool, str, dict]:
        """
        Reads persistent memory, compiles memory_patch.gguf, and hot-swaps it live into VRAM.
        """
        ok, msg, stats = self.compile_memory_patch()
        if not ok:
            return False, msg, stats

        # Hot-swap live into running context
        load_ok, load_msg = self._lora_manager.load_adapter(
            name=self.patch_name,
            file_path=self.patch_path,
            scale=scale
        )

        with self._lock:
            self.last_stats["is_active"] = load_ok
            self.last_stats["scale"] = scale

        if load_ok:
            return True, f"{msg} Hot-swapped memory_patch into live weights ({scale:.2f}x).", self.last_stats
        else:
            return False, f"Compiled adapter but hot-swap failed: {load_msg}", self.last_stats

    def rewire_fact(self, subject: str, association: str, scale: float = 1.0, persist_to_memory: bool = True) -> tuple[bool, str, dict]:
        """
        Surgically rewires a single associative fact into live weights on the fly.
        """
        item = {
            "subject": subject.strip(),
            "association": association.strip(),
            "source": "live_rewire"
        }
        with self._lock:
            self.custom_facts.append(item)

        if persist_to_memory and memory_helpers is not None:
            try:
                memory_helpers.add_fact(f"{subject}: {association}")
            except Exception:
                pass

        return self.sync_memory_to_weights(scale=scale)

    def unload_memory_patch(self) -> tuple[bool, str]:
        """Unloads and detaches the memory patch from live weights."""
        ok, msg = self._lora_manager.unload_adapter(self.patch_name)
        with self._lock:
            self.last_stats["is_active"] = False
        return ok, msg

    def get_status(self) -> dict:
        """Returns the real-time status dictionary of the surgical rewriter."""
        with self._lock:
            st = dict(self.last_stats)
            active = self._lora_manager.get_active_adapters()
            st["is_active"] = self.patch_name in active
            if st["is_active"]:
                st["scale"] = active[self.patch_name].get("scale", 1.0)
            return st

    def get_tunable_parameters(self) -> dict:
        """Returns dictionary of tunable parameters for Phase 4 auto-tuning."""
        with self._lock:
            active = self._lora_manager.get_active_adapters()
            current_scale = active.get(self.patch_name, {}).get("scale", 1.0) if self.patch_name in active else 1.0
            return {
                "scale": current_scale,
                "reg_lambda": self.reg_lambda,
                "rank": self.rank,
                "alpha": self.alpha,
                "layers": list(self.default_layers),
                "projections": list(self.default_projections)
            }

    def set_parameter(self, name: str, value) -> tuple[bool, str]:
        """Programmatically tunes a ROME/MEMIT hyperparameter."""
        with self._lock:
            clean_name = str(name).lower().strip()
            if clean_name == "scale":
                s_val = max(0.0, min(3.0, float(value)))
                self._lora_manager.set_adapter_scale(self.patch_name, s_val)
                self.last_stats["scale"] = s_val
                return True, f"memory_patch scale tuned to {s_val:.2f}x"
            elif clean_name in ("reg_lambda", "lambda", "reg"):
                r_val = max(1e-6, min(10.0, float(value)))
                self.reg_lambda = r_val
                return True, f"reg_lambda tuned to {r_val:.6f}"
            else:
                return False, f"Unknown tunable parameter: '{name}'"


# Global singleton instance
rome_rewriter = ROMESurgicalRewriter()
