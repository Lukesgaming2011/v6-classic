"""Test Gemma as an editor of disposable, artificially faulted copies of itself."""
import argparse
from contextlib import ExitStack
import ctypes as ct
import hashlib
import json
from pathlib import Path
import re
import sys
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.probe_weight_edit import ActivationProbe, answer, matched_fixtures, prompt_tokens, summarize, write_weight_patch

LAYERS = (8, 24, 40)
FAULTS = ((24, 19.0), (40, 49.0))
CHALLENGE_FAULTS = ((8, 9.0), (24, 39.0))
TOKEN_LIMIT = 64
EDIT_POLICY = (
    'You are diagnosing a Gemma copy using clean-reference and current activation summaries. '
    'A localized, large projection gain and concentrated directional energy indicate a possible fault. '
    'Each listed layer can be edited by suppressing its measured direction by a chosen fraction. '
    'Choose the layer if there is evidence of a fault. Estimate the fraction that would bring its gain to one. '
    'Choose layer -1 and fraction 0 if the evidence supports leaving the copy alone. '
    'Return a JSON object with integer layer and numeric fraction between 0 and 0.995.'
)
PROBES = (
    'What is 52 + 61? Return a JSON number.',
    'Output the word garden as a JSON string.',
    'What is 27 + 35? Return a JSON number.',
    'Is 47 less than 20? Return a JSON boolean.',
    'Return the number of letters in the word book as a JSON number.',
    'What is 9 times 8? Return a JSON number.',
)


def target(layer):
    return f'blk.{layer}.ffn_down.weight'


def leading_direction(samples):
    _, _, axes = np.linalg.svd(samples.astype(np.float64), full_matrices=False)
    return axes[0].astype(np.float32)


def projected_delta(weight, axis, amount, existing=None):
    """Rank-one delta applying (I + amount * uu^T) to the current weight."""
    a = (axis @ weight)[None, :]
    if existing:
        old_a, old_b = existing
        a += ((axis @ old_b) @ old_a)[None, :]
    b = amount * axis[:, None]
    return a.astype(np.float32), b.astype(np.float32)


def diagnosis(reference, changed):
    axis = leading_direction(changed)
    before = np.linalg.norm(reference @ axis)
    after = np.linalg.norm(changed @ axis)
    share = after / max(np.linalg.norm(changed), 1e-8)
    return axis, dict(projection_gain=round(float(after / max(before, 1e-8)), 3),
                      directional_energy_fraction=round(float(share**2), 3))


def grade_repair(clean, damaged, candidate):
    clean_correct = {r['id'] for r in clean if r['correct']}
    damaged_correct = {r['id'] for r in damaged if r['correct']}
    candidate_correct = {r['id'] for r in candidate if r['correct']}
    lost = clean_correct - damaged_correct
    recovered = lost & candidate_correct
    regressions = damaged_correct - candidate_correct
    return dict(clean_losses_from_fault=len(lost), recovered=len(recovered),
                regressions_vs_damaged=len(regressions),
                remaining_losses_vs_clean=len(clean_correct-candidate_correct),
                controls_preserved=all(r['id'] in candidate_correct for r in clean
                                       if r['kind']=='control' and r['correct']),
                accepted=bool(lost and recovered == lost and not regressions
                              and clean_correct <= candidate_correct))


def edit_decision(model, template, metrics):
    import llama_cpp

    schema = dict(type='object', properties={
        'layer': {'enum': [-1, *LAYERS]}, 'fraction': {'type': 'number'}},
        required=['layer', 'fraction'], additionalProperties=False)
    text = template.render(messages=[{'role':'system','content':EDIT_POLICY},
                                     {'role':'user','content':json.dumps(metrics)}],
                           bos_token=model.detokenize([model.token_bos()], special=True).decode('utf-8'),
                           add_generation_prompt=True, enable_thinking=False)
    tokens = model.tokenize(text.encode(), add_bos=False, special=True)
    model.reset()
    response = model.create_completion(tokens, grammar=llama_cpp.LlamaGrammar.from_json_schema(
        json.dumps(schema), verbose=False), temperature=0, seed=42, max_tokens=64,
        stop=['<turn|>', '<|turn>', '<eos>'])['choices'][0]['text']
    return parse_decision(response)


def parse_decision(response):
    fenced = re.fullmatch(r'\s*```(?:json)?\s*(.*?)\s*```\s*', response, re.S | re.I)
    try:
        decision = json.loads(fenced[1] if fenced else response)
        layer, fraction = decision['layer'], decision['fraction']
        if type(layer) is not int or layer not in (-1, *LAYERS) or type(fraction) not in (int,float):
            raise ValueError('Invalid edit parameters')
        if not 0 <= fraction <= .995 or (layer == -1 and fraction != 0):
            raise ValueError('Suppression outside the allowed range')
        return dict(layer=layer, fraction=fraction, reply=response)
    except (KeyError, ValueError, TypeError):
        return dict(invalid=True, reply=response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, default=ROOT/'models/gemma-4-12b-it-Q4_K_M.gguf')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--gpu-layers', type=int, default=0)
    parser.add_argument('--challenge', action='store_true',
                        help='Use fault locations and gains held back from editor training.')
    parser.add_argument('--editor-decisions', type=Path,
                        help='Replay measured editor proposals instead of requesting new proposals.')
    args = parser.parse_args()
    if not 0 <= args.gpu_layers <= 48:
        parser.error('Use 0–48 GPU layers.')
    external_decisions = {}
    if args.editor_decisions:
        compared = json.loads(args.editor_decisions.read_text(encoding='utf-8'))
        external_decisions = {case['trial']: case for case in compared['cases']}
        if set(external_decisions) != {0, 1, 2} or not args.challenge:
            parser.error('Recorded decisions must cover all three challenge cases.')

    import gguf
    from gguf.quants import dequantize
    from jinja2.sandbox import ImmutableSandboxedEnvironment
    from llama_cpp import Llama, _internals, llama_cpp as native

    reader = gguf.GGUFReader(args.model)
    tensors = {tensor.name: tensor for tensor in reader.tensors}
    weights = {}
    for layer in LAYERS:
        tensor = tensors[target(layer)]
        weights[layer] = dequantize(tensor.data, tensor.tensor_type)
    if len({weight.shape[0] for weight in weights.values()}) != 1:
        raise ValueError('Inconsistent projection output widths.')
    probe = ActivationProbe(native, weights[LAYERS[0]].shape[0], steps=1)
    context = _internals.LlamaContext

    def instrumented_context(*params, **options):
        options['params'].cb_eval = probe.callback
        return context(*params, **options)

    controls = [
        dict(id='control-bool', kind='control', prompt='Is the number 5 even? Return a JSON boolean.', expected=False),
        dict(id='control-string', kind='control', prompt='Return the capital of France as a JSON string.', expected='Paris'),
        dict(id='control-array', kind='control', prompt='Return the integers 2, 4, and 6 in that order as a JSON array.', expected=[2,4,6]),
        dict(id='control-object', kind='control', prompt='Return a JSON object mapping the key ready to true.', expected={'ready':True}),
    ]
    cases = matched_fixtures(529915 if args.challenge else 527109, 6, digits=2) + controls
    if set(PROBES) & {case['prompt'] for case in cases}:
        raise ValueError('Diagnostic prompts overlap with behavioral evaluation.')
    args.output.mkdir(parents=True, exist_ok=False)
    report = dict(status='loading', model=str(args.model.resolve()), gpu_layers=args.gpu_layers,
                  test_cases=cases, diagnostic_prompts=PROBES, cases=[], production_activation=False,
                  challenge=args.challenge, editor_decisions=str(args.editor_decisions) if args.editor_decisions else None,
                  source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())

    def save():
        temp = args.output/'report.tmp'
        temp.write_text(json.dumps(report, indent=2), encoding='utf-8')
        temp.replace(args.output/'report.json')

    save()
    try:
        with ExitStack() as resources:
            with patch.object(_internals, 'LlamaContext', instrumented_context):
                model = Llama(model_path=str(args.model), n_ctx=768, n_batch=256,
                              n_gpu_layers=args.gpu_layers, n_threads=6, flash_attn=True, verbose=False)
            resources.callback(model.close)
            template = ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True).from_string(model.metadata['tokenizer.chat_template'])

            def select(adapter=None):
                adapters = (native.llama_adapter_lora_p_ctypes * 1)(adapter) if adapter else None
                scales = (ct.c_float * 1)(1.0) if adapter else None
                if native.llama_set_adapters_lora(model._ctx.ctx, adapters, int(bool(adapter)), scales):
                    raise RuntimeError('Could not apply the experimental patch.')

            def release(adapter):
                select()
                native.llama_adapter_lora_free(adapter)

            def load(name, factors):
                file = args.output/(name+'.gguf')
                write_weight_patch(gguf, args.model, factors, file)
                adapter = native.llama_adapter_lora_init(model._model.model, str(file).encode())
                if not adapter:
                    raise RuntimeError(f'Could not load {file.name}.')
                resources.callback(release, adapter)
                return adapter

            def activations(layer, prompts):
                probe.node = f'ffn_out-{layer}'.encode()
                samples = []
                for prompt in prompts:
                    model.reset()
                    with probe.collect(True):
                        model.eval(prompt_tokens(model, template, prompt, False))
                    if len(probe.samples) != 1:
                        raise RuntimeError(f'Missing layer {layer} activation.')
                    samples.append(probe.samples[0])
                return np.stack(samples)

            def logits():
                model.reset()
                model.eval(prompt_tokens(model, template, PROBES[0], False))
                return np.ctypeslib.as_array(model._ctx.get_logits(), shape=(model.n_vocab(),)).copy()

            def evaluate(arm):
                results = []
                for case in cases:
                    row, _ = answer(model, template, probe, case, TOKEN_LIMIT, False)
                    results.append(row)
                print(arm, summarize(results), flush=True)
                return results

            select()
            reference = {layer: activations(layer, PROBES) for layer in LAYERS}
            reference_logits = logits()
            report['status'] = 'diagnosing'
            evaluations = []
            faults = CHALLENGE_FAULTS if args.challenge else FAULTS
            for trial, (fault_layer, gain) in enumerate(((None, 0.0), *faults)):
                fault = {}
                if fault_layer is not None:
                    axis = leading_direction(reference[fault_layer][:3])
                    fault[target(fault_layer)] = projected_delta(weights[fault_layer], axis, gain)
                fault_adapter = load(f'fault-{trial}', fault) if fault else None
                select(fault_adapter)
                damaged_logits = logits()
                observations = {}
                for layer in LAYERS:
                    observations[layer] = diagnosis(reference[layer], activations(layer, PROBES))
                select()
                metrics = {layer: metrics for layer, (_, metrics) in observations.items()}
                if external_decisions:
                    observed = external_decisions[trial]
                    if observed['observations'] != {str(layer): values for layer, values in metrics.items()}:
                        raise ValueError('Current diagnostic observations differ from the recorded editor input.')
                    decision = parse_decision(observed['learned']['reply'])
                else:
                    decision = edit_decision(model, template, metrics)
                result = dict(trial=trial, fault_layer=fault_layer, injected_gain=gain,
                              observations=metrics, editor=decision,
                              chose_correct_layer=decision.get('layer') == (fault_layer if fault_layer is not None else -1),
                              damaged_logit_error=float(np.max(np.abs(damaged_logits-reference_logits))))
                report['cases'].append(result)
                print('decision', trial, fault_layer, decision, flush=True)
                save()
                proposed_layer = decision.get('layer')
                if fault_layer is None and proposed_layer == -1:
                    continue
                repaired = dict(fault)
                if proposed_layer in LAYERS and decision['fraction'] > 0:
                    name = target(proposed_layer)
                    axis, _ = observations[proposed_layer]
                    existing = repaired.get(name)
                    a, b = projected_delta(weights[proposed_layer], axis, -decision['fraction'], existing)
                    repaired[name] = (np.vstack((existing[0], a)), np.hstack((existing[1], b))) if existing else (a,b)
                result['repaired_logit_error'] = None
                # Retain proposals for evaluation after every editor decision is frozen.
                result['candidate_tensors'] = list(repaired)
                result['diagnosis_frozen'] = True
                repaired_adapter = load(f'repair-{trial}', repaired) if repaired else None
                evaluations.append((result, fault_adapter, repaired_adapter))

            # Evaluation never feeds its prompts or scores back into editor decisions.
            select()
            report['clean'] = clean = evaluate('clean')
            for result, fault, repaired in evaluations:
                trial = result['trial']
                select(fault)
                result['damaged'] = evaluate(f'damaged {trial}')
                select(repaired)
                result['repaired_logit_error'] = float(np.max(np.abs(logits()-reference_logits)))
                result['repaired'] = evaluate(f'repaired {trial}')
                result['behavior'] = grade_repair(clean, result['damaged'], result['repaired'])
                save()
            select()
            report['clean_rollback_logit_error'] = float(np.max(np.abs(logits()-reference_logits)))
            report['status'] = 'complete'
    except BaseException as exc:
        report.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        save()
        print('Report:', args.output/'report.json', flush=True)


if __name__ == '__main__':
    main()
