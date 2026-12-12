"""Real QLoRA optimizer updates with baseline/after held-out behavioral checks.

Uses a locally prepared, pinned Hugging Face checkpoint. Does not alter GGUF
weights, load adapters into V6, or count training loss as a reasoning score.
"""
import argparse
from contextlib import nullcontext
import hashlib
import json
import math
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from helpers.learning_evaluation import ensure_disjoint,paired_summary,answer_diagnostics
from helpers.response_contract import ResponseContract
from scripts.generalization_tasks import strict_grade

SYSTEM='Solve the current problem. Return exactly its requested JSON answer, without explanation.'


def read_data(plan):
    splits={}
    for split,entry in plan['data'].items():
        path=Path(entry['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:
            raise ValueError('Prepared '+split+' data changed')
        cases=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
        for case in cases: json.loads(case['answer'])
        splits[split]=cases
    ensure_disjoint(splits)
    return splits


def encode_example(tokenizer,case,max_length):
    messages=[dict(role='system',content=case.get('system',SYSTEM)),dict(role='user',content=case['prompt'])]
    # Gemma's generation prefix includes an empty thought channel that a rendered
    # completed assistant message omits. Train on the EXACT inference prefix.
    text=tokenizer.apply_chat_template(messages,tokenize=False,add_generation_prompt=True,enable_thinking=False)
    if not tokenizer.eos_token: raise ValueError('Tokenizer has no answer termination token')
    prefix=tokenizer(text,add_special_tokens=False)['input_ids']
    full=tokenizer(text+case['answer']+tokenizer.eos_token,add_special_tokens=False)['input_ids']
    if full[:len(prefix)]!=prefix or len(full)<=len(prefix):
        raise ValueError('Chat template cannot provide a trustworthy assistant-only loss mask')
    if len(full)>max_length: raise ValueError('Training example exceeds max length; no silent answer truncation')
    return dict(input_ids=full,attention_mask=[1]*len(full),labels=[-100]*len(prefix)+full[len(prefix):])


def score_result(reply, expected, field=None):
    if field is None:
        return answer_diagnostics(reply, expected)['value_passed']
    contract = ResponseContract()
    contract.kind = 'object'
    parsed = strict_grade(contract.normalize(reply), expected)
    actual = parsed['actual']
    return (isinstance(actual, dict) and field in actual
            and strict_grade(json.dumps(actual[field]), expected[field])['passed'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared',type=Path,default=ROOT/'data/weight-training/gemma4-first-run/preparation.json')
    parser.add_argument('--output',type=Path,default=ROOT/'adapters/weight-training-candidate')
    parser.add_argument('--steps',type=int,default=40)
    parser.add_argument('--max-length',type=int,default=512)
    parser.add_argument('--generation-tokens',type=int,default=128)
    parser.add_argument('--rank',type=int,default=8)
    parser.add_argument('--learning-rate',type=float,default=5e-5)
    parser.add_argument('--check-only',action='store_true')
    args=parser.parse_args()
    if args.steps<1 or args.rank<1 or args.max_length<64 or args.generation_tokens<1 or not 0<args.learning_rate<.01:
        parser.error('Invalid training budget')
    plan=json.loads(args.prepared.read_text(encoding='utf-8'));splits=read_data(plan)
    checkpoint=Path(plan['checkpoint']);config=json.loads((checkpoint/'config.json').read_text(encoding='utf-8'))
    import importlib.util
    missing=[name for name in ('peft','bitsandbytes','accelerate','transformers') if importlib.util.find_spec(name) is None]
    if missing: raise RuntimeError('Missing training dependencies: '+', '.join(missing)+'. Run scripts/setup_weight_training.ps1.')
    import torch
    import transformers
    architecture=config['architectures'][0]
    model_class=getattr(transformers,architecture,None)
    if model_class is None: raise RuntimeError('Training environment does not support '+architecture)
    if not torch.cuda.is_available(): raise RuntimeError('QLoRA requires an available CUDA device')
    weight_files=list(checkpoint.glob('*.safetensors'))
    check=dict(architecture=architecture,transformers=transformers.__version__,cuda=torch.cuda.get_device_name(0),
               weights_present=bool(weight_files),split_sizes={k:len(v) for k,v in splits.items()},revision=plan['revision'])
    print(json.dumps(check,indent=2),flush=True)
    if args.check_only: return
    if not weight_files: raise RuntimeError('Checkpoint weights missing: run prepare_weight_training.py --download')
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    from peft import LoraConfig,get_peft_model,prepare_model_for_kbit_training
    random.seed(42);torch.manual_seed(42)
    tokenizer=transformers.AutoTokenizer.from_pretrained(checkpoint,local_files_only=True,trust_remote_code=False)
    examples=[encode_example(tokenizer,case,args.max_length) for case in splits['train']]
    random.shuffle(examples)
    dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    quant=transformers.BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',
               bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=dtype)
    base=model_class.from_pretrained(checkpoint,local_files_only=True,trust_remote_code=False,
               quantization_config=quant,device_map={'':0},dtype=dtype,attn_implementation='sdpa')
    # Choose existing text-layer attention projections, excluding multimodal encoders.
    targets=[name for name,module in base.named_modules() if '.layers.' in name
             and name.endswith(('.q_proj','.v_proj')) and not any(s in name for s in ('vision','audio'))]
    if not targets: raise RuntimeError('No supported text attention projections found')
    report=dict(status='baseline',check=check,preparation_sha256=hashlib.sha256(args.prepared.read_bytes()).hexdigest(),
                settings=vars(args).copy(),rows=[],losses=[],targets=targets,activated=False)
    report['settings']={k:str(v) if isinstance(v,Path) else v for k,v in report['settings'].items()}
    def save(): (out/'training-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    def evaluate(model,condition):
        model.eval()
        for split in ('validation','test'):
            for case in splits[split]:
                error=None;reply=''
                try:
                    text=tokenizer.apply_chat_template([dict(role='system',content=case.get('system',SYSTEM)),dict(role='user',content=case['prompt'])],
                            tokenize=False,add_generation_prompt=True,enable_thinking=False)
                    inputs=tokenizer(text,return_tensors='pt',add_special_tokens=False).to('cuda')
                    with torch.no_grad(), (model.disable_adapter() if condition=='baseline' else nullcontext()):
                        result=model.generate(**inputs,do_sample=False,max_new_tokens=args.generation_tokens,use_cache=True)
                    reply=tokenizer.decode(result[0,inputs['input_ids'].shape[1]:],skip_special_tokens=True).strip()
                except torch.cuda.OutOfMemoryError: raise
                except Exception as exc: error=f'{type(exc).__name__}: {exc}'
                passed=strict_grade(reply,json.loads(case['answer']))['passed'] and error is None
                result_passed=score_result(reply,json.loads(case['answer']),case.get('score_field'))
                report['rows'].append(dict(id=split+'-'+case['id'],split=split,category=case['category'],
                    family=case['family'],condition=condition,reply=reply,passed=passed,error=error,
                    value_passed=result_passed and error is None))
                save();print(f'{condition} {split} {case["id"]}: {passed}',flush=True)
    try:
        base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,
                       gradient_checkpointing_kwargs={'use_reentrant':False})
        model=get_peft_model(base,LoraConfig(r=args.rank,lora_alpha=args.rank*2,lora_dropout=.05,
                       target_modules=targets,bias='none'))
        model.config.use_cache=True
        evaluate(model,'baseline')
        model.config.use_cache=False
        parameters=[p for p in model.parameters() if p.requires_grad]
        if not parameters: raise RuntimeError('No trainable adapter parameters')
        before=[p.detach().cpu().clone() for p in parameters]
        optimizer=torch.optim.AdamW(parameters,lr=args.learning_rate)
        model.train();report['status']='training'
        for step in range(args.steps):
            case=examples[step%len(examples)]
            batch={k:torch.tensor([v],device='cuda') for k,v in case.items()}
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=dtype): loss=model(**batch).loss
            if not torch.isfinite(loss): raise ValueError('Nonfinite training loss')
            loss.backward();torch.nn.utils.clip_grad_norm_(parameters,1.0,error_if_nonfinite=True);optimizer.step()
            report['losses'].append(float(loss.detach().cpu()));save()
            print(f'optimizer step {step+1}/{args.steps}: {report["losses"][-1]:.4f}',flush=True)
        report['changed_parameters']=sum(not torch.equal(old,p.detach().cpu()) for old,p in zip(before,parameters))
        if not report['changed_parameters']: raise RuntimeError('Optimizer produced no weight updates')
        model.save_pretrained(out/'peft-adapter',safe_serialization=True);tokenizer.save_pretrained(out/'peft-adapter')
        # Evaluation is fresh per prompt with no persistent cache or retrieved experience.
        model.config.use_cache=True;evaluate(model,'learned')
        report['summary']={split:paired_summary([r for r in report['rows'] if r['split']==split]) for split in ('validation','test')}
        report['value_diagnostic']={split:paired_summary([dict(r,passed=r['value_passed']) for r in report['rows'] if r['split']==split]) for split in ('validation','test')}
        report['status']='completed'
        report['scope']='Real optimizer updates; scores apply to this fresh within-family suite. Adapter remains inactive.'
    except Exception as exc:
        report.update(status='failed',error=f'{type(exc).__name__}: {exc}');raise
    finally: save()
    print(json.dumps(report['summary'],indent=2))


if __name__=='__main__': main()
