"""Memory controls must not silently change model, context, precision, or MTP."""
import ast
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(relative, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mtp = load("helpers/mtp_backend.py", "memory_mtp")
hardware = load("helpers/hardware_autodetect.py", "memory_hardware")


class MemorySettingsTests(unittest.TestCase):
    def server(self, root, settings=None, **overrides):
        hw = dict(n_ctx=16384, n_gpu_layers=-1, n_batch=2048, n_ubatch=512,
                  n_threads=6, flash_attn=True, swa_full=False)
        hw.update(overrides)
        (root / "runtime/mtp").mkdir(parents=True, exist_ok=True)
        (root / "models").mkdir(exist_ok=True)
        (root / "runtime/mtp/llama-server.exe").touch()
        (root / "models/mtp-gemma-4-12B-it-BF16.gguf").touch()
        return mtp.ManagedServer(root, settings or {}, root / "base.gguf", "missing.gguf", hw)

    def test_command_keeps_context_precision_and_drafter(self):
        with tempfile.TemporaryDirectory() as directory:
            server = self.server(Path(directory))
            args = server.command()
            def value(flag): return args[args.index(flag) + 1]
            self.assertEqual(value("-c"), "16384")
            self.assertEqual(value("-m"), str(Path(directory) / "base.gguf"))
            self.assertEqual(value("-ctk"), "f16")
            self.assertEqual(value("-ctv"), "f16")
            self.assertEqual(value("-ub"), "512")
            self.assertEqual(value("--cache-ram"), "8192")
            self.assertEqual(value("--ctx-checkpoints"), "32")
            self.assertEqual(value("--spec-type"), "draft-mtp")
            self.assertEqual(value("--spec-draft-n-max"), "3")
            self.assertIn("--no-context-shift", args)
            self.assertNotIn("--swa-full", args)

    def test_explicit_cache_and_swa_overrides_are_honored(self):
        with tempfile.TemporaryDirectory() as directory:
            server = self.server(Path(directory), {"cache_ram_mib": 1024, "ctx_checkpoints": 4}, swa_full=True,
                                 n_ubatch=256)
            args = server.command()
            self.assertEqual(args[args.index("--cache-ram") + 1], "1024")
            self.assertEqual(args[args.index("--ctx-checkpoints") + 1], "4")
            self.assertEqual(args[args.index("-ub") + 1], "256")
            self.assertIn("--swa-full", args)

    def test_invalid_limits_and_batches_fail_before_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            for settings in ({"cache_ram_mib": -2}, {"ctx_checkpoints": -1}):
                with self.assertRaises(ValueError):
                    self.server(Path(directory), settings).command()
            with self.assertRaises(ValueError):
                self.server(Path(directory), n_ubatch=4096).command()

    def test_hardware_config_retains_explicit_context_and_ubatch(self):
        config = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
        # Synthetic GPU detection; exercise production config loading without CUDA.
        gpu = dict(gpu_detected=True, name="RTX 5060 Ti", total_vram_mb=16311, vendor="NVIDIA")
        models = {"12B": str(ROOT / "models/gemma-4-12b-it-Q4_K_M.gguf"),
                  "26B": None, "Mini": None, "mmproj": None, "all_models": []}
        with patch.object(hardware, "get_gpu_hardware_info", return_value=gpu), \
                patch.object(hardware, "scan_available_models", return_value=models):
            settings = hardware.auto_configure_model_and_hardware(script_dir=str(ROOT))
        self.assertEqual(settings["n_ctx"], config["system"]["context_tokens"])
        self.assertEqual(settings["n_ubatch"], 512)
        self.assertIsNone(settings["type_k"])
        self.assertIsNone(settings["type_v"])

    def test_main_and_api_forward_same_swa_configuration(self):
        for path in (ROOT / "Gemma 4 multimodel.py", ROOT / "scripts/api_server.py"):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            factory = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and
                           isinstance(n.func, ast.Name) and n.func.id == "create_backend")
            hw = factory.args[4]
            self.assertTrue(any(k.arg == "swa_full" for k in hw.keywords))


if __name__ == "__main__":
    unittest.main()
