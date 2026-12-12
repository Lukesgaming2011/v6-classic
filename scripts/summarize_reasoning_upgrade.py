"""Summarize the single reserve comparison without rerunning any model calls."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.benchmark_generalization import sha,save
from scripts.generalization_tasks import strict_grade


def main():
    out=Path(sys.argv[1]).resolve()
    report=json.loads((out/'report.json').read_text(encoding='utf-8'))
    base=ROOT/'logs/generalization-benchmark/20261017T210433Z'
    tasks=json.loads((base/'reserve-unrun.json').read_text(encoding='utf-8'))
    expected={t['id']:t['expected'] for t in tasks}
    frozen=json.loads((out/'frozen-policy.json').read_text(encoding='utf-8'))
    rows=report['results'];previous={r['id']:r for r in rows if r['condition']=='previous'}
    upgraded={r['id']:r for r in rows if r['condition']=='upgraded'}
    checks=dict(completed=report['status']=='completed',all_80_results=len(rows)==80,
        independent_oracles=json.loads((out/'oracle-audit.json').read_text(encoding='utf-8'))['passed']==40,
        paired_ids=set(previous)==set(upgraded)==set(expected),
        unique_results=len({(r['id'],r['condition']) for r in rows})==80,
        reserve_unchanged=sha(base/'reserve-unrun.json')==frozen['task_source_sha256'],
        frozen_sources=all(sha(ROOT/f)==h and sha(out/'source'/f)==h for f,h in frozen['sources'].items()),
        bounded_tokens=all(r['completion_tokens']<=512 for r in rows),
        grades_reproduced=all(r['grade']['passed']==(strict_grade(r['reply'],expected[r['id']])['passed'] and r['error'] is None) for r in rows),
        server_stopped=report['server_stopped'],source_unchanged=report['source_unchanged'])
    if not all(checks.values()):raise RuntimeError(str(checks))
    wins=sum(upgraded[k]['grade']['passed'] and not previous[k]['grade']['passed'] for k in expected)
    losses=sum(previous[k]['grade']['passed'] and not upgraded[k]['grade']['passed'] for k in expected)
    summary=dict(conditions=report['summary'],paired_wins=wins,paired_losses=losses,integrity=checks,
                 categories={},tool_errors={})
    task_by_id={t['id']:t for t in tasks}
    lines=['# V6 reasoning upgrade: unused reserve comparison','',
        'Forty previously unused instances from the original 20 task families. '
        'One attempt per condition, identical model, seed 42, temperature 0.2 and 512 total output tokens. '
        'Previous: frozen calculator-only guard. Upgraded: current guard plus pure reasoning_check tool. '
        'Only these pure tools are executable; personal memory, host files, shell and network are unavailable.','',
        '| Condition | Strict JSON/type/value pass |','|---|---:|']
    for condition in ('previous','upgraded'):
        s=report['summary'][condition];lines.append(f'| {condition} | {s["passed"]}/{s["total"]} ({100*s["passed"]/s["total"]:.1f}%) |')
        events=[e for r in rows if r['condition']==condition for e in r['events']]
        def failed(event):
            try:return json.loads(event['result']).get('status')=='error'
            except (ValueError,AttributeError):return event['result'].startswith('Error')
        summary['tool_errors'][condition]=dict(calls=len(events),errors=sum(failed(e) for e in events))
    lines+=['',f'Paired gains: {wins}; paired regressions: {losses}.','',
            '| Category | Previous | Upgraded |','|---|---:|---:|']
    for category in sorted({t['category'] for t in tasks}):
        values={c:sum(r['grade']['passed'] for r in rows if r['condition']==c and task_by_id[r['id']]['category']==category) for c in ('previous','upgraded')}
        summary['categories'][category]=values
        lines.append(f'| {category} | {values["previous"]}/4 | {values["upgraded"]}/4 |')
    lines+=['','| Tool observations | Calls | Errors |','|---|---:|---:|']
    for condition in ('previous','upgraded'):
        e=summary['tool_errors'][condition]
        lines.append(f'| {condition} | {e["calls"]} | {e["errors"]} |')
    lines+=['','Three development revisions used the same 40 already-exposed primary cases. '
        'Those results are development evidence, not fresh generalization scores. '
        'Their scores were 31/40, 27/40 and 27/40; the original scored 26/40 on that subset. '
        'The first revision accepted quoted plan literals as successful expressions. Later revisions reject these '
        'and provide explicit syntax and bounded sequence updates; the final revision was frozen for reserve testing. '
        'The reserve was marked consumed before opening it; there were no reserve retries or production edits during the comparison.','',
        'This is a small within-family holdout. Its percentage cannot replace the earlier 200-task score or establish general intelligence. '
        'The comparison changes the reasoning tool and runtime instructions together; it does not isolate one causal component. '
        'No new independent model or human comparison was run.','',
        'The bounded expression interpreter checks the submitted computation and records state updates. '
        'A successful computation does not prove that the model translated the source rules correctly. '
        'Decimal arithmetic remains the exact calculator’s responsibility; the expression tool uses ordinary floating point for division.','',
        f'Integrity checks: {sum(checks.values())}/{len(checks)} passed. Model server stopped. '
        'Full calls, tool observations, budgets, frozen source and failures are retained in report.json.','']
    save(out/'analysis.json',summary)
    (out/'findings.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':main()
