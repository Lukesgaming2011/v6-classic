"""
Gemma V6 - OpenAI-Compatible Local HTTP API Server
Exposes /v1/chat/completions and /v1/models for PocketPal AI and other OpenAI-compatible clients.
Runs completely standalone — does NOT import Gemma 4 multimodel.py at all.
"""
import os
import sys
import json
import time
import socket
import threading
import hashlib
import pickle
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

# ── Paths ──────────────────────────────────────────────────────────────────
script_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(script_dir)
for p in (script_dir, parent_dir, os.path.join(parent_dir, "helpers")):
    if os.path.exists(p) and p not in sys.path:
        sys.path.append(p)

cand_paths = [
    os.path.join(script_dir, "models", "gemma-4-12b-it-Q4_K_M.gguf"),
    os.path.join(parent_dir, "models", "gemma-4-12b-it-Q4_K_M.gguf"),
    os.path.join(script_dir, "gemma-4-12b-it-Q4_K_M.gguf"),
    os.path.join(parent_dir, "gemma-4-12b-it-Q4_K_M.gguf"),
]
MODEL_PATH = next((p for p in cand_paths if os.path.exists(p)), cand_paths[0])
MODEL_PATH = os.path.abspath(os.environ.get('V6_API_MODEL_PATH') or MODEL_PATH)
MODEL_ID = os.environ.get('V6_API_MODEL_ID') or 'gemma-4-12b-it'
DEFAULT_MODEL = os.path.normcase(MODEL_PATH)==os.path.normcase(os.path.abspath(os.path.join(parent_dir,'models','gemma-4-12b-it-Q4_K_M.gguf')))
STOP_TOKENS = ["<turn|>", "<|turn>", "<end_of_turn>", "<eos>"] if DEFAULT_MODEL else []

# ── Memory & Crash helpers ───────────────────────────────────────────────
from helpers import crash_helpers
from helpers.api_security import server_settings, authorized

def get_api_runtime_context():
    return {
        "Server Status": "Online",
        "Model Ready": _ready_event.is_set() and _load_error is None if "_ready_event" in globals() else False,
        "Model Load Error": str(_load_error) if "_load_error" in globals() and _load_error else "None",
        "Memory System Loaded": _memory_ok if "_memory_ok" in globals() else False
    }

def api_server_crash_handler(exctype, value, tb):
    crash_helpers.record_crash(exctype, value, tb, script_dir, get_api_runtime_context)
    sys.__excepthook__(exctype, value, tb)

sys.excepthook = api_server_crash_handler

# ── V6 Helpers & Tool Framework ──────────────────────────────────────────
try:
    from helpers import memory_helpers
    _memory_ok = True
except Exception:
    memory_helpers = None
    _memory_ok = False

try:
    from helpers import tool_executor
except Exception:
    tool_executor = None

try:
    from helpers import prompt_builder
except Exception:
    prompt_builder = None

try:
    from helpers import intent_router
except Exception:
    intent_router = None

try:
    from helpers import agentic_loop
except Exception:
    agentic_loop = None

try:
    from helpers import tool_sandbox
except Exception:
    tool_sandbox = None

try:
    from helpers import sentinel_repair
except Exception as _sentinel_err:
    sentinel_repair = None

try:
    from helpers import nintendo3ds
    get_3ds_html_page = nintendo3ds.get_3ds_html_page
except Exception:
    try:
        import nintendo3ds
        get_3ds_html_page = nintendo3ds.get_3ds_html_page
    except Exception:
        def get_3ds_html_page(ip, port=8000, history=None):
            return "<html><body><h2>Gemma V6 3DS Link</h2><p>Server running.</p></body></html>"

registered_tools = {}
def load_all_tools():
    global registered_tools
    tools_dir = os.path.join(parent_dir, "tools")
    if not os.path.exists(tools_dir):
        tools_dir = os.path.join(script_dir, "tools")
    if tool_executor and os.path.isdir(tools_dir):
        registered_tools = tool_executor.load_tools(tools_dir)
        print(f"[API Server] Unlocked {len(registered_tools)} dynamic tools and helpers for API clients.")

load_all_tools()





# ── Lazy model loading ─────────────────────────────────────────────────────
_llm         = None
_llm_lock    = threading.Lock()
from helpers import subagent_swarm

subagent_swarm.swarm_manager.generate = lambda messages: subagent_swarm.generate_with_model(
    _llm, _llm_lock, messages
)
_ready_event = threading.Event()
_load_error  = None

def _load_model():
    global _llm, _load_error
    try:
        # Silence llama.cpp output during load
        import ctypes, io, os as _os
        devnull = open(_os.devnull, "w")
        old_stdout_fd = _os.dup(1)
        old_stderr_fd = _os.dup(2)
        _os.dup2(devnull.fileno(), 1)
        _os.dup2(devnull.fileno(), 2)

        try:
            _cfg = {}
            ctx_tokens = 16384
            n_batch = 2048
            n_ubatch = 512
            spec_mode = "prompt_lookup"
            max_ngram = 2
            num_pred = 8
            cfg_file = os.path.join(parent_dir, "config.json")
            if os.path.exists(cfg_file):
                try:
                    with open(cfg_file, "r", encoding="utf-8-sig") as cf:
                        _cfg = json.load(cf)
                        ctx_tokens = int(_cfg.get("system", {}).get("context_tokens", 12288))
                        perf_cfg = _cfg.get("performance", {})
                        n_batch = int(perf_cfg.get("n_batch", 2048))
                        n_ubatch = int(perf_cfg.get("n_ubatch", 512))
                except Exception:
                    pass

            if os.environ.get('V6_API_CONTEXT_TOKENS'):
                from helpers.model_context import validate_context
                ctx_tokens=validate_context(MODEL_PATH,int(os.environ['V6_API_CONTEXT_TOKENS']))

            def load_original():
                from llama_cpp import Llama
                model = Llama(model_path=MODEL_PATH, n_gpu_layers=-1, n_ctx=ctx_tokens,
                    n_batch=n_batch, n_ubatch=n_ubatch, n_threads=max(1, os.cpu_count() // 2),
                    use_mlock=False, flash_attn=True,
                    swa_full=_cfg.get("performance", {}).get("swa_full", False),
                    logits_all=False, verbose=False)
                from helpers.sliding_cache_guard import install_sliding_cache_guard
                return install_sliding_cache_guard(model)
            from helpers.mtp_backend import STARTER_RUNTIME_DIR, create_backend
            _backend_cfg = dict(_cfg)
            if os.environ.get('V6_API_MTP_PORT'):
                _mtp_port = int(os.environ['V6_API_MTP_PORT'])
                if not 1024 <= _mtp_port <= 65535:
                    raise ValueError('V6_API_MTP_PORT must be 1024-65535')
                _backend_cfg['mtp_backend'] = dict(_cfg.get('mtp_backend', {}), port=_mtp_port)
            _model_options=json.loads(os.environ['V6_API_MODEL_OPTIONS']) if os.environ.get('V6_API_MODEL_OPTIONS') else None
            starter_cpu = False
            _clip_path=os.path.join(parent_dir,'models','mmproj-BF16.gguf') if DEFAULT_MODEL else ''
            if _model_options is not None:
                _clip_path=_model_options.get('projector','')
                _backend_cfg['mtp_backend']=dict(_backend_cfg.get('mtp_backend',{}),enabled=True,
                    spec_type=_model_options.get('speculation','none'),draft_model=_model_options.get('draft',''),
                    draft_tokens=_model_options.get('draft_tokens',3),reasoning=_model_options.get('reasoning','auto'),generic=True,require_native=True)
                native = _backend_cfg['mtp_backend']
                starter = os.path.join(parent_dir, STARTER_RUNTIME_DIR, 'llama-server.exe')
                default_native = os.path.join(parent_dir, 'runtime', 'mtp', 'llama-server.exe')
                if 'runtime_dir' not in native and not os.path.isfile(default_native) and os.path.isfile(starter):
                    from secrets import token_urlsafe
                    native['runtime_dir'] = STARTER_RUNTIME_DIR
                    native['api_key'] = token_urlsafe(32)
                    starter_cpu = True
            elif not DEFAULT_MODEL:
                # The installed MTP drafter and projector belong to the 12B model.
                # Other GGUF models use their embedded llama.cpp chat template.
                _backend_cfg['mtp_backend'] = dict(_backend_cfg.get('mtp_backend', {}), enabled=False)
            _llm = create_backend(parent_dir, _backend_cfg, MODEL_PATH,
                _clip_path,
                dict(n_ctx=ctx_tokens, n_gpu_layers=0 if starter_cpu else -1, n_batch=n_batch, n_ubatch=n_ubatch,
                     n_threads=max(1, os.cpu_count() // 2), flash_attn=True,
                     swa_full=_cfg.get("performance", {}).get("swa_full", False)), load_original)
        finally:
            _os.dup2(old_stdout_fd, 1)
            _os.dup2(old_stderr_fd, 2)
            _os.close(old_stdout_fd)
            _os.close(old_stderr_fd)
            devnull.close()

        from helpers.inference_guard import install_context_guard
        install_context_guard(_llm)
        print("[API Server] Model loaded successfully.")
    except Exception as e:
        _load_error = str(e)
        print(f"[API Server] ERROR loading model: {e}")
    finally:
        _ready_event.set()

# Loading starts only after run_server validates authentication settings.

def _ensure_ready():
    if not _ready_event.is_set():
        print("[API Server] Waiting for model to finish loading...", flush=True)
        _ready_event.wait()
    if _load_error:
        raise RuntimeError(f"Model failed to load: {_load_error}")


def execute_tool_call(tool_name: str, args: dict) -> str:
    if tool_executor:
        from helpers.agent_settings import AgentSettings, data_root
        from helpers.task_runtime import CURRENT, tracked
        task=CURRENT.get()
        canonical,_=tool_executor.resolve_tool_alias(tool_name,args,registered_tools)
        if canonical=='adjust_image' and task is not None and getattr(task,'allow_image_edit',None) is False:
            return 'Error: The current user message did not request an image edit. Inspect the image without modifying it.'
        try:
            settings = AgentSettings(data_root())
            disabled = settings.disabled(configured_only=True)
            access = settings.access()
        except (OSError, ValueError):
            return "Error: Agent tool settings could not be read. Tool execution was skipped."
        return tracked(tool_name,args,lambda: tool_executor.execute_tool(
            tool_name, args, registered_tools,
            script_dir=parent_dir,
            agentic_loop=agentic_loop,
            tool_sandbox=tool_sandbox,
            sentinel_repair=sentinel_repair,
            tool_allowed=lambda name: name not in disabled and settings.allows(name, access)
        ))
    return f"Error: Tool executor unavailable for '{tool_name}'."


def run_agentic_turn(messages: list, temperature: float = 0.7, max_tokens: int = None, max_steps: int = None, sampling=None) -> str:
    """
    Executes full multi-step agentic loop:
    Generates turn -> Detects tool calls -> Runs tools -> Observes results -> Synthesizes final response.
    """
    # 1. Identify last user query
    last_user_query = ""
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content", "")
            if isinstance(c, str):
                last_user_query = c
            elif isinstance(c, list):
                last_user_query = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
            break

    from helpers.fast_commands import try_execute
    fast_result = (try_execute(last_user_query, messages[:-1], execute_tool_call, registered_tools)
                   if messages and messages[-1].get("role") == "user"
                   and isinstance(messages[-1].get("content"), str) else None)
    if fast_result is not None:
        return fast_result["reply"]

    # 2. Build system prompt with all tools & memory while preserving KV cache prefix
    has_primary_system = bool(
        messages and messages[0].get("role") == "system" and not messages[0].get("_v6_dynamic_context")
    )
    from helpers.agentic_prompt import parse_catalog_calls, prepare_tool_messages
    prepared = prepare_tool_messages(messages, prompt_builder, registered_tools,
                                     last_user_query, intent_router, memory_helpers)
    if not prepared and _memory_ok and not has_primary_system and not any(m.get("_v6_dynamic_context") for m in messages):
        try:
            mem_ctx = memory_helpers.format_memory_context(last_user_query)
            if mem_ctx:
                last_user_idx = next(
                    (i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"),
                    len(messages),
                )
                messages.insert(last_user_idx, {"role": "system", "content": mem_ctx, "_v6_dynamic_context": True})
        except Exception:
            pass

    from helpers.coding_workflow import CodingSession, is_coding_task
    from helpers.tool_outcomes import tool_result_is_error
    from helpers.agentic_loop import prepare_agentic_turn
    max_steps = prepare_agentic_turn(messages, last_user_query, max_steps)
    coding_session = CodingSession(last_user_query) if is_coding_task(last_user_query) else None
    safety_tracker = (
        agentic_loop.LoopSafetyTracker()
        if agentic_loop and hasattr(agentic_loop, "LoopSafetyTracker")
        else None
    )

    from helpers.action_observation import ActionObservationGuard, calls_for_history
    action_guard = ActionObservationGuard(registered_tools)
    action_guard.install(messages)

    from helpers.answer_guidance import ground_overview
    ground_overview(messages,last_user_query,execute_tool_call,registered_tools)

    # 3. Agentic Multi-Step Loop
    current_step = 0
    final_text = ""

    while current_step < max_steps:
        from helpers.task_runtime import checkpoint
        checkpoint()
        current_step += 1
        with _llm_lock:
            resp = _llm.create_chat_completion(
                messages       = messages,
                temperature    = temperature,
                max_tokens     = max_tokens,
                min_p          = 0.05,
                **{'repeat_penalty':1.15,**(sampling or {})},
                stop           = STOP_TOKENS,
                stream         = False,
                **action_guard.generation_options(),
            )
        step_reply = resp["choices"][0]["message"].get("content", "")
        step_reply, explicit_final = action_guard.prepare_reply(step_reply)

        # Check for tool calls
        tool_calls = []
        constrained = None if explicit_final else action_guard.constrained_tool_call(step_reply)
        if constrained is not None and resp['choices'][0].get('finish_reason')=='length':
            constrained = []
        if tool_executor and registered_tools and not explicit_final:
            if constrained is not None:
                tool_calls = constrained
            else:
                tool_calls, expand = parse_catalog_calls(messages, step_reply, registered_tools,
                    tool_executor.find_and_execute_tool_calls, last_user_query if current_step == 1 else None)
                if expand and current_step < max_steps:
                    prepare_tool_messages(messages, prompt_builder, registered_tools, last_user_query, widen=True)
                    continue
                if expand:
                    final_text = 'I reached the step limit before I could use the additional tools.'
                    break

        if not tool_calls:
            step_reply = action_guard.response_contract.normalize(step_reply)
            feedback = action_guard.completion_feedback('' if constrained is not None else step_reply, resp['choices'][0].get('finish_reason'),globals().get('execute_tool_call'))
            if feedback is None:
                final_text = action_guard.incomplete_reply()
                break
            if feedback:
                messages.append({"role": "user", "content": feedback})
                continue
            final_text = step_reply
            break

        tool_calls = action_guard.select(tool_calls)
        if safety_tracker:
            for t_name, t_args in tool_calls:
                safety_tracker.record_call(t_name, t_args)
            if safety_tracker.is_trapped_in_loop():
                final_text = "I stopped because the tool action kept repeating."
                break

        print(f"[API Agentic] Step {current_step}: Executing {len(tool_calls)} tool call(s)...")
        observations = []
        media_items = []
        result_records = []
        for t_name, t_args in tool_calls:
            print(f"[API Agentic] -> {t_name}({ascii(t_args)})")
            t_res = coding_session.execute(t_name,t_args,execute_tool_call) if coding_session else execute_tool_call(t_name,t_args)
            result_records.append(t_res)
            is_err = tool_result_is_error(t_res)
            if isinstance(t_res, str) and "__LOAD_MEDIA_SUCCESS__:" in t_res:
                from helpers.monitor_capture import load_tool_media
                from helpers.multimodal_helpers import load_media_content
                t_res, attachments = load_tool_media(t_res, load_media_content)
                media_items.extend(attachments)
            if tool_executor:
                t_res = tool_executor.cap_tool_output(t_res, max_chars=12000)
            reflection_prompt = (
                f"\n[Agentic Reflection Guard: Tool '{t_name}' returned an error. "
                f"Analyze the cause of failure, verify parameters/paths, and self-correct with an alternative approach or fix.]"
                if is_err else ""
            )
            observations.append(
                f"<<OBSERVATION:{t_name}>>\n{t_res}{reflection_prompt}\n<<END_OBSERVATION>>\n"
                + (f"<|tool_response>{t_res}{reflection_prompt}<tool_response|>" if coding_session is None else "")
            )

        obs_msg = "\n\n".join(observations)
        obs_msg += "\n" + action_guard.observe(tool_calls, result_records, execute_tool_call)
        if safety_tracker:
            loop_aborted = False
            for (t_name, t_args), result in zip(tool_calls, result_records):
                should_abort, steering = safety_tracker.record_tool_result(t_name, t_args, result)
                if should_abort:
                    final_text = "I couldn't complete that tool action after multiple attempts."
                    loop_aborted = True
                    break
                elif steering:
                    obs_msg += steering
            if loop_aborted:
                break

        messages.append({"role": "assistant", "content": calls_for_history(tool_calls)})
        observation = f"[System Observation]:\n{obs_msg}\nContinue with tools if work remains. Otherwise summarize verified results and unresolved obstacles."
        messages.append({"role": "user", "content": [{"type": "text", "text": observation}] + media_items
                         if media_items else observation})

    if not final_text:
        final_text = f"I reached the {max_steps}-step execution limit. The task may be incomplete; review the tool results before continuing."

    return final_text



# ── Helpers ────────────────────────────────────────────────────────────────
def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# ── HTTP Server ────────────────────────────────────────────────────────────
class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class OpenAIHandler(BaseHTTPRequestHandler):
    def _try_fast_response(self, body):
        received_at = time.perf_counter()
        from helpers.fast_commands import try_execute, text_of, local_time_reply, simple_equality_reply
        tools = globals().get("registered_tools", {})
        execute = globals().get("execute_tool_call")
        history = body.get("messages", [])
        if not execute or not history or history[-1].get("role") != "user":
            return False
        # Attached media requires model interpretation, not a shortcut.
        if not isinstance(history[-1].get("content"), str): return False
        query = text_of(history[-1])
        direct_reply = local_time_reply(query) or simple_equality_reply(query)
        if direct_reply:
            result={'reply':direct_reply,'seconds':0,'timing':{'events':[],'total_ms':0}}
        elif body.get('v6_mode')=='chat':
            return False
        else:
            result = try_execute(query, history[:-1], execute, tools, received_at=received_at)
        if result is None: return False
        created = int(time.time())
        response_id = f"chatcmpl-command-{created}"
        self.send_response(200)
        self.send_header("Connection", "close")
        if body.get("stream"):
            self.send_header("Content-Type", "text/event-stream")
            self._cors(); self.end_headers()
            for delta, finish in (({"role": "assistant", "content": result["reply"]}, None), ({}, "stop")):
                event = {"id": response_id, "object": "chat.completion.chunk", "created": created,
                         "model": MODEL_ID, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            payload = json.dumps({"id": response_id, "object": "chat.completion", "created": created,
                "model": MODEL_ID, "choices": [{"index": 0,
                "message": {"role": "assistant", "content": result["reply"]}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "v6_command_seconds": result["seconds"],
                "v6_command_timing": {"events": result["timing"]["events"], "total_ms": result["timing"]["total_ms"]}}).encode()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self._cors(); self.end_headers(); self.wfile.write(payload)
        self.wfile.flush(); self.close_connection = True
        return True

    def _extract_last_user_query(self, messages):
        for m in reversed(messages):
            if m.get("role") == "user":
                c = m.get("content", "")
                if isinstance(c, str):
                    return c
                if isinstance(c, list):
                    return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
                break
        return ""

    def _prepare_agentic_messages(self, messages, last_user_query, *, widen=False):
        _pb = globals().get("prompt_builder")
        _reg_tools = globals().get("registered_tools")
        _router = globals().get("intent_router")
        _mem = globals().get("memory_helpers")
        if not (_pb and _reg_tools):
            return
        from helpers.agentic_prompt import prepare_tool_messages
        prepare_tool_messages(messages, _pb, _reg_tools, last_user_query, _router, _mem, widen=widen)

    def _execute_agentic_step_tools(self, tool_calls, coding_session=None, result_records=None):
        from helpers.tool_outcomes import tool_result_is_error
        from helpers.tool_executor import execute_ordered_tool_calls
        _exec_fn = globals().get("execute_tool_call")
        _texec = globals().get("tool_executor")
        _reg_tools = globals().get("registered_tools", {})

        def _run_one(t_name, t_args):
            if coding_session is not None:
                return t_name, coding_session.execute(t_name, t_args, _exec_fn)
            if _exec_fn is not None:
                return t_name, _exec_fn(t_name, t_args)
            return t_name, f"Error: Tool executor unavailable for '{t_name}'."

        def _is_ro(t_name, t_args):
            if coding_session is not None:
                return False
            if _texec and hasattr(_texec, "is_read_only_tool_call"):
                return _texec.is_read_only_tool_call(t_name, t_args, _reg_tools)
            return False

        if _texec:
            results = execute_ordered_tool_calls(tool_calls, _run_one, _is_ro)
        else:
            results = [_run_one(n, a) for n, a in tool_calls]
        if result_records is not None:
            result_records.extend(result for _, result in results)

        observations = []
        media_items = []
        for idx in range(len(tool_calls)):
            t_name, t_res = results[idx]
            is_err = tool_result_is_error(t_res)
            if isinstance(t_res, str) and "__LOAD_MEDIA_SUCCESS__:" in t_res:
                from helpers.monitor_capture import load_tool_media
                from helpers.multimodal_helpers import load_media_content
                t_res, attachments = load_tool_media(t_res, load_media_content)
                media_items.extend(attachments)
            if _texec and hasattr(_texec, "cap_tool_output"):
                t_res = _texec.cap_tool_output(t_res, max_chars=12000)
            reflection_prompt = (
                f"\n[Agentic Reflection Guard: Tool '{t_name}' returned an error. "
                f"Analyze the cause of failure, verify parameters/paths, and self-correct with an alternative approach or fix.]"
                if is_err else ""
            )
            observations.append(
                f"<<OBSERVATION:{t_name}>>\n{t_res}{reflection_prompt}\n<<END_OBSERVATION>>\n"
                + (f"<|tool_response>{t_res}{reflection_prompt}<tool_response|>" if coding_session is None else "")
            )
        return "\n\n".join(observations), media_items

    def _stream_chat_turn(self, messages, temperature, max_tokens, completion_id, created_time, temporary=False,learning=False,sampling=None):
        """Opt-in conversation-only stream: no host tools or tool prompt injection."""
        from helpers.chat_stream import VisibleChatStream
        from helpers.inference_guard import ephemeral_inference
        visible = VisibleChatStream(allow_tool_blocks=learning)
        finish_reason = 'stop'
        def emit(text, finish=None):
            data = {'id': completion_id, 'object': 'chat.completion.chunk', 'created': created_time,
                    'model': MODEL_ID, 'choices': [{'index': 0,
                    'delta': {'content': text} if text else {}, 'finish_reason': finish}]}
            self.wfile.write(('data: ' + json.dumps(data) + '\n\n').encode('utf-8'))
            self.wfile.flush()
        with _llm_lock, ephemeral_inference(temporary):
            from helpers.task_runtime import checkpoint
            checkpoint()
            for chunk in _llm.create_chat_completion(messages=messages, temperature=temperature,
                    max_tokens=max_tokens, stop=STOP_TOKENS, stream=True,
                    **{'repeat_penalty':1.05,**(sampling or {})}):
                checkpoint()
                choices = chunk.get('choices', [])
                if not choices: continue
                choice = choices[0]
                if choice.get('finish_reason'): finish_reason = choice['finish_reason']
                text = visible.feed(choice.get('delta', {}).get('content', ''))
                if text: emit(text)
            tail = visible.finish()
            if tail: emit(tail)
        emit('', finish_reason)
        self.wfile.write(b'data: [DONE]\n\n'); self.wfile.flush()

    def _stream_agentic_turn(self, messages, temperature, max_tokens, completion_id, created_time, max_steps=None, thinking='balanced',sampling=None):
        from helpers import context_manager
        _texec = globals().get("tool_executor")
        _reg_tools = globals().get("registered_tools")
        _aloop = globals().get("agentic_loop")

        last_user_query = self._extract_last_user_query(messages)
        self._prepare_agentic_messages(messages, last_user_query)
        from helpers.agentic_loop import prepare_agentic_turn
        max_steps = prepare_agentic_turn(messages, last_user_query, max_steps, thinking=thinking)

        coding_session = None
        if _texec and _reg_tools and last_user_query:
            try:
                from helpers.coding_workflow import CodingSession, is_coding_task
                if is_coding_task(last_user_query):
                    coding_session = CodingSession(last_user_query)
            except Exception:
                coding_session = None

        safety_tracker = (
            _aloop.LoopSafetyTracker()
            if _aloop and hasattr(_aloop, "LoopSafetyTracker")
            else None
        )

        from helpers.action_observation import ActionObservationGuard, calls_for_history
        action_guard = ActionObservationGuard(_reg_tools)
        action_guard.install(messages)

        from helpers.answer_guidance import ground_overview
        ground_overview(messages,last_user_query,globals().get('execute_tool_call'),_reg_tools)

        THOUGHT_START_TAGS = ("<thought>", "<think>", "<|thought>", "<|think>", "<|channel>thought", "<|channel>think", "<|channel>analysis")
        THOUGHT_END_TAGS = ("</thought>", "</think>", "</|thought>", "<|thought_end|>", "</|think>", "<channel|>", "</channel>", "<|channel|>")
        TOOL_START_TAGS = ("<<tool:", "<<tool_call:", "<<call:", "<<tool", "<|tool_call>", "call:tool:", "call:tool")
        TOOL_END_TAGS = ("<<end_tool>>", "<<end_write_file>>", "<tool_call|>", "<|tool_call_end|>", "<|tool_response>", "<tool_response|>")
        ALL_TAGS = THOUGHT_START_TAGS + THOUGHT_END_TAGS + TOOL_START_TAGS + TOOL_END_TAGS

        total_emitted_text = ""
        needs_step_separator = False
        last_clean_reply = ""
        tools_enabled = bool(_texec and _reg_tools)
        from helpers.chat_stream import fenced_code_preview
        last_code_preview = ''
        last_preview_at = 0

        def publish_code_preview(display, force=False):
            nonlocal last_code_preview, last_preview_at
            now = time.monotonic()
            if not force and now-last_preview_at < .15:
                return
            preview = fenced_code_preview(display)
            if preview == last_code_preview:
                return
            last_code_preview, last_preview_at = preview, now
            data = json.dumps({
                "id": completion_id, "object": "chat.completion.chunk",
                "created": created_time, "model": MODEL_ID,
                "choices": [{"index": 0, "delta": {}, "finish_reason": None}],
                "v6_code_preview": preview,
            })
            self.wfile.write(f"data: {data}\n\n".encode())
            self.wfile.flush()

        def _emit_sse_text(text):
            nonlocal total_emitted_text, needs_step_separator, step_emitted_text
            if not text:
                return
            if needs_step_separator:
                if total_emitted_text and not total_emitted_text.endswith("\n") and not text.startswith("\n"):
                    text = "\n\n" + text
                needs_step_separator = False
            data = json.dumps({
                "id": completion_id, "object": "chat.completion.chunk",
                "created": created_time, "model": MODEL_ID,
                "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]
            })
            self.wfile.write(f"data: {data}\n\n".encode())
            self.wfile.flush()
            total_emitted_text += text
            step_emitted_text = True

        for current_step in range(1, max_steps + 1):
            from helpers.task_runtime import checkpoint
            checkpoint()
            step_reply = ""
            buffer = ""
            pending_display = ""
            in_thought = False
            in_tool = False
            saw_tool_tag = False
            step_emitted_text = False
            step_finish_reason = None

            def _queue_or_emit_display(text):
                nonlocal pending_display
                # Keep proposed completion private until the runtime approves it.
                if text:
                    pending_display += text
                    if '```' in pending_display:
                        publish_code_preview(pending_display)

            with _llm_lock:
                if current_step > 1:
                    if hasattr(_llm, "_v6_prepare_messages"):
                        messages = _llm._v6_prepare_messages(messages, max_tokens or 2048)
                    else:
                        budget = context_manager.get_safe_context_token_budget(_llm, generation_tokens=max_tokens or 2048)
                        messages, _ = context_manager.prune_messages(messages, max_tokens=budget, target_llm=_llm)

                stream_iter = _llm.create_chat_completion(
                    messages       = messages,
                    temperature    = temperature,
                    max_tokens     = max_tokens,
                    min_p          = 0.05,
                    stop           = STOP_TOKENS,
                    stream         = True,
                    **action_guard.generation_options(),
                    **{'repeat_penalty':1.05,**(sampling or {})},
                )
                for chunk in stream_iter:
                    from helpers.task_runtime import checkpoint
                    checkpoint()
                    if chunk["choices"][0].get("finish_reason"):
                        step_finish_reason = chunk["choices"][0]["finish_reason"]
                    delta = chunk["choices"][0]["delta"].get("content", "")
                    if not delta:
                        continue
                    step_reply += delta
                    if action_guard.structured_wire or action_guard.repair_tool_format or action_guard.calculation_retry:
                        continue
                    if not tools_enabled and not action_guard.response_contract.kind:
                        _emit_sse_text(delta)
                        continue

                    buffer += delta
                    while True:
                        buffer_lower = buffer.lower()
                        earliest_idx = -1
                        found_tag = None
                        tag_type = None

                        for tag in THOUGHT_START_TAGS:
                            idx = buffer_lower.find(tag)
                            if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                                earliest_idx, found_tag, tag_type = idx, tag, "THOUGHT_START"
                        for tag in THOUGHT_END_TAGS:
                            idx = buffer_lower.find(tag)
                            if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                                earliest_idx, found_tag, tag_type = idx, tag, "THOUGHT_END"
                        for tag in TOOL_START_TAGS:
                            idx = buffer_lower.find(tag)
                            if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                                earliest_idx, found_tag, tag_type = idx, tag, "TOOL_START"
                        for tag in TOOL_END_TAGS:
                            idx = buffer_lower.find(tag)
                            if idx != -1 and (earliest_idx == -1 or idx < earliest_idx):
                                earliest_idx, found_tag, tag_type = idx, tag, "TOOL_END"

                        if earliest_idx == -1:
                            break

                        pre_content = buffer[:earliest_idx]
                        if pre_content and not in_thought and not in_tool and tag_type != "TOOL_START":
                            _queue_or_emit_display(pre_content)

                        if tag_type == "THOUGHT_START":
                            in_thought = True
                        elif tag_type == "THOUGHT_END":
                            in_thought = False
                        elif tag_type == "TOOL_START":
                            in_tool = True
                            saw_tool_tag = True
                            pending_display = ""
                            publish_code_preview('', force=True)
                        elif tag_type == "TOOL_END":
                            in_tool = False

                        buffer = buffer[earliest_idx + len(found_tag):]

                    if buffer:
                        buffer_lower = buffer.lower()
                        printable_part = buffer
                        keep_part = ""
                        for i in range(len(buffer)):
                            suffix = buffer_lower[i:]
                            if any(tag.startswith(suffix) for tag in ALL_TAGS):
                                printable_part = buffer[:i]
                                keep_part = buffer[i:]
                                break
                        if printable_part and not in_thought and not in_tool:
                            _queue_or_emit_display(printable_part)
                        buffer = keep_part

            if pending_display:
                publish_code_preview(pending_display, force=True)
            clean_step_reply = step_reply
            for stop in STOP_TOKENS:
                clean_step_reply = clean_step_reply.replace(stop, "")
            clean_step_reply = clean_step_reply.strip()
            clean_step_reply, explicit_final = action_guard.prepare_reply(clean_step_reply)
            last_clean_reply = clean_step_reply

            tool_calls = []
            constrained = None if explicit_final else action_guard.constrained_tool_call(clean_step_reply)
            if constrained is not None and step_finish_reason=='length':
                constrained = []
            if tools_enabled and not explicit_final:
                if constrained is not None:
                    tool_calls = constrained
                else:
                    from helpers.agentic_prompt import parse_catalog_calls
                    tool_calls, expand = parse_catalog_calls(messages, clean_step_reply, _reg_tools,
                        _texec.find_and_execute_tool_calls, last_user_query if current_step == 1 else None)
                    if expand and current_step < max_steps:
                        self._prepare_agentic_messages(messages, last_user_query, widen=True)
                        continue
                    if expand:
                        _emit_sse_text('I reached the step limit before I could use the additional tools.')
                        break

            if not tool_calls:
                clean_step_reply = action_guard.response_contract.normalize(clean_step_reply)
                feedback = action_guard.completion_feedback('' if constrained is not None else clean_step_reply, step_finish_reason,globals().get('execute_tool_call'))
                if feedback is None:
                    _emit_sse_text(action_guard.incomplete_reply())
                    break
                if feedback:
                    messages.append({"role": "user", "content": feedback})
                    continue
                if action_guard.response_contract.kind:
                    _emit_sse_text(clean_step_reply)
                    break
                if tools_enabled:
                    if buffer and not in_thought and not in_tool and not saw_tool_tag:
                        pending_display += buffer
                        buffer = ""
                    if pending_display and not in_tool:
                        _emit_sse_text(pending_display)
                        pending_display = ""
                break

            tool_calls = action_guard.select(tool_calls)
            if safety_tracker:
                for t_name, t_args in tool_calls:
                    safety_tracker.record_call(t_name, t_args)
                if safety_tracker.is_trapped_in_loop():
                    needs_step_separator = bool(total_emitted_text)
                    _emit_sse_text("I stopped because the tool action kept repeating.")
                    break

            print(f"[API Stream Agentic] Step {current_step}: Executing {len(tool_calls)} tool call(s)...")
            result_records = []
            obs_msg, media_items = self._execute_agentic_step_tools(tool_calls, coding_session=coding_session, result_records=result_records)
            obs_msg += "\n" + action_guard.observe(tool_calls, result_records, globals().get("execute_tool_call"))

            if safety_tracker:
                loop_aborted = False
                for (t_name, t_args), result in zip(tool_calls, result_records):
                    should_abort, steering = safety_tracker.record_tool_result(t_name, t_args, result)
                    if should_abort:
                        needs_step_separator = bool(total_emitted_text)
                        _emit_sse_text("I couldn't complete that tool action after multiple attempts.")
                        loop_aborted = True
                        break
                    elif steering:
                        obs_msg += steering
                if loop_aborted:
                    break

            is_memory_only = all(tc[0] == "manage_memory" for tc in tool_calls)
            from helpers.tool_outcomes import tool_result_is_error
            if is_memory_only and step_emitted_text and not any(tool_result_is_error(r) for r in result_records):
                break

            if step_emitted_text:
                needs_step_separator = True

            messages.append({"role": "assistant", "content": calls_for_history(tool_calls)})
            observation = f"[System Observation]:\n{obs_msg}\nContinue with tools if work remains. Otherwise summarize verified results and unresolved obstacles."
            messages.append({
                "role": "user",
                "content": [{"type": "text", "text": observation}] + media_items if media_items else observation,
                "_v6_verified_files": dict(action_guard.verified_file_actions),
            })

        else:
            step_emitted_text = False
            needs_step_separator = bool(total_emitted_text)
            _emit_sse_text(f"I reached the {max_steps}-step execution limit. The task may be incomplete; review the tool results before continuing.")

        if not total_emitted_text and last_clean_reply and not saw_tool_tag:
            _emit_sse_text(last_clean_reply)

        done = json.dumps({
            "id": completion_id, "object": "chat.completion.chunk",
            "created": created_time, "model": MODEL_ID,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]
        })
        self.wfile.write(f"data: {done}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def _authenticated(self):
        if authorized(self.headers.get("Authorization"), getattr(self.server, "api_token", None)):
            return True
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.send_header("WWW-Authenticate", "Bearer")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b'{"error": "Bearer authentication required"}')
        self.close_connection = True
        return False

    def log_message(self, format, *args):
        print(f"[HTTP] {self.address_string()} - {format % args}")

    def _normalize_path(self, path):
        """PocketPal appends paths to the base URL, so /v1 + /v1/models = /v1/v1/models.
        Strip any doubled /v1 prefix so all handlers see clean paths."""
        while path.startswith("/v1/v1"):
            path = path[3:]  # strip one /v1
        return path

    def _cors(self):
        allowed_origin = os.environ.get("V6_API_ORIGIN")
        if allowed_origin and self.headers.get("Origin") == allowed_origin:
            self.send_header("Access-Control-Allow-Origin", allowed_origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def do_OPTIONS(self):
        self.send_response(200)
        self._cors()
        self.end_headers()

    # ── GET ────────────────────────────────────────────────────────────────
    def do_GET(self):
        from helpers.task_runtime import handle
        if handle(self,'GET'):return
        if not self._authenticated():
            return
        self.path = self._normalize_path(self.path)
        local_ip = get_local_ip()

        if self.path in ("/", "/health", "/v1", "/v1/"):
            body = json.dumps({
                "status":        "online",
                "server":        "Gemma V6 OpenAI-Compatible API",
                "pocketpal_url": f"http://{local_ip}:8000/v1",
                "3ds_url":       f"http://{local_ip}:8000/3ds",
                "localhost_url": "http://127.0.0.1:8000/v1",
                "model":         MODEL_ID,
                "model_ready":   _ready_event.is_set() and _load_error is None,
                "model_error": str(_load_error) if _load_error else None,
                "temporary_chat": True,
            }, indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        elif self.path in ("/3ds", "/3ds/"):
            html = get_3ds_html_page(local_ip)
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        elif self.path in ("/3ds/status", "/3ds/health"):
            body = json.dumps({
                "status": "ready" if (_ready_event.is_set() and _load_error is None) else "loading",
                "model": MODEL_ID,
                "ip": local_ip,
                "error": str(_load_error) if _load_error else None
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        elif self.path in ("/v1/models", "/models"):
            body = json.dumps({
                "object": "list",
                "data": [{
                    "id":       MODEL_ID,
                    "object":   "model",
                    "created":  int(time.time()),
                    "owned_by": "local-gemma-v6",
                }]
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._cors()
            self.end_headers()
            self.wfile.write(body)

        else:
            self.send_response(404)
            self.end_headers()

    # ── POST ───────────────────────────────────────────────────────────────
    def do_POST(self):
        from helpers.task_runtime import handle,request_scope
        if handle(self,'POST'):return
        if not self._authenticated():return
        with request_scope(self):return self._do_POST()

    def _do_POST(self):
        if not self._authenticated():
            return
        self.path = self._normalize_path(self.path)
        local_ip = get_local_ip()

        # ── 3DS Web & Homebrew Endpoint ────────────────────────────────────
        if self.path in ("/3ds/chat", "/3ds", "/3ds/"):
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
            
            prompt = ""
            messages = []
            is_form = False
            
            content_type = self.headers.get("Content-Type", "")
            if "application/json" in content_type:
                try:
                    data = json.loads(raw_body)
                    prompt = data.get("prompt", "")
                    messages = data.get("messages", [])
                except Exception:
                    prompt = raw_body
            else:
                is_form = True
                parsed = urllib.parse.parse_qs(raw_body)
                prompt_list = parsed.get("prompt", [])
                prompt = prompt_list[0] if prompt_list else raw_body

            if not messages:
                if prompt:
                    messages = [{"role": "user", "content": prompt.strip()}]
                else:
                    messages = [{"role": "user", "content": "Hello!"}]
            
            # Inject memory context if available
            if _memory_ok:
                last_user = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
                try:
                    mem_ctx = memory_helpers.format_memory_context(last_user)
                    if mem_ctx:
                        messages.insert(0, {"role": "system", "content": mem_ctx})
                except Exception:
                    pass

            try:
                _ensure_ready()
            except RuntimeError as e:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
                return

            try:
                out_text = run_agentic_turn(messages, temperature=0.7, max_tokens=1024, max_steps=8)

                if is_form and self.path in ("/3ds", "/3ds/"):
                    messages.append({"role": "assistant", "content": out_text})
                    html_page = get_3ds_html_page(local_ip, history=messages)
                    body_bytes = html_page.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body_bytes)))
                    self._cors()
                    self.end_headers()
                    self.wfile.write(body_bytes)
                else:
                    result = json.dumps({
                        "reply": out_text,
                        "status": "ok",
                        "model": MODEL_ID
                    }).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self._cors()
                    self.end_headers()
                    self.wfile.write(result)
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())
            return

        if self.path not in ("/v1/chat/completions", "/chat/completions"):
            self.send_response(404)
            self.end_headers()
            return

        # Parse body
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"error":"Invalid JSON"}')
            return

        v6_mode = body.get('v6_mode', 'agent')
        learning = body.get('v6_learning', False) is True
        temporary = body.get('v6_temporary', False) is True or learning
        if temporary: v6_mode = 'chat'
        if v6_mode not in ('chat', 'agent'):
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"error":"v6_mode must be chat or agent"}')
            return

        from helpers.task_runtime import CURRENT
        task=CURRENT.get()
        if task is not None:
            from helpers.image_requests import explicitly_requests_darken
            latest=next((m.get('content','') for m in reversed(body.get('messages',[])) if m.get('role')=='user'),'')
            prompt=latest if isinstance(latest,str) else (latest[0].get('text','') if latest and latest[0].get('type')=='text' and body.get('v6_user_has_text') is True else '')
            task.allow_image_edit=explicitly_requests_darken(prompt)

        if not learning and self._try_fast_response({**body,'v6_mode':v6_mode}):
            return

        # Ensure model is ready
        try:
            _ensure_ready()
        except RuntimeError as e:
            self.send_response(503)
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode())
            return

        stream          = body.get("stream", False)
        messages        = body.get("messages", [])
        temperature     = float(body.get("temperature", 0.65))
        sampling        = {key:body[key] for key in ('top_p','top_k','repeat_penalty') if body.get(key) is not None}
        max_tokens      = body.get("max_tokens", None)
        created_time    = int(time.time())
        completion_id   = f"chatcmpl-{created_time}"

        # Inject memory context before the latest user turn to preserve KV cache prefix on messages[0..N-2]
        messages = list(messages)
        if _memory_ok and not temporary:
            last_user = next(
                (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
                ""
            )
            if isinstance(last_user, list):
                last_user = " ".join(p.get("text","") for p in last_user if isinstance(p,dict))
            try:
                mem_ctx = memory_helpers.format_memory_context(last_user)
            except Exception:
                mem_ctx = ""
            if mem_ctx:
                last_user_idx = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"), len(messages))
                messages.insert(last_user_idx, {"role": "system", "content": mem_ctx, "_v6_dynamic_context": True})

        # Validate before sending SSE headers, so overflow is a JSON client error.
        from helpers import context_manager
        from helpers.inference_guard import ephemeral_inference
        from helpers.mtp_backend import BackendUnavailable
        try:
            with _llm_lock, ephemeral_inference(temporary):
                if hasattr(_llm, "_v6_prepare_messages"):
                    messages = _llm._v6_prepare_messages(messages, max_tokens or 2048)
                else:
                    budget = context_manager.get_safe_context_token_budget(_llm, generation_tokens=max_tokens or 2048)
                    messages, _ = context_manager.prune_messages(messages, max_tokens=budget, target_llm=_llm)
        except context_manager.ContextWindowError as exc:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self._cors()
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"type": "context_length_exceeded", "message": str(exc)}}).encode())
            return
        except BackendUnavailable as exc:
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self._cors()
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"type": "backend_unavailable", "message": str(exc)}}).encode())
            return

        # ── Streaming ──────────────────────────────────────────────────────
        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection",    "keep-alive")
            self._cors()
            self.end_headers()
            try:
                stream_runner = self._stream_chat_turn if v6_mode == 'chat' else self._stream_agentic_turn
                stream_options = {'temporary': temporary,'learning':learning} if v6_mode == 'chat' else {'thinking':body.get('v6_thinking','balanced')}
                if sampling:stream_options['sampling']=sampling
                stream_runner(
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    completion_id=completion_id,
                    created_time=created_time,
                    **stream_options,
                )
            except Exception as e:
                print(f"[HTTP streaming error] {e}")
                from helpers.mtp_backend import MtpStreamInterrupted
                if isinstance(e, MtpStreamInterrupted):
                    error = {"error": {"type": "backend_stream_interrupted",
                        "message": "Discard this partial answer and retry; the original engine is ready."}}
                else:
                    error = {"error": {"type": "model_stream_error", "message": str(e)[:500]}}
                try:
                    self.wfile.write(("data: " + json.dumps(error) + "\n\n").encode())
                    self.wfile.flush()
                except OSError:
                    pass
                self.close_connection = True

        # ── Non-streaming ──────────────────────────────────────────────────
        else:
            try:
                if v6_mode == 'chat':
                    from helpers.chat_stream import VisibleChatStream
                    with _llm_lock, ephemeral_inference(temporary):
                        chat_result = _llm.create_chat_completion(messages=messages, temperature=temperature,
                            max_tokens=max_tokens or 1024, stop=STOP_TOKENS, stream=False, **sampling)
                    visible = VisibleChatStream()
                    out_text = visible.feed(chat_result['choices'][0]['message'].get('content', '')) + visible.finish()
                else:
                    out_text = run_agentic_turn(messages, temperature=temperature, max_tokens=max_tokens or 1024,
                                               **({'sampling':sampling} if sampling else {}))
                result = json.dumps({
                    "id": completion_id, "object": "chat.completion",
                    "created": created_time, "model": MODEL_ID,
                    "choices": [{
                        "index": 0,
                        "message": {"role":"assistant","content":out_text},
                        "finish_reason": "stop"
                    }],
                    "usage": {}
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self._cors()
                self.end_headers()
                self.wfile.write(result)
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode())


# ── Entry point ────────────────────────────────────────────────────────────
def run_server(port=8000):
    host, token = server_settings()
    local_ip = get_local_ip()
    client_host = local_ip if host == "0.0.0.0" else host
    httpd = ThreadedHTTPServer((host, port), OpenAIHandler)
    httpd.api_token = token
    threading.Thread(target=_load_model, daemon=True).start()

    print("\n" + "=" * 65)
    print("  Gemma V6 - OpenAI-Compatible API Server")
    print("=" * 65)
    print(f"  Bound URL    : http://{host}:{port}/v1")
    print(f"  Localhost URL: http://127.0.0.1:{port}/v1")
    print(f"  Model name   : {MODEL_ID}")
    print("-" * 65)
    print("  PocketPal AI setup:")
    print(f"    1. Open PocketPal AI on your phone.")
    print(f"    2. Settings -> Custom Server -> Add Model.")
    print(f"    3. API Base URL : http://{client_host}:{port}/v1")
    print(f"    4. Model Name   : {MODEL_ID}")
    print("    5. API Key      : your V6_API_TOKEN secret")
    print("-" * 65)
    print("  LAN access requires explicit V6_API_HOST configuration.")
    print("  3DS clients must support the Authorization bearer header.")
    print("=" * 65)
    print("  Model is loading in the background. Server is already")
    print("  accepting connections - first chat request will wait if")
    print("  the model isn't loaded yet.")
    print("=" * 65 + "\n")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[Server stopped]")
        httpd.server_close()


if __name__ == "__main__":
    port = 8000
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        port = int(sys.argv[1])
    run_server(port)
