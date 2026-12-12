"""Frozen fresh-instance comparison of the beta-policy agent runtime.

Conditions: prior runtime, catalog fix only, and catalog plus typed reasoning.
Runs maintained nonstream API code with actual tool schemas, beta system policy,
and only pure calculation tools. No host tools or personal memory are exposed.
"""
import argparse
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import secrets
import shutil
import socket
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.benchmark_generalization import BudgetModel,sha,save,large_sha,POLICY
from scripts.generalization_tasks import make_suite,strict_grade
from scripts.audit_generalization_oracles import solve
from helpers import agentic_loop,tool_executor,prompt_builder,action_observation
from helpers.learning_evaluation import answer_diagnostics
from helpers.mtp_backend import MtpBackend
from tools import calculate,reasoning_check

BACKUP=ROOT/'archive/backups/agent-upgrade-20261101'
FILES=['scripts/api_server.py','helpers/agentic_prompt.py','helpers/action_observation.py',
       'helpers/tool_protocol.py','Gemma 4 multimodel.py',
       'helpers/typed_reasoning.py','helpers/bounded_reasoning.py','helpers/tool_executor.py',
       'helpers/prompt_builder.py','helpers/response_contract.py','helpers/learning_evaluation.py',
       'helpers/artifact_constraints.py','helpers/coding_workflow.py','helpers/agentic_loop.py',
       'helpers/mtp_backend.py','tools/reasoning_check.py','tools/calculate.py','beta/server.py',
       'scripts/generalization_tasks.py','scripts/benchmark_generalization.py','scripts/evaluate_agent_upgrade.py']


def module(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    result=importlib.util.module_from_spec(spec);spec.loader.exec_module(result);return result


def loop(source,model,registry,execute):
    node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='run_agentic_turn')
    env=dict(_llm=model,_llm_lock=threading.Lock(),STOP_TOKENS=['<turn|>','<|turn>','<end_of_turn>','<eos>'],
        tool_executor=tool_executor,agentic_loop=agentic_loop,prompt_builder=prompt_builder,
        registered_tools=registry,execute_tool_call=execute,memory_helpers=None,_memory_ok=False,intent_router=None)
    exec(compile(ast.Module(body=[node],type_ignores=[]),'<maintained API agent>','exec'),env)
    return env['run_agentic_turn']


def beta_policy():
    # Execute the trusted source's literal policy assignment, avoiding copied
    # prompt text and avoiding startup or any real chat database access.
    tree=ast.parse((ROOT/'beta/server.py').read_text(encoding='utf-8-sig'))
    fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='model_messages')
    assignment=next(n for n in fn.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='result' for t in n.targets))
    env={'mode':'agent'}
    exec(compile(ast.Module(body=[assignment],type_ignores=[]),'<beta system policy>','exec'),env)
    return env['result'][0]


def summary(report):
    result={}
    for condition in ('before','catalog','typed'):
        rows=[r for r in report['results'] if r['condition']==condition]
        result[condition]=dict(total=len(rows),passed=sum(r['grade']['passed'] for r in rows),
            value_passed=sum(r['value_passed'] for r in rows),errors=sum(bool(r['error']) for r in rows),
            completion_tokens=sum(r['completion_tokens'] for r in rows),
            categories={c:sum(r['grade']['passed'] for r in rows if r['category']==c) for c in sorted({r['category'] for r in rows})})
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--per-category',type=int,default=6)
    parser.add_argument('--conditions',nargs='+',choices=['before','catalog','typed'],default=['before','catalog','typed'])
    parser.add_argument('--development',action='store_true')
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    hashes={f:sha(ROOT/f) for f in FILES}
    known=set()
    previous_files=list((ROOT/'logs/generalization-benchmark').glob('*/questions.json'))
    previous_files+=list((ROOT/'logs/agent-upgrade').glob('*/questions-and-oracles.json'))
    previous_files += [p.parent/'reserve-unrun.json' for p in (ROOT/'logs/generalization-benchmark').glob('*/reserve-consumed.json')]
    for path in previous_files:
        for task in json.loads(path.read_text(encoding='utf-8')):known.add(task['prompt'].strip())
    for path in (ROOT/'data/weight-training').rglob('*.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                task=json.loads(line)
                if 'prompt' in task:known.add(task['prompt'].strip())
    for path in (ROOT/'logs/experience-learning').glob('*/splits.json'):
        for group in json.loads(path.read_text(encoding='utf-8')).values():
            if isinstance(group,list):
                for task in group:
                    if isinstance(task,dict) and 'prompt' in task:known.add(task['prompt'].strip())
    seed=secrets.randbits(64)
    for _ in range(1000):
        tasks=make_suite(seed,args.per_category)
        if not any(t['prompt'].strip() in known for t in tasks):break
        seed+=1
    else:raise RuntimeError('Could not generate disjoint fresh tasks')
    if args.development:
        prior=json.loads((ROOT/'logs/agent-upgrade/fresh-20261101/questions-and-oracles.json').read_text(encoding='utf-8'))
        families=['stack-language','string-program','new-codebook','retry-state-machine','boolean-composition','fictional-unit-transfer']
        tasks=[next(t for t in prior if t['family']==f) for f in families]
    random.Random(seed).shuffle(tasks)
    save(out/'questions-and-oracles.json',tasks)
    audit=[t['id'] for t in tasks if solve(t)!=t['expected']]
    save(out/'oracle-audit.json',dict(total=len(tasks),passed=len(tasks)-len(audit),errors=audit))
    if audit:raise RuntimeError('Independent oracle audit failed')
    old_source=(BACKUP/'scripts/api_server.py').read_text(encoding='utf-8-sig')
    new_source=(ROOT/'scripts/api_server.py').read_text(encoding='utf-8-sig')
    old_guard=module(BACKUP/'helpers/action_observation.py','prior_action_guard')
    old_reasoning=module(BACKUP/'tools/reasoning_check.py','prior_reasoning_check')
    manifest=dict(generator_seed=seed,source_hashes=hashes,excluded_known_prompts=len(known),
        baseline_hashes={f:sha(BACKUP/f) for f in ['scripts/api_server.py','helpers/action_observation.py','tools/reasoning_check.py']},
        tasks_sha256=sha(out/'questions-and-oracles.json'),policy=dict(POLICY,primary_tasks=len(tasks),reserved_tasks=0,
            repeat_tasks=0,extra_repeat_seeds=[],conditions=args.conditions,development=args.development,tools=['calculate','reasoning_check'],
            scope='Beta system policy + maintained nonstream API loop + real tool catalog. No host actions, personal memory, learning, or UI automation.'))
    save(out/'frozen-manifest.json',manifest)
    for f in FILES:
        target=out/'source'/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/f,target)
    for f in manifest['baseline_hashes']:
        target=out/'before'/f;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(BACKUP/f,target)
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    settings=dict(cfg['mtp_backend'],enabled=True,port=port,startup_timeout=120,request_timeout=60)
    perf=cfg.get('performance',{});hardware=dict(n_ctx=cfg['system']['context_tokens'],n_gpu_layers=-1,
        n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),n_threads=6,flash_attn=True,swa_full=perf.get('swa_full',False))
    report=dict(status='running',results=[],model=cfg['system']['model_filename'],
        model_sha256=large_sha(ROOT/'models'/cfg['system']['model_filename']),manifest_sha256=sha(out/'frozen-manifest.json'))
    model=None
    def refuse():raise RuntimeError('Dedicated backend unavailable; no silent substitution')
    try:
        model=MtpBackend(ROOT,settings,ROOT/'models'/cfg['system']['model_filename'],ROOT/'models'/cfg['system']['clip_filename'],hardware,refuse)
        report['server_pid']=model.server.process.pid
        for index,task in enumerate(tasks):
            order=args.conditions;rotation=index%len(order);order=order[rotation:]+order[:rotation]
            for condition in order:
                sys.modules['helpers.action_observation']=action_observation if condition=='typed' else old_guard
                reasoning=reasoning_check if condition=='typed' else old_reasoning
                tools={m.name:m for m in (calculate,reasoning)}
                registry={n:dict(description=m.description,arguments=m.arguments) for n,m in tools.items()}
                budget=BudgetModel(model,42);events=[];started=time.monotonic();reply='';error=None
                def execute(name,arguments):
                    result=tools[name].execute(arguments) if name in tools else 'Error: unavailable tool'
                    events.append(dict(tool=name,arguments=arguments,result=result));return result
                try:
                    reply=loop(old_source if condition=='before' else new_source,budget,registry,execute)(
                        [beta_policy(),dict(role='user',content=task['prompt'])],temperature=.2,max_tokens=256,max_steps=6)
                except Exception as exc:error=f'{type(exc).__name__}: {exc}'
                grade=strict_grade(reply,task['expected']);grade['passed']=grade['passed'] and error is None
                report['results'].append(dict(id=task['id'],category=task['category'],family=task['family'],condition=condition,
                    reply=reply,error=error,grade=grade,value_passed=answer_diagnostics(reply,task['expected'])['value_passed'] and error is None,
                    completion_tokens=budget.used,calls=budget.calls,events=events,seconds=time.monotonic()-started))
                report['summary']=summary(report);save(out/'report.json',report)
                print(f'{len(report["results"]):03d}/{len(tasks)*len(args.conditions)} {condition} {task["family"]}: {grade["passed"]}',flush=True)
            if hashes!={f:sha(ROOT/f) for f in FILES}:raise RuntimeError('Frozen runtime changed during evaluation')
        report['status']='completed'
    except BaseException as exc:
        report['status']='interrupted';report['fatal_error']=str(exc);raise
    finally:
        sys.modules['helpers.action_observation']=action_observation
        if model:model.close()
        report['server_stopped']=model is None or model.server.process.poll() is not None
        report['source_unchanged']=hashes=={f:sha(ROOT/f) for f in FILES}
        report['summary']=summary(report);save(out/'report.json',report)
        print(json.dumps(report['summary']),flush=True)


if __name__=='__main__':main()
