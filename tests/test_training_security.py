"""No model loads or host-tool imports; real small GGUF exports and HTTP requests."""
import ast
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
from helpers import lora_manager
from helpers.self_training_coder import CodeSandbox, SelfTrainingEngine, IdleSelfTrainer
from helpers.execution_policy import ExecutionDisabledError
from helpers.eval_sandbox import SandboxEvaluator
from helpers.api_security import authorized, server_settings
from helpers.behavior_evaluation import validate_suite, compare_outputs


class TrainingSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tensor = "blk.6.attn_q.weight"
        self.weights = {self.tensor + ".lora_a": np.array([[1, 2]], dtype=np.float32),
                        self.tensor + ".lora_b": np.array([[3], [4], [5]], dtype=np.float32)}
        self.shape_patch = patch.dict(lora_manager._CACHED_TENSOR_SHAPES,
                                     {self.tensor: (2, 3)}, clear=True)
        self.shape_patch.start()
        self.addCleanup(self.shape_patch.stop)

    def export(self, weights, rank=1):
        return lora_manager.DynamicLoRAManager.create_micro_lora(
            str(self.root / "adapter.gguf"), rank=rank, alpha=1,
            layers=[6], target_projections=["attn_q"], init_weights=weights,
            require_nonzero_update=True)

    def engine(self, trainer=None):
        engine = SelfTrainingEngine(llm_instance=Mock(), trainer=trainer, data_dir=str(self.root))
        engine.lora_mgr = lora_manager.DynamicLoRAManager(adapters_dir=str(self.root))
        engine.lora_mgr.load_adapter = Mock()
        sample = {"instruction": "Write a greeting", "verified_code": "print('hello')",
                  "ast_validated": True}
        Path(engine.corpus_path).write_text(json.dumps(sample) + "\n", encoding="utf-8")
        return engine, sample

    def test_no_trainer_preserves_adapter_and_does_not_claim_success(self):
        engine, _ = self.engine()
        adapter = self.root / "self_coder_lora.gguf"
        adapter.write_bytes(b"previous")
        ok, message = engine.synthesize_lora_from_corpus()
        self.assertFalse(ok)
        self.assertIn("Training unavailable", message)
        self.assertEqual(adapter.read_bytes(), b"previous")
        engine.lora_mgr.load_adapter.assert_not_called()

    def test_corpus_reaches_trainer_and_export_never_auto_activates(self):
        trainer = Mock(return_value=self.weights)
        engine, sample = self.engine(trainer)
        ok, message = engine.synthesize_lora_from_corpus(rank=1, alpha=1)
        self.assertTrue(ok, message)
        trainer.assert_called_once_with([sample], rank=1, alpha=1)
        engine.lora_mgr.load_adapter.assert_not_called()
        reader = lora_manager.gguf.GGUFReader(str(self.root / "self_coder_lora.gguf"))
        actual = {tensor.name: tensor.data.copy() for tensor in reader.tensors}
        for name, expected in self.weights.items():
            np.testing.assert_array_equal(actual[name], expected)
        del reader

    def test_empty_and_malformed_corpus_never_reach_trainer(self):
        for content in ("", "not json", "{}\n"):
            trainer = Mock()
            engine, _ = self.engine(trainer)
            Path(engine.corpus_path).write_text(content, encoding="utf-8")
            self.assertFalse(engine.synthesize_lora_from_corpus()[0])
            trainer.assert_not_called()

    def test_invalid_training_parameters_never_reach_trainer(self):
        trainer = Mock()
        engine, _ = self.engine(trainer)
        for rank, alpha in ((0, 1), (True, 1), (1, float("nan")), (1, float("inf"))):
            self.assertFalse(engine.synthesize_lora_from_corpus(rank=rank, alpha=alpha)[0])
        trainer.assert_not_called()

    def test_disabled_training_cycle_does_not_generate_or_mutate_stats(self):
        engine, _ = self.engine()
        before = engine.stats.copy()
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ExecutionDisabledError):
                engine.run_training_cycle(Mock(), verbose=False)
        self.assertEqual(before, engine.stats)
        engine._llm.assert_not_called()

    def test_experimental_fact_export_is_disabled_by_default(self):
        tree = ast.parse((ROOT / "helpers/rome_rewriter.py").read_text(encoding="utf-8-sig"))
        method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and
                      n.name == "compile_memory_patch")
        namespace = dict(os=os, time=__import__("time"))
        exec(compile(ast.Module(body=[method], type_ignores=[]), "<fact export>", "exec"), namespace)
        with patch.dict(os.environ, {}, clear=True):
            ok, message, stats = namespace["compile_memory_patch"](Mock())
        self.assertFalse(ok)
        self.assertIn("disabled", message)
        self.assertEqual(stats, {})

    def test_reject_invalid_weights_before_overwriting_adapter(self):
        target = self.root / "adapter.gguf"
        invalid = [None, {}, {next(iter(self.weights)): self.weights[next(iter(self.weights))]},
                   {k: np.zeros_like(v) for k, v in self.weights.items()},
                   {k: np.full_like(v, np.nan) for k, v in self.weights.items()},
                   {k: np.ones((2, 2), dtype=np.float32) for k in self.weights}]
        for weights in invalid:
            target.write_bytes(b"previous")
            with self.assertRaises(ValueError):
                self.export(weights)
            self.assertEqual(target.read_bytes(), b"previous")

    def test_nonzero_factors_with_cancelled_product_are_rejected(self):
        weights = {self.tensor + ".lora_a": np.array([[1, 2], [1, 2]], dtype=np.float32),
                   self.tensor + ".lora_b": np.array([[1, -1]] * 3, dtype=np.float32)}
        with self.assertRaisesRegex(ValueError, "zero effective update"):
            self.export(weights, rank=2)

    def test_writer_failure_preserves_previous_file_and_cleans_temp(self):
        target = self.root / "adapter.gguf"
        target.write_bytes(b"previous")
        with patch.object(lora_manager.gguf.GGUFWriter, "write_tensors_to_file",
                          side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                self.export(self.weights)
        self.assertEqual(target.read_bytes(), b"previous")
        self.assertEqual(list(self.root.iterdir()), [target])

    def test_generated_execution_defaults_to_disabled(self):
        with patch.dict(os.environ, {}, clear=True), patch("subprocess.run") as run:
            result = CodeSandbox.execute_code("assert True")
            self.assertFalse(result.passed)
            self.assertEqual(result.error_type, "ExecutionDisabledError")
            evaluator = SandboxEvaluator(str(self.root))
            score = evaluator.evaluate_code('def f(x: int):\n    """doc"""\n    return x\nassert f(1) == 1')
            self.assertFalse(score.passed)
            self.assertNotEqual(score.runtime_exit_code, 0)
            run.assert_not_called()
        self.assertFalse(IdleSelfTrainer().is_enabled)

    def test_explicit_opt_in_executes_and_detects_failing_assertions(self):
        with patch.dict(os.environ, {"V6_ALLOW_HOST_CODE_EXECUTION": "1"}):
            self.assertTrue(CodeSandbox.execute_code("assert 2 + 2 == 4").passed)
            self.assertFalse(CodeSandbox.execute_code("assert False").passed)
            self.assertTrue(SandboxEvaluator(str(self.root)).evaluate_code(
                'def f(x: int):\n    """doc"""\n    return x\nassert f(1) == 1').passed)

    def test_api_requires_secret_and_defaults_to_loopback(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                server_settings()
        with patch.dict(os.environ, {"V6_API_TOKEN": "x" * 32}, clear=True):
            self.assertEqual(server_settings(), ("127.0.0.1", "x" * 32))
        for header in (None, "", "Bearer wrong", "Basic " + "x" * 32):
            self.assertFalse(authorized(header, "x" * 32))
        self.assertFalse(authorized("Bearer ", ""))
        self.assertTrue(authorized("Bearer " + "x" * 32, "x" * 32))

    def test_http_auth_blocks_all_routes_before_inference(self):
        # Load the production handler without importing model/tools/daemons.
        tree = ast.parse((ROOT / "scripts/api_server.py").read_text(encoding="utf-8-sig"))
        classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and
                   n.name in ("ThreadedHTTPServer", "OpenAIHandler")]
        namespace = dict(HTTPServer=HTTPServer, BaseHTTPRequestHandler=BaseHTTPRequestHandler,
                         ThreadingMixIn=ThreadingMixIn, authorized=authorized, json=json, os=os)
        exec(compile(ast.Module(body=classes, type_ignores=[]), "<API classes>", "exec"), namespace)
        server = namespace["ThreadedHTTPServer"](("127.0.0.1", 0), namespace["OpenAIHandler"])
        server.api_token = "x" * 32
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for method, path in (("GET", "/health"), ("GET", "/v1/models"),
                                 ("GET", "/3ds"), ("POST", "/v1/chat/completions"),
                                 ("POST", "/3ds/chat")):
                for header in (None, "Bearer wrong"):
                    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
                    try:
                        connection.request(method, path, headers={} if header is None else {"Authorization": header})
                        response = connection.getresponse()
                        self.assertEqual(response.status, 401)
                        response.read()
                    finally:
                        connection.close()
            namespace.update(get_local_ip=lambda: "127.0.0.1", time=__import__("time"))
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                connection.request("GET", "/v1/models", headers={"Authorization": "Bearer " + server.api_token})
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read())["object"], "list")
            finally:
                connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

    def test_paired_behavior_scores_expose_improvement_and_regression(self):
        cases = [{"id": "r", "group": "recall", "prompt": "Capital of France?", "expected": "Paris"},
                 {"id": "q", "group": "reasoning", "prompt": "2 + 2?", "expected": "4"},
                 {"id": "l", "group": "locality", "prompt": "Capital of Italy?", "expected": "Rome"}]
        validate_suite(cases, [{"instruction": "Write a greeting", "verified_code": "print('hello')"}])
        with self.assertRaisesRegex(ValueError, "overlaps"):
            validate_suite(cases, [{"instruction": "Capital of France?"}])
        report = compare_outputs(cases, {"r": "London", "q": "4", "l": "Rome"},
                                 {"r": " PARIS ", "q": "4", "l": "Paris"})
        self.assertEqual(report["groups"]["recall"]["accuracy_delta"], 1)
        self.assertEqual(report["groups"]["locality"]["regressions"], 1)
        self.assertEqual(report["groups"]["reasoning"]["accuracy_delta"], 0)


if __name__ == "__main__":
    unittest.main()
