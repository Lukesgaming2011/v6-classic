"""
cli_ui.py - Console UI, ANSI Styling, Banners, and Interactive Terminal Helpers.
Extracted to keep core agent orchestration clean, modular, and maintainable.
"""

import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import time
import threading

# --- ANSI Color Styling Constants ---
COLOR_GRAY = "\033[90m"
COLOR_GREEN = "\033[32m"
COLOR_CYAN = "\033[36m"
COLOR_YELLOW = "\033[33m"
COLOR_RED = "\033[31m"
COLOR_MAGENTA = "\033[35m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"

SPINNER_CHARS = ["\u280b", "\u2819", "\u2839", "\u2838", "\u283c", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f"]
FALLBACK_SPINNER_CHARS = ["|", "/", "-", "\\"]

def safe_print(*args, **kwargs):
    sep = kwargs.get("sep", " ")
    end = kwargs.get("end", "\n")
    msg = sep.join(str(a) for a in args) + end
    try:
        if hasattr(sys.stdout, "buffer") and sys.stdout.buffer:
            sys.stdout.buffer.write(msg.encode("utf-8", errors="replace"))
            if kwargs.get("flush", False):
                sys.stdout.buffer.flush()
            return
    except Exception:
        pass
    try:
        sys.stdout.write(msg)
        if kwargs.get("flush", False):
            sys.stdout.flush()
    except Exception:
        try:
            enc = getattr(sys.stdout, "encoding", "utf-8") or "utf-8"
            sanitized = msg.encode(enc, errors="replace").decode(enc, errors="replace")
            sys.stdout.write(sanitized)
            if kwargs.get("flush", False):
                sys.stdout.flush()
        except Exception:
            pass

print = safe_print

def print_welcome_banner(model_name: str = "", tools_count: int = 0, is_ready: bool = True):
    """Prints the startup welcome, executive situational briefing, and engine status banner."""
    try:
        from helpers import desktop_awareness
        brief = desktop_awareness.get_executive_briefing_data()
    except Exception:
        brief = {}

    hw = brief.get("hardware", {})
    win = brief.get("window", {})
    media = brief.get("media", {})
    date_str = brief.get("date_str", time.strftime("%A, %B %d, %Y"))
    time_str = brief.get("time_str", time.strftime("%I:%M %p"))

    print(f"\n{COLOR_CYAN}╔══════════════════════════════════════════════════════════════════════════╗{COLOR_RESET}")
    ready_badge = f"{COLOR_GREEN}[ONLINE & READY]{COLOR_RESET}" if is_ready else f"{COLOR_YELLOW}[INITIALIZING]{COLOR_RESET}"
    print(f"{COLOR_CYAN}║{COLOR_RESET}  {COLOR_BOLD}GEMMA V6 EXECUTIVE COMMAND CONSOLE{COLOR_RESET} {ready_badge}")
    print(f"{COLOR_CYAN}║{COLOR_RESET}  {COLOR_GRAY}{date_str} • {time_str}{COLOR_RESET}")
    print(f"{COLOR_CYAN}╠══════════════════════════════════════════════════════════════════════════╣{COLOR_RESET}")

    # Hardware & Resources
    gpu_name = hw.get("gpu_name", "NVIDIA GPU")
    gpu_temp = f"{hw['gpu_temp_c']}°C" if hw.get("gpu_temp_c") else "Nominal"
    gpu_vram = ""
    if hw.get("gpu_mem_used_mb") and hw.get("gpu_mem_total_mb"):
        used_gb = hw["gpu_mem_used_mb"] / 1024
        tot_gb = hw["gpu_mem_total_mb"] / 1024
        pct = (hw["gpu_mem_used_mb"] / hw["gpu_mem_total_mb"]) * 100
        gpu_vram = f" | VRAM: {used_gb:.1f}/{tot_gb:.1f} GB ({pct:.0f}%)"

    print(f"{COLOR_CYAN}║{COLOR_RESET}  {COLOR_BOLD}GPU{COLOR_RESET}       : {COLOR_GREEN}{gpu_name}{COLOR_RESET} ({gpu_temp}{gpu_vram})")

    cpu_pct = f"{hw.get('cpu_percent', 0.0)}%"
    ram_str = f"{hw.get('ram_percent', 0.0)}% ({hw.get('ram_used_gb', 0)}/{hw.get('ram_total_gb', 0)} GB)"
    disk_str = f"{hw.get('disk_c_free_gb', 0)} GB Free" if hw.get('disk_c_free_gb') else ""
    disk_label = f" | Disk C: {disk_str}" if disk_str else ""
    print(f"{COLOR_CYAN}║{COLOR_RESET}  {COLOR_BOLD}CPU & RAM{COLOR_RESET} : CPU: {cpu_pct} | RAM: {ram_str}{disk_label}")

    # Media & Audio
    vol = media.get("volume", 0)
    vol_state = f"{vol}%" + (" (Muted)" if media.get("muted") else "")
    if media.get("active") and media.get("title"):
        artist = f" by {media['artist']}" if media.get('artist') else ""
        media_str = f"{COLOR_GREEN}{media['title']}{artist}{COLOR_RESET} [{media.get('status', 'Playing')}]"
    else:
        media_str = f"{COLOR_GRAY}No active media playback{COLOR_RESET}"
    print(f"{COLOR_CYAN}║{COLOR_RESET}  {COLOR_BOLD}Media{COLOR_RESET}     : {media_str} (Vol: {vol_state})")

    # Focus
    win_title = win.get("title", "")
    win_proc = win.get("process", "")
    if win_title:
        app_tag = f" ({win_proc})" if win_proc and win_proc.lower() not in win_title.lower() else ""
        print(f"{COLOR_CYAN}║{COLOR_RESET}  {COLOR_BOLD}Focus{COLOR_RESET}     : [{win_title[:55]}{app_tag}]")

    # Engine Status
    print(f"{COLOR_CYAN}╠══════════════════════════════════════════════════════════════════════════╣{COLOR_RESET}")
    print(f"{COLOR_CYAN}║{COLOR_RESET}  Model: {COLOR_CYAN}{model_name or 'Gemma 4 12B'}{COLOR_RESET} | Tools: {COLOR_GREEN}{tools_count} active tools{COLOR_RESET} | MoE: {COLOR_GRAY}Dual-Engine Active{COLOR_RESET}")
    print(f"{COLOR_CYAN}║{COLOR_RESET}  Controls: /help • /briefing • /contemplate • /scram • exit")
    print(f"{COLOR_CYAN}╚══════════════════════════════════════════════════════════════════════════╝{COLOR_RESET}\n")

def print_clear_screen_banner(registered_tools: dict = None):
    """Compatibility wrapper for the compact screen-only clear action."""
    from helpers import live_code
    live_code.clear_screen()


def print_sentinel_report(report: dict):
    """Renders a structured health and diagnostics report from Sentinel."""
    print(f"\n{COLOR_GREEN}=== Auto-Repair Sentinel Health Report ==={COLOR_RESET}")
    print(f"  Timestamp    : {report.get('timestamp', 'N/A')}")
    print(f"  Health Score : {report.get('health_score', 100)}/100 ({report.get('status', 'OK')})")
    code_syntax = report.get("code_syntax", {})
    print(f"  Code Syntax  : Scanned {code_syntax.get('scanned', 0)} files | Issues: {len(code_syntax.get('issues', []))}")
    resources = report.get("resources", {})
    print(f"  RAM Status   : {resources.get('ram_percent', 'N/A')}% (API Server Online: {resources.get('api_server_active', False)})")
    crashes = report.get("crashes", {})
    print(f"  Crash Log    : {crashes.get('crash_count', 0)} logged crashes")
    
    repairs = report.get("repairs_executed", [])
    if repairs:
        print(f"{COLOR_YELLOW}[Repairs Executed]:{COLOR_RESET}")
        for r in repairs:
            print(f"  \u21b3 {COLOR_YELLOW}{r}{COLOR_RESET}")
    else:
        print(f"  {COLOR_GREEN}\u2713 No auto-repairs required. System state is healthy.{COLOR_RESET}")

def start_spinner(status_msg: str, done_event: threading.Event, prefix: str = ""):
    """Launches a background daemon thread that renders an animated CLI spinner."""
    clean_msg = status_msg.replace("...", "").strip()
    if prefix:
        label = f"{prefix}: {clean_msg}" if clean_msg else prefix
    elif clean_msg.lower().startswith("loading") or clean_msg.lower().startswith("executing"):
        label = clean_msg
    else:
        label = f"Executing: {clean_msg}"

    def _worker():
        idx = 0
        while not done_event.is_set():
            time.sleep(0.08)
            if done_event.is_set():
                break
            try:
                from helpers import output_mode
                output_mode.check_expand_key()
            except Exception:
                pass
            spin = SPINNER_CHARS[idx % len(SPINNER_CHARS)]
            idx += 1
            try:
                print(f"\r\033[2K{COLOR_CYAN}{spin} [{label}...]{COLOR_RESET}", end="", flush=True)
            except (UnicodeEncodeError, Exception):
                fb = FALLBACK_SPINNER_CHARS[idx % len(FALLBACK_SPINNER_CHARS)]
                print(f"\r\033[2K{COLOR_CYAN}{fb} [{label}...]{COLOR_RESET}", end="", flush=True)

    first_spin = SPINNER_CHARS[0]
    try:
        print(f"\r\033[2K{COLOR_CYAN}{first_spin} [{label}...]{COLOR_RESET}", end="", flush=True)
    except (UnicodeEncodeError, Exception):
        print(f"\r\033[2K{COLOR_CYAN}* [{label}...]{COLOR_RESET}", end="", flush=True)
    t = threading.Thread(target=_worker, daemon=True, name="SpinnerThread")
    t.start()
    return t

def start_tool_spinner(status_msg: str, done_event: threading.Event):
    """Launches an animated CLI spinner for tool/task execution."""
    return start_spinner(status_msg, done_event, prefix="Executing")

def start_model_loading_spinner(done_event: threading.Event, model_name: str = ""):
    """Launches the animated CLI spinner for model loading."""
    msg = f"Loading Model ({model_name})" if model_name else "Loading Model"
    return start_spinner(msg, done_event)

def clear_spinner_line():
    """Clears the spinner status line cleanly."""
    print("\r\033[2K", end="", flush=True)

def print_memory_dashboard(mem_data: dict, filter_query: str = ""):
    """Renders a clean, colorized terminal dashboard of persistent user memories."""
    title_suffix = f" (Filter: '{filter_query}')" if filter_query else ""
    print("\n" + "=" * 60)
    print(f"  {COLOR_CYAN}\U0001f9e0 Gemma V6 Persistent Memory Dashboard{title_suffix}{COLOR_RESET}")
    print("=" * 60)

    facts = mem_data.get("user_facts", [])
    print(f"\n{COLOR_GREEN}[Core User Facts] ({len(facts)} entries):{COLOR_RESET}")
    if facts:
        for idx, f in enumerate(facts, 1):
            print(f"  {COLOR_YELLOW}[{idx}]{COLOR_RESET} {f}")
    else:
        print(f"  {COLOR_GRAY}(No facts matching query){COLOR_RESET}")

    prefs = mem_data.get("preferences", [])
    print(f"\n{COLOR_GREEN}[Preferences & Tastes] ({len(prefs)} entries):{COLOR_RESET}")
    if prefs:
        for idx, p in enumerate(prefs, 1):
            print(f"  {COLOR_YELLOW}[{idx}]{COLOR_RESET} {p}")
    else:
        print(f"  {COLOR_GRAY}(No preferences saved){COLOR_RESET}")

    learnings = mem_data.get("learnings", [])
    print(f"\n{COLOR_GREEN}[Coding Learnings & Solutions] ({len(learnings)} entries):{COLOR_RESET}")
    if learnings:
        for idx, l in enumerate(learnings, 1):
            if isinstance(l, dict):
                prob = l.get("problem", "")
                sol = l.get("solution", "")
                print(f"  {COLOR_YELLOW}[{idx}]{COLOR_RESET} {prob}")
                print(f"      {COLOR_CYAN}\u21b3 Solution:{COLOR_RESET} {sol}")
            else:
                print(f"  {COLOR_YELLOW}[{idx}]{COLOR_RESET} {l}")
    else:
        print(f"  {COLOR_GRAY}(No coding learnings saved){COLOR_RESET}")

    rules = mem_data.get("rules", [])
    print(f"\n{COLOR_GREEN}[Dynamic User Persona Rules] ({len(rules)} active):{COLOR_RESET}")
    if rules:
        for idx, r in enumerate(rules, 1):
            print(f"  {COLOR_YELLOW}[{idx}]{COLOR_RESET} {r}")
    else:
        print(f"  {COLOR_GRAY}(No custom persona rules active){COLOR_RESET}")

    kg = mem_data.get("knowledge_graph", {})
    entities = kg.get("entities", {})
    if entities:
        print(f"\n{COLOR_GREEN}[Entity Knowledge Graph] ({len(entities)} tracked entities):{COLOR_RESET}")
        for idx, (ent_name, ent_info) in enumerate(list(entities.items())[:6], 1):
            etype = ent_info.get("type", "Entity")
            rels = ent_info.get("relations", [])
            rel_str = f" \u2192 ({rels[0].get('relation')} {rels[0].get('target')})" if rels else ""
            print(f"  {COLOR_CYAN}\u2022{COLOR_RESET} {ent_name} ({etype}){rel_str}")

    print("\n" + "-" * 60)
    print(f"  {COLOR_GRAY}Commands: '/memory <search>' | '/memory delete <category> <#>' | '/recap'{COLOR_RESET}")
    print("=" * 60)


def print_session_recap(recap_data: dict):
    """Renders a comprehensive session activity and hardware recap dashboard."""
    print("\n" + "=" * 60)
    print(f"  {COLOR_CYAN}\U0001f4cb Gemma V6 Daily Session Recap{COLOR_RESET}")
    print("=" * 60)
    print(f"  Timestamp        : {recap_data.get('timestamp', 'N/A')}")
    print(f"  Active Mode      : {recap_data.get('mode', 'Normal Assistant Mode')}")
    print(f"  Last Interaction : {recap_data.get('last_interaction', 'N/A')}")
    
    hw = recap_data.get('hardware', {})
    if hw:
        print(f"  System Health    : {COLOR_GREEN}GPU {hw.get('gpu_temp', 'N/A')} | RAM {hw.get('ram_percent', 'N/A')}% | VRAM {hw.get('vram_str', 'N/A')}{COLOR_RESET}")

    print(f"\n{COLOR_GREEN}[Active Background Systems]:{COLOR_RESET}")
    print(f"  \u2022 Transcodes Running : {recap_data.get('active_transcodes', 0)} active HandBrake process(es)")
    print(f"  \u2022 Network Transfers  : {recap_data.get('network_transfers', 'Idle (0 active)')}")
    print(f"  \u2022 Media Playing      : {recap_data.get('now_playing', 'None')}")
    reminders = recap_data.get('reminders', 'None')
    print(f"  \u2022 Reminders & Jobs   : {reminders}")
    loras = recap_data.get('active_loras', {})
    if loras:
        lora_strs = [f"{k} ({v.get('scale', 1.0):.1f}x)" for k, v in loras.items()]
        print(f"  \u2022 Active LoRAs      : {COLOR_CYAN}{', '.join(lora_strs)}{COLOR_RESET}")

    fw = recap_data.get('fast_weights', {})
    if fw and fw.get('is_active'):
        print(f"  • Working Memory    : {COLOR_CYAN}{fw.get('turns_count', 0)} episodic turn(s) active (λ={fw.get('decay_lambda', 0.92):.2f}, η={fw.get('plasticity_eta', 0.10):.2f}){COLOR_RESET}")

    meta = recap_data.get('autotuner', {})
    if meta:
        telem = meta.get('telemetry', {})
        evo = meta.get('subsystems', {}).get('neuroevolution', {})
        print(f"  • Metacognitive Auto: {COLOR_CYAN}{meta.get('tuning_mode', 'auto').capitalize()} (Domain: {telem.get('domain', 'General')} | Evo Gen: {evo.get('generation', 0)}){COLOR_RESET}")

    goal = recap_data.get('active_goal')
    if goal:
        print(f"  • Autonomous Goal    : {COLOR_YELLOW}{goal}{COLOR_RESET}")

    print(f"\n{COLOR_GREEN}[Conversation & Activity]:{COLOR_RESET}")
    print(f"  \u2022 Turns This Session : {recap_data.get('turn_count', 0)} messages")
    recent = recap_data.get('recent_summary', [])
    if recent:
        print(f"  \u2022 Recent Activity    :")
        for r in recent:
            print(f"    - {r}")

    print("\n" + "-" * 60)
    print(f"  {COLOR_GRAY}Commands: '/memories' for long-term facts | '/sentinel' for self-healing{COLOR_RESET}")
    print("=" * 60)


def print_lora_dashboard(active_adapters: dict, available_adapters: list = None):
    """Renders an interactive terminal dashboard of hot-swapped LoRA adapters and live scales."""
    print("\n" + "=" * 60)
    print(f"  {COLOR_CYAN}\u26a1 Gemma V6 Dynamic LoRA Weight Dashboard{COLOR_RESET}")
    print("=" * 60)

    print(f"\n{COLOR_GREEN}[Active Hot-Swapped Adapters] ({len(active_adapters)} loaded in VRAM):{COLOR_RESET}")
    if active_adapters:
        for name, info in active_adapters.items():
            scale = info.get("scale", 1.0)
            sz = info.get("size_mb", 0.0)
            loaded_at = info.get("loaded_at", "N/A")
            bars = int(min(scale, 2.0) * 5)
            gauge = "\u2588" * bars + "\u2591" * max(0, 10 - bars)
            print(f"  {COLOR_YELLOW}\u2022{COLOR_RESET} {COLOR_CYAN}{name}{COLOR_RESET} [{COLOR_GREEN}{gauge}{COLOR_RESET}] {scale:.2f}x ({sz} MB, Loaded: {loaded_at})")
    else:
        print(f"  {COLOR_GRAY}(No dynamic adapters active \u2014 running pure base model weights){COLOR_RESET}")

    if available_adapters:
        print(f"\n{COLOR_GREEN}[Available Micro-Adapters on Disk] ({len(available_adapters)} found):{COLOR_RESET}")
        for item in available_adapters:
            is_active = item.get("is_active", False)
            badge = f"{COLOR_GREEN}[ACTIVE]{COLOR_RESET}" if is_active else f"{COLOR_GRAY}[IDLE]{COLOR_RESET}"
            print(f"  {badge} {item['name']} ({item['size_mb']} MB) \u2192 {item['filename']}")

    print("\n" + "-" * 60)
    print(f"  {COLOR_GRAY}Commands: '/lora load <name>' | '/lora unload <name>' | '/lora scale <name> <val>'{COLOR_RESET}")
    print("=" * 60)


def print_rome_dashboard(status: dict):
    """Renders an interactive terminal dashboard of closed-form surgical weight rewriter state."""
    print("\n" + "=" * 60)
    print(f"  {COLOR_CYAN}\u26a1 Gemma V6 Surgical Fact Rewriter (ROME & MEMIT){COLOR_RESET}")
    print("=" * 60)

    is_active = status.get("is_active", False)
    status_badge = f"{COLOR_GREEN}[ACTIVE IN VRAM]{COLOR_RESET}" if is_active else f"{COLOR_YELLOW}[OFFLINE / UNLOADED]{COLOR_RESET}"
    scale = status.get("scale", 1.0)
    bars = int(min(scale, 2.0) * 5)
    gauge = "\u2588" * bars + "\u2591" * max(0, 10 - bars)

    print(f"\n{COLOR_GREEN}[Weight Patch Status]:{COLOR_RESET} {status_badge}")
    print(f"  \u2022 Adapter Target     : {COLOR_CYAN}adapters/memory_patch.gguf{COLOR_RESET}")
    print(f"  \u2022 Injection Scale    : [{COLOR_GREEN}{gauge}{COLOR_RESET}] {scale:.2f}x multiplier")
    print(f"  \u2022 Compile Latency    : {COLOR_GREEN}{status.get('compile_duration_ms', 0.0):.2f} ms{COLOR_RESET} (Closed-form regularized least-squares)")
    print(f"  \u2022 Condition Number   : \u03ba = {status.get('condition_number', 0.0):.2f}")
    print(f"  \u2022 SVD Recon Error    : {status.get('reconstruction_error', 0.0):.6f}")

    layers = status.get("target_layers", [14, 15, 16, 18, 19, 20])
    projs = status.get("target_projections", ["attn_v", "attn_q"])
    projs_str = ", ".join(projs) if isinstance(projs, list) else str(projs)
    print(f"  \u2022 Target Projections : {COLOR_CYAN}Layers {layers} \u2192 {projs_str}{COLOR_RESET}")

    facts_count = status.get("facts_count", 0)
    recent_facts = status.get("recent_facts", [])
    print(f"\n{COLOR_GREEN}[Surgically Encoded Knowledge] ({facts_count} facts/rules in active weights):{COLOR_RESET}")
    if recent_facts:
        for idx, f in enumerate(recent_facts, 1):
            clean_f = f.replace("\n", " ").strip()
            if len(clean_f) > 75:
                clean_f = clean_f[:72] + "..."
            print(f"  {COLOR_YELLOW}{idx:02d}.{COLOR_RESET} {clean_f}")
    else:
        print(f"  {COLOR_GRAY}(No facts currently encoded in memory patch){COLOR_RESET}")

    print("\n" + "-" * 60)
    print(f"  {COLOR_GRAY}Commands: '/rewire' | '/rewire compile' | '/rewire fact <subj> -> <target>' | '/rewire unload'{COLOR_RESET}")
    print("=" * 60)


def print_fast_weights_dashboard(status: dict):
    """Renders an interactive terminal dashboard of fast-weights working memory state."""
    print("\n" + "=" * 60)
    print(f"  {COLOR_CYAN}\u26a1 Gemma V6 Fast-Weights Working Memory (Hopfield Matrix){COLOR_RESET}")
    print("=" * 60)

    is_active = status.get("is_active", False)
    status_badge = f"{COLOR_GREEN}[ACTIVE IN VRAM]{COLOR_RESET}" if is_active else f"{COLOR_YELLOW}[OFFLINE / IDLE]{COLOR_RESET}"
    scale = status.get("scale", 1.0)
    bars = int(min(scale, 2.0) * 5)
    gauge = "\u2588" * bars + "\u2591" * max(0, 10 - bars)

    decay = status.get("decay_lambda", 0.92)
    decay_bars = int(decay * 10)
    decay_gauge = "\u2588" * decay_bars + "\u2591" * max(0, 10 - decay_bars)

    plasticity = status.get("plasticity_eta", 0.10)
    plast_bars = int(min(plasticity * 50, 10))
    plast_gauge = "\u2588" * plast_bars + "\u2591" * max(0, 10 - plast_bars)

    print(f"\n{COLOR_GREEN}[Working Memory Status]:{COLOR_RESET} {status_badge}")
    print(f"  \u2022 Adapter Target     : {COLOR_CYAN}adapters/fast_weights.gguf{COLOR_RESET}")
    print(f"  \u2022 Injection Scale    : [{COLOR_GREEN}{gauge}{COLOR_RESET}] {scale:.2f}x multiplier")
    print(f"  \u2022 Retention Decay    : [{COLOR_CYAN}{decay_gauge}{COLOR_RESET}] \u03bb = {decay:.2f} (Turn forgetting rate)")
    print(f"  \u2022 Synaptic Plasticity: [{COLOR_YELLOW}{plast_gauge}{COLOR_RESET}] \u03b7 = {plasticity:.2f} (Outer-product weight)")
    print(f"  \u2022 Update Latency     : {COLOR_GREEN}{status.get('update_latency_ms', 0.0):.2f} ms{COLOR_RESET} (Thin QR-SVD rank factorization)")
    print(f"  \u2022 Associative Energy : ||S||_1 = {status.get('memory_energy', 0.0):.4f}")

    layers = status.get("target_layers", [1, 2, 3, 4])
    projs = status.get("target_projections", ["attn_v", "attn_q"])
    projs_str = ", ".join(projs) if isinstance(projs, list) else str(projs)
    print(f"  \u2022 Plastic Layers     : {COLOR_CYAN}Layers {layers} \u2192 {projs_str}{COLOR_RESET}")

    turns_count = status.get("turns_count", 0)
    recent_turns = status.get("recent_turns", [])
    print(f"\n{COLOR_GREEN}[Episodic Working Memory Buffer] ({turns_count} recent turn(s) imprinted):{COLOR_RESET}")
    if recent_turns:
        for t in recent_turns:
            print(f"  {COLOR_YELLOW}\u2022{COLOR_RESET} {t}")
    else:
        print(f"  {COLOR_GRAY}(Working memory buffer empty \u2014 updates dynamically as you chat){COLOR_RESET}")

    print("\n" + "-" * 60)
    print(f"  {COLOR_GRAY}Commands: '/fw' | '/fw decay <val>' | '/fw plasticity <val>' | '/fw clear' | '/fw scale <val>'{COLOR_RESET}")
    print("=" * 60)


def print_autotuner_dashboard(status: dict):
    """Renders an interactive terminal dashboard of the Metacognitive Auto-Tuner & Neuroevolution."""
    print("\n" + "=" * 62)
    print(f"  {COLOR_CYAN}🧬 Gemma V6 Self-Reflective Metacognitive Auto-Tuner{COLOR_RESET}")
    print("=" * 62)

    is_enabled = status.get("is_enabled", True)
    mode = status.get("tuning_mode", "auto").upper()
    mode_badge = f"{COLOR_GREEN}[AUTONOMOUS MODE: {mode}]{COLOR_RESET}" if is_enabled else f"{COLOR_YELLOW}[MANUAL / DISABLED]{COLOR_RESET}"
    total_actions = status.get("total_actions", 0)

    print(f"\n{COLOR_GREEN}[Metacognitive Status]:{COLOR_RESET} {mode_badge} ({total_actions} autonomous adjustments performed)")

    # Telemetry
    telem = status.get("telemetry", {})
    domain = telem.get("domain", "General Dialogue")
    conf = telem.get("domain_confidence", 0.85)
    cog_load = telem.get("cognitive_load", 0.35)
    load_bars = int(cog_load * 10)
    load_gauge = "█" * load_bars + "░" * max(0, 10 - load_bars)

    sent = telem.get("user_sentiment", 0.0)
    sent_sign = "+" if sent > 0 else ""
    sent_color = COLOR_GREEN if sent > 0 else (COLOR_RED if sent < 0 else COLOR_CYAN)

    print(f"\n{COLOR_GREEN}[Inferred Cognitive State]:{COLOR_RESET}")
    print(f"  • Task Domain        : {COLOR_CYAN}{domain}{COLOR_RESET} ({int(conf * 100)}% confidence)")
    print(f"  • Cognitive Load     : [{COLOR_YELLOW}{load_gauge}{COLOR_RESET}] {cog_load:.2f} (Task complexity)")
    print(f"  • User Sentiment     : [{sent_color}{sent_sign}{sent:.2f}{COLOR_RESET}] (Satisfaction/Correction indicator)")

    # Subsystems state
    subsystems = status.get("subsystems", {})
    loras = subsystems.get("active_loras", {})
    fw = subsystems.get("fast_weights", {})
    rome = subsystems.get("rome", {})
    evo = subsystems.get("neuroevolution", {})

    print(f"\n{COLOR_GREEN}[Autonomous Subsystem Allocations]:{COLOR_RESET}")
    # 1. LoRAs
    if loras:
        lora_desc = ", ".join([f"{k} ({v.get('scale', 1.0):.2f}x)" for k, v in loras.items()])
        print(f"  • Active LoRA Boosters: {COLOR_CYAN}{lora_desc}{COLOR_RESET}")
    else:
        print(f"  • Active LoRA Boosters: {COLOR_GRAY}None (Standby){COLOR_RESET}")

    # 2. Fast Weights
    fw_active = f"{COLOR_GREEN}Active{COLOR_RESET}" if fw.get("is_active") else f"{COLOR_GRAY}Idle{COLOR_RESET}"
    print(f"  • Fast-Weights Memory : {fw_active} (λ={fw.get('decay', 0.92):.2f}, η={fw.get('plasticity', 0.10):.2f}, scale={fw.get('scale', 1.0):.2f}x)")

    # 3. ROME Memory
    rome_active = f"{COLOR_GREEN}Active{COLOR_RESET}" if rome.get("is_active") else f"{COLOR_GRAY}Idle{COLOR_RESET}"
    print(f"  • ROME Surgical Patch : {rome_active} (scale={rome.get('scale', 1.0):.2f}x)")

    # 4. Neuroevolution
    evo_active = f"{COLOR_GREEN}Active{COLOR_RESET}" if evo.get("is_active") else f"{COLOR_GRAY}Standby{COLOR_RESET}"
    print(f"  • Neuroevolution      : {evo_active} (Gen {evo.get('generation', 0)} | Best Fit: {evo.get('best_fitness', 0.5):.4f} | Win Rate: {evo.get('win_rate_pct', 0.0):.1f}%)")

    # Recent reflections
    reflections = status.get("recent_reflections", [])
    print(f"\n{COLOR_GREEN}[Recent Metacognitive Reflections]:{COLOR_RESET}")
    if reflections:
        for ref in reflections[-3:]:
            ts = ref.get("timestamp", "")
            d = ref.get("domain", "")
            acts = ref.get("actions", [])
            print(f"  {COLOR_YELLOW}•{COLOR_RESET} [{ts}] {COLOR_CYAN}{d}{COLOR_RESET}:")
            for a in acts[:2]:
                print(f"    ↳ {COLOR_GRAY}{a}{COLOR_RESET}")
    else:
        print(f"  {COLOR_GRAY}(No self-reflective actions recorded yet — will adjust on conversation turns){COLOR_RESET}")

    print("\n" + "-" * 62)
    print(f"  {COLOR_GRAY}Commands: '/meta' | '/meta on|off' | '/meta mode auto|conservative|aggressive' | '/meta evolve'{COLOR_RESET}")
    print("=" * 62)


def print_deep_research_progress(stage: str, detail: str):
    """Prints live step progression during Deep Research solves."""
    stage_icons = {
        "INIT": "🚀",
        "AUTOTUNE": "🧬",
        "RESEARCH": "📚",
        "ROME": "⚡",
        "TREE_OF_THOUGHT": "🌿",
        "SANDBOX": "⚙️",
        "FAST_WEIGHTS": "🧠",
        "SYNTHESIS": "✨",
        "VERIFIER": "🛡️",
        "COMPLETE": "🎯"
    }
    icon = stage_icons.get(stage.upper(), "•")
    print(f"  {COLOR_CYAN}{icon} [{stage}]{COLOR_RESET} {detail}")


def print_deep_research_result(res: dict):
    """Renders the final Deep Research academic solution report."""
    print("\n" + "=" * 68)
    print(f"  {COLOR_CYAN}🎓 Gemma V6 Deep Research Academic Solution Report{COLOR_RESET}")
    print("=" * 68)

    prob = res.get("problem", "")
    print(f"\n{COLOR_GREEN}[Problem Statement]:{COLOR_RESET}")
    print(f"  {prob[:160]}...")

    domain = res.get("domain", "STEM")
    load = res.get("cognitive_load", 0.5)
    lat_s = res.get("total_latency_ms", 0.0) / 1000.0
    print(f"\n{COLOR_GREEN}[Metacognitive Profile]:{COLOR_RESET} {COLOR_CYAN}{domain}{COLOR_RESET} (Cognitive Load: {load:.2f} | Solve Latency: {lat_s:.2f}s)")

    axioms = res.get("discovered_axioms", [])
    if axioms:
        print(f"\n{COLOR_GREEN}[Surgically Ingested Theorems (Phase 2 ROME)]:{COLOR_RESET}")
        for ax in axioms[:2]:
            print(f"  {COLOR_YELLOW}•{COLOR_RESET} {COLOR_GRAY}{ax}{COLOR_RESET}")

    sandbox = res.get("symbolic_sandbox", {})
    if sandbox.get("success"):
        print(f"\n{COLOR_GREEN}[Deterministic SymPy Code Verification (Pillar 2)]:{COLOR_RESET}")
        out_s = sandbox.get("output") or str(sandbox.get("variables"))
        print(f"  {COLOR_GREEN}✓ Execution Output ({sandbox.get('latency_ms')}ms):{COLOR_RESET} {COLOR_CYAN}{out_s}{COLOR_RESET}")

    critique = res.get("critique_notes", "Passed")
    print(f"\n{COLOR_GREEN}[Adversarial Boundary Critique (Pillar 5)]:{COLOR_RESET}")
    print(f"  🛡️ {critique}")

    clean_ans = res.get("clean_answer", "")
    print(f"\n{COLOR_GREEN}[Definitive Verified Solution]:{COLOR_RESET}")
    print(f"  {clean_ans.strip()}")

    print("\n" + "=" * 68)

def print_tool_card(tool_name: str, args: dict, result: str, duration_sec: float = 0.0, is_error: bool = False):
    """
    Renders an aesthetically framed tool execution result card in the terminal.
    """
    from helpers.output_mode import is_debug, is_expanded
    if not (is_debug() or is_expanded()): return
    border_color = COLOR_RED if is_error else COLOR_CYAN
    title_color = COLOR_RED if is_error else COLOR_GREEN
    status_badge = f"{COLOR_RED}[FAILED]{COLOR_RESET}" if is_error else f"{COLOR_GREEN}[OK]{COLOR_RESET}"

    # Format arguments preview
    args_items = [f"{k}={repr(v)}" for k, v in args.items() if k not in ("content", "patch")]
    args_str = ", ".join(args_items)
    if len(args_str) > 55:
        args_str = args_str[:52] + "..."
    header = f" Tool: {tool_name} ({args_str}) " if args_str else f" Tool: {tool_name} "
    
    line_w = max(60, min(80, len(header) + 8))
    top_bar = f"\n{border_color}┌──{COLOR_RESET}{COLOR_BOLD}{title_color}{header}{COLOR_RESET}{border_color}{'─' * max(0, line_w - len(header) - 3)}┐{COLOR_RESET}"
    bottom_bar = f"{border_color}└{'─' * (line_w)}┘{COLOR_RESET}"

    print(top_bar)
    print(f"{border_color}│{COLOR_RESET} Status: {status_badge} | Duration: {COLOR_YELLOW}{duration_sec:.2f}s{COLOR_RESET}")
    res_clean = result.strip() if isinstance(result, str) else str(result)
    res_lines = res_clean.splitlines()
    for l in res_lines[:5]:
        clean_l = l[:75] + ("..." if len(l) > 75 else "")
        print(f"{border_color}│{COLOR_RESET} {clean_l}")
    if len(res_lines) > 5:
        print(f"{border_color}│{COLOR_RESET} {COLOR_GRAY}...[{len(res_lines) - 5} more lines]...{COLOR_RESET}")
    print(bottom_bar)





