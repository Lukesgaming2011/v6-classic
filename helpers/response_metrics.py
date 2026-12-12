"""Monotonic response timing and backend token evaluation measurements."""
def decode_snapshot(model):
    try:
        if callable(getattr(model, "decode_snapshot", None)):
            return model.decode_snapshot()
        import llama_cpp
        stats=llama_cpp.llama_perf_context(model._ctx.ctx)
        return int(stats.n_eval),float(stats.t_eval_ms)
    except (AttributeError,TypeError,ValueError):
        return None

def response_metrics(start,first,end,first_decode=None,end_decode=None):
    total=max(0.0,end-start)
    ttft=max(0.0,first-start) if first is not None else None
    rate=None
    if first_decode is not None and end_decode is not None:
        tokens=end_decode[0]-first_decode[0]
        milliseconds=end_decode[1]-first_decode[1]
        if tokens>0 and milliseconds>0:rate=tokens*1000.0/milliseconds
    return {'total_s':total,'ttft_s':ttft,'decode_tokens_per_second':rate}
