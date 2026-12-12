"""
helpers/cli_commands.py - Interactive CLI Slash Commands & Subsystem Dashboards.

Handles all `/` commands for Gemma V6:
- System & Session: `/help`, `/clear`, `/recap`, `/session`, `/clean`, `/prune`, `/sentinel`, `/health`
- Mode Toggles: `/code`, `/tts`, `/tools`, `/idle`, `/goal`
- AI Research & Neuroevolution: `/deepsolve`, `/meta`, `/autotune`, `/fw`, `/fastweights`, `/rome`, `/rewire`, `/lora`, `/selftrain`
- Autonomous Background Copilot: `/project`, `/status`, `/tell`
- Memory Inspection & Editing: `/memory`, `/facts`, `/profile`
"""

import os
import time
from typing import Tuple, Dict, Any

def handle_slash_command(user_input: str, ctx: Dict[str, Any]) -> Tuple[bool, bool]:
    """
    Executes an interactive slash command.
    Returns: (was_handled: bool, should_exit: bool)
    """
    cmd = user_input.strip()
    if not cmd.startswith("/") and cmd.lower() not in ("clear", "cls", "help", "tools", "exit", "quit"):
        return False, False

    cmd_lower = cmd.lower()
    cmd_parts = cmd.split()
    cmd_root = cmd_parts[0].lower() if cmd_parts else ""

    if cmd_root == '/debug':
        from helpers import output_mode
        option=cmd_parts[1].lower() if len(cmd_parts)>1 else ('off' if output_mode.is_debug() else 'on')
        if len(cmd_parts)>2 or option not in ('on','off'):
            print('Usage: /debug [on|off]');return True,False
        output_mode.set_debug(option=='on');ctx['VERBOSE']=output_mode.is_debug()
        print('Debug mode '+option+'.');return True,False

    if cmd_root in ('/expand', '/working', '/activity'):
        from helpers import output_mode
        if len(cmd_parts) > 1:
            option = cmd_parts[1].lower()
            if option in ('on', 'true', '1'):
                output_mode.set_expanded(True)
                print('Expanded working mode enabled. Real-time tool execution cards and step details will be shown.')
                return True, False
            elif option in ('off', 'false', '0'):
                output_mode.set_expanded(False)
                print('Expanded working mode disabled. Clean progress mode restored.')
                return True, False
            elif option == 'status':
                state = "enabled" if output_mode.is_expanded() else "disabled"
                print(f"Expanded working mode is currently {state}.")
                return True, False
        recent = output_mode.get_recent_activity()
        if recent:
            print(output_mode.format_recent_activity())
        else:
            new_state = not output_mode.is_expanded()
            output_mode.set_expanded(new_state)
            state_str = "enabled (detailed tool cards & reasoning active)" if new_state else "disabled (clean progress active)"
            print(f"Expanded working mode {state_str}. (Use '/expand on' or '/expand off' to set explicitly, or press 'e' while working).")
        return True, False

    # Constants & styling
    cli_ui = ctx.get("cli_ui")
    COLOR_CYAN = getattr(cli_ui, "COLOR_CYAN", "\033[36m")
    COLOR_GREEN = getattr(cli_ui, "COLOR_GREEN", "\033[32m")
    COLOR_YELLOW = getattr(cli_ui, "COLOR_YELLOW", "\033[33m")
    COLOR_RED = getattr(cli_ui, "COLOR_RED", "\033[31m")
    COLOR_GRAY = getattr(cli_ui, "COLOR_GRAY", "\033[90m")
    COLOR_MAGENTA = getattr(cli_ui, "COLOR_MAGENTA", "\033[35m")
    COLOR_BOLD = getattr(cli_ui, "COLOR_BOLD", "\033[1m")
    COLOR_RESET = getattr(cli_ui, "COLOR_RESET", "\033[0m")

    # 1. Exit / Quit
    if cmd_lower in ("exit", "quit", "/exit", "/quit"):
        print("\n  Goodbye!")
        return True, True

    # 1B. Emergency Kill Switch / SCRAM Protocol
    if cmd_root in ("/killswitch", "/scram", "/emergency", "/halt"):
        try:
            from helpers import kill_switch
            kill_switch.trigger_scram("Manual /scram command issued by user in CLI")
        except Exception as e:
            print(f"\n[FATAL SCRAM FAILURE: {e}] - Force exiting process.")
            import os
            os._exit(0)
        return True, True

    # 2. Clear Screen
    if cmd_lower in ("clear", "cls", "/clear", "/cls", "clear screen", "clear terminal"):
        from helpers import live_code
        live_code.clear_screen()
        return True, False

    # 3. Help & Commands
    if cmd_lower in ("/help", "help", "/commands", "commands", "/?"):
        print("\n" + "=" * 60)
        print(f"  {COLOR_CYAN}Gemma V6 - Interactive CLI Commands{COLOR_RESET}")
        print(f"  {COLOR_GREEN}/deepsolve <problem>{COLOR_RESET} : Deep Research Autonomous Solver (HLE 54.6% milestone)")
        print(f"  {COLOR_GREEN}/meta, /autotune{COLOR_RESET}     : Metacognitive auto-tuner & neuroevolution dashboard")
        print(f"  {COLOR_GREEN}/fw, /fastweights{COLOR_RESET}     : Working memory dashboard (Hebbian fast-weights)")
        print(f"  {COLOR_GREEN}/rewire, /rome{COLOR_RESET}         : Surgical weight rewriter dashboard (ROME/MEMIT)")
        print(f"  {COLOR_GREEN}/lora, /adapters{COLOR_RESET}       : Dynamic LoRA weights dashboard (load/unload/scale)")
        print(f"  {COLOR_GREEN}/selftrain <n>{COLOR_RESET}        : Collect evaluated code for external LoRA training")
        print(f"  {COLOR_GREEN}/sandbox{COLOR_RESET}              : Sandboxed 0-100 evaluator & 5-attempt refinement telemetry")
        print(f"  {COLOR_GREEN}/idle [on|off|<min>]{COLOR_RESET} : Configure 30-min idle auto-training daemon")
        print(f"  {COLOR_GREEN}/project <goal>{COLOR_RESET}       : Launch Smart Boy on background project while you chat")
        print(f"  {COLOR_GREEN}/status, /tell <note>{COLOR_RESET} : Check Smart Boy status or relay mid-task guidance")
        print(f"  {COLOR_GREEN}/memory, /memories{COLOR_RESET}     : View persistent memory & knowledge dashboard")
        print(f"  {COLOR_GREEN}/memory <filter>{COLOR_RESET}       : Search/filter stored facts, preferences, rules")
        print(f"  {COLOR_GREEN}/memory delete <c> <i>{COLOR_RESET} : Delete memory item by category & index")
        print(f"  {COLOR_GREEN}/recap, /session{COLOR_RESET}       : Daily session recap (transcodes, music, turns)")
        print(f"  {COLOR_GREEN}/clean, /prune{COLOR_RESET}         : Delete stale temp media, screenshots & captures")
        print(f"  {COLOR_GREEN}/sentinel, /health{COLOR_RESET}     : Run proactive self-healing diagnostics & repair")
        print(f"  {COLOR_GREEN}/code [on|off]{COLOR_RESET}         : Show/hide live code pane (also F2)")
        print(f"  {COLOR_GREEN}/expand [on|off]{COLOR_RESET}       : Expand what it's working on (live cards, steps, args; press 'e' while working)")
        print(f"  {COLOR_GREEN}/tts{COLOR_RESET}                   : Toggle Text-to-Speech voice synthesis")
        print(f"  {COLOR_GREEN}/mic, /listen{COLOR_RESET}          : Local speech input once / hands-free mode")
        print(f"  {COLOR_GREEN}/voice status{COLOR_RESET}          : Show local voice configuration and last error")
        print(f"  {COLOR_GREEN}/mic, /listen{COLOR_RESET}        : Trigger mic recording or toggle hands-free listening")
        print(f"  {COLOR_GREEN}/rollback [file]{COLOR_RESET}     : Roll back generated code file to previous revision")
        print(f"  {COLOR_GREEN}/copy [code|all]{COLOR_RESET}        : Copy last assistant response or code block to clipboard")
        print(f"  {COLOR_GREEN}/tools{COLOR_RESET}                 : List all loaded tool definitions & count")
        print(f"  {COLOR_GREEN}/thoughts [on|off]{COLOR_RESET}    : Continuous subconscious & daydreaming engine status")
        print(f"  {COLOR_GREEN}/style [on|off|reset]{COLOR_RESET} : User typing style & tone morphing engine dashboard")
        print(f"  {COLOR_GREEN}/contemplate [run]{COLOR_RESET}    : Autonomous background contemplation & idle mind status")
        print(f"  {COLOR_GREEN}/goal <objective>{COLOR_RESET}     : Engage autonomous multi-step goal execution")
        print(f"  {COLOR_GREEN}/goal status, /cancel{COLOR_RESET}  : Check or cancel current running goal")
        print(f"  {COLOR_GREEN}/clear, cls{COLOR_RESET}            : Clear screen; keep conversation and active task")
        print(f"  {COLOR_RED}/scram, /killswitch{COLOR_RESET}   : Emergency hardware/process kill switch (SCRAM shutdown)")
        print(f"  {COLOR_GREEN}exit, quit{COLOR_RESET}             : Exit the assistant")
        print("  /debug [on|off] : Show or hide detailed diagnostics")
        print("=" * 60)
        return True, False

    # 4. Mode Toggles
    if cmd_lower in ("/code", "/coding", "toggle code", "toggle coding"):
        ctx["CODING_MODE"] = not ctx.get("CODING_MODE", False)
        state = f"{COLOR_GREEN}ENABLED{COLOR_RESET}" if ctx["CODING_MODE"] else f"{COLOR_YELLOW}DISABLED{COLOR_RESET}"
        print(f"\n[Coding Helper Mode: {state}]")
        return True, False

    if cmd_lower == '/voice status':
        helper = ctx.get('voice_helpers')
        if helper and hasattr(helper, 'voice_status'):
            import json
            print(json.dumps(helper.voice_status(), indent=2))
        else:
            print('[Local voice helper unavailable]')
        return True, False

    if cmd_lower in ("/tts", "/voice", "toggle tts", "toggle voice"):
        ctx["TTS_ENABLED"] = not ctx.get("TTS_ENABLED", False)
        state = f"{COLOR_GREEN}ENABLED{COLOR_RESET}" if ctx["TTS_ENABLED"] else f"{COLOR_YELLOW}DISABLED{COLOR_RESET}"
        print(f"\n[Text-to-Speech Mode: {state}]")
        return True, False

    # 4B. Instant Clipboard Copy (/copy, /clipboard)
    if cmd_lower.startswith("/copy") or cmd_lower.startswith("/clipboard"):
        messages = ctx.get("messages", [])
        last_reply = ""
        for m in reversed(messages):
            if m.get("role") == "assistant" and m.get("content"):
                last_reply = m["content"]
                break

        if not last_reply:
            print(f"\n{COLOR_YELLOW}[Clipboard: No assistant response found to copy]{COLOR_RESET}")
            return True, False

        arg = cmd_parts[1].lower() if len(cmd_parts) > 1 else ""
        target_text = last_reply
        label = "last response"

        if arg in ("code", "py", "python"):
            import re
            code_blocks = re.findall(r'```(?:[a-zA-Z0-9_\-\+]+)?\s*([\s\S]*?)```', last_reply)
            if code_blocks:
                target_text = "\n\n".join(b.strip() for b in code_blocks)
                label = "code block(s)"
            else:
                print(f"{COLOR_YELLOW}[Clipboard: No markdown code block found; copying full response]{COLOR_RESET}")
        elif arg == "all":
            all_turns = []
            for m in messages:
                r = m.get("role", "unknown")
                c = m.get("content", "")
                if isinstance(c, str) and c.strip():
                    all_turns.append(f"[{r.upper()}]:\n{c.strip()}")
            target_text = "\n\n".join(all_turns)
            label = "full conversation transcript"

        copy_fn = ctx.get("copy_to_clipboard")
        if copy_fn and copy_fn(target_text):
            print(f"\n{COLOR_GREEN}[Clipboard: Successfully copied {label} ({len(target_text)} chars) to Windows clipboard! Paste anywhere with Ctrl+V]{COLOR_RESET}")
        else:
            print(f"\n{COLOR_YELLOW}[Clipboard: Failed to write to clipboard]{COLOR_RESET}")
        return True, False

    # 5. List Tools
    if cmd_lower in ("/tools", "/tool", "list tools", "tools"):
        tools = ctx.get("registered_tools", {})
        print(f"\n{COLOR_GREEN}Loaded Tools ({len(tools)} active):{COLOR_RESET}")
        for idx, t_name in enumerate(sorted(tools.keys()), 1):
            print(f"  {COLOR_CYAN}{idx:02d}.{COLOR_RESET} {t_name}")
        print()
        return True, False

    # 6. Sentinel Diagnostics & Cleanup
    if cmd_lower in ("/sentinel", "/repair", "/health", "health check", "system repair"):
        sentinel_repair = ctx.get("sentinel_repair")
        if sentinel_repair:
            print(f"\n{COLOR_CYAN}[Running Proactive Auto-Repair Sentinel Diagnostic Check...]{COLOR_RESET}")
            report = sentinel_repair.run_full_diagnostics_and_repair()
            if cli_ui:
                cli_ui.print_sentinel_report(report)
        return True, False

    if cmd_lower in ("/clean", "/prune", "clean temp", "prune temp", "/clean temp", "/prune temp"):
        sentinel_repair = ctx.get("sentinel_repair")
        if sentinel_repair:
            print(f"\n{COLOR_CYAN}[Cleaning temporary media files, browser captures, and audio caches...]{COLOR_RESET}")
            res = sentinel_repair.prune_stale_temp_files(max_age_hours=0.0, force=True)
            if res["removed_count"] > 0:
                print(f"{COLOR_GREEN}\u2713 Cleaned {res['removed_count']} temp file(s) ({res['freed_str']} freed).{COLOR_RESET}")
                for rf in res["removed_files"][:5]:
                    print(f"  \u21b3 {rf}")
            else:
                print(f"{COLOR_GREEN}\u2713 Temporary directory is already clean (0 stale files found).{COLOR_RESET}")
        return True, False

    # 7. Goals
    agentic_loop = ctx.get("agentic_loop")
    if cmd_lower in ("/goal cancel", "/cancel goal", "/goal stop", "/stop goal"):
        if agentic_loop and hasattr(agentic_loop, "goal_tracker") and agentic_loop.goal_tracker.active_goal:
            curr = agentic_loop.goal_tracker.goal_description
            agentic_loop.goal_tracker.clear()
            print(f"{COLOR_YELLOW}[Goal Canceled: '{curr}']{COLOR_RESET}")
        else:
            print(f"{COLOR_YELLOW}[No active autonomous goal is currently running.]{COLOR_RESET}")
        return True, False

    if cmd_lower in ("/goal status", "/goal list"):
        if agentic_loop and hasattr(agentic_loop, "goal_tracker"):
            print(agentic_loop.goal_tracker.format_status())
        return True, False

    # 8. Memory Management
    memory_helpers = ctx.get("memory_helpers")
    if cmd_root in ("/memory", "/memories", "/facts", "/recap_memory", "/profile") and memory_helpers:
        if len(cmd_parts) >= 4 and cmd_parts[1].lower() == "delete":
            cat = cmd_parts[2].lower()
            idx_str = cmd_parts[3]
            ok, msg = memory_helpers.delete_memory_item(cat, idx_str)
            print(f"\n{COLOR_GREEN}\u2713 {msg}{COLOR_RESET}" if ok else f"\n{COLOR_RED}\u2717 {msg}{COLOR_RESET}")
        elif len(cmd_parts) >= 2:
            filter_str = " ".join(cmd_parts[1:])
            if filter_str.lower().startswith("search "):
                filter_str = filter_str[7:].strip()
            mem_data = memory_helpers.get_memory_summary_dict(query=filter_str)
            if cli_ui: cli_ui.print_memory_dashboard(mem_data, filter_query=filter_str)
        else:
            mem_data = memory_helpers.get_memory_summary_dict()
            if cli_ui: cli_ui.print_memory_dashboard(mem_data)
        return True, False

    # 9. LoRA Adapters
    lora_manager = ctx.get("lora_manager")
    if cmd_root in ("/lora", "/adapters", "/adapter") and lora_manager:
        if len(cmd_parts) >= 3 and cmd_parts[1].lower() == "load":
            adapter_name = cmd_parts[2]
            scale_val = float(cmd_parts[3]) if len(cmd_parts) >= 4 and cmd_parts[3].replace('.','',1).isdigit() else 1.0
            ok, msg = lora_manager.lora_manager.load_adapter(adapter_name, scale=scale_val)
            print(f"\n{COLOR_GREEN}\u2713 {msg}{COLOR_RESET}" if ok else f"\n{COLOR_RED}\u2717 {msg}{COLOR_RESET}")
        elif len(cmd_parts) >= 3 and cmd_parts[1].lower() in ("unload", "detach", "remove"):
            adapter_name = cmd_parts[2]
            if adapter_name.lower() in ("all", "*"):
                lora_manager.lora_manager.unload_all()
                print(f"\n{COLOR_GREEN}\u2713 Detached and freed all active LoRA adapters.{COLOR_RESET}")
            else:
                ok, msg = lora_manager.lora_manager.unload_adapter(adapter_name)
                print(f"\n{COLOR_GREEN}\u2713 {msg}{COLOR_RESET}" if ok else f"\n{COLOR_RED}\u2717 {msg}{COLOR_RESET}")
        else:
            active = lora_manager.lora_manager.get_active_adapters()
            available = lora_manager.lora_manager.list_available_adapters()
            if cli_ui: cli_ui.print_lora_dashboard(active, available)
        return True, False

    # 10. Self Training & Idle Daemon
    self_training_coder = ctx.get("self_training_coder")
    if cmd_root in ("/selftrain", "/self_train", "/train_self") and self_training_coder:
        count_val = int(cmd_parts[1]) if len(cmd_parts) >= 2 and cmd_parts[1].isdigit() else 3
        print(f"\n{COLOR_CYAN}[Engaging Autonomous Self-Training Coding Pipeline ({count_val} cycles)...]{COLOR_RESET}")
        try:
            llm = ctx.get("llm")
            self_training_coder.self_training_engine.attach_llm(llm)
            pool = self_training_coder.ProblemPool()
            passed_cnt = 0
            for i in range(count_val):
                t = pool.get_seed(i)
                res = self_training_coder.self_training_engine.run_training_cycle(t, verbose=True)
                if res["passed"]: passed_cnt += 1
            ok, msg = self_training_coder.self_training_engine.synthesize_lora_from_corpus(rank=16, alpha=32.0)
            color = COLOR_GREEN if ok else COLOR_YELLOW
            print(f"\n{color}Corpus cycle complete: {passed_cnt}/{count_val} tasks passed generated tests. {msg}{COLOR_RESET}")
        except Exception as st_err:
            print(f"\n{COLOR_RED}✗ Error during self-training: {st_err}{COLOR_RESET}")
        return True, False

    # 10b. Sandboxed 0-100 Evaluator & 5-Attempt Refinement Engine
    if cmd_root in ("/sandbox", "/evalsandbox", "/refine"):
        try:
            from helpers import eval_sandbox
            stats_path = os.path.join(ctx.get("script_dir", project_dir), "data", "eval_sandbox_stats.json")
            data = {"total_tasks": 0, "total_verified": 0, "pass_rate_pct": 0.0, "runs": []}
            if os.path.exists(stats_path):
                with open(stats_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            print(f"\n{COLOR_CYAN}╔═══════════════════════════════════════════════════════════════════╗{COLOR_RESET}")
            print(f"{COLOR_CYAN}║     {COLOR_BOLD}SANDBOX EVALUATOR & 5-ATTEMPT REFINEMENT TELEMETRY{COLOR_RESET}{COLOR_CYAN}            ║{COLOR_RESET}")
            print(f"{COLOR_CYAN}╚═══════════════════════════════════════════════════════════════════╝{COLOR_RESET}")
            print(f"  • Total Evaluated Tasks : {data.get('total_tasks', 0)}")
            print(f"  • Verified Solutions    : {data.get('total_verified', 0)} ({data.get('pass_rate_pct', 0.0)}%)")
            print(f"  • Pass Requirement      : >= 75.0% (Score 0-100)")
            print(f"  • Timeout Cap           : 30.0 seconds")
            print(f"  • Max Retry Attempts    : 5 with Reflective Traceback Feedback")
            if data.get("runs"):
                print(f"\n  Recent Sandbox Runs:")
                for r in data["runs"][-5:]:
                    status_col = COLOR_GREEN if r.get("verified") else COLOR_YELLOW
                    print(f"    - {r.get('task_id', 'task')}: {status_col}{r.get('score', 0)}/100{COLOR_RESET} "
                          f"({r.get('attempts', 1)} attempt(s), {r.get('duration_sec', 0)}s)")
            print(f"{COLOR_CYAN}{'═'*67}{COLOR_RESET}")
        except Exception as sb_err:
            print(f"\n{COLOR_RED}Error querying sandbox telemetry: {sb_err}{COLOR_RESET}")
        return True, False

    if cmd_root in ("/idle", "/idletrain", "/idletraining") and self_training_coder:
        sub = cmd_parts[1].lower() if len(cmd_parts) >= 2 else "status"
        if sub == "off":
            self_training_coder.idle_trainer.is_enabled = False
            print(f"\n{COLOR_YELLOW}[Idle Self-Training Daemon: DISABLED]{COLOR_RESET}")
        elif sub == "on":
            self_training_coder.idle_trainer.is_enabled = True
            print(f"\n{COLOR_GREEN}[Idle Self-Training Daemon: ENABLED (30m threshold)]{COLOR_RESET}")
        elif sub.isdigit():
            mins = int(sub)
            self_training_coder.idle_trainer.idle_threshold_sec = mins * 60
            print(f"\n{COLOR_GREEN}[Idle Self-Training: Threshold updated to {mins} minute(s)]{COLOR_RESET}")
        else:
            status = "ENABLED" if self_training_coder.idle_trainer.is_enabled else "DISABLED"
            thresh_min = self_training_coder.idle_trainer.idle_threshold_sec // 60
            away_sec = int(time.time() - self_training_coder.idle_trainer.last_user_activity)
            print(f"\n{COLOR_CYAN}╔═══════════════════════════════════════════════════════════════════╗{COLOR_RESET}")
            print(f"{COLOR_CYAN}║              {COLOR_BOLD}IDLE SELF-TRAINING DAEMON STATUS{COLOR_RESET}{COLOR_CYAN}                     ║{COLOR_RESET}")
            print(f"{COLOR_CYAN}╠═══════════════════════════════════════════════════════════════════╣{COLOR_RESET}")
            print(f"  • Daemon Status       : {COLOR_GREEN}{status}{COLOR_RESET}")
            print(f"  • Inactivity Threshold: {COLOR_BOLD}{thresh_min} minutes{COLOR_RESET}")
            print(f"  • Current Idle Time   : {away_sec}s / {thresh_min * 60}s")
            print(f"  * Controls            : /idle on, /idle off, /idle <minutes>")
            print(f"{COLOR_CYAN}╚═══════════════════════════════════════════════════════════════════╝{COLOR_RESET}")
        return True, False

    # 10B. Autonomous Idle Contemplation Engine
    if cmd_root in ("/contemplate", "/mind", "/introspect"):
        try:
            from helpers import idle_contemplation
            daemon = idle_contemplation.contemplation_daemon
            sub_arg = cmd_parts[1].lower() if len(cmd_parts) > 1 else "status"
            if sub_arg == "run":
                print(f"\n{COLOR_CYAN}[Manually triggering single contemplation cycle]...{COLOR_RESET}")
                daemon._stage_consolidate_memory()
                daemon._stage_self_challenge(0)
                daemon._stage_neuroevolution()
                print(f"{COLOR_GREEN}✓ Contemplation cycle completed.{COLOR_RESET}")
            else:
                idle_sec = int(time.time() - daemon.last_user_activity)
                print(f"\n{COLOR_CYAN}╔═══════════════════════════════════════════════════════════════════╗{COLOR_RESET}")
                print(f"{COLOR_CYAN}║     🧠 V6 Autonomous Idle Mind & Contemplation Telemetry          ║{COLOR_RESET}")
                print(f"{COLOR_CYAN}╠═══════════════════════════════════════════════════════════════════╣{COLOR_RESET}")
                print(f"  • Contemplation State : {COLOR_GREEN}{'Active (Contemplating)' if daemon.is_contemplating else 'Monitoring Inactivity'}{COLOR_RESET}")
                print(f"  • Inactivity Threshold: {COLOR_BOLD}{daemon.idle_threshold_sec}s ({daemon.idle_threshold_sec // 60} mins){COLOR_RESET}")
                print(f"  • Current Inactivity  : {idle_sec}s / {daemon.idle_threshold_sec}s")
                print(f"  • Completed Cycles    : {daemon.completed_cycles}")
                print(f"  • Memory Consolidated : {daemon.consolidated_memories} nodes")
                print(f"  • Puzzles Solved      : {daemon.solved_puzzles}")
                print(f"  • Neuroevolution Steps: {daemon.evolved_steps}")
                print(f"  * Controls            : /contemplate run (manually trigger cycle)")
                print(f"{COLOR_CYAN}╚═══════════════════════════════════════════════════════════════════╝{COLOR_RESET}")
        except Exception as e:
            print(f"Contemplation engine error: {e}")
        return True, False

    # 10C. Continuous Subconscious & Daydreaming Engine
    if cmd_root in ("/thoughts", "/thought", "/daydream", "/daydreams", "/subconscious"):
        try:
            from helpers import subconscious_engine
            daemon = subconscious_engine.subconscious_daemon
            sub_arg = cmd_parts[1].lower() if len(cmd_parts) > 1 else "status"

            if sub_arg == "on":
                daemon.is_enabled = True
                daemon.start()
                print(f"\n{COLOR_GREEN}[Subconscious Daydreaming Engine: ENABLED & RUNNING (2B CPU)]{COLOR_RESET}")
            elif sub_arg == "off":
                daemon.is_enabled = False
                daemon.stop()
                print(f"\n{COLOR_YELLOW}[Subconscious Daydreaming Engine: DISABLED]{COLOR_RESET}")
            elif sub_arg in ("run", "step", "think"):
                print(f"\n{COLOR_CYAN}[Sparking immediate subconscious thought]...{COLOR_RESET}")
                t = daemon.generate_thought_step()
                print(f"{COLOR_CYAN}[Thought]{COLOR_RESET} \"{t}\"\n")
            elif sub_arg == "clear":
                daemon.clear_journal()
                print(f"\n{COLOR_GREEN}[OK] Subconscious thought journal cleared.{COLOR_RESET}\n")
            else:
                status_dict = daemon.get_status_dict()
                state_str = (
                    f"{COLOR_GREEN}Active (Daydreaming Continuously){COLOR_RESET}"
                    if daemon.is_running and not daemon.is_paused
                    else (f"{COLOR_YELLOW}Paused (Inference Busy){COLOR_RESET}" if daemon.is_paused else f"{COLOR_RED}Stopped{COLOR_RESET}")
                )
                print(f"\n{COLOR_MAGENTA}+---------------------------------------------------------------------------+{COLOR_RESET}")
                print(f"{COLOR_MAGENTA}|           GEMMA V6 CONTINUOUS SUBCONSCIOUS & DAYDREAMING STREAM           |{COLOR_RESET}")
                print(f"{COLOR_MAGENTA}+---------------------------------------------------------------------------+{COLOR_RESET}")
                print(f"  * Engine Status       : {state_str}")
                print(f"  * Processing Backend  : {COLOR_CYAN}{status_dict['model']}{COLOR_RESET}")
                print(f"  * Thoughts Generated  : {COLOR_BOLD}{status_dict['total_thoughts']}{COLOR_RESET} total")
                print(f"  * Current Category    : {COLOR_YELLOW}{status_dict['current_category']}{COLOR_RESET}")
                print(f"  * Latest Inner Thought:\n    {COLOR_BOLD}\"{status_dict['current_thought']}\"{COLOR_RESET}")
                
                recent = daemon.get_recent_thoughts(limit=5)
                if recent:
                    print(f"\n  {COLOR_MAGENTA}[Recent Stream-of-Consciousness Journal]{COLOR_RESET}:")
                    for idx, entry in enumerate(reversed(recent), 1):
                        ts = entry.get("timestamp", "").split()[-2:]
                        ts_clean = " ".join(ts) if ts else ""
                        cat = entry.get("category", "musing")
                        print(f"    {idx}. [{ts_clean}] ({cat}) \"{entry.get('thought', '')}\"")

                print(f"\n  * Controls            : /thoughts on | off | run | clear")
                print(f"{COLOR_MAGENTA}+---------------------------------------------------------------------------+{COLOR_RESET}\n")
        except Exception as e:
            print(f"Subconscious engine error: {e}")
        return True, False

    # 10D. Dynamic User Typing Style & Tone Morphing Engine
    if cmd_root in ("/style", "/morph", "/tone", "/typing"):
        try:
            from helpers import style_adaptation
            engine = style_adaptation.style_engine
            sub_arg = cmd_parts[1].lower() if len(cmd_parts) > 1 else "status"

            if sub_arg == "on":
                engine.is_enabled = True
                engine._save_profile()
                print(f"\n{COLOR_GREEN}[Style & Tone Adaptation: ENABLED]{COLOR_RESET}")
                print(f"Gemma will dynamically morph her conversational vibe to match your authentic typing style.\n")
            elif sub_arg == "off":
                engine.is_enabled = False
                engine._save_profile()
                print(f"\n{COLOR_YELLOW}[Style & Tone Adaptation: DISABLED]{COLOR_RESET}")
                print(f"Standard neutral conversational tone restored.\n")
            elif sub_arg == "reset":
                engine.reset_profile()
                print(f"\n{COLOR_GREEN}[OK] User typing style profile reset to defaults.{COLOR_RESET}\n")
            elif sub_arg in ("intensity", "scale") and len(cmd_parts) > 2:
                try:
                    val = float(cmd_parts[2])
                    val = max(0.0, min(1.0, val))
                    engine.mirror_intensity = val
                    engine._save_profile()
                    print(f"\n{COLOR_GREEN}[OK] Style mirror intensity set to {val:.2f}{COLOR_RESET}\n")
                except ValueError:
                    print(f"\n{COLOR_YELLOW}Usage: /style intensity <0.0 to 1.0>{COLOR_RESET}\n")
            else:
                metrics = engine.get_style_metrics()
                state_str = (
                    f"{COLOR_GREEN}ENABLED (Active Dynamic Mirroring){COLOR_RESET}"
                    if engine.is_enabled
                    else f"{COLOR_RED}DISABLED{COLOR_RESET}"
                )
                formality = metrics["formality_score"]
                formality_label = (
                    "Ultra Chill / Text Chat" if formality < 0.35
                    else ("Balanced Conversational" if formality < 0.65 else "Formal / Academic")
                )
                print(f"\n{COLOR_CYAN}+---------------------------------------------------------------------------+{COLOR_RESET}")
                print(f"{COLOR_CYAN}|          GEMMA V6 DYNAMIC USER TYPING STYLE & TONE MORPH ENGINE           |{COLOR_RESET}")
                print(f"{COLOR_CYAN}+---------------------------------------------------------------------------+{COLOR_RESET}")
                print(f"  * Engine Status       : {state_str}")
                print(f"  * Mirror Intensity    : {COLOR_BOLD}{metrics['mirror_intensity']:.2f}{COLOR_RESET} (0.0=neutral, 1.0=full sync)")
                print(f"  * Total Turns Parsed  : {COLOR_BOLD}{metrics['total_messages']}{COLOR_RESET} messages")
                print(f"  * Formality Tendency  : {COLOR_YELLOW}{formality:.2f} ({formality_label}){COLOR_RESET}")
                print(f"  * Lowercase Preference: {COLOR_BOLD}{int(metrics['lowercase_ratio'] * 100)}%{COLOR_RESET}")
                print(f"  * Minimal Punctuation : {COLOR_BOLD}{int(metrics['minimal_punct_ratio'] * 100)}%{COLOR_RESET}")
                print(f"  * Elongated Cadence   : {COLOR_BOLD}{int(metrics['elongated_ratio'] * 100)}%{COLOR_RESET} (e.g. 'finee', 'lolll')")
                print(f"  * Avg Words Per Turn  : {COLOR_BOLD}{metrics['avg_words_per_turn']}{COLOR_RESET}")

                top_slang = metrics["top_slang"]
                if top_slang:
                    slang_str = ", ".join(f"'{s}'" for s in top_slang)
                    print(f"  * Detected Shorthand  : {COLOR_GREEN}{slang_str}{COLOR_RESET}")
                else:
                    print(f"  * Detected Shorthand  : {COLOR_GRAY}(none logged yet){COLOR_RESET}")

                directive = engine.get_prompt_directive("test")
                if directive:
                    preview = directive.strip().replace("\n", " ")
                    if len(preview) > 120:
                        preview = preview[:117] + "..."
                    print(f"  * Active Directive    : {COLOR_GRAY}{preview}{COLOR_RESET}")

                print(f"\n  * Controls            : /style on | off | reset | intensity <0.0-1.0>")
                print(f"{COLOR_CYAN}+---------------------------------------------------------------------------+{COLOR_RESET}\n")
        except Exception as e:
            print(f"Style adaptation error: {e}")
        return True, False

    # 11. Deep Research Solver
    deep_research_solver = ctx.get("deep_research_solver")
    if cmd_root in ("/deepsolve", "/solve", "/research") and deep_research_solver:
        problem_query = " ".join(cmd_parts[1:]).strip()
        if not problem_query:
            print(f"\n{COLOR_YELLOW}Usage: /deepsolve <academic/math/frontier problem>{COLOR_RESET}")
        else:
            print(f"\n{COLOR_CYAN}[Engaging Deep Research Autonomous Solver]...{COLOR_RESET}")
            res = deep_research_solver.deep_solver.solve(
                problem_query,
                progress_callback=cli_ui.print_deep_research_progress if cli_ui else None
            )
            if cli_ui: cli_ui.print_deep_research_result(res)
        return True, False

    # 12. Smart Boy Copilot
    project_copilot = ctx.get("project_copilot")
    if cmd_root in ("/project", "/bg", "/smartboy", "/smart_boy") and project_copilot:
        if len(cmd_parts) < 2:
            print(f"\n{COLOR_YELLOW}Usage: /project <description of what you want the Smart Boy to build>{COLOR_RESET}")
        else:
            proj_goal = " ".join(cmd_parts[1:])
            pid = project_copilot.smart_boy_worker.launch_project(proj_goal)
            print(f"\n{COLOR_GREEN}🚀 [Smart Boy Launched: {pid}]{COLOR_RESET}\n  Project Goal: {proj_goal}")
        return True, False

    if cmd_root in ("/briefing", "/status", "/progress", "/sys", "/system"):
        if cmd_root == "/progress" or (cmd_root == "/status" and project_copilot and project_copilot.project_board.is_active()):
            print(f"\n{COLOR_CYAN}[Smart Boy Project Status]{COLOR_RESET}\n  {project_copilot.project_board.format_status_text()}\n")
        else:
            if cli_ui and hasattr(cli_ui, "print_welcome_banner"):
                cli_ui.print_welcome_banner(
                    model_name=os.path.basename(ctx.get("HW_CONFIG", {}).get("model_path", "gemma-4-12b-it-Q4_K_M.gguf")),
                    tools_count=len(ctx.get("registered_tools", {})),
                    is_ready=True
                )
        return True, False

    if cmd_root in ("/tell", "/note", "/relay") and project_copilot:
        if len(cmd_parts) < 2:
            print(f"\n{COLOR_YELLOW}Usage: /tell <note for Smart Boy>{COLOR_RESET}")
        else:
            note_str = " ".join(cmd_parts[1:])
            if project_copilot.project_board.is_active():
                project_copilot.project_board.inject_user_note(note_str)
                print(f"\n{COLOR_GREEN}✓ Relayed note to Smart Boy: *'{note_str}'*{COLOR_RESET}\n")
        return True, False

    # 13. Surgical Fact Rewriter (ROME & MEMIT)
    rome_rewriter = ctx.get("rome_rewriter")
    if cmd_root in ("/rewire", "/rome") and rome_rewriter:
        if len(cmd_parts) >= 2 and cmd_parts[1].lower() in ("compile", "sync", "build", "rebuild"):
            scale_val = float(cmd_parts[2]) if len(cmd_parts) >= 3 and cmd_parts[2].replace('.','',1).isdigit() else 1.0
            print(f"\n{COLOR_CYAN}[Compiling memory.json facts into closed-form ROME weight deltas...]{COLOR_RESET}")
            ok, msg, stats = rome_rewriter.rome_rewriter.sync_memory_to_weights(scale=scale_val)
            print(f"{COLOR_GREEN}\u2713 {msg}{COLOR_RESET}" if ok else f"{COLOR_RED}\u2717 {msg}{COLOR_RESET}")
        elif len(cmd_parts) >= 2 and cmd_parts[1].lower() in ("unload", "detach", "clear", "remove"):
            ok, msg = rome_rewriter.rome_rewriter.unload_memory_patch()
            print(f"\n{COLOR_GREEN}\u2713 Detached and freed surgical memory_patch from weights.{COLOR_RESET}" if ok else f"\n{COLOR_RED}\u2717 {msg}{COLOR_RESET}")
        elif len(cmd_parts) >= 3 and cmd_parts[1].lower() in ("fact", "add", "inject", "rule"):
            raw_fact_text = " ".join(cmd_parts[2:])
            if "->" in raw_fact_text:
                subj, target = raw_fact_text.split("->", 1)
            elif ":" in raw_fact_text:
                subj, target = raw_fact_text.split(":", 1)
            else:
                subj, target = "User fact", raw_fact_text
            ok, msg, stats = rome_rewriter.rome_rewriter.rewire_fact(subj.strip(), target.strip(), scale=1.0)
            print(f"{COLOR_GREEN}\u2713 Injected into weights!{COLOR_RESET}" if ok else f"{COLOR_RED}\u2717 Rewiring failed: {msg}{COLOR_RESET}")
        else:
            status = rome_rewriter.rome_rewriter.get_status()
            if cli_ui: cli_ui.print_rome_dashboard(status)
        return True, False

    # 14. Fast-Weights & Auto-Tuner
    fast_weights = ctx.get("fast_weights")
    if cmd_root in ("/fw", "/fastweights") and fast_weights:
        if len(cmd_parts) > 1 and cmd_parts[1].lower() in ("clear", "reset"):
            ok, msg = fast_weights.fast_weights.clear_working_memory()
            print(f"\n{COLOR_GREEN}✓ {msg}{COLOR_RESET}")
        else:
            fw_status = fast_weights.fast_weights.get_status()
            if cli_ui: cli_ui.print_fast_weights_dashboard(fw_status)
        return True, False

    auto_tuner = ctx.get("auto_tuner")
    neuroevolution = ctx.get("neuroevolution")
    if cmd_root in ("/meta", "/autotune", "/autotuner", "/evolve") and auto_tuner:
        if len(cmd_parts) > 1 and cmd_parts[1].lower() == "on":
            auto_tuner.auto_tuner.toggle_enabled(True)
            print(f"\n{COLOR_GREEN}✓ Autonomous Metacognitive Auto-Tuning ENABLED.{COLOR_RESET}")
        elif len(cmd_parts) > 1 and cmd_parts[1].lower() == "off":
            auto_tuner.auto_tuner.toggle_enabled(False)
            print(f"\n{COLOR_YELLOW}⚠ Autonomous Metacognitive Auto-Tuning DISABLED.{COLOR_RESET}")
        elif len(cmd_parts) > 1 and cmd_parts[1].lower() == "evolve" and neuroevolution:
            signals = {"tool_status": "conversational", "user_sentiment": 0.5, "token_count": 80, "ttft_seconds": 0.25}
            improved, msg = neuroevolution.neuroevolution.evaluate_and_step(signals)
            badge = f"{COLOR_GREEN}✓{COLOR_RESET}" if improved else f"{COLOR_YELLOW}↺{COLOR_RESET}"
            print(f"{badge} {msg}")
        else:
            t_status = auto_tuner.auto_tuner.get_status()
            if cli_ui: cli_ui.print_autotuner_dashboard(t_status)
        return True, False

    # 15. Session Recap & Telemetry Dashboard
    if cmd_root in ("/recap", "/summary", "/session", "/dashboard"):
        desktop_awareness = ctx.get("desktop_awareness")
        hw_summary = desktop_awareness.get_ambient_hardware_summary() if desktop_awareness else {}
        hw_info = {
            "gpu_temp": f"{hw_summary.get('gpu_temp_c', 'N/A')}°C" if hw_summary.get('gpu_temp_c') else "N/A",
            "ram_percent": hw_summary.get('ram_percent', 'N/A'),
            "vram_str": ctx.get("HW_CONFIG", {}).get("vram_mode", "Optimized")
        }
        active_xcode = hw_summary.get("active_transcodes", 0)
        network_transfer = ctx.get("network_transfer")
        net_jobs = network_transfer.transfer_manager.get_active_jobs() if network_transfer and hasattr(network_transfer, "transfer_manager") else []
        net_str = f"{len(net_jobs)} active job(s)" if net_jobs else "Idle (0 active)"

        now_playing = "None"
        try:
            from helpers import supersonic_controller
            media_st = supersonic_controller.get_media_status()
            if media_st.get("active") and media_st.get("title"):
                now_playing = f"'{media_st['title']}' by {media_st.get('artist', 'Unknown')} ({media_st.get('status', 'Playing')})"
        except Exception:
            pass

        scheduler_helpers = ctx.get("scheduler_helpers")
        reminders = scheduler_helpers.list_reminders() if scheduler_helpers else ""
        reminders_clean = reminders.replace("ACTIVE SCHEDULED REMINDERS:", "").strip() if reminders and "No active" not in reminders else "None active"

        import datetime
        messages = ctx.get("messages", [])
        recap_data = {
            "timestamp": datetime.datetime.now().strftime("%A, %B %d, %Y, %I:%M %p"),
            "mode": "Coding Helper Mode" if ctx.get("CODING_MODE") else "Normal Assistant Mode",
            "last_interaction": memory_helpers.get_time_elapsed_since_last_interaction() if memory_helpers else "Just now",
            "hardware": hw_info,
            "active_transcodes": active_xcode,
            "network_transfers": net_str,
            "now_playing": now_playing,
            "reminders": reminders_clean,
            "active_loras": lora_manager.lora_manager.get_active_adapters() if lora_manager and hasattr(lora_manager, "lora_manager") else {},
            "fast_weights": fast_weights.fast_weights.get_status() if fast_weights and hasattr(fast_weights, "fast_weights") else {},
            "autotuner": auto_tuner.auto_tuner.get_status() if auto_tuner and hasattr(auto_tuner, "auto_tuner") else {},
            "active_goal": agentic_loop.goal_tracker.goal_description if agentic_loop and hasattr(agentic_loop, "goal_tracker") and agentic_loop.goal_tracker.active_goal else None,
            "turn_count": len([m for m in messages if m.get("role") == "user"]) if messages else 0,
            "recent_summary": ["Session active"]
        }
        if cli_ui: cli_ui.print_session_recap(recap_data)
        return True, False

    # 10. Code Revision Rollback
    if cmd_lower.startswith("/rollback") or cmd_lower.startswith("rollback"):
        code_tracker = ctx.get("code_tracker")
        script_dir = ctx.get("script_dir")
        target_arg = cmd_parts[1] if len(cmd_parts) > 1 else None
        if code_tracker and hasattr(code_tracker, "rollback_file"):
            ok, msg = code_tracker.rollback_file(target_arg, script_dir=script_dir)
            col = COLOR_GREEN if ok else COLOR_YELLOW
            print(f"\n{col}[Rollback: {msg}]{COLOR_RESET}")
        else:
            print(f"\n{COLOR_RED}[Rollback: Code tracker module is not available.]{COLOR_RESET}")
        return True, False

    # 11. Hands-Free Voice Listening & Mic Capture
    if cmd_lower in ("/listen", "/voice-in", "/continuous", "toggle listen"):
        curr = ctx.get("continuous_voice_mode", False)
        ctx["continuous_voice_mode"] = not curr
        state = f"{COLOR_GREEN}ENABLED{COLOR_RESET}" if ctx["continuous_voice_mode"] else f"{COLOR_YELLOW}DISABLED{COLOR_RESET}"
        print(f"\n[Continuous Hands-Free Voice Mode: {state}]")
        return True, False

    if cmd_lower in ("/mic", "/speak"):
        voice_helpers = ctx.get("voice_helpers")
        if voice_helpers and hasattr(voice_helpers, "record_mic_input"):
            audio_text = voice_helpers.record_mic_input()
            if audio_text:
                ctx["injected_user_input"] = audio_text
                print(f"You (Voice): {audio_text}")
            else:
                print(f"{COLOR_YELLOW}[System: No speech detected]{COLOR_RESET}")
        else:
            print(f"{COLOR_RED}[Voice input helper not available]{COLOR_RESET}")
        return True, False

    return False, False
