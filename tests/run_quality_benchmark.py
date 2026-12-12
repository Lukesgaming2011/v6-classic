"""Run real-model context quality gates. GPU benchmark, not a unit test.

Usage: python -B tests/run_quality_benchmark.py --output RESULTS.json
Full synthetic turns are archived in a temporary database, removed on exit.
"""
import argparse
import json
import pathlib
import sys
import tempfile
import time

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=pathlib.Path)
    args=parser.parse_args()
    from llama_cpp import Llama
    from helpers import context_manager,context_matrix
    cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
    perf=cfg.get('performance',{})
    llm=Llama(model_path=str(ROOT/'models'/cfg['system']['model_filename']),n_ctx=cfg['system']['context_tokens'],
              n_gpu_layers=-1,n_batch=perf.get('n_batch',2048),n_ubatch=perf.get('n_ubatch',512),
              n_threads=6,flash_attn=True,type_k=None,type_v=None,verbose=False)
    result={'model':cfg['system']['model_filename'],'context_tokens':llm.n_ctx()}
    def history(n):
        text=('Constraint: Keep FP16 cache precision.\nDecision: Use 16384 context tokens.\n'
              'Original delivery plan: Friday. Correction: delivery is Monday; Friday is obsolete.\n'
              'Invoice ALPHA is 17 dollars. Invoice BETA is 25 dollars.\n'
              'Verified Python function: def factorial(n): return 1 if n == 0 else n * factorial(n-1).\n'
              +'\n'.join(f'Inventory item{i:04d} checksum C{i:04d}-ZETA; ordinary record.' for i in range(n)))
        return [{'role':'system','content':'Use evidence accurately; later user corrections supersede earlier statements.'},
                {'role':'user','content':text},{'role':'assistant','content':'Acknowledged the records.'},
                {'role':'user','content':'Return JSON with keys ctx (context tokens), cache (precision), delivery (corrected day), total (ALPHA plus BETA dollars), factorial0 (factorial(0)).'}]
    expected=dict(ctx=16384,cache='FP16',delivery='Monday',total=42,factorial0=1)
    def answer(messages):
        started=time.perf_counter()
        response=llm.create_chat_completion(messages=messages,max_tokens=192,temperature=0,seed=42,
                                           response_format={'type':'json_object'})
        obj=json.loads(response['choices'][0]['message']['content'])
        return dict(seconds=time.perf_counter()-started,answer=obj,
                    checks={key:obj.get(key)==value for key,value in expected.items()},usage=response['usage'])
    try:
        budget=context_manager.get_safe_context_token_budget(llm,generation_tokens=192)
        target=int(budget*.90)
        lo,hi=200,2200
        while lo<hi:
            mid=(lo+hi)//2
            if context_manager.count_prompt_tokens(history(mid),llm)<target:lo=mid+1
            else:hi=mid
        messages=history(lo)
        result['before_tokens']=context_manager.count_prompt_tokens(messages,llm)
        result['full_context']=answer(messages)
        llm.reset()
        with tempfile.TemporaryDirectory(prefix='v6_quality_') as temp:
            store=context_matrix.ArchiveStore(pathlib.Path(temp)/'archive.sqlite3')
            started=time.perf_counter()
            fitted,excluded,stats=context_matrix.fit_context(messages,budget,llm,
                raw_completion=llm.create_chat_completion,store=store)
            result['compaction_seconds']=time.perf_counter()-started
            result['compacted']=answer(fitted)
            result['compacted_messages']=len(excluded)
            _,state=context_matrix.strip_matrices(fitted,store)
            source=next(row for row in state['rows'] if row['origin']=='user')
            result['archive_intact']=store.read(source['source_id'],state['session_id'])==messages[1]
            fitted += [{'role':'assistant','content':json.dumps(result['compacted']['answer'])},
                       {'role':'user','content':'Return JSON with checksum for inventory item0173.'}]
            fitted,_,stats=context_matrix.fit_context(fitted,budget,llm,
                raw_completion=llm.create_chat_completion,store=store)
            response=llm.create_chat_completion(messages=fitted,max_tokens=64,temperature=0,
                                               response_format={'type':'json_object'})
            result['retrieval_answer']=json.loads(response['choices'][0]['message']['content'])
            result['retrieval_correct']=result['retrieval_answer'].get('checksum')=='C0173-ZETA'
        result['passed']=(all(result['full_context']['checks'].values()) and
                          all(result['compacted']['checks'].values()) and
                          result['archive_intact'] and result['retrieval_correct'])
    finally:
        llm.close()
        serialized=json.dumps(result,indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(serialized,encoding='utf-8')
        print(serialized)
    return 0 if result.get('passed') else 1

if __name__=='__main__':raise SystemExit(main())
