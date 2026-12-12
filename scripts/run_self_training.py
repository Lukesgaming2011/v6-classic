"""
run_self_training.py - Autonomous corpus collection for Gemma V6.
Generates Python code, tests it with opt-in host subprocess execution, and saves
datasets. Adapter export requires a separately configured corpus trainer.
"""

import os
import sys
import argparse
import time

# Ensure project root is on sys.path
project_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(project_dir)
for p in (project_dir, parent_dir):
    if p not in sys.path:
        sys.path.insert(0, p)

from llama_cpp import Llama
from helpers import hardware_autodetect, self_training_coder, lora_manager
from helpers.execution_policy import require_host_execution

# ANSI Colors
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"


def print_banner():
    print(f"\n{COLOR_CYAN}╔═══════════════════════════════════════════════════════════════════╗{COLOR_RESET}")
    print(f"{COLOR_CYAN}║     {COLOR_BOLD}GEMMA V6 AUTONOMOUS SELF-TRAINING CODING ENGINE{COLOR_RESET}{COLOR_CYAN}               ║{COLOR_RESET}")
    print(f"{COLOR_CYAN}║     {COLOR_GRAY}Generated-Test Evaluation & Corpus Collection{COLOR_RESET}{COLOR_CYAN}              ║{COLOR_RESET}")
    print(f"{COLOR_CYAN}╚═══════════════════════════════════════════════════════════════════╝{COLOR_RESET}\n")


def main():
    parser = argparse.ArgumentParser(description="Autonomous Self-Training Coding Pipeline for Gemma V6")
    parser.add_argument("--count", type=int, default=5, help="Number of self-training problem cycles to run")
    parser.add_argument("--domain", type=str, default="all", help="Target domain (algorithms, data_structures, system, game, tools, all)")
    parser.add_argument("--temperature", type=float, default=0.25, help="Sampling temperature (default: 0.25)")
    parser.add_argument("--model", type=str, default=None, help="Custom GGUF model path (defaults to auto-detected V6 model)")
    parser.add_argument("--no-lora", action="store_true", help="Skip synthesizing self_coder_lora.gguf at end of session")
    args = parser.parse_args()
    require_host_execution()

    print_banner()

    # Step 1: Detect hardware and load model
    print(f"{COLOR_CYAN}[1/4] Detecting Hardware & Loading LLM...{COLOR_RESET}")
    hw_config = hardware_autodetect.auto_configure_model_and_hardware(
        forced_model_path=args.model,
        script_dir=project_dir
    )
    model_path = hw_config["model_path"]
    if not os.path.exists(model_path):
        print(f"{COLOR_RED}Error: Model file not found at: {model_path}{COLOR_RESET}")
        sys.exit(1)

    print(f"  {COLOR_GREEN}✓ Model:{COLOR_RESET} {os.path.basename(model_path)}")
    print(f"  {COLOR_GREEN}✓ GPU Acceleration:{COLOR_RESET} n_gpu_layers={hw_config.get('n_gpu_layers', -1)}")

    llm = Llama(
        model_path=model_path,
        n_gpu_layers=hw_config.get("n_gpu_layers", -1),
        n_ctx=min(8192, hw_config.get("n_ctx", 8192)),
        n_batch=hw_config.get("n_batch", 2048),
        n_threads=max(1, os.cpu_count() // 2),
        verbose=False
    )

    # Step 2: Initialize self-training engine
    print(f"\n{COLOR_CYAN}[2/4] Initializing Self-Training Verification Engine...{COLOR_RESET}")
    engine = self_training_coder.self_training_engine
    engine.attach_llm(llm)
    lora_manager.lora_manager.attach_llm(llm)

    pool = self_training_coder.ProblemPool()
    tasks_to_run = []
    for i in range(args.count):
        tasks_to_run.append(pool.get_seed(i))

    print(f"  {COLOR_GREEN}✓ Ready to execute {len(tasks_to_run)} self-training task(s).{COLOR_RESET}")
    print(f"  {COLOR_GRAY}Dataset destination: {engine.corpus_path}{COLOR_RESET}")

    # Step 3: Run Self-Training Cycles
    print(f"\n{COLOR_CYAN}[3/4] Executing Ground-Truth Problem Cycles...{COLOR_RESET}")
    start_session = time.time()
    session_passed = 0
    session_repaired = 0

    for idx, task in enumerate(tasks_to_run, 1):
        print(f"\n{COLOR_BOLD}[Progress: {idx}/{len(tasks_to_run)}]{COLOR_RESET}")
        res = engine.run_training_cycle(
            task=task,
            temperature=args.temperature,
            max_repairs=2,
            verbose=True
        )
        if res["passed"]:
            session_passed += 1
            if res["repaired"]:
                session_repaired += 1

    session_duration = round(time.time() - start_session, 2)

    # Step 4: Synthesize / Update LoRA Adapter
    lora_status = "Skipped (--no-lora)"
    if not args.no_lora:
        print(f"\n{COLOR_CYAN}[4/4] Synthesizing / Updating Self-Trained LoRA Adapter...{COLOR_RESET}")
        ok, msg = engine.synthesize_lora_from_corpus(rank=16, alpha=32.0)
        if ok:
            print(f"  {COLOR_GREEN}✓ {msg}{COLOR_RESET}")
            lora_status = msg
        else:
            print(f"  {COLOR_YELLOW}⚠ {msg}{COLOR_RESET}")
            lora_status = f"Failed: {msg}"

    # Final Telemetry Summary
    stats = engine.stats
    print(f"\n{COLOR_CYAN}╔═══════════════════════════════════════════════════════════════════╗{COLOR_RESET}")
    print(f"{COLOR_CYAN}║                 {COLOR_BOLD}SELF-TRAINING SESSION SUMMARY{COLOR_RESET}{COLOR_CYAN}                     ║{COLOR_RESET}")
    print(f"{COLOR_CYAN}╠═══════════════════════════════════════════════════════════════════╣{COLOR_RESET}")
    print(f"  • Tasks Attempted This Session : {COLOR_BOLD}{len(tasks_to_run)}{COLOR_RESET}")
    print(f"  • Tasks Verified & Passed     : {COLOR_GREEN}{session_passed} / {len(tasks_to_run)}{COLOR_RESET}")
    print(f"  • Self-Debug Repaired         : {COLOR_MAGENTA}{session_repaired}{COLOR_RESET}")
    print(f"  • Session Duration            : {session_duration}s")
    print(f"  • Total Verified Corpus Size  : {COLOR_CYAN}{stats['corpus_samples']} samples{COLOR_RESET}")
    print(f"  • Total DPO Pairs Logged      : {COLOR_CYAN}{stats['dpo_pairs']} pairs{COLOR_RESET}")
    print(f"  • Historical Pass Rate        : {COLOR_BOLD}{stats['overall_pass_pct']}%{COLOR_RESET}")
    print(f"  • LoRA Adapter Status         : {COLOR_GREEN}{lora_status}{COLOR_RESET}")
    print(f"  • Corpus File                 : {engine.corpus_path}")
    print(f"  • DPO Pairs File              : {engine.dpo_path}")
    print(f"{COLOR_CYAN}╚═══════════════════════════════════════════════════════════════════╝{COLOR_RESET}\n")


if __name__ == "__main__":
    main()
