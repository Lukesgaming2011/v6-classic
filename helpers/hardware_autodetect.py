"""
hardware_autodetect.py - Dynamic GPU, VRAM, and Model Auto-Configuration Engine.
Detects the host GPU (e.g. GTX 1080 8GB, RTX 5060 Ti 16GB, RTX 3090/4090 24GB, or CPU),
scans available local GGUF models, and automatically calculates optimal:
  - Model selection (26B vs 12B vs Mini 2B/4B)
  - Context size (n_ctx: 4096 to 24576)
  - Safe GPU layer offloading (n_gpu_layers: full vs partial)
  - Batching / memory parameters
"""

import os
import sys
import subprocess
import json
import glob

_GPU_HARDWARE_INFO_CACHE = None

def get_gpu_hardware_info() -> dict:
    """
    Detects GPU model, total VRAM (MB), free VRAM (MB), and driver info
    using multi-tier fallbacks (nvidia-smi -> PyTorch -> Windows CIM/WMI -> CPU fallback).
    Cached after first run to avoid spawning subprocesses repeatedly.
    """
    global _GPU_HARDWARE_INFO_CACHE
    if _GPU_HARDWARE_INFO_CACHE is not None:
        return _GPU_HARDWARE_INFO_CACHE

    info = {
        "gpu_detected": False,
        "name": "CPU / Integrated Graphics",
        "total_vram_mb": 0,
        "free_vram_mb": 0,
        "vendor": "Unknown",
        "detection_method": "none"
    }

    # 1. Primary Method: nvidia-smi query
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2
        )
        if res.returncode == 0 and res.stdout.strip():
            lines = res.stdout.strip().splitlines()
            if lines:
                parts = [p.strip() for p in lines[0].split(",")]
                if len(parts) >= 3:
                    info["gpu_detected"] = True
                    info["name"] = parts[0]
                    info["total_vram_mb"] = int(parts[1])
                    info["free_vram_mb"] = int(parts[2])
                    info["vendor"] = "NVIDIA"
                    info["detection_method"] = "nvidia-smi"
                    _GPU_HARDWARE_INFO_CACHE = info
                    return info
    except Exception:
        pass

    # 2. Secondary Method: PyTorch CUDA (if installed and working)
    try:
        import torch
        if torch.cuda.is_available():
            dev = 0
            total_b = torch.cuda.get_device_properties(dev).total_memory
            info["gpu_detected"] = True
            info["name"] = torch.cuda.get_device_name(dev)
            info["total_vram_mb"] = int(total_b / (1024 * 1024))
            info["free_vram_mb"] = int(torch.cuda.mem_get_info(dev)[0] / (1024 * 1024))
            info["vendor"] = "NVIDIA" if "NVIDIA" in info["name"].upper() or "GEFORCE" in info["name"].upper() else "CUDA"
            info["detection_method"] = "torch_cuda"
            _GPU_HARDWARE_INFO_CACHE = info
            return info
    except Exception:
        pass

    # 3. Tertiary Method: Windows CIM / WMI VideoController
    try:
        cmd = "Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM | ConvertTo-Json"
        res = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=3)
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            if isinstance(data, dict):
                data = [data]
            for item in data:
                name = item.get("Name", "")
                ram = item.get("AdapterRAM") or 0
                ram_mb = int(ram) // (1024 * 1024) if ram else 0
                if any(k in name.upper() for k in ("NVIDIA", "GEFORCE", "RTX", "GTX", "RADEON", "ARC")):
                    info["gpu_detected"] = True
                    info["name"] = name
                    info["total_vram_mb"] = ram_mb if ram_mb > 0 else 8192
                    info["free_vram_mb"] = info["total_vram_mb"]
                    info["vendor"] = "NVIDIA" if "NVIDIA" in name.upper() or "GEFORCE" in name.upper() else "AMD/Intel"
                    info["detection_method"] = "windows_wmi"
                    _GPU_HARDWARE_INFO_CACHE = info
                    return info
    except Exception:
        pass

    _GPU_HARDWARE_INFO_CACHE = info
    return info


def scan_available_models(search_dirs: list = None) -> dict:
    """
    Scans specified directories and finds all usable GGUF models,
    categorizing them by parameter class (26B, 12B, Mini/2B/4B, etc.).
    """
    if not search_dirs:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        parent_dir = os.path.dirname(script_dir)
        root_dir = os.path.dirname(parent_dir)
        search_dirs = [
            script_dir,
            os.path.join(script_dir, "models"),
            parent_dir,
            os.path.join(parent_dir, "models"),
            os.path.join(parent_dir, "models", "Gemma 4 Mini"),
            os.path.join(parent_dir, "models", "Gemma 4 Mini", "models"),
            os.path.join(root_dir, "V5"),
            os.path.join(root_dir, "V5", "models"),
            os.path.join(root_dir, "V5", "Gemma 4 Mini"),
            os.path.join(root_dir, "V6"),
            os.path.join(root_dir, "V6", "models"),
            os.path.join(root_dir, "V6", "models", "Gemma 4 Mini")
        ]

    models_found = {
        "26B": None,
        "12B": None,
        "Mini": None,
        "mmproj": None,
        "all_models": []
    }

    seen = set()
    for sdir in search_dirs:
        if not sdir or not os.path.exists(sdir):
            continue
        try:
            for f in os.listdir(sdir):
                if f.lower().endswith(".gguf"):
                    full_path = os.path.abspath(os.path.join(sdir, f))
                    if full_path in seen:
                        continue
                    seen.add(full_path)
                    models_found["all_models"].append(full_path)

                    f_lower = f.lower()
                    if "mmproj" in f_lower and not models_found["mmproj"]:
                        models_found["mmproj"] = full_path
                    elif "26b" in f_lower and not models_found["26B"]:
                        models_found["26B"] = full_path
                    elif ("12b" in f_lower or "9b" in f_lower) and not models_found["12B"]:
                        models_found["12B"] = full_path
                    elif any(k in f_lower for k in ("e2b", "2b", "4b", "mini")) and not models_found["Mini"]:
                        models_found["Mini"] = full_path
        except Exception:
            pass

    return models_found


def auto_configure_model_and_hardware(forced_model_path: str = None, script_dir: str = None) -> dict:
    """
    Computes optimal configuration based on host GPU VRAM and available models.
    """
    gpu_info = get_gpu_hardware_info()
    vram_mb = gpu_info.get("total_vram_mb", 0)
    vram_gb = vram_mb / 1024.0

    if not script_dir:
        script_dir = os.path.dirname(os.path.abspath(__file__))
    models = scan_available_models([
        script_dir,
        os.path.join(script_dir, "models"),
        os.path.dirname(script_dir),
        os.path.join(os.path.dirname(script_dir), "models")
    ])

    clip_path = models.get("mmproj") or (
        os.path.join(script_dir, "models", "mmproj-BF16.gguf")
        if os.path.exists(os.path.join(script_dir, "models", "mmproj-BF16.gguf"))
        else os.path.join(script_dir, "mmproj-BF16.gguf")
    )

    # If user provided a specific model path, respect it
    if forced_model_path and os.path.exists(forced_model_path):
        selected_model = forced_model_path
    else:
        # Automated Model Selection Matrix:
        if vram_gb >= 22.0 and models.get("26B"):
            selected_model = models.get("26B")
        elif vram_gb >= 11.5 and models.get("12B"):
            selected_model = models.get("12B")
        elif vram_gb >= 7.2:
            if models.get("Mini"):
                selected_model = models.get("Mini")
            elif models.get("12B"):
                selected_model = models.get("12B")
            else:
                selected_model = models.get("all_models", [None])[0]
        else:
            selected_model = models.get("Mini") or models.get("12B") or (models.get("all_models") and models["all_models"][0])

    if not selected_model:
        cand_models = os.path.join(script_dir, "models", "gemma-4-12b-it-Q4_K_M.gguf")
        selected_model = cand_models if os.path.exists(cand_models) else os.path.join(script_dir, "gemma-4-12b-it-Q4_K_M.gguf")

    model_name = os.path.basename(selected_model).lower()

    if not gpu_info["gpu_detected"] or vram_gb < 3.0:
        tier = "CPU / Fallback"
        n_ctx = 4096
        n_gpu_layers = 0
        n_batch = 512
        n_ubatch = 256
        safe_budget = 3200
        desc = "CPU Execution: conservative context & single thread batching to prevent RAM overload."
    elif vram_gb < 9.0:
        tier = "8GB VRAM (GTX 1080 / RTX x060-x070 Class)"
        if "12b" in model_name:
            n_ctx = 8192
            n_gpu_layers = 36
            n_batch = 1024
            n_ubatch = 512
            safe_budget = 6500
            desc = "12B on 8GB VRAM: Partial GPU offload (36 layers) + 8K context to prevent VRAM overflow."
        else:
            n_ctx = 12288
            n_gpu_layers = -1
            n_batch = 2048
            n_ubatch = 1024
            safe_budget = 10000
            desc = "Mini Model on 8GB VRAM: 100% GPU offload, 12K context. Ultra-fast performance (45-60+ tok/s)."
    elif vram_gb < 18.0:
        tier = "16GB VRAM (RTX 5060 Ti / RTX 4080 Class)"
        n_ctx = 8192
        n_gpu_layers = -1
        n_batch = 2048
        n_ubatch = 1024
        safe_budget = 7000
        desc = "100% GPU Offload with 8K context window & sub-100ms TTFT."
    else:
        tier = "24GB+ VRAM (RTX 3090 / 4090 Class)"
        n_ctx = 24576
        n_gpu_layers = -1
        n_batch = 2048
        n_ubatch = 1024
        safe_budget = 20000
        desc = "Maximum tier: Full 24.5K context window with 100% GPU layer acceleration."

    # Detect Pascal / older GPU architectures (GTX 1080, 1070, 1060, Titan X Pascal, etc.)
    gpu_name_upper = gpu_info.get("name", "").upper()
    is_pascal_or_older = any(k in gpu_name_upper for k in (
        "GTX 10", "GTX 9", "GTX 8", "GTX 7", "TITAN X", "1080", "1070", "1060", "1050", "1030", "P100", "P40", "M60"
    )) or ("RTX" not in gpu_name_upper and "GTX" in gpu_name_upper)

    # FlashAttention requires Compute Capability >= 7.0 (Turing / RTX 20+).
    # On Pascal (GTX 1080 Compute 6.1), flash_attn must be False to prevent CUDA error.
    flash_attn_supported = bool(gpu_info.get("gpu_detected", False) and not is_pascal_or_older)

    # On cards with ample VRAM (>= 10GB for 12B/Mini), use native FP16 KV cache (None)
    # to eliminate Q8_0 dequantization overhead on NVIDIA Tensor Cores for peak generation speed.
    if flash_attn_supported and vram_gb < 10.0 and "12b" in model_name:
        type_k_val = 8
        type_v_val = 8
    else:
        type_k_val = None
        type_v_val = None

    # Honor explicit user context and batching; never silently force 8K on 16GB.
    config_path = os.path.join(script_dir, "config.json")
    if os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8-sig") as config_file:
            app_config = json.load(config_file)
        configured_ctx = app_config.get("system", {}).get("context_tokens")
        performance = app_config.get("performance", {})
        if configured_ctx is not None:
            n_ctx = int(configured_ctx)
            if n_ctx < 512:
                raise ValueError("context_tokens must be at least 512")
            safe_budget = max(1, n_ctx - 2176)
        n_batch = int(performance.get("n_batch", n_batch))
        n_ubatch = int(performance.get("n_ubatch", n_ubatch))
        if not 1 <= n_ubatch <= n_batch:
            raise ValueError("Require 1 <= n_ubatch <= n_batch")
        desc = f"Configured {n_ctx:,}-token context; native cache precision and hardware-selected offload."

    return {
        "gpu_info": gpu_info,
        "model_path": selected_model,
        "clip_path": clip_path,
        "tier_name": tier,
        "n_ctx": n_ctx,
        "n_gpu_layers": n_gpu_layers,
        "n_batch": n_batch if flash_attn_supported else min(1024, n_batch),
        "n_ubatch": n_ubatch if flash_attn_supported else min(512, n_ubatch),
        "safe_token_budget": safe_budget,
        "flash_attn": flash_attn_supported,
        "type_k": type_k_val,
        "type_v": type_v_val,
        "description": desc
    }


def format_hardware_banner(config: dict) -> str:
    """Returns a clean, single-line ANSI status summarizing the hardware & model setup."""
    gpu = config["gpu_info"]
    model_fname = os.path.basename(config["model_path"])
    vram_str = f"{gpu.get('total_vram_mb', 0)/1024:.1f} GB" if gpu.get("total_vram_mb") else "RAM"
    layers_str = "100% GPU" if config["n_gpu_layers"] == -1 else f"{config['n_gpu_layers']} GPU layers"

    return (
        f"\033[36m[Hardware Auto-Config]\033[0m "
        f"\033[32m{gpu['name']}\033[0m (\033[33m{vram_str}\033[0m) | "
        f"Model: \033[32m{model_fname}\033[0m | "
        f"Context: \033[33m{config['n_ctx']} tokens\033[0m | "
        f"Offload: \033[32m{layers_str}\033[0m"
    )
