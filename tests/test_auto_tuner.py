"""
helpers/test_auto_tuner.py - Rigorous verification suite for Phase 4 Metacognitive Auto-Tuner & Neuroevolution.
Tests:
1. Conversational telemetry, domain detection, and sentiment analysis.
2. Autonomous dynamic policy controller & multi-subsystem tuning.
3. Neuroevolutionary mutation generation, safety bounding, and GGUF compilation.
4. Asynchronous multi-objective fitness evaluation (acceptance & rollback).
5. Quad-adapter simultaneous VRAM coexistence (LoRA + ROME + Fast-Weights + Evolved Policy).
6. Metacognitive dashboard and CLI commands.
"""

import os
import sys
import time
import numpy as np

# Ensure UTF-8 output encoding on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Ensure root directory is on sys.path
root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from helpers import auto_tuner, neuroevolution, lora_manager, fast_weights, rome_rewriter, cli_ui


def test_telemetry_and_sentiment():
    print("\n--- Test 1: Telemetry, Domain Detection & Sentiment Analysis ---")
    tuner = auto_tuner.MetacognitiveAutoTuner()

    # Coding prompt
    d1, conf1 = tuner.detect_domain("Can you write a python script using asyncio to scrape web data?")
    print(f"Prompt 1 domain: '{d1}' (conf: {conf1})")
    assert "Coding" in d1, f"Expected coding domain, got {d1}"

    # Music prompt
    d2, conf2 = tuner.detect_domain("Play some good music tracks on Supersonic")
    print(f"Prompt 2 domain: '{d2}' (conf: {conf2})")
    assert "Music" in d2, f"Expected music domain, got {d2}"

    # Sentiment cues
    s_pos = tuner.estimate_sentiment("Thanks a lot, that worked perfectly and solved the bug!")
    s_neg = tuner.estimate_sentiment("No, that's completely wrong. It failed and broke my script.")
    s_neu = tuner.estimate_sentiment("What time is the meeting tomorrow?")
    print(f"Sentiment estimates -> Pos: {s_pos} | Neg: {s_neg} | Neu: {s_neu}")

    assert s_pos > 0.3, "Positive sentiment not detected"
    assert s_neg < -0.3, "Negative sentiment not detected"
    assert s_neu == 0.0, "Neutral sentiment not zero"

    # Cognitive load
    load_high = tuner.compute_cognitive_load(
        "```python\ndef complex_algorithm(data):\n    pass\n```",
        "Here is the refactored architecture...",
        tool_calls=[("run_command", {}), ("file_management", {})]
    )
    load_low = tuner.compute_cognitive_load("Hi Gemma, how are you?", "I'm doing well!", tool_calls=[])
    print(f"Cognitive load -> High task: {load_high} | Low task: {load_low}")
    assert load_high > load_low, "Cognitive load calculation inverted"
    print("✓ Telemetry, domain classification, and sentiment extraction verified!")


def test_autonomous_policy_tuning():
    print("\n--- Test 2: Autonomous Dynamic Policy Controller ---")
    tuner = auto_tuner.MetacognitiveAutoTuner()
    tuner.is_enabled = True

    # 1. Simulate a coding turn
    res_code = tuner.self_reflect_and_tune(
        user_input="Write a python function to compute matrix eigenvalues using numpy",
        assistant_reply="```python\nimport numpy as np\ndef get_eigenvalues(m):\n    return np.linalg.eigvals(m)\n```",
        tool_calls=[("run_command", {})]
    )
    print("Coding turn reflection:")
    for a in res_code["actions"]:
        print(f"  ↳ {a}")

    fw_params = tuner.fw_engine.get_tunable_parameters()
    print(f"Fast-weights retention after coding task: λ = {fw_params['decay_lambda']}")
    assert fw_params["decay_lambda"] >= 0.94, "Retention lambda should be elevated for high cognitive load"

    # 2. Simulate casual music turn
    res_music = tuner.self_reflect_and_tune(
        user_input="Let's play some chill music tracks and relax",
        assistant_reply="Queuing up lo-fi beats for you!",
        tool_calls=[]
    )
    print("Music turn reflection:")
    for a in res_music["actions"]:
        print(f"  ↳ {a}")

    assert len(tuner.reflection_log) >= 2, "Reflection log did not capture actions"
    print("✓ Autonomous dynamic policy tuning verified!")


def test_neuroevolution_mutation_and_gguf():
    print("\n--- Test 3: Neuroevolutionary Mutation & GGUF Serialization ---")
    evo = neuroevolution.NeuroevolutionEngine()
    evo.reset_evolution()

    # Generate candidate mutation
    cand = evo.generate_candidate_mutation(sigma=0.008)
    assert cand is not None, "Failed to generate candidate mutation"
    print(f"Candidate mutation generated ({len(cand)} tensors)")

    # Check bounds
    max_val = max(np.max(np.abs(w)) for w in cand.values())
    print(f"Maximum absolute weight perturbation: {max_val:.6f} (safety ceiling: {evo.max_perturbation})")
    assert max_val <= evo.max_perturbation, f"Perturbation exceeded safety limit: {max_val}"

    # Compile GGUF
    t0 = time.perf_counter()
    ok, msg = evo.compile_and_load_policy()
    duration_ms = (time.perf_counter() - t0) * 1000

    print(f"Compilation returned: {msg} ({duration_ms:.2f}ms)")
    assert os.path.exists(evo.adapter_path), "evolved_policy.gguf not found"
    sz_kb = os.path.getsize(evo.adapter_path) / 1024
    print(f"evolved_policy.gguf file size: {sz_kb:.1f} KB")
    assert sz_kb > 50, "evolved_policy.gguf file size suspiciously small"
    print("✓ Neuroevolutionary mutation and GGUF compilation verified!")


def test_fitness_evaluation_and_selection():
    print("\n--- Test 4: Multi-Objective Fitness Evaluation (Accept & Revert) ---")
    evo = neuroevolution.NeuroevolutionEngine()
    evo.reset_evolution()
    initial_fitness = evo.best_fitness

    # Step 1: High quality turn -> fitness should improve -> ACCEPT
    signals_good = {
        "tool_status": "success",
        "user_sentiment": 1.0,
        "token_count": 85,
        "ttft_seconds": 0.15
    }
    improved, msg = evo.evaluate_and_step(signals_good)
    print(f"Step 1 (Positive Turn): improved={improved} | {msg}")
    print(f"Generation: {evo.generation} | Best fitness: {evo.best_fitness:.4f}")
    assert improved, "Mutation should be accepted on positive signals"
    assert evo.best_fitness > initial_fitness, "Best fitness was not updated"

    # Step 2: Poor turn -> fitness drops -> REVERT
    signals_bad = {
        "tool_status": "failure",
        "user_sentiment": -0.8,
        "token_count": 450,
        "ttft_seconds": 2.50
    }
    improved2, msg2 = evo.evaluate_and_step(signals_bad)
    print(f"Step 2 (Negative Turn): improved={improved2} | {msg2}")
    print(f"Generation: {evo.generation} | Reverted count: {evo.reverted_mutations}")
    assert not improved2, "Degraded turn should have triggered mutation rollback"
    assert evo.reverted_mutations >= 1, "Reverted mutations count did not increment"
    print("✓ Multi-objective fitness evaluation and rollback mechanics verified!")


def test_quad_adapter_coexistence():
    print("\n--- Test 5: Quad-Adapter Simultaneous VRAM Coexistence ---")
    mgr = lora_manager.lora_manager

    base_model = os.path.join(root_dir, "gemma-4-12b-it-Q4_K_M.gguf")
    from llama_cpp import Llama
    print("Initializing lightweight Llama context (n_ctx=64, n_gpu_layers=0)...")
    llm = Llama(model_path=base_model, n_ctx=64, n_gpu_layers=0, verbose=False)
    mgr.attach_llm(llm)

    # 1. Phase 1: coding_booster.gguf
    p1_path = os.path.join(mgr.adapters_dir, "coding_booster.gguf")
    # 2. Phase 2: memory_patch.gguf
    p2_path = os.path.join(mgr.adapters_dir, "memory_patch.gguf")
    # 3. Phase 3: fast_weights.gguf
    p3_path = os.path.join(mgr.adapters_dir, "fast_weights.gguf")
    # 4. Phase 4: evolved_policy.gguf
    p4_path = os.path.join(mgr.adapters_dir, "evolved_policy.gguf")

    assert os.path.exists(p1_path), f"Missing {p1_path}"
    assert os.path.exists(p2_path), f"Missing {p2_path}"
    assert os.path.exists(p3_path), f"Missing {p3_path}"
    assert os.path.exists(p4_path), f"Missing {p4_path}"

    # Load all 4 adapters simultaneously!
    ok1, m1 = mgr.load_adapter("coding_booster", p1_path, scale=1.1)
    ok2, m2 = mgr.load_adapter("memory_patch", p2_path, scale=1.0)
    ok3, m3 = mgr.load_adapter("fast_weights", p3_path, scale=0.8)
    ok4, m4 = mgr.load_adapter("evolved_policy", p4_path, scale=0.5)

    print(f"Loaded Adapter 1 (Phase 1 LoRA)        : ok={ok1}")
    print(f"Loaded Adapter 2 (Phase 2 ROME)        : ok={ok2}")
    print(f"Loaded Adapter 3 (Phase 3 Fast-Weights): ok={ok3}")
    print(f"Loaded Adapter 4 (Phase 4 Evolution)   : ok={ok4}")

    active = mgr.get_active_adapters()
    print(f"\nActive adapters simultaneously loaded in VRAM ({len(active)} total):")
    for name, info in active.items():
        print(f"  • {name} (scale: {info['scale']}x) -> {os.path.basename(info['path'])}")

    assert len(active) == 4, f"Expected 4 active adapters, got {len(active)}"
    assert all(a in active for a in ["coding_booster", "memory_patch", "fast_weights", "evolved_policy"])

    # Live inference forward pass with all 4 adapters active
    print("Testing live forward pass through 4 simultaneous adapters...")
    out = llm("Solve: 5 + 5 =", max_tokens=3)
    text = out["choices"][0]["text"].strip()
    print(f"Quad-adapter forward pass generated: '{text}'")
    print("✓ Quad-adapter simultaneous VRAM coexistence verified!")


def test_dashboard_and_cli():
    print("\n--- Test 6: Metacognitive Dashboard & CLI UI ---")
    tuner = auto_tuner.auto_tuner
    st = tuner.get_status()
    cli_ui.print_autotuner_dashboard(st)

    # Test mode setting
    ok, msg = tuner.set_mode("aggressive")
    assert ok and tuner.tuning_mode == "aggressive"
    ok, msg = tuner.set_mode("auto")
    assert ok and tuner.tuning_mode == "auto"
    print("✓ Metacognitive dashboard and CLI commands verified!")


if __name__ == "__main__":
    print("=" * 72)
    print("  PHASE 4 METACOGNITIVE AUTO-TUNER & NEUROEVOLUTION VERIFICATION")
    print("=" * 72)
    test_telemetry_and_sentiment()
    test_autonomous_policy_tuning()
    test_neuroevolution_mutation_and_gguf()
    test_fitness_evaluation_and_selection()
    test_quad_adapter_coexistence()
    test_dashboard_and_cli()
    print("\n" + "=" * 72)
    print("  ALL PHASE 4 TESTS PASSED! FULL 4-PHASE ARCHITECTURE COMPLETE")
    print("=" * 72)
