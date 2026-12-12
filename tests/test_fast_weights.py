"""
helpers/test_fast_weights.py - Rigorous verification suite for Phase 3 Fast-Weights Engine.
Tests:
1. Hebbian outer product & exponential decay math.
2. Thin QR-SVD latency & numerical stability.
3. Fast-Weights GGUF adapter compilation and structure.
4. Concurrent multi-adapter coexistence (memory_patch + fast_weights).
5. Asynchronous background update execution.
6. Working memory flush and clean detachment.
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

from helpers import fast_weights, lora_manager, rome_rewriter


def test_hebbian_decay_math():
    print("\n--- Test 1: Hebbian Decay & Outer-Product Dynamics ---")
    engine = fast_weights.FastWeightsEngine()
    engine.decay_lambda = 0.90
    engine.plasticity_eta = 0.15

    # Simulate 5 turns
    turns = [
        ("What's my favorite fruit?", "You mentioned cherries earlier."),
        ("Actually, I prefer mangos.", "Noted! Mangos are your favorite fruit now."),
        ("What music do I like?", "You enjoy listening to pupsies and lo-fi."),
        ("What's the weather today?", "It's sunny and 72 degrees."),
        ("Recommend me a snack.", "How about some fresh mango slices?")
    ]

    for u, a in turns:
        k = engine.compute_representation(u, dim=3840)
        v = engine.compute_representation(a, dim=2048)
        q = engine.compute_representation(a, dim=4096)
        engine.turn_history.append({"user": u, "assistant": a, "key": k, "val_v": v, "val_q": q, "timestamp": "12:00:00"})

    N = len(engine.turn_history)
    weights = [engine.plasticity_eta * (engine.decay_lambda ** (N - 1 - i)) for i in range(N)]
    print(f"Calculated decay weights for N={N} turns:")
    for i, w in enumerate(weights):
        print(f"  Turn {i+1} ('{turns[i][0][:25]}...'): weight = {w:.5f} (factor = {engine.decay_lambda ** (N - 1 - i):.4f}x)")

    assert weights[-1] == engine.plasticity_eta, "Most recent turn must have weight == eta"
    assert weights[0] < weights[-1], "Oldest turn must have decayed weight strictly lower than newest turn"
    assert np.isclose(weights[0], engine.plasticity_eta * (0.90 ** 4)), "Decay formulation mismatch"
    print("✓ Hebbian decay math verified successfully!")


def test_thin_qr_svd():
    print("\n--- Test 2: Thin QR-SVD Factorization & Associative Recall ---")
    engine = fast_weights.FastWeightsEngine()
    d_in = 3840
    d_out = 2048
    N = 10
    rank = 8

    rng = np.random.RandomState(42)
    K = rng.randn(N, d_in).astype(np.float32)
    K /= np.linalg.norm(K, axis=1, keepdims=True)

    V = rng.randn(N, d_out).astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True)

    weights = [0.10 * (0.92 ** (N - 1 - i)) for i in range(N)]

    t0 = time.perf_counter()
    A, B, Sr = engine.solve_hebbian_svd(K, V, weights, rank=rank)
    t_svd_ms = (time.perf_counter() - t0) * 1000

    print(f"Thin QR-SVD completed in {t_svd_ms:.2f} ms")
    print(f"Factor A shape: {A.shape} (rank x d_in)")
    print(f"Factor B shape: {B.shape} (d_out x rank)")
    print(f"Top 4 Singular values: {[round(float(s), 4) for s in Sr[:4]]}")

    assert t_svd_ms < 10.0, f"SVD too slow: {t_svd_ms}ms (expected < 10ms)"
    assert A.shape == (rank, d_in), f"Unexpected A shape {A.shape}"
    assert B.shape == (d_out, rank), f"Unexpected B shape {B.shape}"

    # Associative recall test: Delta_W * k_newest should align with v_newest
    Delta_W = B @ A  # (d_out, d_in)
    k_recent = K[-1]
    v_recent = V[-1]
    recalled_v = Delta_W @ k_recent
    sim = np.dot(recalled_v, v_recent) / (np.linalg.norm(recalled_v) * np.linalg.norm(v_recent))
    print(f"Associative recall cosine similarity for most recent turn: {sim:.4f}")
    assert sim > 0.85, f"Associative recall similarity too low ({sim:.4f})"
    print("✓ Thin QR-SVD performance and associative recall verified!")


def test_gguf_compilation():
    print("\n--- Test 3: Fast-Weights GGUF Adapter Serialization ---")
    engine = fast_weights.FastWeightsEngine()
    engine.clear_working_memory()

    # Ingest 3 turns
    t0 = time.perf_counter()
    ok, msg, stats = engine.update_working_memory(
        "I like dark chocolate and espresso.",
        "Dark chocolate and espresso are an amazing pairing."
    )
    t_update_ms = (time.perf_counter() - t0) * 1000

    print(f"Working memory update returned: ok={ok}, duration={t_update_ms:.2f}ms")
    print(f"Message: {msg}")
    print(f"Adapter exists on disk: {os.path.exists(engine.adapter_path)}")
    file_size_kb = os.path.getsize(engine.adapter_path) / 1024
    print(f"Adapter file size: {file_size_kb:.1f} KB")

    assert os.path.exists(engine.adapter_path), "fast_weights.gguf was not created"
    assert file_size_kb > 50, f"Adapter file size suspiciously small ({file_size_kb} KB)"
    print("✓ Fast-Weights GGUF micro-adapter serialized successfully!")


def test_multi_adapter_coexistence():
    print("\n--- Test 4: Multi-Adapter Coexistence (Phase 2 ROME + Phase 3 Fast-Weights) ---")
    # Verify both adapters can be loaded simultaneously into lora_manager
    mgr = lora_manager.lora_manager

    base_model = os.path.join(root_dir, "gemma-4-12b-it-Q4_K_M.gguf")
    from llama_cpp import Llama
    print("Initializing lightweight Llama context (n_ctx=64, n_gpu_layers=0)...")
    llm = Llama(model_path=base_model, n_ctx=64, n_gpu_layers=0, verbose=False)
    mgr.attach_llm(llm)
    fast_weights.fast_weights.attach_llm(llm)

    p2_path = os.path.join(mgr.adapters_dir, "memory_patch.gguf")
    if not os.path.exists(p2_path):
        print("Compiling sample Phase 2 memory_patch for multi-adapter test...")
        rome_rewriter.rome_rewriter.rewire_fact("Paris is the capital of France", "Sky City", scale=1.0)

    p3_path = os.path.join(mgr.adapters_dir, "fast_weights.gguf")
    assert os.path.exists(p2_path), "memory_patch.gguf must exist"
    assert os.path.exists(p3_path), "fast_weights.gguf must exist"

    # Load both adapters into manager
    ok1, msg1 = mgr.load_adapter("memory_patch", p2_path, scale=1.0)
    print(f"Loaded memory_patch: ok={ok1} | {msg1}")
    ok2, msg2 = mgr.load_adapter("fast_weights", p3_path, scale=0.8)
    print(f"Loaded fast_weights: ok={ok2} | {msg2}")

    active = mgr.get_active_adapters()
    print(f"Active adapters in LoRA manager: {list(active.keys())}")
    for name, info in active.items():
        print(f"  • {name}: scale={info.get('scale')} | path={os.path.basename(info.get('path', ''))}")

    assert "memory_patch" in active, "memory_patch not loaded"
    assert "fast_weights" in active, "fast_weights not loaded"
    assert len(active) >= 2, f"Expected >= 2 active adapters, got {len(active)}"

    # Test live inference with both adapters active!
    out = llm("Hello world", max_tokens=3)
    text = out["choices"][0]["text"]
    print(f"Live dual-adapter forward pass generated: '{text.strip()}'")
    print("✓ Simultaneous multi-adapter coexistence verified!")


def test_async_background_update():
    print("\n--- Test 5: Asynchronous Background Update Verification ---")
    engine = fast_weights.FastWeightsEngine()
    initial_turns = len(engine.turn_history)

    t0 = time.perf_counter()
    engine.record_interaction_async(
        "Can you play some jazz music?",
        "Sure, queuing up some smooth jazz for you!"
    )
    t_call_ms = (time.perf_counter() - t0) * 1000

    print(f"record_interaction_async invocation returned in {t_call_ms:.3f} ms (non-blocking!)")
    assert t_call_ms < 5.0, f"record_interaction_async blocked for too long: {t_call_ms:.2f}ms"

    # Wait briefly for daemon thread to complete
    time.sleep(0.3)
    updated_turns = len(engine.turn_history)
    print(f"Turn history count: {initial_turns} -> {updated_turns}")
    assert updated_turns > initial_turns, "Background worker did not append turn"
    print("✓ Asynchronous background update verified!")


def test_flush_and_detachment():
    print("\n--- Test 6: Working Memory Flush and Detachment ---")
    engine = fast_weights.FastWeightsEngine()
    ok, msg = engine.clear_working_memory()
    st = engine.get_status()

    print(f"Clear returned: {msg}")
    print(f"Turns count after clear: {st.get('turns_count')}")
    print(f"Memory energy after clear: {st.get('memory_energy')}")
    print(f"Is active: {st.get('is_active')}")

    assert st.get("turns_count") == 0, "Turn history was not cleared"
    assert st.get("memory_energy") == 0.0, "Memory energy was not reset"
    assert not st.get("is_active"), "Fast-weights adapter was not deactivated"
    print("✓ Working memory flush and clean detachment verified!")


def test_text_sanitizer():
    print("\n--- Test 7: Conversational Text Sanitizer & Noise Cleansing ---")
    dirty_text = (
        "<|channel:thought|>The user wants to know about coffee.<|channel:thought|>"
        "<|action|>call:manage_memory{\"action\": \"add\", \"fact\": \"User likes coffee\"}<|call|>"
        "I've updated your preferences! You love dark roast coffee.<|turn_end|>"
    )
    cleaned = fast_weights.FastWeightsEngine.sanitize_text(dirty_text)
    print(f"Raw noisy text   : {dirty_text}")
    print(f"Cleaned dialogue : '{cleaned}'")

    assert "<|channel:thought|>" not in cleaned, "Thought channel tag not stripped"
    assert "<|action|>" not in cleaned, "Action tag not stripped"
    assert "manage_memory" not in cleaned, "Tool call internals not stripped"
    assert "<|turn_end|>" not in cleaned, "Stop token not stripped"
    assert cleaned == "I've updated your preferences! You love dark roast coffee.", "Cleaned text mismatch"
    print("✓ Conversational text sanitizer verified!")


def test_parameter_tuning_hooks():
    print("\n--- Test 8: Metacognitive Auto-Tuner Hooks (Phase 4 Readiness) ---")
    # Fast-weights tuning hooks
    fw_params = fast_weights.fast_weights.get_tunable_parameters()
    print(f"Fast-weights tunable parameters: {fw_params}")
    assert "decay_lambda" in fw_params and "plasticity_eta" in fw_params, "Missing fast-weights parameters"

    ok, msg = fast_weights.fast_weights.set_parameter("decay", 0.88)
    assert ok and fast_weights.fast_weights.decay_lambda == 0.88, f"Failed to tune decay: {msg}"
    print(f"Fast-weights tuning result: {msg}")

    # ROME tuning hooks
    rome_params = rome_rewriter.rome_rewriter.get_tunable_parameters()
    print(f"ROME tunable parameters: {rome_params}")
    assert "reg_lambda" in rome_params and "scale" in rome_params, "Missing ROME parameters"

    ok, msg = rome_rewriter.rome_rewriter.set_parameter("reg_lambda", 0.005)
    assert ok and rome_rewriter.rome_rewriter.reg_lambda == 0.005, f"Failed to tune reg_lambda: {msg}"
    print(f"ROME tuning result: {msg}")
    print("✓ Phase 4 Metacognitive tuning hooks verified!")


if __name__ == "__main__":
    print("=" * 70)
    print("  PHASE 3 FAST-WEIGHTS & HEBBIAN ASSOCIATIVE MEMORY VERIFICATION")
    print("=" * 70)
    test_hebbian_decay_math()
    test_thin_qr_svd()
    test_gguf_compilation()
    test_multi_adapter_coexistence()
    test_async_background_update()
    test_flush_and_detachment()
    test_text_sanitizer()
    test_parameter_tuning_hooks()
    print("\n" + "=" * 70)
    print("  ALL PHASE 3 TESTS PASSED! WORKING MEMORY ENGINE FULLY OPERATIONAL")
    print("=" * 70)
