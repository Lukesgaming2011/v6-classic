"""Bounded GGUF metadata reads and context/KV memory estimates without loading weights."""
from functools import lru_cache
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time

MIN_CONTEXT=4096  # Practical V6 prompt + tool + answer budget, not a model training limit.
SCALARS={0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'f',7:'?',10:'Q',11:'q',12:'d'}


@lru_cache(maxsize=32)
def _metadata(path,size,modified):
    wanted=('context_length','block_count','embedding_length','attention.head_count','attention.head_count_kv',
            'attention.key_length','attention.value_length','attention.key_length_swa','attention.value_length_swa',
            'attention.sliding_window','attention.sliding_window_pattern')
    wanted+=('nextn_predict_layers','attention.kv_lora_rank')
    result={}
    with open(path,'rb') as source:
        def read(n):
            data=source.read(n)
            if len(data)!=n:raise ValueError('Truncated GGUF metadata')
            return data
        def number(fmt):return struct.unpack('<'+fmt,read(struct.calcsize('<'+fmt)))[0]
        def string(keep):
            length=number('Q')
            if length>32*1024*1024 or source.tell()+length>size:raise ValueError('Invalid GGUF string')
            if keep:return read(length).decode('utf-8',errors='replace')
            source.seek(length,1)
        def value(kind,keep):
            if kind in SCALARS:
                if keep:return number(SCALARS[kind])
                source.seek(struct.calcsize('<'+SCALARS[kind]),1);return
            if kind==8:return string(keep)
            if kind==9:
                subtype=number('I');count=number('Q')
                if count>2_000_000 or subtype==9:raise ValueError('Invalid GGUF array')
                if not keep and subtype in SCALARS:source.seek(count*struct.calcsize('<'+SCALARS[subtype]),1);return
                if keep and count>8192:raise ValueError('Model layer metadata is too large')
                if keep:return [value(subtype,True) for _ in range(count)]
                for _ in range(count):value(subtype,False)
                return None
            raise ValueError('Unsupported GGUF metadata type')
        if read(4)!=b'GGUF' or number('I') not in (2,3):raise ValueError('Unsupported GGUF header')
        number('Q');count=number('Q')
        if count>100000:raise ValueError('Invalid GGUF metadata count')
        for _ in range(count):
            name=string(True);kind=number('I')
            keep=name in ('general.architecture','general.type','general.name','tokenizer.chat_template','clip.projector_type','clip.has_vision_encoder','clip.has_audio_encoder','clip.vision.projection_dim','clip.audio.projection_dim') or any(name.endswith('.'+key) for key in wanted)
            data=value(kind,keep)
            if keep:result[name]=data
    return result


def metadata(path):
    try:
        path=Path(path);stat=path.stat();return _metadata(str(path),stat.st_size,stat.st_mtime_ns)
    except (OSError,ValueError,struct.error,OverflowError):return {}


def limits(path):
    data=metadata(path);arch=data.get('general.architecture','');maximum=data.get(arch+'.context_length')
    known=isinstance(maximum,int) and 512<=maximum<=16_777_216
    maximum=maximum if known else 16384
    minimum=min(MIN_CONTEXT,maximum)
    steps=sorted({minimum,maximum,*[v for v in (4096,8192,12288,16384,24576,32768,49152,65536,98304,131072,196608,262144,524288,1048576,2097152,4194304,8388608) if minimum<=v<=maximum]})
    return {'minimum':minimum,'maximum':maximum,'maximum_known':known,'steps':steps}


def validate_context(path,tokens):
    bounds=limits(path)
    if isinstance(tokens,bool) or not isinstance(tokens,int) or not bounds['minimum']<=tokens<=bounds['maximum']:
        raise ValueError(f"Context must be between {bounds['minimum']:,} and {bounds['maximum']:,} tokens for this model.")
    return tokens


_gpu_cache=(0,None)
def gpu_memory():
    global _gpu_cache
    if _gpu_cache[0]>time.monotonic():return _gpu_cache[1]
    capacity=None;exe=shutil.which('nvidia-smi')
    if exe:
        try:
            result=subprocess.run([exe,'--query-gpu=memory.total','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3,
                                  creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode==0:capacity=max(float(v.strip()) for v in result.stdout.splitlines())/1024
        except (OSError,ValueError,subprocess.TimeoutExpired):pass
    _gpu_cache=(time.monotonic()+30,capacity);return capacity


def runtime_config(root):
    try:return json.loads((Path(root)/'config.json').read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return {}


def kv_bytes(data,tokens,full=False,padding=0):
    arch=data.get('general.architecture','')
    def get(key,default=None):return data.get(arch+'.'+key,default)
    if get('attention.kv_lora_rank'):return None # MLA cache layout needs backend-specific measurement.
    layers=get('block_count');heads=get('attention.head_count_kv');embed=get('embedding_length');qheads=get('attention.head_count')
    keydim=get('attention.key_length',embed//qheads if isinstance(embed,int) and isinstance(qheads,int) and qheads else None)
    valuedim=get('attention.value_length',keydim);pattern=get('attention.sliding_window_pattern');window=get('attention.sliding_window',0)
    valid=isinstance(layers,int) and 0<layers<=8192 and isinstance(keydim,int) and keydim>0 and isinstance(valuedim,int) and valuedim>0 and (isinstance(heads,int) and heads>0 or isinstance(heads,list) and len(heads)==layers and all(isinstance(h,int) and h>0 for h in heads))
    if not valid:return None
    total=0
    for index in range(layers):
        swa=not full and window and isinstance(pattern,list) and len(pattern)==layers and pattern[index]
        # Reserve room for an in-flight microbatch in a bounded sliding cache.
        count=min(tokens,window+padding) if swa else tokens
        dims=(get('attention.key_length_swa',keydim)+get('attention.value_length_swa',valuedim)) if swa else keydim+valuedim
        total+=count*(heads[index] if isinstance(heads,list) else heads)*dims*2
    return total


def context_info(model,root,saved=None):
    bounds=limits(model['path']);data=metadata(model['path'])
    config=runtime_config(root);full=config.get('performance',{}).get('swa_full',False)
    base=model['size'];mtp=config.get('mtp_backend',{})
    options=model.get('options')
    if options is not None:
        draft_path=Path(options['draft']) if options.get('speculation')!='none' and options.get('draft') else None
        extras=[Path(options['projector'])] if options.get('projector') else []
        if draft_path:extras.append(draft_path)
        base+=sum(p.stat().st_size for p in extras if p.is_file())
    elif model.get('default'):
        extras=[Path(root)/'models/mmproj-BF16.gguf']
        if mtp.get('enabled',False):extras.append(Path(root)/mtp.get('draft_model','models/mtp-gemma-4-12B-it-BF16.gguf'))
        base+=sum(p.stat().st_size for p in extras if p.is_file())
    configured=config.get('system',{}).get('context_tokens',16384)
    try:current=int(saved if saved is not None else configured)
    except (ValueError,TypeError):current=min(16384,bounds['maximum'])
    current=max(bounds['minimum'],min(bounds['maximum'],current))
    bounds['steps']=sorted({*bounds['steps'],current})
    capacity=gpu_memory();choices=[]
    allowance=2.0
    budget=max(0,capacity-max(2.0,capacity*.15)) if capacity else None
    draft_data={}
    if options is not None:
        if draft_path:draft_data=metadata(draft_path)
    elif model.get('default') and mtp.get('enabled',False):draft_data=metadata(Path(root)/mtp.get('draft_model','models/mtp-gemma-4-12B-it-BF16.gguf'))
    padding=int(config.get('performance',{}).get('n_ubatch',512))
    for tokens in bounds['steps']:
        kv=kv_bytes(data,tokens,full,padding);draft=kv_bytes(draft_data,tokens,full,padding) if draft_data else 0
        estimate=round((base+kv+(draft or 0))/1024**3+allowance,2) if kv is not None else None
        if options is not None and options.get('speculation')!='none' and (not draft_data or draft is None):estimate=None
        choices.append({'tokens':tokens,'vram_gib':estimate,'kv_gib':round(kv/1024**3,2) if kv is not None else None,
                        'draft_kv_gib':round(draft/1024**3,2) if draft is not None else None,
                        'may_exceed_gpu':bool(estimate is not None and budget is not None and estimate>budget),
                        'untested_long_context':tokens>32768})
        choices[-1]['rating']='unknown' if estimate is None or budget is None else 'over-budget' if estimate>budget else 'tight' if estimate>budget*.9 else 'within-budget'
    recommended=min(16384,bounds['maximum']);fits=[c['tokens'] for c in choices if c['tokens']<=recommended and c['vram_gib'] is not None and (budget is None or c['vram_gib']<=budget)]
    recommended=max(fits) if fits else bounds['minimum']
    return {**bounds,'model_id':model['id'],'model_name':model['name'],'selected':current,'recommended':recommended,
            'choices':choices,'gpu_total_gib':capacity,'gpu_budget_gib':round(budget,2) if budget is not None else None,
            'runtime_allowance_gib':allowance,'estimate_note':'Estimate, not a measured fit: model/projector/draft weights, F16 main and draft caches, sliding-cache microbatch padding, and a 2 GiB runtime allowance. The working budget reserves at least 2 GiB or 15% of GPU capacity for headroom. Media, compute buffers, backend cache sharing and other apps can change actual use.'}
