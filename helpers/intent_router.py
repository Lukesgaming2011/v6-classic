import os
import sys
import re
from typing import Optional, List, Dict

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.append(project_dir)

from helpers import vector_memory

# Always include essential system tools regardless of prompt intent
MANDATORY_CORE_TOOLS = {
    "recall_context",
    "file_management",
    "run_command",
    "system_auto_repair",
    "manage_memory",
    "synthesize_tool",
    "sandbox_tools",
    "media_menu"
}

_TOOL_EMBEDDINGS_CACHE = {}

def get_tool_embedding(tool_name: str, tool_data: dict):
    """Computes and caches vector embedding for a tool definition."""
    if tool_name in _TOOL_EMBEDDINGS_CACHE:
        return _TOOL_EMBEDDINGS_CACHE[tool_name]

    desc = tool_data.get("description", "")
    args = tool_data.get("arguments", "")
    full_text = f"{tool_name} {desc} {args}"
    emb = vector_memory.get_text_embedding(full_text)
    _TOOL_EMBEDDINGS_CACHE[tool_name] = emb
    return emb

def filter_relevant_tools(user_query: str, registered_tools: dict, top_k: int = 4) -> dict:
    """
    Dynamically filters registered tools using semantic cosine similarity.
    Returns a dictionary of (Core Tools + Top K relevant tools).
    """
    if not user_query or not registered_tools:
        return registered_tools
    from helpers.answer_guidance import product_overview
    overview=product_overview(user_query)

    query_emb = vector_memory.get_text_embedding(user_query)

    scored_tools = []
    selected_tools = {}

    for t_name, t_data in registered_tools.items():
        lower_q = user_query.lower()
        include_verification = t_name == "verify_code" and (is_coding_query(user_query) or bool(re.search(r'\b(test|tests|verify|verification)\b', lower_q)))
        include_evidence = t_name == "search_project_evidence" and bool(re.search(r'\b(v6|api|source|docs|documentation|evidence)\b|\.(py|md|toml)\b', lower_q))
        include_desktop_vision = t_name == "control_desktop" and bool(
            re.search(
                r"\b(what am i doing|what i'?m doing|see what i'?m|what am i looking at|what am i working on|what am i watching|what'?s on my screen|what is on my screen|look at my screen|inspect screen|on my screen|on the screen|this window|my monitor|left monitor|right monitor|move (?:the |my )?(?:mouse|cursor)|click (?:on |the )?|double click|right click|drag (?:the )?mouse|scroll down|scroll up|type (?:this |into )|press (?:key|enter|escape|ctrl|alt)|control (?:my )?(?:pc|mouse|keyboard|desktop|screen)|open (?:up )?[a-z0-9_.\-]+|launch [a-z0-9_.\-]+|close [a-z0-9_.\-]+|minecraft|create a world|singleplayer|multiplayer)\b",
                lower_q,
            )
        )
        include_transcode = t_name in ('transcode_movie','transcode_tv_show','convert_media') and bool(re.search(r'\b(transcod\w*|encod\w*|convert\w*|blu[ -]?ray|blue[ -]?ray)\b',lower_q))
        include_image=t_name=='adjust_image' and bool(re.search(r'\b(darken|darker|brightness|night scene|picture|photo|image)\b',lower_q))
        if t_name in MANDATORY_CORE_TOOLS or include_verification or include_evidence or include_desktop_vision or include_transcode or include_image or (t_name=='web_search' and overview):
            selected_tools[t_name] = t_data
            continue

        t_emb = get_tool_embedding(t_name, t_data)
        sim = vector_memory.cosine_similarity(query_emb, t_emb)

        # Keyword boost for direct string matching and domain intents
        lower_q = user_query.lower()
        if t_name.lower() in lower_q:
            sim += 0.3
        elif t_name == "control_lights" and any(k in lower_q for k in ("light", "lights", "lamp", "bulb", "dim", "brightness", "brighten", "hubspace", "bedroom", "warm white", "daylight", "kelvin", "mr room", "movie mode", "night mode", "reading mode", "scene")):
            sim += 0.4
        elif t_name == "control_phone" and not overview and any(k in lower_q for k in ("phone", "android", "samsung", "mobile", "scrcpy", "sms", "text message", "phone screen", "tap phone", "swipe phone", "phone battery")):
            sim += 0.4
        elif t_name == "control_desktop" and any(k in lower_q for k in ("screen", "monitor", "window", "desktop", "doing", "watching", "looking at", "working on", "volume", "mute", "spotify", "youtube", "mouse", "cursor", "click", "scroll", "drag", "keyboard", "hotkey", "shortcut", "open", "launch", "close", "minecraft", "game", "world", "menu", "button", "singleplayer")):
            sim += 0.4
        elif t_name == "convert_media" and any(k in lower_q for k in ("convert", "avi", "3ds", "mp4", "mp3", "transcode", "turn into")):
            sim += 0.25
        elif t_name == "play_music" and (any(k in lower_q for k in ("play", "music", "song", "track", "maroon", "artist", "album", "playlist", "favorites", "volume", "sound", "pause", "resume", "skip", "next", "shuffle", "find it", "find itt", "find that track", "supersonic", "navidrome")) or lower_q.startswith("play ")):
            sim += 0.5
        elif t_name == "get_lyrics" and any(k in lower_q for k in ("lyric", "lyrics", "song", "singing", "words to", "track")):
            sim += 0.45

        scored_tools.append((t_name, t_data, sim))

    # Sort non-core tools by relevance score descending
    scored_tools.sort(key=lambda x: x[2], reverse=True)

    # Select top_k non-core tools
    for t_name, t_data, sim in scored_tools[:top_k]:
        selected_tools[t_name] = t_data

    return selected_tools

def is_coding_query(query: str, coding_mode: bool = False) -> bool:
    """
    Evaluates whether a user prompt is specifically asking for coding/engineering implementation.
    """
    if coding_mode:
        return True
    # Paths and substrings such as "api" in "capital" are not coding requests.
    lower = re.sub(r'"[^"\n]*"|\'[^\'\n]*\'', ' ', query.lower())
    lower = re.sub(r'[a-z]:[\\/][^\s]+', ' ', lower)
    coding_indicators = [
        'def ', 'class ', 'import ', 'return ', 'function', 'variable', 'syntax',
        'traceback', 'exception', 'refactor', 'write a script', 'write a python',
        'implement', 'debug', 'algorithm', 'sqlite', 'api', 'regex',
        'pygame', 'html', 'css', 'javascript', 'unittest', 'pytest', 'compile'
    ]
    if any(re.search(r'(?<!\w)' + re.escape(ind.strip()) + r'(?!\w)', lower) for ind in coding_indicators):
        return True
    if re.search(r'\w\.(py|js|ts|cpp|rs|ps1|sh|bat|go|cs)\b', lower):
        return True
    # A bare mention of "code"/"script" ("you could gain this skill with code")
    # is conversation, not a request. Require a build/edit verb or a concrete
    # object ("my code", "this script") before launching a coding task.
    if re.search(r'\b(code|coding|script|program)\b', lower):
        request_verb = r'\b(write|make|build|create|generate|fix|edit|change|update|modify|add|rewrite|review|optimi[sz]e|convert|port|code me|show me)\b'
        concrete_object = r'\b(the|my|this|that|your|some|a|new)\s+(code|script|program)\b'
        return bool(re.search(request_verb, lower) or re.search(concrete_object, lower))
    return False

def get_recent_context_summary(messages: Optional[list] = None) -> dict:
    """
    Inspects recent conversation turns to detect active context topics
    (e.g., smart lights, media/audio, coding, desktop tasks).
    """
    ctx = {
        "recent_lights": False,
        "recent_media": False,
        "recent_coding": False,
        "last_action": None
    }
    if not messages:
        return ctx

    # Check last 6 turns working backwards
    for m in reversed(messages[-6:]):
        content = m.get("content", "")
        if isinstance(content, str):
            content_lower = content.lower()
            if "control_lights" in content_lower or any(k in content_lower for k in ("light", "lights", "lamp", "bedroom", "hubspace", "dim")):
                ctx["recent_lights"] = True
                if not ctx["last_action"]:
                    ctx["last_action"] = "control_lights"
            if "control_desktop" in content_lower or "play_music" in content_lower or any(k in content_lower for k in ("volume", "mute", "spotify", "music", "maroon", "song", "track", "supersonic")):
                ctx["recent_media"] = True
                if not ctx["last_action"]:
                    ctx["last_action"] = "play_music" if "play_music" in content_lower or any(k in content_lower for k in ("music", "song", "maroon", "track", "play")) else "control_desktop"
            if any(k in content_lower for k in ("```python", "def ", "class ", "traceback", "syntaxerror")):
                ctx["recent_coding"] = True
    return ctx

def route_query_complexity(user_input: str, coding_mode: bool = False, messages: Optional[list] = None) -> dict:
    """
    Autonomously evaluates the inherent cognitive complexity and reasoning demand of a user query.
    Dynamically routes between MoE Fast Expert (2B), CODING, VISION, and DEEP (12B),
    taking active conversation history and contextual follow-ups into account.
    """
    text = user_input.strip()
    text_lower = text.lower()

    # Analyze active conversation context for follow-up continuation commands
    ctx = get_recent_context_summary(messages)

    LIGHTS_FOLLOW_UP_PHRASES = (
        "back on", "now on", "turn them on", "turn it on", "put them on", "turn them back on",
        "turn back on", "lights back on", "back on plz", "on plz", "now on plz",
        "now off", "back off", "turn them off", "turn it off", "shut them off", "put them off",
        "turn back off", "lights back off", "off plz", "now off plz",
        "dim them", "dim it", "brighter", "darker", "dimmer", "make it brighter", "make them brighter"
    )
    is_lights_continuation = ctx["recent_lights"] and any(p in text_lower for p in LIGHTS_FOLLOW_UP_PHRASES)
    is_lights = is_lights_continuation or any(k in text_lower for k in ("light", "lights", "lamp", "bulb", "dim", "hubspace", "bedroom"))

    # 0. MoE Neural Gating: check if Fast Expert should handle
    try:
        from helpers import moe_manager
        if hasattr(moe_manager, "moe_engine"):
            moe_intent = moe_manager.moe_engine.classify_intent(text, coding_mode=coding_mode, messages_history=messages)
            if moe_intent == "FAST" and not is_lights_continuation:
                return {
                    "mode": "FAST",
                    "score": 0.0,
                    "temperature": 0.70,
                    "min_p": 0.10,
                    "max_tokens": None,
                    "skip_thoughts": True,
                    "is_action": False
                }
    except Exception:
        pass

    words = text_lower.split()
    word_count = len(words)

    # 1. Action & Tool Execution Demand (Smart Home, Desktop, Media, Terminal, Phone, Games/Apps)
    action_keywords = [
        "light", "lights", "lamp", "bulb", "dim", "brightness", "brighten", "hubspace", "bedroom",
        "turn on", "turn off", "shut off", "power on", "power off", "switch on", "switch off",
        "back on", "back off", "now on", "now off", "turn them on", "turn them off", "turn it on", "turn it off",
        "lights on", "lights off", "phone", "android", "scrcpy", "adb", "volume", "mute", "unmute",
        "spotify", "play music", "play", "playing", "song", "track", "maroon 5", "find it", "find itt", "pause", "resume", "skip", "lyrics", "lyric", "words to", "download", "rip media", "weather", "forecast",
        "restart", "powershell", "cmd", "run command", "screenshot", "mouse", "cursor", "click", "double click",
        "right click", "scroll down", "scroll up", "drag", "open", "close", "launch", "minecraft", "create a world",
        "singleplayer", "reminder", "schedule", "alarm", "timer"
    ]
    if is_lights or any(re.search(r'\b' + re.escape(kw) + r'\b', text_lower) for kw in action_keywords) or any(k in text_lower for k in ["turn off", "turn on", "shut off", "power off", "lights off", "lights on", "back on", "now off", "now on"]):
        return {
            "mode": "ACTION",
            "score": 0.90,
            "temperature": 0.20,
            "min_p": 0.05,
            "max_tokens": None,
            "skip_thoughts": False,
            "is_action": True
        }

    # 2. Check for image/media/screen/activity indicators
    if any(ext in text_lower for ext in [
        ".png", ".jpg", ".jpeg", ".mp4", ".mp3", "screenshot", "inspect screen", "look at my screen",
        "on my screen", "on the screen", "what am i doing", "what i'm doing", "what im doing",
        "see what i'm", "see what im", "what am i looking at", "what am i working on", "what am i watching",
        "this window", "my monitor", "left monitor", "right monitor"
    ]):
        return {"mode": "VISION", "score": 0.50, "temperature": 0.5, "min_p": 0.05, "max_tokens": None, "skip_thoughts": False}

    # 2. Coding Intent & Syntax Demand
    code_syntax_patterns = [
        r'\bdef\s+\w+\s*\(', r'\bclass\s+\w+', r'\bimport\s+\w+', r'\bfrom\s+\w+\s+import',
        r'```', r'\bfunction\b', r'\breturn\b', r'[{};]{2,}', r'->\s*\w+'
    ]
    code_keywords = [
        'code', 'script', 'python', 'pygame', 'html', 'css', 'javascript', 'bug', 'error',
        'traceback', 'syntaxerror', 'refactor', 'algorithm', 'function', 'class', 'api',
        'endpoint', 'sqlite', 'sql', 'regex', 'unittest', 'compile', 'repo', 'git'
    ]
    code_score = 0.0
    if any(re.search(p, text) for p in code_syntax_patterns):
        code_score += 0.60
    code_hits = sum(1 for kw in code_keywords if re.search(r'\b' + re.escape(kw) + r'\b', text_lower))
    code_score += min(0.60, code_hits * 0.20)

    if coding_mode or is_coding_query(user_input, coding_mode) or code_score >= 0.40 or any(k in text_lower for k in ['write code', 'fix the code', 'code me', 'implement', 'debug this']):
        return {"mode": "CODING", "score": round(code_score, 2), "temperature": 0.2, "min_p": 0.05, "max_tokens": None, "skip_thoughts": True, "is_coding": True}

    # 3. Mathematical, Formal Logic & STEM Demand
    math_symbols = ['∫', '∑', '√', '≡', '∈', '⊆', '≠', '≈', '∂', '∇', r'\frac', r'\int']
    symbol_score = sum(1 for s in math_symbols if s in text) * 0.30

    math_patterns = [
        r'\b\d+\s*[\+\-\*\/\^=]\s*\d+',
        r'\b[a-z]\s*=\s*[\d\w\+\-\*\/]+',
        r'\b\d+\s*%\s*of\s+\d+',
        r'\$\s*\d+(?:\.\d+)?',
        r'\b(?:cost|costs|total|more than|less than|divided by|multiplied by)\b'
    ]
    calc_hits = sum(1 for p in math_patterns if re.search(p, text_lower))
    calc_score = min(0.60, calc_hits * 0.20)

    stem_keywords = [
        'prove', 'proof', 'theorem', 'lemma', 'derive', 'derivation', 'calculate', 'compute',
        'integral', 'derivative', 'eigenvalue', 'matrix', 'modulo', 'prime', 'probability',
        'combinatorics', 'permutation', 'deduce', 'deduction', 'logic puzzle', 'riddle',
        'paradox', 'contradiction', 'axiom', 'physics', 'equation', 'equations', 'metric',
        'schrodinger', 'quantum', 'calculus', 'algebra', 'geometry', 'topology', 'hypothesis'
    ]
    stem_hits = sum(1 for kw in stem_keywords if re.search(r'\b' + re.escape(kw) + r'\b', text_lower))
    stem_score = min(0.80, stem_hits * 0.25) + symbol_score + calc_score

    # 4. Multi-Step Analytical Reasoning Demand
    analytical_keywords = [
        'analyze', 'analysis', 'compare', 'contrast', 'trade-offs', 'tradeoffs',
        'step by step', 'pros and cons', 'synthesize', 'critique', 'root cause',
        'architecture', 'scalability', 'benchmark', 'tradeoff', 'system design',
        'optimize', 'optimization', 'complexity analysis', 'big o'
    ]
    analytical_hits = sum(1 for kw in analytical_keywords if re.search(r'\b' + re.escape(kw) + r'\b', text_lower))
    analytical_score = min(0.60, analytical_hits * 0.25)

    question_count = text.count('?')
    has_numbered_steps = bool(re.search(r'\b(?:1\.|step\s*1)\b', text_lower))
    structure_score = 0.0
    if question_count >= 2:
        structure_score += 0.20
    if has_numbered_steps:
        structure_score += 0.30
    if word_count > 60:
        structure_score += 0.20

    reasoning_demand = stem_score + analytical_score + structure_score

    # 5. Autonomous Depth Classification (unlimited output length; never hard-cap tokens)
    if reasoning_demand < 0.40:
        return {
            "mode": "FAST",
            "score": round(reasoning_demand, 2),
            "temperature": 0.35,
            "min_p": 0.12,
            "max_tokens": None,
            "skip_thoughts": True
        }

    return {
        "mode": "DEEP",
        "score": round(reasoning_demand, 2),
        "temperature": 0.60,
        "min_p": 0.05,
        "max_tokens": None,
        "skip_thoughts": False
    }
