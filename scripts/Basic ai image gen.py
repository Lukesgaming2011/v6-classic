import os
import sys
import time
import torch
from diffusers import (
    StableDiffusionXLPipeline,
    StableDiffusionXLImg2ImgPipeline,
    HeunDiscreteScheduler,
    DPMSolverMultistepScheduler,
)
from diffusers.utils import logging as diffusers_logging
from PIL import Image

# --- Configuration ---
script_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(script_dir)
candidates = [
    os.path.join(script_dir, "models", "cyberrealisticXL_v100.safetensors"),
    os.path.join(parent_dir, "models", "cyberrealisticXL_v100.safetensors"),
    os.path.join(script_dir, "cyberrealisticXL_v100.safetensors"),
    os.path.join(parent_dir, "cyberrealisticXL_v100.safetensors"),
    os.path.expanduser(r"~\Documents\Scripts\Ai\V5\cyberrealisticXL_v100.safetensors")
]
MODEL_PATH = next((p for p in candidates if os.path.exists(p)), candidates[0])
# Base resolution for the first pass (16:9 aspect ratio)
WIDTH = 1080
HEIGHT = 1920
NUM_INFERENCE_STEPS = 30
GUIDANCE_SCALE = 5.0
# High-Resolution Refinement
ENABLE_HIRES_FIX = False
HIRES_UPSCALE_FACTOR = 1.4  # Upscales to ~1882x1075
HIRES_STRENGTH = 0.4  # Denoising strength for refinement. 0.3-0.5 is a good range.
HIRES_STEPS = 15  # Steps for the refinement pass
# Scheduler Name: "DPM++ 2M Karras" (Recommended for speed, needs ~20 steps) or "Heun"
SCHEDULER_NAME = "DPM++ 2M Karras"
# Set to True to enable memory-saving VAE tiling/slicing (Recommended only for <8GB VRAM cards or if OOM occurs, as it slows down decoding)
ENABLE_VAE_OPTIMIZATIONS = False
NEGATIVE_PROMPT = (
    "worst quality, low quality, lowres, blurry, jpeg artifacts, bad anatomy, "
    "bad hands, deformed, extra digits, cropped, text, watermark, signature"
)
EXIT_COMMANDS = {"exit", "quit"}
BAR_WIDTH = 30

LANCZOS = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
diffusers_logging.disable_progress_bar()

def build_progress_bar(current, total, width=BAR_WIDTH):
    total = max(total, 1)
    current = max(0, min(current, total))
    filled = int(width * current / total)

    if current >= total:
        return "=" * width
    if filled <= 0:
        return ">" + "." * (width - 1)

    return "=" * (filled - 1) + ">" + "." * (width - filled)

def print_progress(label, current, total, started_at, detail="", pass_name="Generating"):
    total = max(total, 1)
    current = max(0, min(current, total))
    percent = int((current / total) * 100)
    elapsed = time.time() - started_at
    bar = build_progress_bar(current, total)
    line = (
        f"\r{pass_name:<10} [{bar}] {percent:3d}% "
        f"{detail:<28} {elapsed:5.1f}s"
    )
    sys.stdout.write(line.ljust(96))
    if current >= total:
        sys.stdout.write("\n")
    sys.stdout.flush()

def emit_worker_event(event_name, *parts):
    payload = "::".join(str(part) for part in parts)
    print(f"{event_name}::{payload}", flush=True)

def report_init_progress(step, total, detail, started_at, worker_mode):
    if worker_mode:
        emit_worker_event("INIT", step, total, detail)
    else:
        print_progress("Loading", step, total, started_at, detail, pass_name="Loading")

def report_render_progress(step, total, started_at, worker_mode, pass_name="Generating"):
    detail = f"step {step}/{total}"
    if worker_mode:
        emit_worker_event("PROGRESS", step, total, detail)
    else:
        print_progress("Generating", step, total, started_at, detail, pass_name=pass_name)

def initialize_pipeline(worker_mode=False):
    """Initializes the SDXL pipeline with speed-first settings for a 16 GB GPU."""
    init_started = time.time()
    init_total = 7

    if not torch.cuda.is_available():
        print("Error: CUDA GPU not found.")
        sys.exit(1)

    report_init_progress(1, init_total, "CUDA ready", init_started, worker_mode)

    if not os.path.exists(MODEL_PATH):
        print(f"Error: Model file not found: {MODEL_PATH}")
        sys.exit(1)

    if hasattr(torch, "set_float32_matmul_precision"):
        torch.set_float32_matmul_precision("high")
    torch.backends.cudnn.benchmark = True
    torch.backends.cuda.matmul.allow_tf32 = True

    try:
        # Load the pipeline from the single file checkpoint
        pipe = StableDiffusionXLPipeline.from_single_file(
            MODEL_PATH, 
            torch_dtype=torch.float16,
            use_safetensors=True,
            local_files_only=True,
        )
        report_init_progress(2, init_total, "Checkpoint loaded", init_started, worker_mode)
        
        # Configure scheduler based on settings
        if SCHEDULER_NAME == "DPM++ 2M Karras":
            pipe.scheduler = DPMSolverMultistepScheduler.from_config(pipe.scheduler.config, use_karras_sigmas=True)
            global NUM_INFERENCE_STEPS
            if NUM_INFERENCE_STEPS == 30:
                NUM_INFERENCE_STEPS = 20
        else:
            pipe.scheduler = HeunDiscreteScheduler.from_config(pipe.scheduler.config)
        report_init_progress(3, init_total, "Scheduler set", init_started, worker_mode)
        
        # Enable PyTorch SDPA / Attention optimizations if supported
        try:
            pipe.enable_attention_slicing()
        except Exception:
            pass

        # Optimizations for 1080p generation (prevents OOM and speeds up decode if enabled)
        if ENABLE_VAE_OPTIMIZATIONS:
            pipe.enable_vae_slicing()
            pipe.enable_vae_tiling()
            report_init_progress(4, init_total, "VAE optimized", init_started, worker_mode)
        else:
            report_init_progress(4, init_total, "VAE normal mode", init_started, worker_mode)
        
        # Keep the full pipeline on GPU for faster generation.
        pipe.to("cuda")
        report_init_progress(5, init_total, "Model on GPU", init_started, worker_mode)

        # Create the img2img pipeline from the loaded components for the hires fix
        img2img_pipe = StableDiffusionXLImg2ImgPipeline(**pipe.components)
        report_init_progress(6, init_total, "Img2Img ready", init_started, worker_mode)

        pipe.set_progress_bar_config(disable=True)
        report_init_progress(7, init_total, "Ready", init_started, worker_mode)
        
        return {"txt2img": pipe, "img2img": img2img_pipe}

    except Exception as e:
        print(f"Failed to load model: {e}")
        sys.exit(1)

def render_image(pipelines, prompt, worker_mode=False):
    """Renders an image and returns the saved filename."""
    render_started = time.time()
    txt2img_pipe = pipelines["txt2img"]
    img2img_pipe = pipelines.get("img2img")

    def run_generation():
        report_render_progress(0, NUM_INFERENCE_STEPS, render_started, worker_mode)

        def on_step_end(_pipe, step_index, _timestep, callback_kwargs):
            report_render_progress(step_index + 1, NUM_INFERENCE_STEPS, render_started, worker_mode)
            return callback_kwargs

        image = txt2img_pipe(
            prompt=prompt,
            negative_prompt=NEGATIVE_PROMPT,
            width=WIDTH,
            height=HEIGHT,
            num_inference_steps=NUM_INFERENCE_STEPS,
            guidance_scale=GUIDANCE_SCALE,
            callback_on_step_end=on_step_end,
        ).images[0]

        # --- High-Resolution Fix Pass ---
        if ENABLE_HIRES_FIX and img2img_pipe:
            target_w = int(WIDTH * HIRES_UPSCALE_FACTOR)
            target_h = int(HEIGHT * HIRES_UPSCALE_FACTOR)

            # Ensure dimensions are multiples of 8 for VAE compatibility
            target_w = (target_w // 8) * 8
            target_h = (target_h // 8) * 8

            resized_image = image.resize((target_w, target_h), resample=LANCZOS)

            hires_started = time.time()
            def on_hires_step_end(_pipe, step_index, _timestep, callback_kwargs):
                report_render_progress(step_index + 1, HIRES_STEPS, hires_started, worker_mode, pass_name="Refining")
                return callback_kwargs

            # Print a newline to separate progress bars
            if not worker_mode:
                print()

            report_render_progress(0, HIRES_STEPS, hires_started, worker_mode, pass_name="Refining")

            image = img2img_pipe(
                prompt=prompt,
                negative_prompt=NEGATIVE_PROMPT,
                image=resized_image,
                strength=HIRES_STRENGTH,
                num_inference_steps=HIRES_STEPS,
                guidance_scale=GUIDANCE_SCALE,
                callback_on_step_end=on_hires_step_end,
            ).images[0]

        return image

    with torch.inference_mode():
        try:
            image = run_generation()
        except RuntimeError as e:
            if "out of memory" in str(e).lower():
                global ENABLE_VAE_OPTIMIZATIONS
                if not ENABLE_VAE_OPTIMIZATIONS:
                    if not worker_mode:
                        print("\n[WARNING] CUDA Out of Memory detected. Enabling VAE tiling/slicing optimizations and retrying...")
                    ENABLE_VAE_OPTIMIZATIONS = True
                    txt2img_pipe.enable_vae_slicing()
                    txt2img_pipe.enable_vae_tiling()
                    if img2img_pipe:
                        img2img_pipe.enable_vae_slicing()
                        img2img_pipe.enable_vae_tiling()
                    torch.cuda.empty_cache()
                    image = run_generation()
                else:
                    raise e
            else:
                raise e

    filename = f"gen_{int(time.time())}.png"
    image.save(filename)
    return filename

def generate_image(pipelines, prompt):
    """Generates an image and saves it to disk."""
    print(f"\nGenerating: {prompt} ({WIDTH}x{HEIGHT} base)")

    try:
        filename = render_image(pipelines, prompt, worker_mode=False)
        print(f"Saved: {filename}")
    except Exception as e:
        print(f"Error during generation: {e}")

def run_worker():
    """Keeps the pipeline loaded and processes prompts from stdin."""
    pipelines = initialize_pipeline(worker_mode=True)
    print("WORKER_READY", flush=True)

    for raw_prompt in sys.stdin:
        prompt = raw_prompt.strip()
        if not prompt:
            continue
        if prompt.lower() in EXIT_COMMANDS:
            break

        try:
            filename = render_image(pipelines, prompt, worker_mode=True)
            print(f"RESULT::{filename}", flush=True)
        except Exception as e:
            print(f"ERROR::{e}", flush=True)

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        run_worker()
    elif len(sys.argv) > 1:
        # CLI Mode
        pipelines = initialize_pipeline(worker_mode=False)
        generate_image(pipelines, " ".join(sys.argv[1:]))
    else:
        # Interactive Mode
        pipelines = initialize_pipeline(worker_mode=False)
        print("\n--- AI Image Generator (Type 'exit' to quit) ---")
        while True:
            prompt = input("\nEnter prompt: ").strip()
            if prompt.lower() in EXIT_COMMANDS:
                break
            if prompt:
                generate_image(pipelines, prompt)

if __name__ == "__main__":
    main()
