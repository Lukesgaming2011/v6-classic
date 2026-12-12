"""
helpers/lora_manager.py - Dynamic Hot-Swappable Micro-LoRA Weight Engine for Gemma V6.
Enables real-time loading, unloading, scaling, and generation of low-rank adapter weights
directly inside llama.cpp memory without restarting the model or process.
"""

import os
import sys
import time
import ctypes
import threading
import json
import tempfile
import numpy as np

try:
    import gguf
except ImportError:
    gguf = None

try:
    from llama_cpp import llama_cpp as lc
except ImportError:
    lc = None

# Pre-load base model tensor shapes from json cache for instant sub-millisecond GGUF compilation
_CACHED_TENSOR_SHAPES = {}
_SHAPES_JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model_tensor_shapes.json")
if os.path.exists(_SHAPES_JSON_PATH):
    try:
        with open(_SHAPES_JSON_PATH, "r", encoding="utf-8") as _f:
            _raw_shapes = json.load(_f)
        _CACHED_TENSOR_SHAPES = {k: (int(v[0]), int(v[1])) for k, v in _raw_shapes.items()}
    except Exception:
        pass


class DynamicLoRAManager:
    """
    Manages low-rank adapter weights dynamically attached to an active llama.cpp context.
    Provides adapter attachment, multi-adapter chaining, and scale modulation.
    """

    def __init__(self, llm_instance=None, adapters_dir=None):
        self._llm = llm_instance
        self._lock = threading.RLock()
        self.adapters = {}  # {name: {"ptr": c_void_p, "path": str, "scale": float, "size_mb": float, "loaded_at": str}}

        # Default adapters directory
        if adapters_dir:
            self.adapters_dir = adapters_dir
        else:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self.adapters_dir = os.path.join(base_dir, "adapters")

        os.makedirs(self.adapters_dir, exist_ok=True)

    def attach_llm(self, llm_instance):
        """Attaches or updates the active Llama model instance."""
        with self._lock:
            self._llm = llm_instance
            if self.adapters and self._llm is not None:
                self._apply_active_adapters()

    def _get_model_and_ctx(self):
        """Retrieves raw ctypes pointers from the active Llama instance."""
        if self._llm is None:
            return None, None
        model_ptr = getattr(self._llm, "model", None)
        ctx_obj = getattr(self._llm, "_ctx", None)
        ctx_ptr = getattr(ctx_obj, "ctx", None) if ctx_obj else None
        return model_ptr, ctx_ptr

    def _apply_active_adapters(self) -> bool:
        """Applies the current chain of active adapters and scales to the llama context."""
        if lc is None:
            return False

        model_ptr, ctx_ptr = self._get_model_and_ctx()
        if not ctx_ptr:
            return False

        n = len(self.adapters)
        if n == 0:
            ret = lc.llama_set_adapters_lora(ctx_ptr, None, 0, None)
            return ret == 0

        ptrs = [a["ptr"] for a in self.adapters.values()]
        scales = [float(a["scale"]) for a in self.adapters.values()]

        adapter_array = (lc.llama_adapter_lora_p_ctypes * n)(*ptrs)
        scale_array = (ctypes.c_float * n)(*scales)

        ret = lc.llama_set_adapters_lora(ctx_ptr, adapter_array, n, scale_array)
        return ret == 0

    def load_adapter(self, name: str, file_path: str = None, scale: float = 1.0) -> tuple[bool, str]:
        """
        Loads a GGUF LoRA adapter into memory and hot-swaps it onto the running LLM.
        """
        if lc is None:
            return False, "llama_cpp C-bindings unavailable."

        with self._lock:
            model_ptr, ctx_ptr = self._get_model_and_ctx()
            if not model_ptr or not ctx_ptr:
                return False, "Base model is not initialized or ready."

            clean_name = name.strip()
            if not clean_name:
                return False, "Adapter name cannot be empty."

            # Resolve file path
            if not file_path:
                candidate = os.path.join(self.adapters_dir, clean_name)
                if not candidate.endswith(".gguf"):
                    candidate += ".gguf"
                file_path = candidate

            if not os.path.exists(file_path):
                return False, f"Adapter file not found: {file_path}"

            # If an adapter with this name is already loaded, unload it first
            if clean_name in self.adapters:
                self.unload_adapter(clean_name)

            try:
                adapter_ptr = lc.llama_adapter_lora_init(model_ptr, file_path.encode("utf-8"))
                if not adapter_ptr:
                    return False, f"llama_adapter_lora_init returned NULL for: {file_path} (architecture/shape mismatch)"

                size_mb = round(os.path.getsize(file_path) / (1024 * 1024), 2)
                loaded_at = time.strftime("%Y-%m-%d %H:%M:%S")

                self.adapters[clean_name] = {
                    "ptr": adapter_ptr,
                    "path": file_path,
                    "scale": float(scale),
                    "size_mb": size_mb,
                    "loaded_at": loaded_at
                }

                ok = self._apply_active_adapters()
                if not ok:
                    # Rollback
                    self.unload_adapter(clean_name)
                    return False, "Failed to activate adapter on running context via llama_set_adapters_lora."

                return True, f"Successfully hot-swapped LoRA '{clean_name}' (scale: {scale:.2f}x, {size_mb} MB)."
            except Exception as e:
                return False, f"Exception while loading LoRA adapter: {e}"

    def unload_adapter(self, name: str) -> tuple[bool, str]:
        """
        Detaches an active LoRA adapter and frees its memory in C.
        """
        if lc is None:
            return False, "llama_cpp C-bindings unavailable."

        with self._lock:
            clean_name = name.strip()
            if clean_name not in self.adapters:
                return False, f"Adapter '{clean_name}' is not currently loaded."

            entry = self.adapters.pop(clean_name)
            ptr = entry.get("ptr")

            try:
                self._apply_active_adapters()
            except Exception:
                pass

            if ptr:
                try:
                    lc.llama_adapter_lora_free(ptr)
                except Exception:
                    pass

            return True, f"Detached and freed LoRA adapter '{clean_name}'."

    def unload_all(self):
        """Unloads and frees all currently active adapters."""
        with self._lock:
            names = list(self.adapters.keys())
            for name in names:
                self.unload_adapter(name)

    def set_adapter_scale(self, name: str, scale: float) -> tuple[bool, str]:
        """
        Dynamically adjusts the scaling multiplier of an active adapter in real time.
        """
        with self._lock:
            clean_name = name.strip()
            if clean_name not in self.adapters:
                return False, f"Adapter '{clean_name}' is not currently loaded."

            self.adapters[clean_name]["scale"] = float(scale)
            ok = self._apply_active_adapters()
            if ok:
                return True, f"Updated LoRA '{clean_name}' scale to {scale:.2f}x."
            return False, "Failed to apply updated scale to context."

    def get_active_adapters(self) -> dict:
        """Returns a snapshot dictionary of all loaded adapters."""
        with self._lock:
            res = {}
            for k, v in self.adapters.items():
                res[k] = {
                    "path": v["path"],
                    "scale": v["scale"],
                    "size_mb": v["size_mb"],
                    "loaded_at": v["loaded_at"]
                }
            return res

    def list_available_adapters(self) -> list:
        """Lists all .gguf adapter files located in the adapters directory."""
        if not os.path.exists(self.adapters_dir):
            return []
        items = []
        for f in os.listdir(self.adapters_dir):
            if f.endswith(".gguf"):
                full_p = os.path.join(self.adapters_dir, f)
                try:
                    sz_mb = round(os.path.getsize(full_p) / (1024 * 1024), 2)
                except Exception:
                    sz_mb = 0.0
                name = f[:-5]
                items.append({
                    "name": name,
                    "filename": f,
                    "path": full_p,
                    "size_mb": sz_mb,
                    "is_active": name in self.adapters
                })
        return sorted(items, key=lambda x: x["name"])

    @staticmethod
    def create_micro_lora(
        output_path: str,
        architecture: str = "gemma4",
        rank: int = 4,
        alpha: float = 16.0,
        layers: list = None,
        target_projections: list = None,
        base_model_path: str = None,
        init_weights: dict = None,
        require_nonzero_update: bool = False
    ) -> bool:
        """
        Generates a valid GGUF LoRA adapter file compatible with llama.cpp.
        Automatically resolves layer projection shapes directly from the base model.
        """
        if not isinstance(rank, int) or isinstance(rank, bool) or rank <= 0:
            raise ValueError("rank must be a positive integer")
        if not np.isfinite(alpha) or alpha <= 0:
            raise ValueError("alpha must be finite and positive")
        if require_nonzero_update and not init_weights:
            raise ValueError("Learned adapter export requires supplied weights")
        if gguf is None:
            raise ImportError("The 'gguf' package is required to create micro-LoRA adapters.")

        if layers is None:
            layers = [0, 1, 2, 3]  # Default to bottom 4 layers for micro-plasticity

        if target_projections is None:
            target_projections = ["attn_q", "attn_v"]

        # Known fallback shape map for Gemma 4: {proj: (ne0, ne1)}
        default_shape_map = {
            "attn_q": (3840, 4096),
            "attn_k": (3840, 2048),
            "attn_v": (3840, 2048),
            "attn_output": (4096, 3840),
            "ffn_gate": (3840, 16384),
            "ffn_up": (3840, 16384),
            "ffn_down": (16384, 3840),
        }

        tensor_shapes = dict(_CACHED_TENSOR_SHAPES)
        if not tensor_shapes:
            if not base_model_path:
                v6_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                candidate = os.path.join(v6_dir, "gemma-4-12b-it-Q4_K_M.gguf")
                if os.path.exists(candidate):
                    base_model_path = candidate
            if base_model_path and os.path.exists(base_model_path):
                try:
                    reader = gguf.GGUFReader(base_model_path)
                    for t in reader.tensors:
                        if len(t.shape) == 2:
                            tensor_shapes[t.name] = (int(t.shape[0]), int(t.shape[1]))
                    _CACHED_TENSOR_SHAPES.update(tensor_shapes)
                except Exception:
                    pass

        tensors = {}
        has_update = False
        for layer_idx in layers:
            for proj in target_projections:
                tensor_name = f"blk.{layer_idx}.{proj}.weight"
                a_name, b_name = f"{tensor_name}.lora_a", f"{tensor_name}.lora_b"
                if require_nonzero_update:
                    if a_name not in init_weights and b_name not in init_weights:
                        continue
                    if a_name not in init_weights or b_name not in init_weights:
                        raise ValueError(f"Incomplete learned weight pair: {tensor_name}")
                if tensor_shapes:
                    if tensor_name not in tensor_shapes:
                        continue
                    ne0, ne1 = tensor_shapes[tensor_name]
                elif proj in default_shape_map:
                    ne0, ne1 = default_shape_map[proj]
                else:
                    ne0, ne1 = (3840, 4096)

                # NumPy shape (r, ne0) maps in GGML to ne[0]=ne0, ne[1]=r
                # NumPy shape (ne1, r) maps in GGML to ne[0]=r, ne[1]=ne1
                if init_weights and f"{tensor_name}.lora_a" in init_weights:
                    a_data = init_weights[f"{tensor_name}.lora_a"].astype(np.float32)
                else:
                    a_data = np.zeros((rank, ne0), dtype=np.float32)

                if init_weights and f"{tensor_name}.lora_b" in init_weights:
                    b_data = init_weights[f"{tensor_name}.lora_b"].astype(np.float32)
                else:
                    b_data = np.zeros((ne1, rank), dtype=np.float32)

                if a_data.shape != (rank, ne0) or b_data.shape != (ne1, rank):
                    raise ValueError(f"Invalid adapter shapes for {tensor_name}")
                if not np.isfinite(a_data).all() or not np.isfinite(b_data).all():
                    raise ValueError(f"Non-finite weights for {tensor_name}")
                if require_nonzero_update:
                    # ||B A||_F = ||R_B R_A^T||_F; avoid a model-sized product.
                    _, ra = np.linalg.qr(a_data.T.astype(np.float64), mode="reduced")
                    _, rb = np.linalg.qr(b_data.astype(np.float64), mode="reduced")
                    has_update |= np.linalg.norm(rb @ ra.T) > 1e-12
                tensors[a_name], tensors[b_name] = a_data, b_data

        if not tensors:
            raise ValueError("No matching adapter tensors to export")
        if require_nonzero_update:
            if set(init_weights) != set(tensors):
                raise ValueError("Learned weights contain unknown or untargeted tensors")
            if not has_update:
                raise ValueError("Learned weights produce a zero effective update")

        # Validate before opening any file; replace the previous export atomically.
        output_path = os.path.abspath(output_path)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        fd, temp_path = tempfile.mkstemp(suffix=".gguf", dir=os.path.dirname(output_path))
        os.close(fd)
        writer = None
        try:
            writer = gguf.GGUFWriter(temp_path, architecture)
            writer.add_string("general.type", "adapter")
            writer.add_string("adapter.type", "lora")
            writer.add_float32("adapter.lora.alpha", float(alpha))
            for name, data in tensors.items():
                writer.add_tensor(name, data)
            writer.write_header_to_file()
            writer.write_kv_data_to_file()
            writer.write_tensors_to_file()
            writer.close()
            writer = None
            os.replace(temp_path, output_path)
        finally:
            if writer is not None:
                writer.close()
            if os.path.exists(temp_path):
                os.remove(temp_path)
        return True


# Global shared instance
lora_manager = DynamicLoRAManager()
