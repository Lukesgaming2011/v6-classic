"""
helpers/moe_manager.py - Local Mixture-of-Experts (MoE) Orchestrator and Gating Agent.

Coordinates:
- Expert 1: Fast Conversational Expert (Gemma 4 Mini 2B) @ 125 tokens/sec
- Expert 2: Heavy Systems and Tool Expert (Gemma 4 12B) @ 45.2 tokens/sec
- Expert 3: Elite Coding Specialist (Gemma 4 12B) with AST validation
- Gating Agent: Fast Neural Intent Evaluation and Dynamic Dispatching
- Shared Context: Unified conversation history across all experts
"""

import os
import sys
import time
import re
import threading
from typing import Dict, Any, List, Optional, Tuple, Generator

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.append(project_dir)

import llama_cpp
from llama_cpp import Llama

COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"


class MoEManager:
    """
    Local Mixture-of-Experts Orchestrator for Gemma V6.
    Dynamically routes between Fast (2B) and Heavy (12B) models while maintaining unified context.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self.expert_fast: Optional[Llama] = None
        self.expert_heavy: Optional[Llama] = None
        self.is_ready = False
        self.fast_model_path = ""
    def set_primary_model(self, model: Llama):
        with self._lock:
            self.expert_heavy = model
            self.expert_fast = model
            self.is_ready = True

    def initialize_experts(
        self,
        heavy_path: str = "",
        fast_path: Optional[str] = None,
        heavy_ctx: int = 8192,
        fast_ctx: int = 2048,
        progress_cb: Optional[callable] = None,
        heavy_llm: Optional[Llama] = None
    ) -> bool:
        with self._lock:
            if self.is_ready:
                return True

            if heavy_llm is not None:
                self.expert_heavy = heavy_llm
            elif self.expert_heavy is None:
                try:
                    main_mod = sys.modules.get("__main__")
                    if main_mod and getattr(main_mod, "llm", None) is not None:
                        self.expert_heavy = main_mod.llm
                except Exception:
                    pass

            self.heavy_model_path = heavy_path
            if not fast_path:
                cand_fast = os.path.join(project_dir, "models", "Gemma 4 Mini", "gemma-4-E2B-it-Q4_K_M.gguf")
                if os.path.exists(cand_fast):
                    fast_path = cand_fast
            self.fast_model_path = fast_path or ""

            # Only initialize expert_heavy if it was NOT already attached
            if self.expert_heavy is None and self.heavy_model_path and os.path.exists(self.heavy_model_path):
                if progress_cb:
                    progress_cb("Loading 12B Systems Expert into GPU...")
                try:
                    self.expert_heavy = Llama(
                        model_path=self.heavy_model_path,
                        n_gpu_layers=-1,
                        n_ctx=heavy_ctx,
                        n_batch=4096,
                        n_ubatch=2048,
                        n_threads=max(1, os.cpu_count() // 2),
                        flash_attn=True,
                        type_k=llama_cpp.GGML_TYPE_Q8_0,
                        type_v=llama_cpp.GGML_TYPE_Q8_0,
                        verbose=False
                    )
                except Exception:
                    self.expert_heavy = Llama(
                        model_path=self.heavy_model_path,
                        n_gpu_layers=-1,
                        n_ctx=min(4096, heavy_ctx),
                        flash_attn=True,
                        verbose=False
                    )

            if self.fast_model_path and os.path.exists(self.fast_model_path):
                if progress_cb:
                    progress_cb("Loading 2B Fast Expert into GPU...")
                try:
                    self.expert_fast = Llama(
                        model_path=self.fast_model_path,
                        n_gpu_layers=-1,
                        n_ctx=fast_ctx,
                        n_batch=2048,
                        n_ubatch=1024,
                        n_threads=max(1, os.cpu_count() // 2),
                        flash_attn=True,
                        type_k=llama_cpp.GGML_TYPE_Q8_0,
                        type_v=llama_cpp.GGML_TYPE_Q8_0,
                        verbose=False
                    )
                except Exception:
                    try:
                        self.expert_fast = Llama(
                            model_path=self.fast_model_path,
                            n_gpu_layers=0,
                            n_ctx=fast_ctx,
                            verbose=False
                        )
                    except Exception:
                        self.expert_fast = None

            self.is_ready = True
            return True

    def attach_tools(self, tools: dict):
        self.registered_tools = tools

    def _clean_content_for_expert(self, content: str) -> str:
        if not isinstance(content, str):
            return ""
        c = re.sub(r"\[System Metadata - [^\]]+\]", "", content)
        c = re.sub(r"\[MANDATORY TOOL DIRECTIVE:[^\]]+\]", "", c)
        c = re.sub(r"\[Directive:[^\]]+\]", "", c)
        c = re.sub(r"\[ELITE CODING[^\]]+\]", "", c)
        return c.strip()

    def classify_intent(self, user_query: str, coding_mode: bool = False, messages_history: Optional[List[Dict]] = None) -> str:
        if coding_mode:
            return "CODE"

        clean = user_query.strip()
        lower = clean.lower()

        # Context-aware follow-up detection: check if previous turns were smart lights
        has_lights_context = False
        if messages_history:
            for m in reversed(messages_history[-6:]):
                c = str(m.get("content", "")).lower()
                if "control_lights" in c or any(k in c for k in ("light", "lights", "lamp", "bedroom", "hubspace", "dim")):
                    has_lights_context = True
                    break

        LIGHTS_FOLLOW_UPS = (
            "back on", "now on", "turn them on", "turn it on", "put them on", "turn them back on",
            "turn back on", "lights back on", "back on plz", "on plz", "now on plz",
            "now off", "back off", "turn them off", "turn it off", "shut them off", "put them off",
            "turn back off", "lights back off", "off plz", "now off plz",
            "dim them", "dim it", "brighter", "darker", "dimmer", "make it brighter", "make them brighter"
        )
        if has_lights_context and any(p in lower for p in LIGHTS_FOLLOW_UPS):
            return "FAST"

        greeting_patterns = [
            r"^h+i+$", r"^h+e+y+$", r"^h+e+l+l+o+$", r"^s+u+p+$", r"^y+o+$",
            r"^(what'?s\s*up|whats\s*up|how'?s\s*it\s*going|how\s*are\s*you|how\s*r\s*u)$",
            r"^(good\s*(morning|afternoon|evening|night|day))$",
            r"^(thanks?(\s*you)?|thank\s*u|thx|ty|cool|awesome|great|sounds\s*good)$",
            r"^(who\s*are\s*you|what\s*can\s*you\s*do|tell\s*me\s*about\s*yourself)$",
            r"^(tell\s*me\s*a\s*joke|make\s*me\s*laugh|say\s*something\s*funny)$",
        ]
        if any(re.match(p, re.sub(r"[^\w\s]", "", lower).strip()) for p in greeting_patterns):
            return "FAST"

        # Conversational interjections and single-word banter route instantly to FAST expert
        chat_interjections = {
            "huh", "what", "why", "who", "ok", "okay", "sure", "yep", "nope", "yeah",
            "nah", "wait", "oh", "wow", "cool", "nice", "true", "really", "hmm", "hm"
        }
        clean_word = re.sub(r"[^\w]", "", lower)
        if clean_word in chat_interjections:
            return "FAST"

        # Smart lights can be handled at ultra-high speed (125 tok/s) by Fast Mode
        if any(k in lower for k in ("light", "lights", "bedroom", "hubspace", "lamp", "bulb")) and any(k in lower for k in ("on", "off", "dim", "bright", "color", "scene", "status", "toggle", "switch", "turn")):
            return "FAST"

        tool_keywords = [
            "phone", "android", "scrcpy",
            "volume", "mute", "spotify", "play music", "download", "rip media", "weather",
            "restart", "powershell", "cmd", "run command", "screenshot", "mouse", "click",
            "screen", "monitor", "window", "desktop", "what am i", "what i'm", "what im",
            "see what", "looking at", "working on", "watching", "open", "launch", "close",
            "minecraft", "create a world", "singleplayer", "lyrics", "lyric"
        ]
        if any(k in lower for k in tool_keywords):
            return "ACTION"

        code_keywords = [
            "def ", "class ", "import ", "python", "script", "refactor", "debug",
            "traceback", "exception", "algorithm", "html", "javascript", "sql"
        ]
        if any(k in lower for k in code_keywords):
            return "CODE"

        # Only invoke expert_fast LLM classification when a separate dedicated 2B model is loaded;
        # never invoke on the primary 12B model as that would evict the single-slot KV cache prefix.
        if self.expert_fast is not None and self.expert_fast is not self.expert_heavy and len(clean) > 0:
            try:
                gating_prompt = (
                    "Classify user intent into exactly one word: [CHAT], [ACTION], or [CODE].\n\n"
                    f"User: {clean[:150]}\n"
                    "Intent:"
                )
                res = self.expert_fast.create_chat_completion(
                    messages=[{"role": "user", "content": gating_prompt}],
                    max_tokens=4,
                    temperature=0.0
                )
                raw = res["choices"][0]["message"]["content"].strip().upper()
                if "ACTION" in raw or "TOOL" in raw:
                    return "ACTION"
                elif "CODE" in raw:
                    return "CODE"
                elif "CHAT" in raw:
                    return "FAST"
            except Exception:
                pass

        return "ACTION"

    def stream_fast_expert(
        self,
        user_query: str,
        messages_history: List[Dict],
        temperature: float = 0.7
    ):
        engine = self.expert_fast or self.expert_heavy
        if engine is None:
            yield "Engine not ready.", 0.0, 0.0
            return

        recent_turns = []
        if messages_history:
            history_pool = list(messages_history)
            # Prevent duplicate user turn if main loop already appended user_message
            if history_pool and history_pool[-1].get("role") == "user":
                last_content = self._clean_content_for_expert(history_pool[-1].get("content", ""))
                clean_query = user_query.strip()
                if last_content == clean_query or last_content.endswith(clean_query):
                    history_pool = history_pool[:-1]

            for m in history_pool[-6:]:
                role = m.get("role", "")
                content = m.get("content", "")
                if role in ("user", "assistant") and isinstance(content, str):
                    cleaned = self._clean_content_for_expert(content)
                    if cleaned:
                        recent_turns.append({"role": role, "content": cleaned})

        query_lower = user_query.lower()
        is_lights_turn = any(k in query_lower for k in ("light", "lights", "lamp", "bedroom", "hubspace", "dim", "bright"))
        if not is_lights_turn and messages_history:
            for m in reversed(messages_history[-4:]):
                c = str(m.get("content", "")).lower()
                if "control_lights" in c or any(k in c for k in ("light", "lights", "lamp", "hubspace")):
                    is_lights_turn = True
                    break

        if is_lights_turn:
            sys_content = (
                "You are Gemma (Fast Mode), a helpful local assistant.\n"
                "Reply naturally, concisely, and keep full conversation context.\n\n"
                "SMART LIGHTS TOOL INVOCATION:\n"
                "When the user commands smart lights (including contextual follow-ups like 'turn on', 'now off', 'back on', 'dim them', 'brighter', 'again'), output:\n"
                "<<TOOL:control_lights>>\n"
                "action: power | toggle | dim | brighten | color | scene | status\n"
                "state: on | off\n"
                "target: all | Bedroom | Mr room\n"
                "value: (0-100 or scene name: movie, night, reading, work)\n"
                "color: (e.g. warm white, daylight, red, blue)\n"
                "<<END_TOOL>>\n\n"
                "CRITICAL CONTEXT & CONTINUATION RULES:\n"
                "- Always track the conversation context across turns!\n"
                "- If previous messages discussed lights:\n"
                "  * 'now off', 'turn them off', 'off plz' -> turn lights OFF!\n"
                "  * 'back on', 'turn them on', 'back on plz', 'on plz' -> turn lights ON!\n"
                "  * 'dim', 'dim them', 'darker' -> action: dim\n"
                "  * 'brighter', 'brighten' -> action: brighten\n"
                "- NEVER ask 'What would you like me to do now?' when given a follow-up command. Immediately emit <<TOOL:control_lights>>!"
            )
        else:
            sys_content = (
                "You are Gemma, a helpful local assistant.\n"
                "Reply naturally, concisely, and conversationally in 1-2 sentences.\n"
                "Do not bring up smart lights, music, or unsolicited tools unless the user asks."
            )

        sys_prompt = {"role": "system", "content": sys_content}
        prompt_msgs = [sys_prompt] + recent_turns + [{"role": "user", "content": user_query.strip()}]

        t0 = time.time()
        ttft = 0.0
        tok_count = 0

        try:
            stream = engine.create_chat_completion(
                messages=prompt_msgs,
                max_tokens=150,
                temperature=temperature,
                stop=["<turn|>", "<|turn>", "<end_of_turn>", "<eos>"],
                stream=True
            )
            for chunk in stream:
                delta = chunk["choices"][0].get("delta", {})
                content = delta.get("content", "")
                if content:
                    if ttft == 0.0:
                        ttft = time.time() - t0
                    tok_count += 1
                    yield content, tok_count, ttft
        except Exception as e:
            yield f"Hey! How can I help you? ({e})", 1, 0.01


moe_engine = MoEManager()
