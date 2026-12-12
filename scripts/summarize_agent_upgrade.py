"""Audit a completed frozen agent-upgrade run without rerunning inference."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.benchmark_generalization import sha,save
from scripts.generalization_tasks import strict_grade
from helpers.learning_evaluation import answer_diagnostics


def main():
    out=Path(sys.argv[1]).resolve()
    report_path=out/('corrected-report.json' if (out/'corrected-report.json').exists() else 'report.json')
    report=json.loads(report_path.read_text(encoding='utf-8'))
    manifest=json.loads((out/'frozen-manifest.json').read_text(encoding='utf-8'))
    tasks=json.loads((out/'questions-and-oracles.json').read_text(encoding='utf-8'))
    expected={t['id']:t['expected'] for t in tasks};rows=report['results']
    n=len(tasks);total=n*3
    checks=dict(completed=report['status']=='completed',all_results=len(rows)==total,
        complete_pairs=all({r['condition'] for r in rows if r['id']==key}=={'before','catalog','typed'} for key in expected),
        unique_results=len({(r['id'],r['condition']) for r in rows})==total,
        tasks_unchanged=sha(out/'questions-and-oracles.json')==manifest['tasks_sha256'],
        independent_oracles=json.loads((out/'oracle-audit.json').read_text(encoding='utf-8'))['passed']==n,
        frozen_sources=all(sha(out/'source'/f)==h for f,h in manifest['source_hashes'].items()),
        baseline_sources=all(sha(out/'before'/f)==h for f,h in manifest['baseline_hashes'].items()),
        bounded_tokens=all(r['completion_tokens']<=512 for r in rows),
        grades_reproduced=all(r['grade']['passed']==(strict_grade(r['reply'],expected[r['id']])['passed'] and not r['error']) for r in rows),
        diagnostics_reproduced=all(r['value_passed']==(answer_diagnostics(r['reply'],expected[r['id']])['value_passed'] and not r['error']) for r in rows),
        source_unchanged=report['source_unchanged'],server_stopped=report['server_stopped'])
    if not all(checks.values()):raise RuntimeError(str(checks))
    analysis=dict(integrity=checks,summary=report['summary'],paired={},families={})
    by={c:{r['id']:r for r in rows if r['condition']==c} for c in ('before','catalog','typed')}
    for left,right in [('before','catalog'),('catalog','typed'),('before','typed')]:
        analysis['paired'][left+'->'+right]=dict(wins=sum(not by[left][k]['grade']['passed'] and by[right][k]['grade']['passed'] for k in expected),
            regressions=sum(by[left][k]['grade']['passed'] and not by[right][k]['grade']['passed'] for k in expected))
    for family in sorted({r['family'] for r in rows}):
        analysis['families'][family]={c:sum(r['grade']['passed'] for r in rows if r['condition']==c and r['family']==family) for c in by}
    def failed(event):
        try:return json.loads(event['result']).get('status')=='error'
        except (ValueError,TypeError,AttributeError):return str(event['result']).startswith('Error')
    analysis['tools']={c:dict(calls=sum(len(r['events']) for r in by[c].values()),
        errors=sum(failed(e) for r in by[c].values() for e in r['events'])) for c in by}
    lines=['# V6 agent upgrade: fresh controlled comparison','',
        f'{n} fresh instances across 20 previously designed families. '
        f'Exact prompts were checked against {manifest["excluded_known_prompts"]} previously exposed benchmark/training prompts. '
        'No family-level novelty or independent reference model is claimed.','',
        '| Condition | Strict pass | Formatting-tolerant value pass |','|---|---:|---:|']
    for c in by:
        s=report['summary'][c];lines.append(f'| {c} | {s["passed"]}/{n} ({100*s["passed"]/n:.1f}%) | {s["value_passed"]}/{n} |')
    lines+=['','- **before:** pre-change API, guard and reasoning tool, with the beta system policy.',
        '- **catalog:** current API catalog fix with the previous guard and expression-only reasoning tool.',
        '- **typed:** catalog fix plus typed sequence/state operations and final sequence consistency checks. The final revision also constrains JSON tool/final transport from the first model call and shortens repeated instructions. See frozen source for the exact version.','',
        'All use the identical local model, beta policy, seed 42, temperature 0.2 and 512 total output-token budget per task. '
        'At most six 256-token model calls share that budget. Condition order rotates. '
        'The actual maintained nonstream API function and tool schemas execute; only pure calculate/reasoning_check tools are allowed. '
        'Personal memory, host tools, training, desktop/browser actions and the live beta HTTP/UI transport are outside this run. '
        'Both response modes and beta routing were checked separately by automated integration tests.','',
        '| Paired comparison | Gains | Regressions |','|---|---:|---:|']
    for pair,s in analysis['paired'].items():lines.append(f'| {pair} | {s["wins"]} | {s["regressions"]} |')
    lines+=['','| Family | Before | Catalog | Typed |','|---|---:|---:|---:|']
    for family,s in analysis['families'].items():lines.append(f'| {family} | {s["before"]} | {s["catalog"]} | {s["typed"]} |')
    lines+=['','Tool call/error counts: '+json.dumps(analysis['tools'])+'.','',
        'One attempt per condition; no model-driven production tuning during the frozen run. '
        'Questions, independent oracle audit, full failures, tool observations, budgets and source snapshots are retained. '
        'Formatting-tolerant diagnostics normalize only a complete JSON fence and a single-field scalar wrapper. '
        'They do not replace strict grading or extract answers from prose.','',
        'A successful typed operation proves the supplied transformation executed, not that the model interpreted the source correctly. '
        'The guard also rejects final array/string answers inconsistent with the last observed typed sequence result. '
        'These small within-family scores cannot replace the earlier 200-task result or establish general intelligence.','',
        f'Integrity: {sum(checks.values())}/{len(checks)} checks passed. Owned model server stopped.','']
    if report.get('catalog_correction'):
        lines+=['## Evaluation correction','',
            'The original catalog-only condition was invalid: every request raised AttributeError because the prior guard lacked the new API’s prepare_reply method. '
            'It is not a model score. All 40 catalog cases were rerun with an identity compatibility adapter; original raw errors remain in report.json. '
            'Valid before/typed results were preserved exactly. The rerun used the same model, prompts, seed and budget; '
            'its ordering was separate rather than interleaved. corrected-report.json contains the merged valid results.','']
    lines+=['## Deployment decision','',
        'The beta catalog fix remains enabled. Advanced typed tool advertising and constrained JSON transport are opt-in through '
        'V6_TYPED_REASONING=1 at process startup, because advanced mode did not outperform baseline. '
        'Default prompts and expression-tool metadata retain their pre-experiment versions. '
        'The pure typed interpreter remains directly callable; no model weights or adapters were activated.','']
    save(out/'analysis.json',analysis)
    (out/'findings.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps(analysis,indent=2))


if __name__=='__main__':main()
