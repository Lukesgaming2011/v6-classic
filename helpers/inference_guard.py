"""One budget and serialization gate for foreground, API, and coding requests."""
try:
    from helpers.output_mode import debug_print as print
except ImportError:
    def print(*args,**kwargs):pass  # Standalone test/embedding defaults to quiet.
import functools
import threading
from contextvars import ContextVar
from contextlib import contextmanager
from helpers import context_manager, context_matrix
_EPHEMERAL=ContextVar('v6_ephemeral_inference',default=False)


@contextmanager
def ephemeral_inference(enabled=True):
    """Request-local suppression of persistent context retrieval and archiving."""
    token=_EPHEMERAL.set(bool(enabled))
    try: yield
    finally: _EPHEMERAL.reset(token)
try:
    from helpers import project_evidence
except ImportError:
    project_evidence = None
try:
    from helpers import experience_memory
except ImportError:
    experience_memory = None

def install_context_guard(llm):
    if getattr(llm, '_v6_context_guard', False):
        return llm
    original = llm.create_chat_completion
    lock = threading.RLock()

    def prepare(messages, reserve=2048):
        with lock:
            budget = context_manager.get_safe_context_token_budget(llm, generation_tokens=reserve)
            if _EPHEMERAL.get():
                fitted, excluded = context_manager.prune_messages(messages,max_tokens=budget,target_llm=llm)
                llm._v6_last_context_stats = dict(context_tokens=llm.n_ctx(),
                    prompt_tokens=context_manager.count_prompt_tokens(fitted,llm),prompt_budget=budget,
                    excluded_messages=len(excluded),pruned_messages=len(excluded),
                    experience_records=0,evidence_sources=0,temporary=True)
                if isinstance(messages,list) and fitted != messages: messages[:] = fitted
                return fitted
            experienced, experience_count = experience_memory.enrich(messages,llm) if experience_memory else (messages,0)
            experienced, evidence_count = project_evidence.enrich(experienced,llm) if project_evidence else (experienced,0)
            # Experience must never force rejection of an otherwise fitting current request.
            try:
                fitted, excluded, stats = context_matrix.fit_context(
                    experienced, budget, llm, raw_completion=original)
            except Exception:
                clean=[m for m in experienced if not (project_evidence and m.get(project_evidence.MARKER)) and not (experience_memory and m.get(experience_memory.MARKER))]
                try:
                    fitted, excluded, stats = context_matrix.fit_context(clean,budget,llm,raw_completion=original)
                except Exception:
                    fitted, excluded = context_manager.prune_messages(clean, max_tokens=budget, target_llm=llm)
                    stats = {'compacted_messages': len(excluded), 'retrieved_sources': 0, 'summary_method': 'pruning'}
                experience_count=evidence_count=0
            stats['experience_records']=experience_count
            stats['evidence_sources']=evidence_count
            llm._v6_last_context_stats = dict(stats,
                context_tokens=llm.n_ctx(), prompt_tokens=context_manager.count_prompt_tokens(fitted,llm),
                prompt_budget=budget, excluded_messages=len(excluded))
            if stats.get('compacted_messages'):
                llm._v6_last_compaction = dict(llm._v6_last_context_stats)
                print(f"[Context] Archived {len(excluded)} older messages; retained {stats.get('matrix_rows',0)} matrix rows and searchable originals.",flush=True)
            if isinstance(messages,list) and fitted != messages:
                messages[:] = fitted
            return fitted

    @functools.wraps(original)
    def guarded(*args, **kwargs):
        if args:
            if len(args) != 1 or 'messages' in kwargs:
                raise TypeError('Pass chat messages once, by position or keyword')
            kwargs['messages'] = args[0]
        def run():
            messages = kwargs.get('messages', [])
            reserve = kwargs.get('max_tokens')
            if reserve is None or reserve <= 0:
                reserve = 2048
            fitted = prepare(messages, reserve)
            kwargs['messages'] = fitted
            return original(**kwargs)
        if kwargs.get('stream', False):
            def stream():
                with lock:
                    yield from run()
            return stream()
        with lock:
            return run()
    llm.create_chat_completion = guarded
    llm._v6_prepare_messages = prepare
    llm._v6_inference_lock = lock
    llm._v6_context_guard = True
    return llm
