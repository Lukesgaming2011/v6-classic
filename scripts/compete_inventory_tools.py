"""Compare ways of writing a reusable inventory checker in V6's sandbox."""
import argparse
import asyncio
import json
from itertools import product
from pathlib import Path
import random
import re
import sys
import tempfile

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.learning_sandbox import LearningSandbox


def cases(seed, domains):
    rng = random.Random(seed)
    for index, fields in enumerate(domains):
        ident, amount, state, ready = fields
        for repeat_counts in (False, True):
            quantity, extra = rng.randint(2, 9), rng.randint(1, 6)
            ready_row = {ident: 'first', amount: quantity, state: ready}
            rows = [ready_row, dict(ready_row), {ident: 'second', amount: extra, state: ready},
                    {ident: 'pending', amount: 99, state: 'pending'}]
            rng.shuffle(rows)
            total = extra + quantity * (2 if repeat_counts else 1)
            target = total + rng.choice((-1, 0, 1))
            yield {'id': f'{index}-{repeat_counts}',
                   'arguments': dict(records=rows, id_field=ident, amount_field=amount,
                                     status_field=state, confirmed_status=ready,
                                     count_repeats=repeat_counts, target=target),
                   'expected': dict(total=total, completed=total >= target)}


async def judge(sandbox, code, fixtures):
    rows = []
    for case in fixtures:
        try:
            result = await sandbox.tools.run(code, case['arguments'])
            answer = result.get('result')
            passed = result.get('status') == 'success' and json.dumps(answer, sort_keys=True) == json.dumps(case['expected'], sort_keys=True)
            rows.append(dict(id=case['id'], passed=passed, answer=answer, error=result.get('error')))
        except (ValueError, RuntimeError, OSError) as exc:
            rows.append(dict(id=case['id'], passed=False, error=str(exc)))
    return rows


def ordered_cases(seed, fields):
    rng = random.Random(seed)
    ident, amount, state = fields
    for index, (repeat_counts, reverse, signed) in enumerate(product((False, True), repeat=3)):
        x, y, z = rng.sample(range(2, 13), 3)
        if signed:
            y = -y
        prefix = [('a', x, 'pending'), ('a', x, 'confirmed'), ('b', y, 'confirmed'),
                  ('a', z, 'confirmed'), ('c', 99, 'void'), ('b', y, 'confirmed')]
        events = list(reversed(prefix)) if reverse else prefix
        # Closed-form oracle for these fixtures, separate from the generated checker.
        total = x + z + 2*y if repeat_counts else (z if reverse else x) + y
        target = total + (-1, 0, 1)[index % 3]
        yield dict(id=f'{seed}-{index}',
                   arguments=dict(records=[{ident: key, amount: value, state: status} for key, value, status in events],
                                  id_field=ident, amount_field=amount, status_field=state, confirmed_status='confirmed',
                                  count_repeats=repeat_counts, target=target),
                   expected=dict(total=total, completed=total >= target))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ordered', action='store_true', help='Test first-confirmed semantics, signed values and reordered streams.')
    args = parser.parse_args()
    training = list(cases(191, [('shipment_id', 'units', 'state', 'received')]))
    screening = list(cases(253, [('ref', 'quantity', 'stage', 'received'), ('sku', 'pieces', 'status', 'accepted')]))
    held_out = list(cases(369, [('invoice_id', 'cents', 'state', 'paid'), ('ticket', 'hours', 'phase', 'approved'),
                                ('reading', 'units', 'status', 'confirmed')]))
    contract = ('Implement function execute(args) in JavaScript. Sum the amount field for records whose status field '
                'equals confirmed_status. When count_repeats is false, count each eligible ID once. '
                'When true, count each eligible row. Return {total,completed}, where completed means total >= target. '
                'Use the field names supplied in args. Return a JSON object with one string property code.')
    if args.ordered:
        training = list(ordered_cases(132, ('shipment', 'units', 'stage')))[::4]
        screening = list(ordered_cases(249, ('sku', 'delta', 'status')))[::2]
        held_out = list(ordered_cases(692, ('invoice', 'cents', 'state'))) + list(
            ordered_cases(983, ('ticket', 'hours', 'phase')))[1::2]
        contract += (' Records arrive in the supplied order. Filter by confirmed status first. For deduplication, '
                     'retain the first confirmed record for each ID, even if a later confirmation has a different amount. '
                     'Amounts may be negative. Pending and void rows have no effect.')
    report = dict(training=training, screening=screening, held_out=held_out, candidates=[])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    def save():
        args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')

    async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{args.port}', timeout=90, trust_env=False) as client:
        catalog = (await client.get('/v1/models')).raise_for_status().json()
        report['model'] = catalog['data'][0]['id']
        with tempfile.TemporaryDirectory(prefix='v6-inventory-') as directory:
            sandbox = LearningSandbox(Path(directory)/'sandbox')
            for index, method in enumerate(('direct loop', 'filter then reduce', 'explicit state transitions')):
                response = await client.post('/v1/chat/completions', json=dict(
                    messages=[dict(role='system', content=contract),
                              dict(role='user', content=f'Use a {method} approach. Examples: '+json.dumps(training))],
                    temperature=.2, seed=42+index, max_tokens=512, cache_prompt=False))
                response.raise_for_status()
                raw = response.json()['choices'][0]['message']['content'] or ''
                candidate = dict(method=method, raw=raw)
                report['candidates'].append(candidate)
                try:
                    fenced = re.fullmatch(r'\s*```(?:json)?\s*([\s\S]*?)```\s*', raw, re.I)
                    script = re.fullmatch(r'\s*```(?:javascript|js)\s*([\s\S]*?)```\s*', raw, re.I)
                    code = script[1] if script else json.loads(fenced[1] if fenced else raw)['code']
                    if not isinstance(code, str) or len(code) > 8000:
                        raise ValueError('Invalid candidate code')
                    candidate.update(code=code, screening=await judge(sandbox, code, screening))
                except (KeyError, ValueError, TypeError) as exc:
                    candidate['error'] = str(exc)
                save()
                print(method, sum(row['passed'] for row in candidate.get('screening', [])), '/', len(screening), flush=True)
            eligible = [candidate for candidate in report['candidates'] if candidate.get('screening')
                        and all(row['passed'] for row in candidate['screening'])]
            if eligible:
                winner = min(eligible, key=lambda candidate: len(candidate['code']))
                report['selected'] = winner['method']
                report['validation'] = await judge(sandbox, winner['code'], held_out)
                if all(row['passed'] for row in report['validation']):
                    tool = await sandbox.tools.create(dict(name='inventory_checker', code=winner['code'],
                        tests=[{k: case[k] for k in ('arguments', 'expected')} for case in held_out]))
                    report['sandbox_saved'] = tool.get('verified') is True
                    reloaded = LearningSandbox(Path(directory)/'sandbox')
                    if report['sandbox_saved']:
                        result = await reloaded.tools.call('inventory_checker', held_out[0]['arguments'])
                        report['reloaded_tool_passed'] = result.get('status') == 'success' and result.get('result') == held_out[0]['expected']
            save()
            report['baseline'] = []
            for case in held_out:
                response = await client.post('/v1/chat/completions', json=dict(
                    messages=[dict(role='system', content=contract.replace('Return a JSON object with one string property code.', '')
                                   .replace('Implement function execute(args) in JavaScript. ', '')+
                                   ' Compute the result yourself and return the JSON result.'),
                              dict(role='user', content=json.dumps(case['arguments']))],
                    temperature=0, seed=42, max_tokens=256, cache_prompt=False))
                response.raise_for_status()
                raw = response.json()['choices'][0]['message']['content'] or ''
                from helpers.learning_evaluation import answer_diagnostics
                report['baseline'].append(dict(id=case['id'], raw=raw, **answer_diagnostics(raw, case['expected'])))
                save()
            print(args.output.resolve(), flush=True)


if __name__ == '__main__':
    asyncio.run(main())
