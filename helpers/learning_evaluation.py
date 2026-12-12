"""Paired behavioral gates for learned experience; no inference or answer keys."""


def answer_diagnostics(reply, expected):
    """Keep strict grading primary, report narrowly tolerated formatting separately.

    Only a complete JSON fence and an unambiguous single-field scalar wrapper
    are normalized. No answer extraction from prose or multiple candidates.
    """
    import json
    from helpers.response_contract import ResponseContract
    from scripts.generalization_tasks import strict_grade
    contract=ResponseContract()
    contract.kind=('boolean' if type(expected) is bool else 'number' if type(expected) in (int,float)
                   else 'array' if isinstance(expected,list) else 'object' if isinstance(expected,dict) else 'string')
    normalized=contract.normalize(reply)
    return dict(strict_passed=strict_grade(reply,expected)['passed'],
                value_passed=strict_grade(normalized,expected)['passed'])


def paired_summary(rows):
    pairs = {}
    for row in rows:
        key = row['id']
        condition = row['condition']
        if condition not in ('baseline', 'learned'):
            raise ValueError('Unknown comparison condition')
        if condition in pairs.setdefault(key, {}):
            raise ValueError('Duplicate task/condition')
        pairs[key][condition] = row['passed'] is True and not row.get('error')
    if not pairs or any(set(pair) != {'baseline', 'learned'} for pair in pairs.values()):
        raise ValueError('Require complete paired results')
    wins = sum(not p['baseline'] and p['learned'] for p in pairs.values())
    losses = sum(p['baseline'] and not p['learned'] for p in pairs.values())
    return dict(total=len(pairs), baseline=sum(p['baseline'] for p in pairs.values()),
                learned=sum(p['learned'] for p in pairs.values()), wins=wins, regressions=losses,
                difference=(wins-losses)/len(pairs), errors=sum(bool(r.get('error')) for r in rows))


def validation_gate(rows, minimum_pairs=8, minimum_wins=2):
    summary = paired_summary(rows)
    accepted = (summary['total'] >= minimum_pairs and summary['wins'] >= minimum_wins
                and summary['regressions'] == 0 and summary['errors'] == 0)
    return dict(accepted=accepted, summary=summary,
                rule=dict(minimum_pairs=minimum_pairs, minimum_wins=minimum_wins,
                          maximum_regressions=0, maximum_errors=0))


def ensure_disjoint(splits):
    seen = set()
    for name, cases in splits.items():
        if not cases:
            raise ValueError('Empty split: '+name)
        for case in cases:
            prompt = case['prompt'].strip()
            if not prompt or prompt in seen:
                raise ValueError('Repeated or empty prompt across learning splits')
            seen.add(prompt)
