"""Prevent reuse of a prompt prefix whose sliding-window state was evicted."""
import functools

def install_sliding_cache_guard(llm):
    if getattr(llm,'_v6_sliding_cache_guard',False) or llm.context_params.swa_full:
        return llm
    original=llm.generate
    @functools.wraps(original)
    def guarded(tokens,*args,**kwargs):
        import llama_cpp
        if kwargs.get('reset',True) and llm.n_tokens:
            memory=llama_cpp.llama_get_memory(llm._ctx.ctx)
            minimum=llama_cpp.llama_memory_seq_pos_min(memory,0) if memory else -1
            # A suffix decode needs its preceding attention window. Keep recent
            # prefix reuse only when every required position is still available.
            if minimum>0:
                prefix=0
                for old,new in zip(llm._input_ids,tokens):
                    if old!=new:break
                    prefix+=1
                metadata=getattr(llm,'metadata',{})
                architecture=metadata.get('general.architecture','gemma4')
                window=int(metadata.get(architecture+'.attention.sliding_window',llm.n_tokens))
                if prefix<minimum+window:
                    llm._ctx.kv_cache_clear()
                    llm.reset()
        yield from original(tokens,*args,**kwargs)
    llm.generate=guarded
    llm._v6_sliding_cache_guard=True
    return llm
