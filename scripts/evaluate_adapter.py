"""Evaluate an adapter against the same model without it, then detach it."""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.behavior_evaluation import validate_suite, collect_outputs, compare_outputs


def read_jsonl(path):
    return [json.loads(line) for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]


def file_digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--suite", required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-tokens", type=int, default=128)
    parser.add_argument("--gpu-layers", type=int, default=0)
    args = parser.parse_args()
    cases, corpus = read_jsonl(args.suite), read_jsonl(args.corpus)
    validate_suite(cases, corpus)
    from llama_cpp import Llama
    from helpers.lora_manager import DynamicLoRAManager
    llm = Llama(model_path=args.model, n_ctx=4096, n_gpu_layers=args.gpu_layers, verbose=False)
    manager = DynamicLoRAManager(llm)

    def generate(prompt):
        llm.reset()  # Exclude KV state from preceding prompts/adapters.
        result = llm.create_chat_completion(
            messages=[{"role": "system", "content": "Answer concisely with only the answer."},
                      {"role": "user", "content": prompt}],
            seed=args.seed, temperature=0.0, max_tokens=args.max_tokens)
        return result["choices"][0]["message"]["content"]

    try:
        baseline = collect_outputs(cases, generate)
        ok, message = manager.load_adapter("evaluation", args.adapter, scale=1.0)
        if not ok:
            raise RuntimeError(message)
        adapted = collect_outputs(cases, generate)
        report = compare_outputs(cases, baseline, adapted)
        report.update({"model": str(pathlib.Path(args.model).resolve()),
                       "adapter": str(pathlib.Path(args.adapter).resolve()),
                       "model_sha256": file_digest(args.model),
                       "adapter_sha256": file_digest(args.adapter),
                       "corpus_sha256": file_digest(args.corpus),
                       "seed": args.seed, "temperature": 0.0, "scale": 1.0,
                       "context_tokens": 4096, "gpu_layers": args.gpu_layers,
                       "max_tokens": args.max_tokens})
        pathlib.Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report["groups"], indent=2))
    finally:
        manager.unload_all()
        llm.close()


if __name__ == "__main__":
    main()
