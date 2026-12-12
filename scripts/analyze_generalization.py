"""Verify and interpret a completed frozen benchmark; never changes scored answers."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.generalization_tasks import strict_grade


def read(path):return json.loads(path.read_text(encoding='utf-8'))
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path);args=parser.parse_args();out=args.directory.resolve()
    report=read(out/'report.json')
    if report['status']!='completed':raise RuntimeError('Benchmark is not complete; do not interpret a partial score as final')
    manifest=read(out/'frozen-manifest.json');answers={t['id']:t for t in read(out/'answer-key.json')}
    checks={'manifest_unchanged':digest(out/'frozen-manifest.json')==report['manifest_sha256'],
            'questions_unchanged':digest(out/'questions.json')==manifest['questions_sha256'],
            'answers_unchanged':digest(out/'answer-key.json')==manifest['answers_sha256'],
            'reserve_unchanged':digest(out/'reserve-unrun.json')==manifest['reserve_sha256'],
            'production_source_unchanged':all(digest(ROOT/name)==sha for name,sha in manifest['source_hashes'].items()),
            'source_snapshot_matches':all(digest(out/'source'/name)==sha for name,sha in manifest['source_hashes'].items()),
            'harness_unchanged':digest(ROOT/'scripts/benchmark_generalization.py')==manifest['harness_sha256'],
            'generator_unchanged':digest(ROOT/'scripts/generalization_tasks.py')==manifest['generator_sha256'],
            'primary_questions':len(answers)==200,'all_results_present':len(report['results'])==480,
            'all_ids_are_primary':all(r['id'] in answers for r in report['results']),
            'oracle_audit_passed':read(out/'oracle-audit.json')['passed']==200,
            'server_stopped':report['server_stopped']}
    primary=[r for r in report['results'] if r['trial']=='primary'];seen=Counter((r['id'],r['condition']) for r in primary)
    checks['exactly_one_primary_per_condition']=len(seen)==400 and all(n==1 for n in seen.values())
    checks['token_budget_respected']=all(r['completion_tokens']<=512 for r in report['results'])
    checks['grades_recompute']=all((strict_grade(r['reply'],answers[r['id']]['expected'])['passed'] and r['error'] is None)==r['grade']['passed'] for r in report['results'])
    primary_errors={};family_scores={};events_summary={}
    raw={r['id']:r for r in primary if r['condition']=='raw'}
    v6={r['id']:r for r in primary if r['condition']=='v6'}
    diagnostic_pairing=dict(n=len(raw),v6_wins=sum(v6[k]['semantic_diagnostic'] and not raw[k]['semantic_diagnostic'] for k in raw),
                            v6_losses=sum(raw[k]['semantic_diagnostic'] and not v6[k]['semantic_diagnostic'] for k in raw))
    for condition in ['raw','v6']:
        rows=[r for r in primary if r['condition']==condition];counts=Counter();families=defaultdict(list);tools=Counter()
        for row in rows:
            families[row['family']].append(row['grade']['passed'])
            if row['grade']['passed']:counts['passed']+=1
            elif row['error']:counts['execution_or_budget_error']+=1
            elif not row['grade']['valid_json']:counts['invalid_json']+=1
            else:counts['wrong_value_or_shape']+=1
            if not row['grade']['passed'] and row['semantic_diagnostic']:counts['correct_value_under_format_diagnostic']+=1
            if row['completion_tokens']==512:counts['full_token_budget_spent']+=1
            for event in row['events']:
                if event['tool']!='calculate':tools['unavailable_tool_attempts_blocked']+=1;continue
                try:status=json.loads(event['result']).get('status')
                except ValueError:status='error'
                tools['calculator_successes' if status=='success' else 'calculator_errors']+=1
        primary_errors[condition]=dict(counts)
        family_scores[condition]={f:dict(passed=sum(values),total=len(values)) for f,values in sorted(families.items())}
        events_summary[condition]=dict(tools)
    analysis=dict(integrity=checks,integrity_passed=all(checks.values()),primary_failure_breakdown=primary_errors,
                  family_scores=family_scores,tool_observations=events_summary,summary=report['summary'],format_tolerant_pairing=diagnostic_pairing)
    (out/'analysis.json').write_text(json.dumps(analysis,indent=2),encoding='utf-8')
    conditions=report['summary']['conditions'];paired=report['summary']['paired']
    lines=['# V6 generalization benchmark: final findings','',
           f'Integrity verification: {sum(checks.values())}/{len(checks)} checks passed. The primary comparison covers 200 tasks per condition; 80 additional seeded trials check repeatability on 20 tasks selected in advance. The 40 reserve tasks were not evaluated.','',
           '| Condition | Strict JSON/type/value | Format-tolerant value diagnostic | Approx. strict 95% interval |','|---|---:|---:|---|']
    for name,label in [('raw','Raw Gemma model'),('v6','V6 with calculator allowlist')]:
        s=conditions[name];lo,hi=s['approximate_wilson_95']
        lines.append(f'| {label} | {s["passed"]}/200 ({s["accuracy"]:.1%}) | {s["semantic_diagnostic_passed"]}/200 | {lo:.1%}–{hi:.1%} |')
    lines+=['',f'V6 gained {paired["v6_wins"]} and lost {paired["v6_losses"]} paired tasks, for a net {paired["accuracy_difference"]:+.1%} strict-score difference. Family-cluster bootstrap interval: '+str(paired.get('family_cluster_bootstrap_95'))+'.','',
            f'Under the format-tolerant value diagnostic, V6 gained {diagnostic_pairing["v6_wins"]} and lost {diagnostic_pairing["v6_losses"]} tasks. This separates some formatting effects from value correctness.','',
            'These scores measure a defined local system on twenty procedural task families. They cannot confirm AGI, imply a human IQ, or establish performance on unfamiliar real-world domains. The tolerant diagnostic helps distinguish output-format failures from wrong values, but is not a human assessment of every answer.','',
            '## Category scores','', '| Category | Raw | V6 |','|---|---:|---:|']
    for category in sorted(conditions['raw']['categories']):
        a=conditions['raw']['categories'][category];b=conditions['v6']['categories'][category]
        lines.append(f'| {category} | {a["passed"]}/{a["total"]} | {b["passed"]}/{b["total"]} |')
    lines+=['','## Repeatability','']
    for s in report['summary']['repeatability']:
        lines.append(f'- {s["condition"]}: {s["passed_all_three"]}/{s["tasks_completed"]} selected tasks passed all three seeds; {s["trials_passed"]}/{s["trials_total"]} individual trials passed.')
    lines+=['','## Task-family detail','', '| Family | Raw | V6 |','|---|---:|---:|']
    for family in sorted(family_scores['raw']):
        a=family_scores['raw'][family];b=family_scores['v6'][family]
        lines.append(f'| {family} | {a["passed"]}/{a["total"]} | {b["passed"]}/{b["total"]} |')
    lines+=['','## Failure diagnostics','', '```json',json.dumps(dict(failures=primary_errors,tool_calls=events_summary),indent=2),'```','',
            'A matching calculator result is not proof of correct interpretation: selecting cancelled adjustments, applying a novel codebook, or translating a symbolic program can still be wrong. Unsupported calculator calls return errors rather than execute code. Attempts to use other tools were denied by the evaluation allowlist.','',
            '## What was controlled','',
            'The questions, expected answers, primary seed, temperature and total completion-token budget were frozen before inference. Condition order alternated by task. Both conditions used the same local model and MTP backend; no weights were trained. V6 production source was unchanged throughout. A separate audit recomputed all 200 expected answers from the question text with independent solvers.','',
            'Raw received a minimal answer prompt and one completion. V6 received its personal base/rule prompt and the guarded loop, with only calculate enabled and up to six calls sharing the same output-token budget. Larger prompts, tool observations, retry logic and configured sampling policies add compute: this is a whole-runtime comparison, not a single-variable ablation. Raw used server-default repetition penalty 1.0; V6 explicitly used 1.15. Both explicitly used temperature 0.2 and the same per-trial seed. See sampling-metadata.json for remaining defaults.','',
            'The tasks are fresh instances of designed families. Their families were anticipated by the evaluator; novelty of numbers/symbols is weaker evidence than success on independently authored, previously unseen task families. The approximate intervals describe this sample, not a probability that the system is generally intelligent.','',
            'No independent model/human baseline, public ARC/GAIA/SWE-bench run, live browsing/desktop use, personal-memory access, generated-code execution or parameter learning is covered. The user selected the two available local conditions; a reference model comparison remains deferred.','',
            '## Evidence','',
            '- report.md / report.json: primary/repeated results and complete traces.',
            '- frozen-manifest.json: policy, hashes, primary/repeat selection and generator seed.',
            '- oracle-audit.json: independent answer validation, with no reserve/model-output inspection.',
            '- analysis.json: integrity checks, family results and failure breakdown.',
            '- evaluator-tests.json: evaluator regression checks.',
            '- reserve-unrun.json: sealed reserve; using it for tuning would require a new holdout.',
            '- source/: frozen production and harness source; audit-source/: independent oracle checker.',
            '- sampling-metadata.json: inference policy differences.','']
    (out/'findings.md').write_text('\n'.join(lines),encoding='utf-8')
    print(json.dumps(dict(integrity_passed=all(checks.values()),scores={c:{k:conditions[c][k] for k in ['passed','total','accuracy','semantic_diagnostic_passed']} for c in conditions},paired=paired,repeatability=report['summary']['repeatability']),indent=2))
    raise SystemExit(not all(checks.values()))


if __name__=='__main__':main()
