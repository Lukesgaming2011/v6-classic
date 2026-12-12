"""Compare old/new memory settings with the same model and 16K context.

Uses only servers it starts; refuses to run beside the existing V6 MTP listener.
--check-only validates the plan without loading a model or changing a server.
"""
import argparse
import base64
import copy
from io import BytesIO
import json
import pathlib
import socket
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.mtp_backend import ManagedServer, HttpTransport


def gpu_used_mib():
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return int(output.splitlines()[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def build_plan(config, port):
    performance = config.get("performance", {})
    hardware = dict(n_ctx=int(config["system"]["context_tokens"]), n_gpu_layers=-1,
                    n_batch=int(performance.get("n_batch", 2048)),
                    n_ubatch=int(performance.get("n_ubatch", 512)),
                    n_threads=6, flash_attn=True, swa_full=performance.get("swa_full", False))
    model = ROOT / "models" / config["system"]["model_filename"]
    if not model.is_file(): model = ROOT / config["system"]["model_filename"]
    clip = ROOT / "models" / config["system"]["clip_filename"]
    if not clip.is_file(): clip = ROOT / config["system"]["clip_filename"]
    optimized = dict(config["mtp_backend"], port=port)
    baseline = dict(optimized, cache_ram_mib=8192, ctx_checkpoints=32)
    return [("baseline", ManagedServer(ROOT, baseline, model, clip, hardware)),
            ("optimized", ManagedServer(ROOT, optimized, model, clip, hardware))]


def sample(process):
    memory = process.memory_info()
    return {"rss_mib": memory.rss / 1024**2,
            "private_mib": getattr(memory, "private", memory.rss) / 1024**2,
            "gpu_total_used_mib": gpu_used_mib()}


def run_profile(server):
    import psutil
    stop = threading.Event()
    snapshots = []
    gpu_before = gpu_used_mib()
    started = time.perf_counter()
    thread = None
    try:
        server.start()
        process = psutil.Process(server.process.pid)
        report = {"startup_seconds": time.perf_counter() - started,
                  "idle": sample(process), "gpu_before_mib": gpu_before, "cases": []}

        def monitor():
            while not stop.is_set():
                try: snapshots.append(sample(process))
                except (psutil.Error, OSError): break
                stop.wait(0.5)

        thread = threading.Thread(target=monitor, daemon=True)
        thread.start()
        transport = HttpTransport(server.url, timeout=180)
        filler = " quiet" * 11500
        cases = [
            ("arithmetic", "What is 37 times 19? Answer only the integer.", "703"),
            ("reasoning", "All daxes are wugs. No wugs are red. Can a dax be red? Answer only yes or no.", "no"),
            ("recall", "What is the capital of Japan? Answer only the city name.", "Tokyo"),
            ("long_context", "The secret reference code is 4172.\n" + filler +
             "\nWhat was the secret reference code at the beginning? Answer only the code.", "4172")]

        def measure(name, messages, expected):
            began = time.perf_counter()
            text = []
            first_text = None
            timings = {}
            usage = {}
            for chunk in transport.stream({
                    "messages": messages, "temperature": 0, "seed": 42, "max_tokens": 64,
                    "stream": True, "stream_options": {"include_usage": True}}):
                choices = chunk.get("choices", [])
                content = choices[0].get("delta", {}).get("content") if choices else None
                if content:
                    if first_text is None:
                        first_text = time.perf_counter() - began
                    text.append(content)
                timings.update(chunk.get("timings") or {})
                usage.update(chunk.get("usage") or {})
            output = "".join(text)
            report["cases"].append({"id": name, "prompt_tokens": usage.get("prompt_tokens"),
                "evaluated_prompt_tokens": timings.get("prompt_n"),
                "output": output, "expected": expected, "correct": output.strip().casefold() == expected.casefold(),
                "first_text_seconds": first_text, "seconds": time.perf_counter() - began, "timings": timings})
            return output

        for name, prompt, expected in cases:
            measure(name, [{"role": "user", "content": prompt}], expected)
        if (report["cases"][-1]["prompt_tokens"] or 0) < 8192:
            raise ValueError("Long-context fixture did not exceed 8K tokens.")
        long_chat = [{"role": "user", "content": cases[-1][1]},
                     {"role": "assistant", "content": report["cases"][-1]["output"]}]
        follow_up = {"role": "user", "content": "Repeat the reference code. Answer only the code."}
        measure("long_follow_up", [*long_chat, follow_up], "4172")
        measure("switch_chat", [{"role": "user", "content": "This chat's reference code is 6218. Repeat only that code."}], "6218")
        measure("return_to_long_chat", [*long_chat, follow_up], "4172")
        from PIL import Image
        png = BytesIO()
        Image.new("RGB", (384, 384), "blue").save(png, format="PNG")
        image_url = "data:image/png;base64," + base64.b64encode(png.getvalue()).decode("ascii")
        measure("image", [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": "Which color is the image: red, green, or blue? Reply with only one of those words."}
        ]}], "blue")
        snapshots.append(sample(process))
        report["peak"] = {key: max(s[key] for s in snapshots if s[key] is not None)
                          if any(s[key] is not None for s in snapshots) else None
                          for key in ("rss_mib", "private_mib", "gpu_total_used_mib")}
        report["peak_scope"] = "Post-startup workload samples; GPU usage is device-wide, not per-process."
        return report
    finally:
        stop.set()
        if thread is not None: thread.join(4)
        server.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--port", type=int, default=18187)
    parser.add_argument("--output", type=pathlib.Path, default=ROOT / "logs/memory_benchmark.json")
    args = parser.parse_args()
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
    plan = build_plan(config, args.port)
    report = {"context_tokens": config["system"]["context_tokens"], "profiles": {},
              "behavior_verified": False, "check_only": args.check_only}
    for name, server in plan:
        command = server.command()
        help_result = subprocess.run([command[0], "--help"], capture_output=True, text=True, timeout=15)
        if help_result.returncode:
            raise RuntimeError("MTP runtime help failed")
        for flag in ("--cache-ram", "--ctx-checkpoints"):
            if flag not in help_result.stdout + help_result.stderr:
                raise RuntimeError(f"Installed runtime lacks {flag}")
        if not pathlib.Path(server.model_path).is_file(): raise FileNotFoundError(server.model_path)
        report["profiles"][name] = {"command": command, "hardware": copy.deepcopy(server.hardware)}
    active = listening(int(config["mtp_backend"].get("port", 18087))) or listening(args.port)
    report["existing_server_active"] = active
    if not args.check_only:
        if active:
            raise RuntimeError("V6 is running. Close V6 before benchmarking; no existing process was stopped.")
        import psutil
        if any((p.info["name"] or "").casefold() in ("llama-server.exe", "llama-server")
               for p in psutil.process_iter(["name"])):
            raise RuntimeError("An existing llama-server process is active. No process was stopped.")
        for name, server in plan:
            report["profiles"][name].update(run_profile(server))
        before = report["profiles"]["baseline"]["cases"]
        after = report["profiles"]["optimized"]["cases"]
        report["regressions"] = [b["id"] for b, a in zip(before, after) if b["correct"] and not a["correct"]]
        report["behavior_verified"] = not report["regressions"] and all(c["correct"] for c in after)
        report["behavior_scope"] = "Eight deterministic text and image smoke cases."
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report: {args.output}; live comparison {'skipped' if args.check_only else 'completed'}")


if __name__ == "__main__":
    main()
