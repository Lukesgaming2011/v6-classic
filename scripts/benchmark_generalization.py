"""Frozen 200-task private generalization benchmark; local raw model vs V6.

One primary attempt per task/condition; 20 preselected tasks receive two additional
seeded repeatability trials. Forty reserve tasks are frozen and never evaluated.
No production fixes or retuning during this run; results are not an AGI certificate.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import secrets
import shutil
import socket
import sys
import time
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.generalization_tasks import make_suite,strict_grade
from scripts.evaluate_capabilities import load_loop
from helpers import prompt_builder,memory_helpers
from helpers.mtp_backend import MtpBackend
from tools import calculate

SOURCES=['helpers/response_contract.py','helpers/action_observation.py','helpers/artifact_constraints.py',
         'helpers/tool_executor.py','helpers/prompt_builder.py','helpers/coding_workflow.py',
         'helpers/agentic_loop.py','helpers/mtp_backend.py','tools/calculate.py','scripts/api_server.py']
POLICY={'primary_tasks':200,'reserved_tasks':40,'repeat_tasks':20,'extra_repeat_seeds':[43,44],
        'primary_seed':42,'temperature':0.2,'total_completion_tokens':512,'per_v6_call_tokens':256,
        'max_v6_calls':6,'task_seconds':60,'grading':'strict JSON syntax, type and value; no model judge',
        'wall_deadline_enforcement':'checked before calls; individual request timeout 60 seconds',
        'tools':['calculate'],'personal_memory':False,'reference_model':'deferred by user; only one local model installed'}


def dump(value):return json.dumps(value,ensure_ascii=False,indent=2)+'\n'
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def large_sha(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(8*1024*1024),b''):result.update(chunk)
    return result.hexdigest()
def hashes():return {name:sha(ROOT/name) for name in SOURCES}
def save(path,value):
    temporary=path.with_suffix('.tmp');temporary.write_text(dump(value),encoding='utf-8');temporary.replace(path)


class BudgetExceeded(RuntimeError):pass


class BudgetModel:
    def __init__(self,model,seed):
        self.model=model;self.seed=seed;self.calls=[];self.used=0;self.deadline=time.monotonic()+POLICY['task_seconds']
    def create_chat_completion(self,**kwargs):
        if time.monotonic()>self.deadline or self.used>=POLICY['total_completion_tokens']:
            raise BudgetExceeded('Fixed task time/token budget exhausted')
        kwargs.update(temperature=POLICY['temperature'],seed=self.seed)
        kwargs['max_tokens']=min(kwargs.get('max_tokens') or POLICY['total_completion_tokens'],POLICY['total_completion_tokens']-self.used)
        start=time.monotonic();reply=self.model.create_chat_completion(**kwargs)
        choice=reply['choices'][0];usage=reply.get('usage',{})
        completion=usage.get('completion_tokens')
        if not isinstance(completion,int):raise RuntimeError('Backend did not report completion-token usage; budget cannot be audited')
        self.used+=completion
        self.calls.append(dict(reply=choice['message'].get('content',''),finish_reason=choice.get('finish_reason'),
                               seconds=time.monotonic()-start,usage=usage,response_format=kwargs.get('response_format')))
        return reply


def semantic_diagnostic(reply,expected):
    """Predeclared tolerant diagnostic; never substituted for strict primary grade."""
    import re
    text=reply.strip();fences=re.findall(r'```(?:json)?\s*\n([\s\S]*?)```',text)
    if len(fences)==1:text=fences[0].strip()
    elif len(fences)>1:return False
    try:value=json.loads(text)
    except (ValueError,TypeError):return False
    if not isinstance(expected,(dict,list)) and isinstance(value,dict) and len(value)==1:value=next(iter(value.values()))
    return strict_grade(json.dumps(value),expected)['passed']


def wilson(k,n):
    if not n:return None
    z=1.96;p=k/n;denom=1+z*z/n;center=(p+z*z/(2*n))/denom
    radius=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denom
    return [max(0,center-radius),min(1,center+radius)]


def summarize(report,out):
    primary=[r for r in report['results'] if r['trial']=='primary']
    summary={}
    for condition in ('raw','v6'):
        rows=[r for r in primary if r['condition']==condition];n=len(rows);k=sum(r['grade']['passed'] for r in rows)
        categories={}
        for category in sorted({r['category'] for r in rows}):
            group=[r for r in rows if r['category']==category]
            categories[category]={'passed':sum(r['grade']['passed'] for r in group),'total':len(group)}
        summary[condition]=dict(passed=k,total=n,accuracy=k/n if n else None,approximate_wilson_95=wilson(k,n),
                                semantic_diagnostic_passed=sum(r['semantic_diagnostic'] for r in rows),
                                valid_json=sum(r['grade']['valid_json'] for r in rows),categories=categories,
                                completion_tokens=sum(r['completion_tokens'] for r in rows),
                                wall_seconds=sum(r['seconds'] for r in rows))
    raw={r['id']:r for r in primary if r['condition']=='raw'};v6={r['id']:r for r in primary if r['condition']=='v6'}
    matched=set(raw)&set(v6);wins=sum(not raw[k]['grade']['passed'] and v6[k]['grade']['passed'] for k in matched)
    losses=sum(raw[k]['grade']['passed'] and not v6[k]['grade']['passed'] for k in matched)
    report['summary']=dict(conditions=summary,paired=dict(n=len(matched),v6_wins=wins,v6_losses=losses,
                             accuracy_difference=(wins-losses)/len(matched) if matched else None),
                           repeat_trials_completed=sum(r['trial']!='primary' for r in report['results']))
    if matched:
        families={r['family'] for r in raw.values()};families=sorted(families)
        cluster_diffs={f:[int(v6[k]['grade']['passed'])-int(raw[k]['grade']['passed']) for k in matched if raw[k]['family']==f] for f in families}
        rng=random.Random(98035);samples=[]
        for _ in range(1000):
            values=[x for f in rng.choices(families,k=len(families)) for x in cluster_diffs[f]]
            if values:samples.append(sum(values)/len(values))
        samples.sort()
        if samples:report['summary']['paired']['family_cluster_bootstrap_95']=[samples[int(.025*len(samples))],samples[min(len(samples)-1,int(.975*len(samples)))]]
    repeats=[]
    for condition in ('raw','v6'):
        by_id={}
        for row in report['results']:
            if row['condition']==condition and row['id'] in report['repeat_ids']:by_id.setdefault(row['id'],[]).append(row)
        complete=[rows for rows in by_id.values() if len(rows)==3]
        repeats.append(dict(condition=condition,tasks_completed=len(complete),passed_all_three=sum(all(r['grade']['passed'] for r in rows) for rows in complete),
                            trials_passed=sum(r['grade']['passed'] for rows in complete for r in rows),trials_total=len(complete)*3))
    report['summary']['repeatability']=repeats
    save(out/'report.json',report)
    lines=['# V6: frozen private generalization benchmark','',
           f'Status: {report["status"]}. Primary results recorded: {len(primary)}/400. Extra repeat results: {report["summary"]["repeat_trials_completed"]}/80.','',
           'Custom procedural benchmark: 200 fresh instances across 20 designed task families; not an official ARC-AGI, GAIA, SWE-bench score or AGI certification. Forty additional tasks remain reserved and unrun.','',
           '| Condition | Strict pass | Value diagnostic | Valid JSON | Completion tokens |','|---|---:|---:|---:|---:|']
    for condition in ('raw','v6'):
        s=summary[condition]
        lines.append(f'| {condition} | {s["passed"]}/{s["total"]} | {s["semantic_diagnostic_passed"]}/{s["total"]} | {s["valid_json"]}/{s["total"]} | {s["completion_tokens"]} |')
    lines+=['','| Category | Raw | V6 |','|---|---:|---:|']
    for category in sorted(set(summary['raw']['categories'])|set(summary['v6']['categories'])):
        cells=[]
        for condition in ('raw','v6'):
            s=summary[condition]['categories'].get(category,{'passed':0,'total':0});cells.append(f'{s["passed"]}/{s["total"]}')
        lines.append(f'| {category} | {cells[0]} | {cells[1]} |')
    lines+=['',f'On {len(matched)} matched primary cases, V6 gained {wins} and lost {losses}.', '',
            '## Interpretation and limits','',
            '- The raw condition uses the same model without tools and a minimal JSON-answer prompt. V6 uses the maintained API loop, personal base/user rules and only the pure calculator. The complete host tool catalog and personal memory are disabled.',
            '- Both conditions receive the identical task text, model weights, temperature, seed and 512-token total completion budget. V6 can distribute its tokens across up to six calls; raw uses one. Tool observations and larger policy prompts add input/computation overhead, reported separately through call logs.',
            '- Questions and expected answers were frozen before inference. No V6 production code is tuned during the benchmark, and failed tasks are never rerun selectively. Repeats use 20 preselected tasks with two extra seeds; primary scores always use the first trial.',
            '- The evaluator has expected answers. Model messages contain only the question and condition-specific policy/tool instructions. The calculator cannot read the answer key, files, network or shell.',
            '- Value diagnostics tolerate one markdown JSON fence and an unambiguous single-field scalar wrapper. They do not replace strict syntax/type/value grades.',
            '- Wilson intervals are approximate task-level intervals; instances share designed families. Family-cluster bootstrap estimates describe variation within this suite, not universal intelligence.',
            '- Novel numeric seeds and symbols do not make the underlying task families wholly novel. This tests bounded transfer/generalization within designed families, not open-ended discovery.',
            '- Recovery tasks are reasoning about supplied retry/idempotency scenarios; they are not live browser/desktop recovery. No generated code execution, web research, real learning, human comparison or independent reference model is evaluated.',
            '- The reserve file is generated but excluded from all inference. Inspecting or tuning on it would spend that holdout; create a new reserve afterward.',
            '- A perfect score would establish success only on this distribution. An overall failure remains in the report even if JSON formatting, arithmetic or task interpretation explains it.','',
            'Full outputs, per-call usage, tool events, run policy, generator and frozen source hashes are retained locally. No private prompt text or API keys are copied into the report.','']
    (out/'report.md').write_text('\n'.join(lines),encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',action='store_true');parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if not args.run:parser.error('Use --run to freeze tasks and execute both local conditions')
    out=(args.output or ROOT/'logs/generalization-benchmark'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')).resolve()
    out.mkdir(parents=True,exist_ok=False)
    seed=secrets.randbits(64);all_tasks=make_suite(seed,24);seen={};primary=[];reserve=[]
    for task in all_tasks:
        index=seen.get(task['category'],0);seen[task['category']]=index+1
        (primary if index<20 else reserve).append(task)
    assert len(primary)==200 and len(reserve)==40
    rng=random.Random(seed^0x98f4);rng.shuffle(primary)
    repeat_ids=[]
    for category in sorted(seen):
        group=[t for t in primary if t['category']==category]
        for family in sorted({t['family'] for t in group}):repeat_ids.append(next(t['id'] for t in group if t['family']==family))
    save(out/'questions.json',[{k:v for k,v in t.items() if k!='expected'} for t in primary])
    save(out/'answer-key.json',primary);save(out/'reserve-unrun.json',reserve)
    manifest=dict(policy=POLICY,generator_seed=seed,source_hashes=hashes(),harness_sha256=sha(__file__),
                  generator_sha256=sha(ROOT/'scripts/generalization_tasks.py'),questions_sha256=sha(out/'questions.json'),
                  answers_sha256=sha(out/'answer-key.json'),reserve_sha256=sha(out/'reserve-unrun.json'),repeat_ids=repeat_ids)
    save(out/'frozen-manifest.json',manifest)
    for name in SOURCES+['scripts/generalization_tasks.py','scripts/benchmark_generalization.py']:
        target=out/'source'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,target)
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    personal=prompt_builder.build_base_system_prompt(memory_helpers=memory_helpers)
    report=dict(status='running',started=datetime.now(timezone.utc).isoformat(),policy=POLICY,manifest_sha256=sha(out/'frozen-manifest.json'),
                model=cfg['system']['model_filename'],personal_prompt_sha256=hashlib.sha256(personal.encode()).hexdigest(),
                repeat_ids=repeat_ids,results=[])
    report['model_sha256']=large_sha(ROOT/'models'/cfg['system']['model_filename'])
    summarize(report,out);print('REPORT',out,flush=True)
    with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    settings=dict(cfg['mtp_backend'],enabled=True,port=port,startup_timeout=120,request_timeout=60)
    perf=cfg.get('performance',{});hardware=dict(n_ctx=cfg['system']['context_tokens'],n_gpu_layers=-1,
         n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),n_threads=6,flash_attn=True,swa_full=perf.get('swa_full',False))
    def refuse():raise RuntimeError('Dedicated MTP unavailable; no silent runtime substitution')
    model=None
    try:
        model=MtpBackend(ROOT,settings,ROOT/'models'/cfg['system']['model_filename'],ROOT/'models'/cfg['system']['clip_filename'],hardware,refuse)
        report['server_pid']=model.server.process.pid;report['hardware']=hardware
        registry={'calculate':dict(description=calculate.description,arguments=calculate.arguments)}
        schedule=[(task,'primary',42) for task in primary]
        schedule += [(task,f'repeat-{seed}',seed) for seed in POLICY['extra_repeat_seeds'] for task in primary if task['id'] in repeat_ids]
        for index,(task,trial,trial_seed) in enumerate(schedule):
            conditions=['raw','v6'] if index%2==0 else ['v6','raw']
            for condition in conditions:
                budget=BudgetModel(model,trial_seed);events=[];started=time.monotonic();reply='';error=None
                def execute(name,arguments):
                    if time.monotonic()>budget.deadline:raise BudgetExceeded('Tool deadline exceeded')
                    result=calculate.execute(arguments) if name=='calculate' else 'Error: benchmark allows calculate only'
                    events.append(dict(tool=name,arguments=arguments,result=result));return result
                try:
                    messages=[dict(role='system',content='Answer with only the requested JSON value. Do not use tools.' if condition=='raw' else personal),dict(role='user',content=task['prompt'])]
                    if condition=='raw':reply=budget.create_chat_completion(messages=messages,max_tokens=512)['choices'][0]['message'].get('content','')
                    else:reply=load_loop(budget,execute,registry)(messages,temperature=POLICY['temperature'],max_tokens=256,max_steps=POLICY['max_v6_calls'])
                except Exception as exc:error=f'{type(exc).__name__}: {exc}'
                grade=strict_grade(reply,task['expected'])
                if error:grade['passed']=False
                row=dict(id=task['id'],category=task['category'],family=task['family'],trial=trial,seed=trial_seed,condition=condition,
                         reply=reply,error=error,grade=grade,semantic_diagnostic=semantic_diagnostic(reply,task['expected']) and error is None,
                         completion_tokens=budget.used,seconds=time.monotonic()-started,calls=budget.calls,events=events)
                report['results'].append(row)
                # Checkpoint each completed condition; full report/intervals every paired case.
                with (out/'results.jsonl').open('a',encoding='utf-8') as stream:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
                if len(report['results'])%2==0:summarize(report,out)
                print(f'{len(report["results"]):03d}/480 {trial} {task["id"]} {condition}: {"PASS" if grade["passed"] else "FAIL"} tokens={budget.used}',flush=True)
            if hashes()!=manifest['source_hashes']:raise RuntimeError('Frozen V6 source changed during evaluation; stop rather than mix versions')
        report['status']='completed'
    except BaseException as exc:
        report['status']='interrupted';report['fatal_error']=f'{type(exc).__name__}: {exc}';raise
    finally:
        if model is not None:model.close()
        report['ended']=datetime.now(timezone.utc).isoformat();report['source_unchanged']=hashes()==manifest['source_hashes']
        report['server_stopped']=model is None or model.server.process.poll() is not None
        summarize(report,out)


if __name__=='__main__':main()
