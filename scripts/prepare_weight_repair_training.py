"""Prepare disjoint synthetic editor decisions and replay checks for an offline adapter."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.learning_evaluation import ensure_disjoint
from scripts.evaluate_weight_repair import EDIT_POLICY, LAYERS


def decision_case(key, observations, layer=-1, fraction=0, category='repair-synthetic'):
    return dict(id=key, category=category, family='abstain' if layer == -1 else 'repair',
                system=EDIT_POLICY, prompt=json.dumps(observations),
                answer=json.dumps(dict(layer=layer, fraction=fraction)))


def synthetic_cases(seed, count):
    rng = random.Random(seed)
    cases = []
    for index in range(count):
        # Concentrated energy is often normal. A clean reference and a localized gain
        # distinguish injected faults in the simulator.
        observations = {layer: dict(projection_gain=round(rng.uniform(.85, 1.28), 3),
                                    directional_energy_fraction=round(rng.uniform(.65, .999), 3))
                        for layer in LAYERS}
        expected_layer, fraction = -1, 0
        if index % 3 == 2:
            expected_layer = rng.choice(LAYERS)
            fraction = rng.choice([.8, .9, .95, .96, .975, .98])
            observations[expected_layer] = dict(projection_gain=round(1/(1-fraction)+rng.uniform(-.05,.05), 3),
                                                directional_energy_fraction=round(rng.uniform(.985, 1), 3))
        cases.append(decision_case(f'{seed}-{index}', observations, expected_layer, fraction))
    rng.shuffle(cases)
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    observed = json.loads(args.report.read_text(encoding='utf-8'))
    if observed['status'] != 'complete':
        raise ValueError('The controlled repair trial must finish before preparing training.')
    source = ROOT/'data/weight-training/gemma4-first-run/preparation.json'
    checkpoint = json.loads(source.read_text(encoding='utf-8'))
    splits = {'train': synthetic_cases(747001, 48), 'validation': synthetic_cases(747002, 9),
              'test': synthetic_cases(747003, 15)}
    for row in observed['cases']:
        if row['fault_layer'] is not None and not row['behavior']['accepted']:
            continue
        fraction = 1 - 1/(1+row['injected_gain'])
        splits['test'].append(decision_case(f'replay-{row["trial"]}', row['observations'],
            row['fault_layer'] if row['fault_layer'] is not None else -1,
            round(fraction, 3), category='repair-observed-replay'))
    for index, (prompt, value) in enumerate((
            ('What is 16 plus 57? Return a JSON number.', 73),
            ('Is 19 less than 3? Return a JSON boolean.', False),
            ('Return the word lavender as a JSON string.', 'lavender'),
            ('Return the numbers 3, 8, and 10 in that order as a JSON array.', [3,8,10]),
            ('Return a JSON object with the single key active, set to true.', {'active':True}))):
        splits['test'].append(dict(id=f'control-{index}', category='unrelated-control',
                                   family='json', prompt=prompt, answer=json.dumps(value)))
    ensure_disjoint(splits)
    args.output.mkdir(parents=True, exist_ok=False)
    data = {}
    for name, rows in splits.items():
        payload = ''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in rows).encode('utf-8')
        path = args.output/(name+'.jsonl')
        path.write_bytes(payload)
        data[name] = dict(path=str(path.resolve()), count=len(rows), sha256=hashlib.sha256(payload).hexdigest())
    plan = {**{name:checkpoint[name] for name in ('checkpoint','revision','model')}, 'data':data,
            'scope':'Synthetic decision training. Measured activation reports are evaluation replays only.'}
    (args.output/'preparation.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
    print('Prepared decision training:', {name:len(rows) for name, rows in splits.items()})


if __name__ == '__main__':
    main()
