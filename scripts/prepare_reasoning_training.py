"""Generate oracle-graded record reasoning and unrelated control tasks for offline LoRA."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.learning_evaluation import ensure_disjoint
from scripts.generalization_tasks import make_suite


def ledger_cases(seed, count, *, transfer=False):
    rng = random.Random(seed)
    for index in range(count):
        latest = index % 2 == 0
        ids = rng.sample(range(100, 999), 3 if not transfer else 4)
        rows = []
        for code in ids:
            for version in rng.sample(range(1, 10), 2):
                rows.append([code, version, rng.random() < .65, rng.randint(1, 6), rng.randint(-9, 19)])
        rng.shuffle(rows)
        winners = {}
        for position, row in enumerate(rows, 1):
            code, version, *_ = row
            if code not in winners or (latest and version > rows[winners[code]-1][1]):
                winners[code] = position
        chosen = sorted(position for position in winners.values() if rows[position-1][2])
        starting_value = rng.randint(15, 70) if transfer else 0
        result = starting_value + sum(rows[position-1][3]*rows[position-1][4] for position in chosen)
        keep = ('Keep the highest-version row for each reference, even if that row is inactive.'
                if latest else 'Keep the first row for each reference, even if that row is inactive. '
                'Any later row with the same reference is a retry.')
        if transfer:
            entries = [{'pallet': code, 'edition': version, 'usable': active, 'count': amount, 'rate': price}
                       for code, version, active, amount, price in rows]
            problem = (f'Warehouse dispatch records, oldest to newest: {json.dumps(entries, separators=(",",":"))}. '
                       f'Each pallet is a reference and edition is its version. {keep} '
                       f'Then discard unusable rows. Start at {starting_value} and add count times signed rate '
                       'for each remaining row.')
        else:
            problem = (f'Ledger rows [reference, version, active, units, signed cents per unit], oldest first: '
                       f'{json.dumps(rows, separators=(",",":"))}. {keep} '
                       'Then discard inactive rows. Sum units times signed cents per unit for the remaining rows.')
        prompt = (problem + ' Return a JSON object with exactly "rows" (kept 1-based row numbers in ascending order) '
                  'and "result" (the final integer).')
        family = 'latest-revision' if latest else 'first-retry'
        yield dict(id=f'{seed}-{index}', category='transfer' if transfer else 'ledger',
                   family=family, prompt=prompt, answer=json.dumps(dict(rows=chosen, result=result)),
                   score_field='result')


def control_cases(seed, count):
    cases = [row for row in make_suite(seed, per_category=count)
             if row['category'] in ('evidence', 'uncertainty', 'abstraction', 'robustness')]
    rng = random.Random(seed)
    rng.shuffle(cases)
    for row in cases[:count]:
        yield dict(id=f'control-{seed}-{row["id"]}', category='control', family=row['family'],
                   prompt=row['prompt'], answer=json.dumps(row['expected']))


def reconciliation_cases(seed, count, *, transfer=False):
    rng = random.Random(seed)
    for index in range(count):
        deduplicate = index % 2 == 0
        ids = rng.sample(range(10, 99), 3)
        values = [rng.randint(1, 9), rng.randint(1, 9), rng.randint(-5, 9)]
        records = [[ids[0], True, values[0]], [ids[0], True, values[0]],
                   [ids[1], True, values[1]], [ids[2], False, values[2]]]
        if transfer:
            records.append([rng.randrange(100, 999), True, rng.randint(-5, 5)])
        rng.shuffle(records)
        chosen = []
        seen = set()
        for position, (key, valid, value) in enumerate(records, 1):
            if valid and (not deduplicate or key not in seen):
                chosen.append(position)
                seen.add(key)
        total = sum(records[position-1][2] for position in chosen)
        rule = ('Rows with the same ID are retries. Count only the first accepted row for each ID.'
                if deduplicate else 'Count every accepted row, including repeats of an ID.')
        if transfer:
            payload = [dict(ticket=key, posted=valid, units=value) for key, valid, value in records]
            description = 'Warehouse adjustments. Ticket is the ID and posted means accepted.'
        else:
            payload = records
            description = 'Ledger rows are [ID, accepted, signed units].'
        prompt = (f'{description} Records: {json.dumps(payload,separators=(",",":"))}. {rule} '
                  'Return a JSON object with exactly "rows" (1-based row numbers counted, in order) '
                  'and "result" (the sum of the counted units).')
        yield dict(id=f'{seed}-{index}', category='transfer' if transfer else 'reconciliation',
                   family='deduplicate' if deduplicate else 'count-repeats', prompt=prompt,
                   answer=json.dumps(dict(rows=chosen,result=total)), score_field='result')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reconciliation', action='store_true',
                        help='Train the narrower retry/filter/sum curriculum.')
    args = parser.parse_args()
    prepared = ROOT/'data/weight-training/gemma4-first-run/preparation.json'
    base = json.loads(prepared.read_text(encoding='utf-8'))
    if args.reconciliation:
        splits = {
            'train': [*reconciliation_cases(552710, 56), *control_cases(552711, 16)],
            'validation': [*reconciliation_cases(552712, 8), *control_cases(552713, 4)],
            'test': [*reconciliation_cases(552714, 12), *reconciliation_cases(552715, 8, transfer=True),
                     *control_cases(552716, 8)],
        }
    else:
        splits = {
            'train': [*ledger_cases(422710, 72), *control_cases(422711, 24)],
            'validation': [*ledger_cases(422712, 8), *control_cases(422713, 4)],
            'test': [*ledger_cases(422714, 12), *ledger_cases(422715, 8, transfer=True), *control_cases(422716, 10)],
        }
    # Some unrelated control templates can express identical questions across seeds.
    seen = set()
    for name, cases in splits.items():
        unique = []
        for case in cases:
            if case['prompt'] not in seen:
                unique.append(case)
                seen.add(case['prompt'])
        splits[name] = unique
    ensure_disjoint(splits)
    args.output.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, cases in splits.items():
        content = ''.join(json.dumps(case, ensure_ascii=False)+'\n' for case in cases).encode('utf-8')
        file = args.output/(name+'.jsonl')
        file.write_bytes(content)
        files[name] = dict(path=str(file.resolve()), sha256=hashlib.sha256(content).hexdigest(), count=len(cases))
    plan = {**{key:base[key] for key in ('model', 'revision', 'checkpoint')}, 'data':files,
            'scope':'Record filtering and aggregation. Transfer and unrelated controls remain held out.'}
    (args.output/'preparation.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')
    print({name:len(cases) for name, cases in splits.items()}, flush=True)


if __name__ == '__main__':
    main()
