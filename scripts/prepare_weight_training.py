"""Freeze a matching checkpoint revision and disjoint oracle-labelled data.

Preparation downloads metadata only. --download additionally fetches the pinned
weights into a separate training directory; never replaces the inference GGUF.
"""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from helpers.learning_evaluation import ensure_disjoint
from scripts.generalization_tasks import make_suite

MODEL='google/gemma-4-12B-it'
FAMILIES={'stack-language','string-program','relational-order','boolean-composition',
          'fictional-unit-transfer','new-codebook'}


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare_data(out,seed):
    splits={}
    seen=set()
    for index,(name,count) in enumerate((('train',20),('validation',4),('test',6))):
        cases=make_suite(seed+index*100003,per_category=count)
        # Retain unrelated uncertainty/evidence cases to measure collateral damage.
        if name=='train': cases=[t for t in cases if t['family'] in FAMILIES]
        else: cases=[t for t in cases if t['family'] in FAMILIES or t['category'] in ('evidence','uncertainty')]
        # Some small task spaces repeat across independent seeds. Exclude those
        # prompts before inference rather than silently leaking a training case.
        cases=[t for t in cases if t['prompt'] not in seen]
        seen.update(t['prompt'] for t in cases)
        splits[name]=cases
    ensure_disjoint(splits)
    paths={}
    for name,cases in splits.items():
        path=out/(name+'.jsonl')
        path.write_text(''.join(json.dumps(dict(id=t['id'],family=t['family'],category=t['category'],
            prompt=t['prompt'],answer=json.dumps(t['expected'],ensure_ascii=False,separators=(',',':'))),ensure_ascii=False)+'\n'
            for t in cases),encoding='utf-8')
        paths[name]=dict(path=str(path),sha256=digest(path),count=len(cases))
    return paths


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'data/weight-training/gemma4-first-run')
    parser.add_argument('--download',action='store_true')
    parser.add_argument('--ranged-download',action='store_true',help='Resumable ranges if the Hub bulk transfer stalls')
    parser.add_argument('--seed',type=int)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    manifest=out/'preparation.json'
    if manifest.exists():
        plan=json.loads(manifest.read_text(encoding='utf-8'))
        if any(digest(entry['path'])!=entry['sha256'] for entry in plan['data'].values()):
            raise ValueError('Prepared data changed; use a fresh output directory')
    else:
        seed=args.seed if args.seed is not None else secrets.randbits(30)
        plan=dict(model=MODEL,seed=seed,data=prepare_data(out,seed),status='data-prepared',
                  activation='Candidate PEFT adapter only; no inference model replacement or automatic activation.')
    from huggingface_hub import HfApi,snapshot_download
    if not plan.get('revision') or (args.ranged_download and not plan.get('weights')):
        info=HfApi().model_info(MODEL,revision=plan.get('revision'),files_metadata=True)
        plan.update(revision=info.sha,weight_bytes=sum(s.size or 0 for s in info.siblings if s.rfilename.endswith('.safetensors')))
        plan['weights']=[dict(name=s.rfilename,size=s.size,sha256=s.lfs.sha256)
                         for s in info.siblings if s.rfilename.endswith('.safetensors') and s.lfs]
    checkpoint=out/'checkpoint'
    plan['checkpoint']=str(checkpoint)
    manifest.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8')
    patterns=['config.json','generation_config.json','tokenizer*','special_tokens_map.json','chat_template*','*.model']
    if args.download or args.ranged_download:
        remaining=plan['weight_bytes'] if not (checkpoint/'model.safetensors').is_file() else 0
        if shutil.disk_usage(out).free < remaining+5*2**30: raise RuntimeError('Not enough free disk for checkpoint plus working space')
        if not args.ranged_download: patterns+=['*.safetensors','*.safetensors.index.json']
    try:
        snapshot_download(MODEL,revision=plan['revision'],local_dir=checkpoint,allow_patterns=patterns,max_workers=2)
        if args.ranged_download:
            from helpers.checkpoint_download import download
            for weight in plan['weights']:
                url=f'https://huggingface.co/{MODEL}/resolve/{plan["revision"]}/{weight["name"]}?download=true'
                last=[-1]
                def progress(done,total):
                    if done//2**30!=last[0] or done==total:
                        last[0]=done//2**30
                        print(f'checkpoint: {done/2**30:.2f}/{total/2**30:.2f} GiB',flush=True)
                download(url,checkpoint/weight['name'],weight['size'],weight['sha256'],workers=8,progress=progress)
        plan['status']='checkpoint-downloaded' if args.download or args.ranged_download else 'download-prepared'
        plan['config_sha256']=digest(checkpoint/'config.json')
    finally:
        manifest.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(status=plan['status'],model=MODEL,revision=plan['revision'],
        weight_gib=round(plan['weight_bytes']/2**30,2),data=plan['data']),indent=2))


if __name__=='__main__': main()
