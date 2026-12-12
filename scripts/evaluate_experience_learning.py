"""Learn one strategy, validate it, then measure untouched within-family transfer.

Only pure reasoning tools are exposed. Personal memories are never used as inputs.
--install promotes the lesson only if the predeclared VALIDATION gate passes;
the separate test result does not select, revise, or retrain the lesson.
No weight update is performed by this experiment.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.experience_memory import ExperienceStore, default_store, format_context
from helpers.learning_evaluation import ensure_disjoint, paired_summary, validation_gate
from helpers.mtp_backend import MtpBackend
from scripts.benchmark_generalization import BudgetModel, POLICY, save, sha
from scripts.evaluate_capabilities import load_loop
from scripts.generalization_tasks import make_suite, strict_grade
from tools import calculate, reasoning_check

FAMILIES = ('stack-language', 'string-program', 'relational-order', 'boolean-composition')
SOURCES = ['helpers/experience_memory.py', 'helpers/learning_evaluation.py',
           'scripts/evaluate_experience_learning.py', 'scripts/generalization_tasks.py',
           'scripts/benchmark_generalization.py', 'scripts/evaluate_capabilities.py',
           'helpers/action_observation.py', 'helpers/bounded_reasoning.py', 'helpers/mtp_backend.py',
           'tools/calculate.py', 'tools/reasoning_check.py', 'scripts/api_server.py']
SYSTEM = 'Solve the current problem. Use pure tools when useful. Follow its requested JSON output exactly.'


def make_splits(seed):
    splits = {}
    for index, (name, count) in enumerate((('train', 1), ('validation', 2), ('test', 3))):
        tasks = make_suite(seed+index*100003, per_category=count*2)
        selected = [t for t in tasks if t['family'] in FAMILIES]
        for task in selected:
            task['id'] = name+'-'+task['id']
        splits[name] = selected
    ensure_disjoint(splits)
    return splits


def run(args):
    seed = args.seed if args.seed is not None else secrets.randbits(30)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sources = {f: sha(ROOT/f) for f in SOURCES}
    splits = make_splits(seed)
    save(out/'splits.json', splits)
    report = dict(status='prepared', seed=seed, sources=sources,
                  split_sha256=sha(out/'splits.json'), policy=POLICY,
                  scope='Four existing procedural families; fresh instances, not unseen task families.',
                  gate=dict(minimum_pairs=8, minimum_wins=2, maximum_regressions=0, maximum_errors=0),
                  rows=[], installed=False, model=None)
    save(out/'report.json', report)
    if not args.run:
        print('Prepared splits and policy; use --run for live inference.'); return
    cfg = json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0)); port = probe.getsockname()[1]
    settings = dict(cfg['mtp_backend'], enabled=True, port=port, startup_timeout=180, request_timeout=60)
    perf = cfg.get('performance', {})
    hardware = dict(n_ctx=cfg['system']['context_tokens'], n_gpu_layers=-1,
                    n_batch=perf.get('n_batch', 2048), n_ubatch=perf.get('n_ubatch', 512),
                    n_threads=6, flash_attn=True, swa_full=perf.get('swa_full', False))
    def refuse(): raise RuntimeError('Configured model unavailable; no fallback model allowed')
    model = None
    store = ExperienceStore(out/'experience.sqlite3')
    try:
        model = MtpBackend(ROOT, settings, ROOT/'models'/cfg['system']['model_filename'],
                           ROOT/'models'/cfg['system']['clip_filename'], hardware, refuse)
        report['model'] = cfg['system']['model_filename']
        report['status'] = 'learning'
        # Only TRAIN examples are visible to lesson generation. No test answer enters memory.
        examples = [dict(prompt=t['prompt'], correct_answer=t['expected']) for t in splits['train']]
        instruction = ('Distill a reusable problem-solving method from these worked examples. '
                       'Explain state tracking, operation order, and checking intermediate results. '
                       'Give concise reasoning_check expression patterns only if useful. '
                       'Do not retain example answers, invented operation names, numbers, or task-local mappings. '
                       'Write at most 220 words. This lesson will be tested on new inputs.\n'+json.dumps(examples))
        response = model.create_chat_completion(messages=[dict(role='system', content='Write a general technical lesson.'),
                    dict(role='user', content=instruction)], temperature=0.0, seed=42, max_tokens=512)
        report['lesson_generation'] = response
        lesson = response['choices'][0]['message']['content'].strip()
        if not lesson or response['choices'][0].get('finish_reason') != 'stop':
            raise ValueError('Lesson generation was empty or truncated')
        problem = 'Execute new stack language and invented string operations, relational order and Boolean composition.'
        tags = ['stack', 'string', 'operations', 'state', 'order', 'boolean']
        ident = store.record(problem, lesson, tags, source='model-distilled worked training examples')
        report.update(lesson=lesson, experience_id=ident)
        save(out/'report.json', report)
        modules = [calculate, reasoning_check]
        registry = {m.name: dict(description=m.description, arguments=m.arguments) for m in modules}
        allowed = {m.name: m.execute for m in modules}
        # Freeze candidate and retrieval presentation before either validation or test.
        contexts = {t['id']: format_context(t['prompt'], store, include_proposed=True)
                    for name in ('validation', 'test') for t in splits[name]}
        save(out/'retrieved-contexts.json', contexts)
        for split in ('validation', 'test'):
            report['status'] = split
            for index, task in enumerate(splits[split]):
                conditions = ('baseline', 'learned') if index % 2 == 0 else ('learned', 'baseline')
                for condition in conditions:
                    messages = [dict(role='system', content=SYSTEM)]
                    if condition == 'learned' and contexts[task['id']]:
                        messages.append(dict(role='system', content=contexts[task['id']]))
                    messages.append(dict(role='user', content=task['prompt']))
                    budget = BudgetModel(model, 42); events = []; error = None; reply = ''
                    def execute(name, arguments):
                        value = allowed[name](arguments) if name in allowed else 'Error: unavailable tool'
                        events.append(dict(tool=name, arguments=arguments, result=value)); return value
                    start = time.monotonic()
                    try:
                        reply = load_loop(budget, execute, registry)(messages, temperature=.2, max_tokens=256, max_steps=6)
                    except Exception as exc:
                        error = f'{type(exc).__name__}: {exc}'
                    passed = strict_grade(reply, task['expected'])['passed'] and error is None
                    report['rows'].append(dict(id=task['id'], split=split, family=task['family'], condition=condition,
                        passed=passed, error=error, reply=reply, events=events, calls=budget.calls,
                        completion_tokens=budget.used, seconds=time.monotonic()-start,
                        retrieved=bool(contexts[task['id']]) if condition == 'learned' else False))
                    save(out/'report.json', report)
                    print(f'{split} {task["id"]} {condition}: {passed}', flush=True)
                if sources != {f: sha(ROOT/f) for f in SOURCES}:
                    raise RuntimeError('Frozen experiment source changed')
            rows = [r for r in report['rows'] if r['split'] == split]
            report[split] = paired_summary(rows)
            if split == 'validation':
                report['validation_gate'] = validation_gate(rows)
                # Promotion is selected before opening test answers for grading.
                if report['validation_gate']['accepted']:
                    evidence = ('Paired validation on eight fresh procedural tasks: '+
                                json.dumps(report['validation'])+'; report='+str(out/'report.json')+
                                '; split_sha256='+report['split_sha256']+
                                '. Limited within-family behavioral evidence; not weight training.')
                    store.record(problem, lesson, tags, source='validation-gated experience learning',
                                 evidence=evidence, verified=True)
                    if args.install:
                        default_store().record(problem, lesson, tags, source='validation-gated experience learning',
                                               evidence=evidence, verified=True)
                        report['installed'] = True
            save(out/'report.json', report)
        report['status'] = 'completed'
    except Exception as exc:
        report.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        if model: model.close()
        report['server_stopped'] = model is None or model.server.process is None or model.server.process.poll() is not None
        report['sources_unchanged'] = sources == {f: sha(ROOT/f) for f in SOURCES}
        save(out/'report.json', report)
    print(json.dumps({k: report[k] for k in ('validation', 'test', 'installed')}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--install', action='store_true')
    parser.add_argument('--seed', type=int)
    parser.add_argument('--output', type=Path, default=ROOT/'logs/experience-learning'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    run(parser.parse_args())
