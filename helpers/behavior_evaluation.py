"""Paired exact-match evaluation of adapter behavior on independent fixtures."""
import hashlib
import json


def normalize(text):
    return " ".join(text.strip().split()).casefold()


def validate_suite(cases, corpus):
    if not cases or not corpus:
        raise ValueError("A held-out suite and training corpus are required")
    ids = set()
    training_text = [normalize(s.get("instruction", "") + " " + s.get("verified_code", ""))
                     for s in corpus]
    for case in cases:
        if (not isinstance(case, dict) or not case.get("id") or
                case.get("group") not in ("recall", "reasoning", "locality") or
                not isinstance(case.get("prompt"), str) or not case["prompt"].strip() or
                not isinstance(case.get("expected"), str) or not case["expected"].strip()):
            raise ValueError("Each case requires id, group, prompt, and expected text")
        if case["id"] in ids:
            raise ValueError("Duplicate evaluation case id")
        ids.add(case["id"])
        if any(normalize(case["prompt"]) in text for text in training_text):
            raise ValueError(f"Evaluation prompt overlaps training corpus: {case['id']}")
    if {c["group"] for c in cases} != {"recall", "reasoning", "locality"}:
        raise ValueError("Include recall, reasoning, and locality cases")


def collect_outputs(cases, generate):
    return {case["id"]: generate(case["prompt"]) for case in cases}


def compare_outputs(cases, baseline, adapted):
    rows = []
    groups = {}
    for case in cases:
        before, after = baseline[case["id"]], adapted[case["id"]]
        before_ok = normalize(before) == normalize(case["expected"])
        after_ok = normalize(after) == normalize(case["expected"])
        rows.append({**case, "baseline": before, "adapted": after,
                     "baseline_correct": before_ok, "adapted_correct": after_ok})
        group = groups.setdefault(case["group"], {"count": 0, "baseline_correct": 0,
                                                  "adapted_correct": 0, "regressions": 0})
        group["count"] += 1
        group["baseline_correct"] += int(before_ok)
        group["adapted_correct"] += int(after_ok)
        group["regressions"] += int(before_ok and not after_ok)
    for group in groups.values():
        group["accuracy_delta"] = (group["adapted_correct"] - group["baseline_correct"]) / group["count"]
    suite_digest = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    return {"metric": "normalized exact match", "suite_sha256": suite_digest,
            "groups": groups, "cases": rows,
            "scope": "Observed behavior on these fixtures only; no general learning claim."}
