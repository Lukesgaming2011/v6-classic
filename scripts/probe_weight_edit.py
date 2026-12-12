"""Isolated Gemma activation probe and optional gradient-free GGUF patch trial."""
import argparse
from contextlib import contextmanager
import ctypes as ct
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import re
import sys
import time
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.generalization_tasks import strict_grade

LAYER = 8
PROJECTION = f'blk.{LAYER}.ffn_down.weight'
GRAPH_NODE = f'ffn_out-{LAYER}'.encode()
CAPTURE_STEPS = 4
MATCHED_CAPTURE_START = 8
MATCHED_CAPTURE_STEPS = 12
CALIBRATION_SEEDS = (117, 433, 821)
HOLDOUT_SEEDS = (197, 613)
MATCHED_TEMPERATURE = 0.65
STRENGTH = 0.05
SYSTEM = 'Solve the problem. Put only the requested JSON value in your final answer.'


def fixtures(seed, pairs):
    rng = random.Random(seed)
    cases = []
    for index in range(pairs):
        numbers = rng.sample(range(3, 33), 8)
        a, b, c, d, e, f, g, h = numbers
        cases.append(dict(id=f'{seed}-{index}-short', kind='short',
                          prompt=f'What is {a} + {b}? Return a JSON number.',
                          expected=a+b))
        cases.append(dict(id=f'{seed}-{index}-long', kind='long',
                          prompt=f'An order has {a} items at {b} dollars each and {c} items at {d} dollars each. '
                                 f'Return {e} of the first items, capped at the number ordered. '
                                 f'Add {f} dollars shipping and subtract a {g} dollar credit if the '
                                 f'pre-shipping subtotal is greater than {h*20} dollars. '
                                 'Return the final amount as a JSON number.',
                          expected=(subtotal := (a-min(a,e))*b+c*d)+f-(g if subtotal>h*20 else 0)))
    rng.shuffle(cases)
    return cases


def matched_fixtures(seed, count, digits=3):
    rng = random.Random(seed)
    numbers = rng.sample(range(10**(digits-1), 10**digits), count * 2)
    return [dict(id=f'{seed}-{index}', kind='addition',
                 prompt=f'What is {a} + {b}? Return a JSON number.',
                 expected=a+b)
            for index, (a, b) in enumerate(zip(numbers[::2], numbers[1::2]))]


def activation_contrasts(rows, vectors):
    """Give each exact prompt with both outcomes one vote in the direction."""
    groups = {}
    for row in rows:
        vector = vectors.get((row['id'], row['seed']))
        if vector is None:
            continue
        correct_finish = row['correct'] and not row['capped']
        wrong_cutoff = row['capped'] and not row['correct']
        if correct_finish or wrong_cutoff:
            group = groups.setdefault(row['id'], {True: [], False: []})
            group[correct_finish].append(vector)
    return {key: np.mean(group[False], axis=0) - np.mean(group[True], axis=0)
            for key, group in groups.items() if group[False] and group[True]}


class ActivationProbe:
    """Read the real FFN down-projection output using llama.cpp's eval callback."""

    def __init__(self, api, width, skip=0, steps=CAPTURE_STEPS):
        ggml = ct.CDLL(str(Path(api._lib._name).with_name('ggml-base.dll')))
        ggml.ggml_get_name.argtypes = [ct.c_void_p]
        ggml.ggml_get_name.restype = ct.c_char_p
        ggml.ggml_nelements.argtypes = [ct.c_void_p]
        ggml.ggml_nelements.restype = ct.c_int64
        ggml.ggml_nbytes.argtypes = [ct.c_void_p]
        ggml.ggml_nbytes.restype = ct.c_size_t
        ggml.ggml_is_contiguous.argtypes = [ct.c_void_p]
        ggml.ggml_is_contiguous.restype = ct.c_bool
        ggml.ggml_backend_tensor_get.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_size_t, ct.c_size_t]
        ggml.ggml_backend_tensor_get.restype = None
        self.enabled = False
        self.samples = []
        self.error = None
        self.steps = steps
        self.seen = 0
        self.node = GRAPH_NODE

        @api.ggml_backend_sched_eval_callback
        def callback(tensor, ask, _):
            try:
                if not self.enabled or len(self.samples) >= self.steps:
                    return not ask
                if ask:
                    if ggml.ggml_get_name(tensor) != self.node:
                        return False
                    self.seen += 1
                    return self.seen > skip
                count = ggml.ggml_nelements(tensor)
                size = ggml.ggml_nbytes(tensor)
                if count < width or count % width or size != count*4 or not ggml.ggml_is_contiguous(tensor):
                    raise ValueError(f'Unexpected activation layout ({count} elements, {size} bytes).')
                sample = np.empty(width, dtype=np.float32)
                ggml.ggml_backend_tensor_get(tensor, sample.ctypes.data, size-sample.nbytes, sample.nbytes)
                if not np.isfinite(sample).all():
                    raise ValueError('Nonfinite activation.')
                self.samples.append(sample)
            except Exception as exc:
                self.error = str(exc)
                self.enabled = False
            return True

        self.callback = callback

    @contextmanager
    def collect(self, enabled):
        self.samples = []
        self.seen = 0
        self.enabled = enabled
        try:
            yield
        finally:
            self.enabled = False
        if self.error:
            raise RuntimeError(self.error)


def prompt_tokens(model, template, prompt, thinking):
    text = template.render(messages=[{'role': 'system', 'content': SYSTEM},
                                     {'role': 'user', 'content': prompt}],
                           bos_token=model.detokenize([model.token_bos()], special=True).decode('utf-8'),
                           add_generation_prompt=True, enable_thinking=thinking)
    return model.tokenize(text.encode(), add_bos=False, special=True)


def answer(model, template, probe, case, budget, thinking, capture=False, *, seed=42, temperature=0):
    start = time.monotonic()
    model.reset()
    tokens = prompt_tokens(model, template, case['prompt'], thinking)
    with probe.collect(capture):
        result = model.create_completion(tokens, max_tokens=budget, temperature=temperature, seed=seed,
                                         stop=['<turn|>', '<|turn>', '<eos>'])
    choice = result['choices'][0]
    completion = choice['text'].strip()
    # Score the final channel. An unfinished thought is never graded as an answer.
    response = completion.rsplit('<channel|>', 1)[-1].strip()
    if '<|channel>thought' in response:
        response = ''
    response = response.removeprefix('<|channel>final').strip()
    fence = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', response, re.S | re.I)
    graded = strict_grade(fence[1] if fence else response, case['expected'])
    capped = choice['finish_reason'] == 'length'
    row = dict(id=case['id'], kind=case['kind'], seed=seed, correct=graded['passed'], capped=capped,
               tokens=result['usage']['completion_tokens'], seconds=round(time.monotonic()-start, 3),
               captured=len(probe.samples), answer=response)
    activation = np.mean(probe.samples, axis=0) if capture and len(probe.samples) == probe.steps else None
    return row, activation


def export_patch(gguf, model_file, tensor, direction, output):
    from gguf.quants import dequantize

    weight = dequantize(tensor.data, tensor.tensor_type)
    if weight.ndim != 2 or weight.shape[0] != direction.size:
        raise ValueError(f'Cannot align {PROJECTION} {weight.shape} with the activation direction.')
    # llama.cpp applies scale 1 when alpha=rank=1. B@A is -alpha*u*(u^T W).
    a = (direction @ weight)[None, :].astype(np.float32)
    b = (-STRENGTH * direction[:, None]).astype(np.float32)
    write_weight_patch(gguf, model_file, {PROJECTION: (a, b)}, output)


def write_weight_patch(gguf, model_file, factors, output):
    ranks = {a.shape[0] for a, _ in factors.values()}
    if len(ranks) != 1:
        raise ValueError('Every tensor in a GGUF patch must use the same rank.')
    writer = gguf.GGUFWriter(output, 'gemma4')
    try:
        writer.add_type('adapter')
        writer.add_string('adapter.type', 'lora')
        writer.add_float32('adapter.lora.alpha', float(ranks.pop()))
        writer.add_name(model_file.stem + ' activation experiment')
        for name, (a, b) in factors.items():
            if (a.ndim != 2 or b.ndim != 2 or a.shape[0] != b.shape[1]
                    or not np.isfinite(a).all() or not np.isfinite(b).all() or not np.any(a) or not np.any(b)):
                raise ValueError(f'Invalid adapter factors for {name}.')
            writer.add_tensor(name + '.lora_a', a)
            writer.add_tensor(name + '.lora_b', b)
        writer.write_header_to_file()
        writer.write_kv_data_to_file()
        writer.write_tensors_to_file()
    finally:
        writer.close()


def summarize(rows):
    return dict(total=len(rows), correct=sum(row['correct'] for row in rows),
                cutoffs=sum(row['capped'] for row in rows),
                correct_and_finished=sum(row['correct'] and not row['capped'] for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=ROOT/'models/gemma-4-12b-it-Q4_K_M.gguf')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tokens', type=int, default=96, metavar='16–256')
    parser.add_argument('--gpu-layers', type=int, default=0)
    parser.add_argument('--calibration-pairs', type=int, default=4)
    parser.add_argument('--test-pairs', type=int, default=4)
    parser.add_argument('--thinking', action='store_true')
    parser.add_argument('--try-patch', action='store_true')
    parser.add_argument('--matched-prompts', action='store_true',
                        help='Compare finished and capped samples from exact same prompts at different seeds.')
    parser.add_argument('--matched-digits', type=int, choices=(2, 3), default=3)
    args = parser.parse_args()
    if min(args.calibration_pairs, args.test_pairs) < 2 or not 0 <= args.gpu_layers <= 48 or not 16 <= args.tokens <= 256:
        parser.error('Use at least two case pairs, 0–48 GPU layers, and 16–256 tokens.')
    if args.matched_prompts and 2*max(args.calibration_pairs, args.test_pairs) > 9*10**(args.matched_digits-1):
        parser.error('Too many prompts for distinct operands at the chosen digit count.')

    import gguf
    import llama_cpp
    from llama_cpp import _internals, llama_cpp as native
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    reader = gguf.GGUFReader(args.model)
    tensor = next(tensor for tensor in reader.tensors if tensor.name == PROJECTION)
    skip = MATCHED_CAPTURE_START if args.matched_prompts else 0
    steps = MATCHED_CAPTURE_STEPS if args.matched_prompts else CAPTURE_STEPS
    temperature = MATCHED_TEMPERATURE if args.matched_prompts else 0
    calibration_seeds = CALIBRATION_SEEDS if args.matched_prompts else (42,)
    holdout_seeds = HOLDOUT_SEEDS if args.matched_prompts else (42,)
    probe = ActivationProbe(native, int(tensor.shape[1]), skip=skip, steps=steps)
    context = _internals.LlamaContext

    def instrumented_context(*params, **options):
        options['params'].cb_eval = probe.callback
        return context(*params, **options)

    args.output.mkdir(parents=True, exist_ok=False)
    if args.matched_prompts:
        calibration = matched_fixtures(322121+args.matched_digits, args.calibration_pairs, args.matched_digits)
        holdout = matched_fixtures(642121+args.matched_digits, args.test_pairs, args.matched_digits)
    else:
        calibration = fixtures(221121, args.calibration_pairs)
        holdout = fixtures(941121, args.test_pairs)
    if {c['prompt'] for c in calibration} & {c['prompt'] for c in holdout}:
        raise ValueError('Calibration and holdout must be disjoint.')
    manifest = json.dumps({'calibration': calibration, 'holdout': holdout,
                           'calibration_seeds': calibration_seeds, 'holdout_seeds': holdout_seeds}, indent=2)
    (args.output/'fixtures.json').write_text(manifest, encoding='utf-8')
    report = dict(status='loading', model=str(args.model.resolve()), projection=PROJECTION, node=GRAPH_NODE.decode(),
                  runtime=llama_cpp.__version__, gpu_layers=args.gpu_layers, tokens=args.tokens,
                  thinking=args.thinking, strength=STRENGTH, artifact_active=False,
                  matched_prompts=args.matched_prompts, matched_digits=args.matched_digits if args.matched_prompts else None,
                  temperature=temperature, capture_skip=skip, capture_steps=steps,
                  script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  fixture_sha256=hashlib.sha256(manifest.encode()).hexdigest(),
                  calibration=[], baseline=[], edited=[], created=datetime.now(timezone.utc).isoformat())

    def save():
        temp = args.output/'report.tmp'
        temp.write_text(json.dumps(report, indent=2), encoding='utf-8')
        temp.replace(args.output/'report.json')

    model = None
    adapter = None
    save()
    try:
        with patch.object(_internals, 'LlamaContext', instrumented_context):
            model = llama_cpp.Llama(model_path=str(args.model), n_ctx=768, n_batch=256,
                                    n_gpu_layers=args.gpu_layers, n_threads=6, flash_attn=True, verbose=False)
        env = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
        template = env.from_string(model.metadata['tokenizer.chat_template'])
        finished, capped, calibration_vectors = [], [], {}
        for case in calibration:
            for seed in calibration_seeds:
                row, vector = answer(model, template, probe, case, args.tokens, args.thinking, capture=True,
                                     seed=seed, temperature=temperature)
                report['calibration'].append(row)
                if vector is not None:
                    calibration_vectors[(case['id'], seed)] = vector
                    if row['capped'] and not row['correct']:
                        capped.append(vector)
                    elif row['correct'] and not row['capped']:
                        finished.append(vector)
                save()
                print('calibration', row['id'], seed, row['correct'], row['capped'], row['tokens'], flush=True)
        report['calibration_summary'] = summarize(report['calibration'])
        report['cohorts'] = {'finished_correct': len(finished), 'capped_wrong': len(capped)}
        contrasts = activation_contrasts(report['calibration'], calibration_vectors) if args.matched_prompts else {}
        if args.matched_prompts:
            report['matched_calibration_prompts'] = sorted(contrasts)
        enough = len(contrasts) >= 2 if args.matched_prompts else min(len(finished), len(capped)) >= 2
        if not args.try_patch or not enough:
            report['status'] = 'probe_complete'
            requirement = ('requires at least two exact prompts with both outcomes' if args.matched_prompts
                           else 'requires at least two complete activation traces in each cohort')
            report['trial'] = requirement if args.try_patch else 'disabled'
            return
        direction = (np.mean(list(contrasts.values()), axis=0) if args.matched_prompts
                     else np.mean(capped, axis=0) - np.mean(finished, axis=0))
        norm = np.linalg.norm(direction)
        if not np.isfinite(norm) or norm <= 1e-8:
            raise ValueError('The measured direction is degenerate.')
        artifact = args.output/'candidate.gguf'
        export_patch(gguf, args.model, tensor, direction/norm, artifact)
        report['candidate'] = artifact.name
        report['status'] = 'paired_trial'
        save()
        adapter = native.llama_adapter_lora_init(model._model.model, str(artifact).encode())
        if not adapter:
            raise RuntimeError('llama.cpp rejected the candidate adapter.')
        def select_edited(edited):
            adapters = (native.llama_adapter_lora_p_ctypes * 1)(adapter) if edited else None
            scales = (ct.c_float * 1)(1.0) if edited else None
            if native.llama_set_adapters_lora(model._ctx.ctx, adapters, int(edited), scales) != 0:
                raise RuntimeError('Failed to change the isolated evaluation adapter.')

        diagnostic = prompt_tokens(model, template, calibration[0]['prompt'], args.thinking)
        logits = []
        for edited in (False, True, False):
            select_edited(edited)
            model.reset()
            model.eval(diagnostic)
            logits.append(np.ctypeslib.as_array(model._ctx.get_logits(), shape=(model.n_vocab(),)).copy())
        if not all(np.isfinite(values).all() for values in logits):
            raise RuntimeError('Nonfinite diagnostic logits.')
        rollback = float(np.max(np.abs(logits[0]-logits[2])))
        change = float(np.max(np.abs(logits[0]-logits[1])))
        report['logit_change'] = change
        report['rollback_difference'] = rollback
        if change <= max(1e-6, 2*rollback):
            raise RuntimeError('Could not distinguish the candidate from unpatched inference.')
        save()
        holdout_vectors = {}
        trials = [(case, seed) for case in holdout for seed in holdout_seeds]
        for index, (case, seed) in enumerate(trials):
            for arm in (('baseline', 'edited') if index % 2 == 0 else ('edited', 'baseline')):
                select_edited(arm == 'edited')
                row, vector = answer(model, template, probe, case, args.tokens, args.thinking,
                                     capture=args.matched_prompts and arm == 'baseline', seed=seed, temperature=temperature)
                if vector is not None:
                    holdout_vectors[(case['id'], seed)] = vector
                report[arm].append(row)
                save()
                print(arm, row['id'], seed, row['correct'], row['capped'], row['tokens'], flush=True)
        report['summaries'] = {arm: summarize(report[arm]) for arm in ('baseline', 'edited')}
        before = {(row['id'], row['seed']): row['correct'] for row in report['baseline']}
        report['wins'] = sum(row['correct'] and not before[(row['id'], row['seed'])] for row in report['edited'])
        report['regressions'] = sum(not row['correct'] and before[(row['id'], row['seed'])] for row in report['edited'])
        if args.matched_prompts:
            observed = activation_contrasts(report['baseline'], holdout_vectors)
            report['holdout_activation_separation'] = {
                key: float(vector @ (direction/norm)) for key, vector in observed.items()
            }
        report['status'] = 'trial_complete'
    except BaseException as exc:
        report.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        save()
        if adapter:
            native.llama_set_adapters_lora(model._ctx.ctx, None, 0, None)
            native.llama_adapter_lora_free(adapter)
        if model is not None:
            model.close()
        print('Report:', args.output/'report.json', flush=True)


if __name__ == '__main__':
    main()
