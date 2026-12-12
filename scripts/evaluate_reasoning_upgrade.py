"""Development regression or single-use frozen reserve comparison.

No task generator or expected answer is reachable from either allowed tool.
Reserve: compares previous calculator-only guard to upgraded guard on identical
questions, budgets and model. Does not claim a raw-model or AGI comparison.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import socket
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.benchmark_generalization import BudgetModel,POLICY,sha,save,large_sha
from scripts.generalization_tasks import strict_grade
from scripts.evaluate_capabilities import load_loop
from helpers import prompt_builder,memory_helpers,action_observation
from helpers.mtp_backend import MtpBackend
from tools import calculate,reasoning_check

BASE=ROOT/'logs/generalization-benchmark/20261017T210433Z'
FILES=['helpers/action_observation.py','helpers/bounded_reasoning.py','tools/reasoning_check.py',
       'tools/calculate.py','helpers/response_contract.py','helpers/tool_executor.py',
       'helpers/prompt_builder.py','scripts/api_server.py','scripts/evaluate_reasoning_upgrade.py',
       'helpers/artifact_constraints.py','helpers/coding_workflow.py','helpers/agentic_loop.py',
       'helpers/mtp_backend.py','scripts/evaluate_capabilities.py','scripts/benchmark_generalization.py']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reserve',action='store_true')
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    # Freeze code BEFORE opening reserve. Refuse a second reserve evaluation.
    manifest={f:sha(ROOT/f) for f in FILES}
    for f in FILES:
        target=out/'source'/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/f,target)
    save(out/'frozen-policy.json',dict(sources=manifest,policy=POLICY,
         conditions=['previous','upgraded'] if args.reserve else ['upgraded'],
         task_source_sha256=sha(BASE/('reserve-unrun.json' if args.reserve else 'answer-key.json'))))
    if args.reserve:
        marker=BASE/'reserve-consumed.json'
        with marker.open('x',encoding='utf-8') as stream:json.dump({'output':str(out),'policy_sha256':sha(out/'frozen-policy.json')},stream)
        tasks=json.loads((BASE/'reserve-unrun.json').read_text(encoding='utf-8'))
        from scripts.audit_generalization_oracles import solve
        errors=[t['id'] for t in tasks if solve(t)!=t['expected']]
        save(out/'oracle-audit.json',dict(audited=len(tasks),passed=len(tasks)-len(errors),errors=errors))
        if errors:raise RuntimeError('Reserve oracle audit failed; do not run invalid tasks')
    else:
        all_tasks=json.loads((BASE/'answer-key.json').read_text(encoding='utf-8'))
        counts={};tasks=[]
        for t in all_tasks:
            count=counts.get(t['family'],0)
            if count<2:tasks.append(t);counts[t['family']]=count+1
    spec=importlib.util.spec_from_file_location('previous_guard',BASE/'source/helpers/action_observation.py')
    previous=importlib.util.module_from_spec(spec);spec.loader.exec_module(previous)
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    personal=prompt_builder.build_base_system_prompt(memory_helpers=memory_helpers)
    with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    settings=dict(cfg['mtp_backend'],enabled=True,port=port,startup_timeout=120,request_timeout=60)
    perf=cfg.get('performance',{});hardware=dict(n_ctx=cfg['system']['context_tokens'],n_gpu_layers=-1,
         n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),n_threads=6,flash_attn=True,swa_full=perf.get('swa_full',False))
    def refuse():raise RuntimeError('No silent model substitution')
    report=dict(status='running',reserve=args.reserve,results=[],model=cfg['system']['model_filename'],
                model_sha256=large_sha(ROOT/'models'/cfg['system']['model_filename']))
    model=None
    try:
        model=MtpBackend(ROOT,settings,ROOT/'models'/cfg['system']['model_filename'],ROOT/'models'/cfg['system']['clip_filename'],hardware,refuse)
        for index,task in enumerate(tasks):
            conditions=(['previous','upgraded'] if index%2==0 else ['upgraded','previous']) if args.reserve else ['upgraded']
            for condition in conditions:
                sys.modules['helpers.action_observation']=previous if condition=='previous' else action_observation
                modules=[calculate] if condition=='previous' else [calculate,reasoning_check]
                registry={m.name:dict(description=m.description,arguments=m.arguments) for m in modules}
                allowed={m.name:m.execute for m in modules};events=[];budget=BudgetModel(model,42);start=time.monotonic();reply='';error=None
                def execute(name,arguments):
                    result=allowed[name](arguments) if name in allowed else 'Error: unavailable tool'
                    events.append(dict(tool=name,arguments=arguments,result=result));return result
                try:
                    reply=load_loop(budget,execute,registry)([dict(role='system',content=personal),dict(role='user',content=task['prompt'])],
                           temperature=.2,max_tokens=256,max_steps=6)
                except Exception as exc:error=f'{type(exc).__name__}: {exc}'
                grade=strict_grade(reply,task['expected'])
                if error:grade['passed']=False
                report['results'].append(dict(id=task['id'],family=task['family'],condition=condition,reply=reply,error=error,
                    grade=grade,events=events,calls=budget.calls,completion_tokens=budget.used,seconds=time.monotonic()-start))
                save(out/'report.json',report)
                print(f'{len(report["results"])} {condition} {task["family"]}: {grade["passed"]}',flush=True)
            if manifest!={f:sha(ROOT/f) for f in FILES}:raise RuntimeError('Frozen source changed')
        report['status']='completed'
    finally:
        sys.modules['helpers.action_observation']=action_observation
        if model:model.close()
        report['server_stopped']=model is None or model.server.process.poll() is not None
        report['source_unchanged']=manifest=={f:sha(ROOT/f) for f in FILES}
        report['summary']={c:dict(passed=sum(r['grade']['passed'] for r in report['results'] if r['condition']==c),
            total=sum(r['condition']==c for r in report['results'])) for c in {r['condition'] for r in report['results']}}
        save(out/'report.json',report)
        print(json.dumps(report['summary']),flush=True)


if __name__=='__main__':main()
