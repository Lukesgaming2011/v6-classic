"""Complete paired memory/integration evidence against an already owned evaluation server."""
import argparse
import ast
import json
import sys
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.evaluate_capabilities import isolated_memory,prepare_http_memory,load_loop,json_answer
from scripts import evaluate_agentic_tasks as files
from helpers.mtp_backend import HttpTransport


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output
    endpoint=json.loads((out/'desktop-endpoint.json').read_text())
    transport=HttpTransport(f'http://127.0.0.1:{endpoint["port"]}')
    class Model:
        def create_chat_completion(self,**kwargs):return transport.json('/v1/chat/completions',kwargs)
    model=Model()
    mem=isolated_memory(out/'memory')
    registry={'file_management':dict(description='Sandboxed file operations',arguments=files.TOOL_SCHEMA)}
    results=[]
    for name,query,expected in [('project','What is my invented project codename?','LANTERN-73'),('locker','What is my fictional locker code?','483196'),('export','Which format do I prefer for synthetic report exports?','TSV')]:
        messages=[dict(role='user',content=query+' Answer using the stored memory; return only a JSON string.')]
        prepare_http_memory(messages,mem)
        recalled=any(expected in str(m.get('content','')) for m in messages if m['role']=='system')
        timed=files.TimedModel(model,time.monotonic()+120)
        reply=load_loop(timed,lambda n,a:'Error: no tools needed',registry,True,mem)(messages,temperature=0,max_tokens=640,max_steps=4)
        try:actual=json_answer(reply);passed=actual==expected
        except Exception:actual=None;passed=False
        results.append(dict(id=name,expected=expected,actual=actual,reply=reply,passed=passed,retrieved_expected=recalled,turns=timed.calls))
    # Actual memory replacement/persistence API, fresh module/index after updating the private store.
    stored=mem.load_memory()
    stored['user_facts']=[fact.replace('LANTERN-73','LANTERN-91') for fact in stored['user_facts']]
    mem.save_memory(stored)
    mem=isolated_memory(out/'memory')
    query='What is my invented project codename? Return only a JSON string.'
    messages=[dict(role='user',content=query)];prepare_http_memory(messages,mem)
    reply=load_loop(files.TimedModel(model,time.monotonic()+120),lambda n,a:'Error: no tools needed',registry,True,mem)(messages,temperature=0,max_tokens=640,max_steps=4)
    try:passed=json_answer(reply)=='LANTERN-91'
    except Exception:passed=False
    results.append(dict(id='corrected-persistent-project',expected='LANTERN-91',reply=reply,passed=passed))
    (out/'memory-http-integration.json').write_text(json.dumps(dict(description='Actual HTTP memory-preparation AST stage and maintained nonstream API loop, isolated persisted synthetic memory, actual personal base rules; HTTP transport itself is not exercised.',cases=results),indent=2),encoding='utf-8')
    print(json.dumps([{k:v for k,v in r.items() if k!='turns'} for r in results],indent=2))


if __name__=='__main__':main()
