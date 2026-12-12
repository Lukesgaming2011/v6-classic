"""
helpers/context_manager.py - Conversation Context Window & Memory Compaction Manager.

Handles:
- User message preparation and attachment parsing (images, audio, video frames, local file hints)
- Context budgeting and token headroom enforcement
- Dynamic prompt pruning and non-blocking extractive turn summarization
- Asynchronous background fact consolidation into persistent RAG memory
- Session recaps and persistence on shutdown
"""

import os
import sys
import re
import time
import json
import threading
from typing import List, Dict, Any, Tuple, Optional

class ContextWindowError(ValueError):
    """The current request cannot fit without losing its input or instructions."""

def get_safe_context_token_budget(llm=None, app_config=None, generation_tokens=2048) -> int:
    ctx = int((app_config or {}).get("system", {}).get("context_tokens", 16384))
    if llm is not None:
        ctx = int(llm.n_ctx())
    return max(1, ctx - int(generation_tokens) - 128)

def count_prompt_tokens(messages, llm=None):
    # Native media preflight is repeated by callers and the inference gate.
    # Cache only counts, keyed by all input content and the current handler.
    if llm is None:
        return _count_prompt_tokens_uncached(messages, llm)
    import hashlib
    key = (id(getattr(llm, 'chat_handler', None)), hashlib.sha256(
        json.dumps(messages, sort_keys=True, ensure_ascii=False).encode('utf-8')).digest())
    cache = getattr(llm, '_v6_token_counts', None)
    if cache is None:
        cache = llm._v6_token_counts = {}
    if key not in cache:
        value = _count_prompt_tokens_uncached(messages, llm)
        if len(cache) >= 32:
            cache.clear()
        cache[key] = value
    return cache[key]

def _count_prompt_tokens_uncached(messages, llm=None):
    """Count the rendered chat template, including native media tokenization."""
    if llm is None:
        # Conservative fallback for callers without a model; live inference is exact.
        return sum(len(str(m.get('content', '')).encode('utf-8')) + 32 for m in messages) + 32
    if getattr(llm, '_v6_remote_backend', False):
        return llm.count_chat_tokens(messages)
    handler = getattr(llm, 'chat_handler', None)
    has_media = any(isinstance(m.get('content'), list) and any(
        isinstance(item, dict) and ('image_url' in item or 'audio_url' in item)
        for item in m['content']) for m in messages)
    if has_media:
        if handler is None or not hasattr(handler, 'count_prompt_tokens'):
            raise ContextWindowError('Native media token counting requires the V6 multimodal handler.')
        return handler.count_prompt_tokens(llm, messages)
    if hasattr(llm, 'count_chat_tokens'):
        return llm.count_chat_tokens(messages)
    formatter = getattr(llm, '_v6_chat_formatter', None)
    if formatter is None:
        chat_handler = getattr(llm, '_chat_handlers', {}).get(llm.chat_format)
        if chat_handler is None:
            from llama_cpp import llama_chat_format
            chat_handler = llama_chat_format.get_chat_completion_handler(llm.chat_format)
        closure = dict(zip(getattr(chat_handler, '__code__', type('', (), {'co_freevars': ()})()).co_freevars,
                           getattr(chat_handler, '__closure__', ()) or ()))
        if 'chat_formatter' not in closure:
            raise ContextWindowError('Cannot determine the active text chat template for exact budgeting.')
        formatter = closure['chat_formatter'].cell_contents
        llm._v6_chat_formatter = formatter
    rendered = formatter(messages=messages)
    return len(llm.tokenize(rendered.prompt.encode('utf-8'), add_bos=not rendered.added_special, special=True))

def truncate_message_content(m: dict, max_toks: int = 8000) -> dict:
    """
    Truncates individual oversized message turns to prevent any single turn
    from consuming the entirety of the context window.
    """
    content = m.get("content", "")
    max_chars = max(1000, max_toks * 3)
    if isinstance(content, str) and len(content) > max_chars:
        m = m.copy()
        m["content"] = content[:max_chars] + "\n[...Content truncated to fit context window...]"
    elif isinstance(content, list):
        new_items = []
        media_items = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    txt = item.get("text", "")
                    if len(txt) > max_chars:
                        item = item.copy()
                        item["text"] = txt[:max_chars] + "\n[...Content truncated to fit context window...]"
                    new_items.append(item)
                elif item.get("type") in ("image_url", "audio_url") or "image_url" in item or "audio_url" in item:
                    media_items.append(item)
                else:
                    new_items.append(item)
        # Cap media frames if they would blow past safe budget (768 tokens per vision frame)
        max_media_count = max(1, max_toks // 768)
        if len(media_items) > max_media_count:
            step = len(media_items) / float(max_media_count)
            media_items = [media_items[int(i * step)] for i in range(max_media_count)]
        new_items.extend(media_items)
        m = m.copy()
        m["content"] = new_items
    return m

def summarize_older_conversation_turns(target_llm, older_messages: list) -> str:
    """Keep explicit requests and tool-verified file actions as separate evidence."""
    constraints = []
    requests = []
    files = {}
    for message in older_messages:
        verified = message.get('_v6_verified_files')
        if isinstance(verified, dict):
            files.update({path: action for path, action in verified.items()
                          if isinstance(path, str) and isinstance(action, str)})
        if message.get('role') != 'user':
            continue
        content = message.get('content')
        if isinstance(content, list):
            content = '\n'.join(part.get('text', '') for part in content
                                if isinstance(part, dict) and part.get('type') == 'text')
        if not isinstance(content, str) or content.startswith(('[System', 'System:', 'Tool observation:')):
            continue
        content = content.strip()
        if content:
            requests.append(' '.join(content.split())[:220])
        for line in re.split(r'\n+|(?<=[.!?])\s+', content):
            if re.search(r"\b(?:must|never|always|only|do not|don't|keep|require[ds]?)\b", line, re.I):
                constraints.append(' '.join(line.split())[:220])
    sections = []
    for title, entries in (
        ('Earlier user constraints (newer instructions take precedence)', list(dict.fromkeys(constraints))[-6:]),
        ('Verified file actions', [f'{action}: {path[:240]}' for path, action in list(files.items())[-8:]]),
        ('Earlier user requests', list(dict.fromkeys(requests))[-4:]),
    ):
        if entries:
            sections.append(title + '\n' + '\n'.join('- ' + entry for entry in entries))
    return '\n'.join(sections)


def prune_messages(messages: list, max_tokens=None, target_llm=None):
    """Keep a contiguous recent conversation without truncating current input.

    Preserve all system instructions and the newest user request. Remove complete
    older exchanges only when necessary, and include a recap only if it also fits.
    """
    if not messages:
        return [], []
    budget = max_tokens if max_tokens is not None else get_safe_context_token_budget(target_llm)
    retained = list(messages)
    excluded = []
    while count_prompt_tokens(retained, target_llm) > budget:
        user_indices = [i for i, m in enumerate(retained) if m.get('role') == 'user']
        if len(user_indices) < 2:
            raise ContextWindowError('Current input exceeds token budget. Reduce input or requested output.')
        end = user_indices[1]
        removable = [i for i in range(end) if retained[i].get('role') != 'system']
        if not removable:
            break
        excluded.extend(retained[i] for i in removable)
        removed = set(removable)
        retained = [m for i, m in enumerate(retained) if i not in removed]
    if excluded:
        recap = summarize_older_conversation_turns(target_llm, excluded)
        index = next((i for i, m in enumerate(retained) if m.get('role') == 'user'), None)
        if recap and index is not None and isinstance(retained[index].get('content'), str):
            candidate = list(retained)
            candidate[index] = dict(candidate[index], content=f'[{recap}]\n\n{candidate[index]["content"]}')
            if count_prompt_tokens(candidate, target_llm) <= budget:
                retained = candidate
    return retained, excluded

def consolidate_pruned_in_background(llm, excluded_messages: list, memory_helpers=None):
    """
    Asynchronous factual consolidation: parses pruned older turns in a daemon worker thread
    to extract persistent user profile facts and memories without pausing main chat.
    """
    if not excluded_messages or not memory_helpers:
        return

    def worker():
        try:
            for m in excluded_messages:
                content = m.get("content", "")
                if m.get("role") == "user" and isinstance(content, str):
                    clean_text = re.sub(r"^\[System Metadata - [^\]]+\]\n", "", content).strip()
                    # Auto-detect profile statements
                    name_m = re.search(r"\bmy name is ([A-Z][a-z]+)\b", clean_text, re.IGNORECASE)
                    if name_m and hasattr(memory_helpers, "update_profile"):
                        memory_helpers.update_profile("name", name_m.group(1).title())
                    fav_m = re.search(r"\bmy favorite ([\w\s]+) is ([\w\s]+)\b", clean_text, re.IGNORECASE)
                    if fav_m and hasattr(memory_helpers, "add_preference"):
                        memory_helpers.add_preference(f"Favorite {fav_m.group(1).strip()}: {fav_m.group(2).strip()}")
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()

def prepare_user_message(
    user_input: str,
    multimodal_enabled: bool,
    time_prefix: str = "",
    load_media_func=None
) -> dict:
    """
    Prepares user input into a multimodal LLM turn dictionary, extracting referenced media
    files (images, video, audio) or annotating local file references.
    """
    prefix_block = f"{time_prefix.strip()}\n\n" if time_prefix and time_prefix.strip() else ""

    if not multimodal_enabled:
        return {"role": "user", "content": f"{prefix_block}{user_input}"}

    tokens = re.findall(r'(?:"([^"]+)"|\'([^\']+)\'|([^\s\x00-\x1f\x7f]+))', user_input)
    found_files = []

    for token_tuple in tokens:
        token = next((t for t in token_tuple if t), "").strip()
        if not token:
            continue
        if os.path.isfile(token):
            found_files.append(os.path.abspath(token))

    if not found_files:
        return {"role": "user", "content": f"{prefix_block}{user_input}"}

    media_contents = []
    file_hints = []
    MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".mp4", ".mkv", ".avi", ".mov", ".wav", ".mp3", ".ogg", ".flac"}

    for file_path in found_files:
        base_name = os.path.basename(file_path)
        ext = os.path.splitext(file_path)[1].lower()
        size_mb = (os.path.getsize(file_path) / (1024 * 1024)) if os.path.exists(file_path) else 0.0

        if ext in MEDIA_EXTS and load_media_func:
            item = load_media_func(file_path, multimodal_enabled=True)
            if item:
                if isinstance(item, list):
                    media_contents.extend(item)
                    file_hints.append(f"[Media Attached - Video: '{base_name}' ({file_path})]")
                elif isinstance(item, dict):
                    media_contents.append(item)
                    hint_type = "Image"
                    if item.get("image_url", {}).get("url", "").startswith("data:audio/"):
                        hint_type = "Audio"
                    file_hints.append(f"[Media Attached - {hint_type}: '{base_name}' ({file_path})]")
        else:
            if ext in (".gguf", ".safetensors", ".bin", ".pt", ".pth", ".onnx"):
                file_desc = f"GGUF/AI Model File ({size_mb:.1f} MB)"
            elif ext in (".py", ".js", ".ts", ".cpp", ".c", ".h", ".rs", ".go", ".json", ".yaml", ".yml", ".md", ".txt"):
                file_desc = f"Source Code/Text ({size_mb:.2f} MB)"
            else:
                file_desc = f"Local File ({size_mb:.1f} MB)"
            file_hints.append(f"[Local File Detected: '{file_path}' | Type: {file_desc}]")

    hint_text = "\n".join(file_hints)
    full_text = f"{prefix_block}{hint_text}\n\n{user_input}" if hint_text else f"{prefix_block}{user_input}"

    if media_contents:
        media_contents.append({"type": "text", "text": full_text})
        return {"role": "user", "content": media_contents}
    else:
        return {"role": "user", "content": full_text}

def save_session_summary(llm, messages: list, memory_helpers=None):
    """
    Saves a session summary turn when the application exits.
    """
    if not memory_helpers or not messages or len(messages) <= 1:
        return
    try:
        user_turns = [m.get("content", "") for m in messages if m.get("role") == "user" and isinstance(m.get("content"), str)]
        if user_turns and hasattr(memory_helpers, "add_session_summary"):
            topics = user_turns[-3:]
            recap_str = f"Session on {time.strftime('%Y-%m-%d %H:%M')}: Discussed {len(user_turns)} topics including {'; '.join(topics[:2])}"
            memory_helpers.add_session_summary(recap_str)
    except Exception:
        pass
