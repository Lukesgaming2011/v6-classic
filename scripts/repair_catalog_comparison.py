"""Rerun the entire invalid catalog-only condition; preserve valid comparisons."""
import argparse
import json
from pathlib import Path
import socket
import sys
import time
import types

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.evaluate_agent_upgrade import module,loop,beta_policy
from scripts.benchmark_generalization import BudgetModel,save,large_sha,sha
from scripts.generalization_tasks import strict_grade
from helpers.learning_evaluation import answer_diagnostics
from helpers.mtp_backend import MtpBackend
from helpers import action_observation
from tools import calculate


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path)
    parser.add_argument('--compact-development',action='store_true');args=parser.parse_args()
    parent=args.directory.resolve();out=parent/('compact-development' if args.compact_development else 'catalog-correction');out.mkdir(exist_ok=False)
    report=json.loads((parent/'report.json').read_text(encoding='utf-8'))
    invalid=[r for r in report['results'] if r['condition']=='catalog']
    if not invalid or not all(r['error'] and 'prepare_reply' in r['error'] for r in invalid):
        raise ValueError('This repair applies only to the fully invalid catalog condition')
    tasks=json.loads((parent/'questions-and-oracles.json').read_text(encoding='utf-8'))
    prior=module(parent/'before/helpers/action_observation.py','catalog_prior_guard')
    class CompatibleGuard(prior.ActionObservationGuard):
        def prepare_reply(self,reply):return reply,False
    compatible=types.SimpleNamespace(ActionObservationGuard=CompatibleGuard,calls_for_history=prior.calls_for_history)
    reasoning=module(parent/'before/tools/reasoning_check.py','catalog_prior_reasoning')
    source=(parent/'source/scripts/api_server.py').read_text(encoding='utf-8-sig')
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    if large_sha(ROOT/'models'/cfg['system']['model_filename'])!=report['model_sha256']:raise ValueError('Model changed')
    correction=dict(status='running',reason='The prior guard lacked prepare_reply required by the new API. Identity adapter changes no prior reasoning behavior.',
        original_report_sha256=sha(parent/'report.json'),results=[])
    if args.compact_development:
        correction['reason']='Development replay of compact catalog on all 40 already-exposed cases. Not a fresh generalization measurement.'
        from scripts.evaluate_agent_upgrade import FILES
        import shutil
        hashes={f:sha(ROOT/f) for f in FILES+['helpers/reasoning_policy.py']}
        for f in hashes:
            target=out/'source'/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/f,target)
        save(out/'source-hashes.json',hashes)
    with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    settings=dict(cfg['mtp_backend'],enabled=True,port=port,startup_timeout=120,request_timeout=60)
    perf=cfg.get('performance',{});hardware=dict(n_ctx=cfg['system']['context_tokens'],n_gpu_layers=-1,
        n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),n_threads=6,flash_attn=True,swa_full=perf.get('swa_full',False))
    model=None
    def refuse():raise RuntimeError('No silent model substitution')
    try:
        model=MtpBackend(ROOT,settings,ROOT/'models'/cfg['system']['model_filename'],ROOT/'models'/cfg['system']['clip_filename'],hardware,refuse)
        sys.modules['helpers.action_observation']=compatible
        tools={m.name:m for m in (calculate,reasoning)}
        registry={n:dict(description=m.description,arguments=m.arguments) for n,m in tools.items()}
        for task in tasks:
            budget=BudgetModel(model,42);events=[];reply='';error=None;started=time.monotonic()
            def execute(name,arguments):
                result=tools[name].execute(arguments) if name in tools else 'Error: unavailable tool'
                events.append(dict(tool=name,arguments=arguments,result=result));return result
            try:reply=loop(source,budget,registry,execute)([beta_policy(),dict(role='user',content=task['prompt'])],temperature=.2,max_tokens=256,max_steps=6)
            except Exception as exc:error=f'{type(exc).__name__}: {exc}'
            grade=strict_grade(reply,task['expected']);grade['passed']=grade['passed'] and error is None
            correction['results'].append(dict(id=task['id'],category=task['category'],family=task['family'],condition='catalog',
                reply=reply,error=error,grade=grade,value_passed=answer_diagnostics(reply,task['expected'])['value_passed'] and error is None,
                completion_tokens=budget.used,events=events,calls=budget.calls,seconds=time.monotonic()-started))
            save(out/'report.json',correction);print(f'{len(correction["results"])}/{len(tasks)} catalog: {grade["passed"]}',flush=True)
            if args.compact_development and hashes!={f:sha(ROOT/f) for f in hashes}:raise RuntimeError('Frozen development source changed')
        correction['status']='completed'
    finally:
        sys.modules['helpers.action_observation']=action_observation
        if model:model.close()
        correction['server_stopped']=model is None or model.server.process.poll() is not None
        save(out/'report.json',correction)
    if correction['status']=='completed' and not args.compact_development:
        merged=dict(report,results=[r for r in report['results'] if r['condition']!='catalog']+correction['results'],
            catalog_correction=dict(reason=correction['reason'],report='catalog-correction/report.json',
                original_report_sha256=correction['original_report_sha256'],non_interleaved=True))
        from scripts.evaluate_agent_upgrade import summary
        merged['summary']=summary(merged);save(parent/'corrected-report.json',merged)
    print('Passed',sum(r['grade']['passed'] for r in correction['results']),'/',len(correction['results']),flush=True)


if __name__=='__main__':main()
