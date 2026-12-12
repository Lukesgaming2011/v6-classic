# Measured learning in V6

V6 has two separate learning paths. Background daydreams are neither training data
nor optimizer updates and are never promoted as tested lessons automatically.

## Persistent experience

`scripts/evaluate_experience_learning.py` asks the configured model to distill one
general strategy from four worked training examples. Eight fresh validation cases
compare the same model with and without candidate retrieval, using identical tools,
seeds and output budgets. Promotion requires at least two paired wins, no paired
regressions, no request errors, and eight complete pairs. Twelve separate test
cases then measure transfer. Neither validation nor test answers are saved to memory.

The first run (`logs/experience-learning/live-20261031/report.json`) achieved:

| Split | Baseline | Candidate lesson | Paired wins / regressions |
|---|---:|---:|---:|
| Validation | 2/8 | 4/8 | 2 / 0 |
| Test | 3/12 | 6/12 | 3 / 0 |

The lesson was installed after validation, before test grading. It is retrieved by
the existing experience path on later V6 requests, including after restarting V6.
The model weights did not change. The live experiment used an explicitly labelled
candidate-context header in both splits; normal deployment uses the existing
verified-experience header. The substantive lesson is identical. Deployment-wide
quality has not been measured. All stack/string composition cases still failed;
the gains occurred in deduction cases. This is a small within-family experiment,
not a broad intelligence score, and it does not isolate knowledge transfer from
the effect of extra reasoning guidance.

To run a fresh experiment (new output folder and new random task instances):

```powershell
python scripts/evaluate_experience_learning.py --run --install
```

Without `--install`, it modifies only the experiment's private memory database.
Proposed records remain excluded from ordinary inference. The evaluation-only
`include_proposed=True` formatting flag does not alter that default.

## Real weight training

`scripts/setup_weight_training.ps1` creates `.venv-training` with separate versions
of Transformers, PEFT, bitsandbytes and tokenizers. It reuses the installed CUDA
PyTorch through system site packages. Run V6 with the original interpreter; the
training environment deliberately does not support every optional V6 voice tool.

`scripts/prepare_weight_training.py` pins the matching official
`google/gemma-4-12B-it` checkpoint revision, generates oracle-labelled JSONL splits,
removes cross-split prompt overlap, and hashes the data. Preparation alone downloads
only tokenizer/configuration files. The first preparation contains 60 train, 20
validation and 30 test cases. Unrelated evidence/uncertainty cases are held out of
training to measure collateral changes. Exact-prompt disjointness does not prove
semantic independence; these are fresh instances of known procedural task families.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup_weight_training.ps1
.\.venv-training\Scripts\python.exe scripts/prepare_weight_training.py
.\.venv-training\Scripts\python.exe scripts/train_weight_adapter.py --check-only
powershell -ExecutionPolicy Bypass -File scripts/run_weight_training.ps1
```

The runner resumes the approximately 22.28-GiB checkpoint transfer, verifies its
published SHA-256 before installing the final checkpoint filename, runs preflight,
then trains and evaluates a candidate. It writes persistent status and separate
stage logs under `logs/weight-training/<UTC timestamp>/`. The ranged fallback
retains resumable parts; assembling the final checkpoint temporarily needs another
22.28 GiB. Data, checkpoint and candidate adapters are local runtime artifacts.

`train_weight_adapter.py` performs real AdamW updates on NF4/LoRA attention adapters,
with assistant-only loss masks, gradient checkpointing, finite-loss/gradient checks,
and checks that adapter parameters actually changed. It measures baseline and
post-training exact-answer accuracy on identical held-out prompts, with separate
validation/test summaries. It never feeds held-out answers to the optimizer.
Training loss alone is not evidence of improved reasoning. The first 40-step run
is a small experiment and may produce regressions; inspect all retained outputs.

Training reports now retain strict accuracy and a separate `value_diagnostic`:
the latter tolerates only a complete JSON fence and an unambiguous single-field
scalar wrapper. It does not extract an answer from prose or replace strict
grading. Reanalysis of the completed first run found strict test accuracy 0/30
to 9/30, while this value diagnostic was 13/30 to 13/30, with one paired gain
and one regression. Validation value accuracy was 10/20 in both conditions.
The earlier exploratory diagnostic that extracted a fence from surrounding prose
counted an additional learned answer; the narrower deployed diagnostic does not.
These results support separating output-format learning from answer correctness.
No optimizer run or adapter activation was performed for this reanalysis.

`smoke_weight_training.py` passed three CUDA optimizer steps and saved an adapter
on a **tiny random** Gemma4Unified model. This tests integration only, not the real
12B model or task quality.

The output is a PEFT adapter in a new `adapters/weight-training-candidate-*` folder.
It remains inactive. It is not a GGUF adapter and cannot be loaded through V6's
existing GGUF-only loader directly. Compatible conversion and a separate evaluation
against the exact deployed quantized model are still required before activation.
The older self-training corpus collector remains separate; its external-trainer
hook is not falsely marked configured by this standalone training experiment.

Implementation references: [official matching checkpoint](https://huggingface.co/google/gemma-4-12B-it),
[PEFT quantized LoRA training](https://huggingface.co/docs/peft/developer_guides/quantization).
