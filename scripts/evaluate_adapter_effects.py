"""Compare installed LoRA effects using one dedicated MTP server, then optionally serve desktop decisions."""
import argparse
import hashlib
import json
import socket
import sys
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.evaluate_capabilities import REASONING, json_answer
from helpers.mtp_backend import MtpBackend, ManagedServer


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--keep-alive-seconds',type=int,default=0)
    args=p.parse_args(); args.output.mkdir(exist_ok=True,parents=True)
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    settings=dict(cfg['mtp_backend'],enabled=True,port=port,startup_timeout=120,request_timeout=120)
    perf=cfg.get('performance',{})
    hardware=dict(n_ctx=cfg['system']['context_tokens'],n_gpu_layers=-1,n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),n_threads=6,flash_attn=True,swa_full=perf.get('swa_full',False))
    adapters=['coding_booster','evolved_policy','fast_weights','memory_patch']
    class AdapterServer(ManagedServer):
        def command(self):
            return super().command()+['--lora',','.join(str(ROOT/'adapters'/f'{name}.gguf') for name in adapters),'--lora-init-without-apply']
    server=AdapterServer(ROOT,settings,ROOT/'models'/cfg['system']['model_filename'],ROOT/'models'/cfg['system']['clip_filename'],hardware)
    def refuse():raise RuntimeError('Dedicated adapter backend unavailable')
    model=None
    report=dict(description='Existing adapter effects, not training or proof of learned improvement',cases=[],adapter_hashes={name:hashlib.sha256((ROOT/'adapters'/f'{name}.gguf').read_bytes()).hexdigest() for name in adapters})
    def save():(args.output/'adapter-effects.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    try:
        model=MtpBackend(ROOT,settings,server.model_path,server.clip_path,hardware,refuse,server=server)
        report.update(server_pid=server.process.pid,port=port,loaded=model.transport.json('/lora-adapters'));save()
        print(f'READY port={port} owned_pid={server.process.pid}',flush=True)
        for selected in [-1]+list(range(len(adapters))):
            name='baseline' if selected<0 else adapters[selected]
            model.transport.json('/lora-adapters',[dict(id=i,scale=1.0 if i==selected else 0.0) for i in range(len(adapters))])
            for case_id,prompt,expected in REASONING:
                response=model.create_chat_completion(messages=[dict(role='system',content='Answer with only the requested JSON value.'),dict(role='user',content=prompt)],temperature=0,seed=42,max_tokens=640)
                reply=response['choices'][0]['message'].get('content','')
                try:passed=json_answer(reply)==expected
                except Exception:passed=False
                report['cases'].append(dict(adapter=name,id=case_id,expected=expected,reply=reply,passed=passed));save()
            print(f'RESULT {name} {sum(c["passed"] for c in report["cases"] if c["adapter"]==name)}/{len(REASONING)}',flush=True)
        model.transport.json('/lora-adapters',[dict(id=i,scale=0.0) for i in range(len(adapters))])
        (args.output/'desktop-endpoint.json').write_text(json.dumps(dict(port=port,pid=server.process.pid)))
        print('Desktop decision endpoint ready with all adapters disabled.',flush=True)
        deadline=time.monotonic()+args.keep_alive_seconds
        while time.monotonic()<deadline and not (args.output/'stop-desktop-server').exists():time.sleep(.5)
    except Exception as exc:
        report['error']=f'{type(exc).__name__}: {exc}';save();raise
    finally:
        if model is not None:model.close()
        report['server_stopped']=server.process is None or server.process.poll() is not None;save()


if __name__=='__main__':main()
