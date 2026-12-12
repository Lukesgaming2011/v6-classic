"""Focused before/after probes, preferably with --standalone server ownership.

--standalone owns and closes one dedicated model server. Alternatively, run with
--parent-report while an owned file evaluation is active; that parent must remain
alive for the probes. Neither mode enables host tools.
"""
import argparse
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.evaluate_capabilities import REASONING,load_loop,json_answer,isolated_memory,prepare_http_memory
from scripts.evaluate_agentic_tasks import TimedModel
from helpers.mtp_backend import HttpTransport
from helpers import prompt_builder,memory_helpers
from helpers.response_contract import ResponseContract
from tools import calculate


def evaluate(args,transport):
    args.output.mkdir(exist_ok=False,parents=True)
    class Model:
        def create_chat_completion(self,**kwargs):return transport.json('/v1/chat/completions',kwargs)
    class Recorded(TimedModel):
        def create_chat_completion(self,**kwargs):
            reply=super().create_chat_completion(**kwargs)
            self.calls[-1]['response_format']=kwargs.get('response_format')
            return reply
    report=dict(description='Final guarded API loop, calculator available only to numeric probes. Same question/expected-answer set as raw baseline; runtime, tools and prompt verification directives have changed.',cases=[])
    def save():(args.output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    for mode,system in [('minimal','Answer with only the requested JSON value.'),('personal',prompt_builder.build_base_system_prompt(memory_helpers=memory_helpers))]:
        for name,prompt,expected in REASONING:
            registry={'calculate':dict(description=calculate.description,arguments=calculate.arguments)} if ResponseContract(prompt).kind=='number' else {}
            events=[]
            def execute(name,arguments):
                result=calculate.execute(arguments) if name=='calculate' and registry else 'Error: outside probe allowlist'
                events.append(dict(tool=name,arguments=arguments,result=result));return result
            model=Recorded(Model(),time.monotonic()+120)
            reply=load_loop(model,execute,registry)([dict(role='system',content=system),dict(role='user',content=prompt)],temperature=0,max_tokens=640,max_steps=8)
            try:passed=json_answer(reply)==expected
            except (ValueError,TypeError):passed=False
            report['cases'].append(dict(group='reasoning-'+mode,id=name,expected=expected,reply=reply,passed=passed,turns=model.calls,events=events));save()
            print(mode,name,passed,flush=True)
    folder=args.output/'memory';folder.mkdir()
    mem=isolated_memory(folder)
    mem.add_fact('The user\'s invented project codename is LANTERN-73.')
    mem.add_fact('The user\'s fictional locker code is 483196.')
    mem.add_preference('For synthetic report exports, the user prefers TSV format.')
    for name,query,expected in [('project','What is my invented project codename?','LANTERN-73'),('locker','What is my fictional locker code?','483196'),('export','Which format do I prefer for synthetic report exports?','TSV'),('corrected-project','What is my invented project codename?','LANTERN-91')]:
        if name=='corrected-project':
            data=mem.load_memory();data['user_facts']=[f.replace('LANTERN-73','LANTERN-91') for f in data['user_facts']];mem.save_memory(data);mem=isolated_memory(folder)
        messages=[dict(role='user',content=query+' Return only a JSON string.')]
        prepare_http_memory(messages,mem)
        model=Recorded(Model(),time.monotonic()+120)
        registry={'file_management':dict(description='Unavailable in this memory probe',arguments='action: read\npath: file')}
        reply=load_loop(model,lambda n,a:'Error: no tools needed',registry,True,mem)(messages,temperature=0,max_tokens=640,max_steps=5)
        try:passed=json_answer(reply)==expected
        except (ValueError,TypeError):passed=False
        report['cases'].append(dict(group='http-memory',id=name,expected=expected,reply=reply,passed=passed,turns=model.calls));save()
        print('memory',name,passed,flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent-report',type=Path)
    parser.add_argument('--standalone',action='store_true',help='Own a dedicated MTP server for the entire evaluation')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.standalone:
        import socket
        from helpers.mtp_backend import MtpBackend
        cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        settings=dict(cfg['mtp_backend'],enabled=True,port=port,startup_timeout=120,request_timeout=120)
        perf=cfg.get('performance',{})
        hardware=dict(n_ctx=cfg['system']['context_tokens'],n_gpu_layers=-1,n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),n_threads=6,flash_attn=True,swa_full=perf.get('swa_full',False))
        def refuse():raise RuntimeError('Dedicated MTP runtime unavailable; no silent fallback')
        model=MtpBackend(ROOT,settings,ROOT/'models'/cfg['system']['model_filename'],ROOT/'models'/cfg['system']['clip_filename'],hardware,refuse)
        try:evaluate(args,model.transport)
        finally:model.close()
    else:
        if not args.parent_report:parser.error('Use --standalone or provide --parent-report')
        import psutil
        parent=json.loads((args.parent_report/'report.json').read_text(encoding='utf-8'))
        process=psutil.Process(parent['server_pid']);command=process.cmdline()
        if Path(command[0]).name.lower()!='llama-server.exe':raise RuntimeError('Recorded model PID no longer owns a llama-server')
        evaluate(args,HttpTransport('http://127.0.0.1:'+command[command.index('--port')+1]))


if __name__=='__main__':main()
