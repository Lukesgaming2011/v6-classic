import ast,pathlib,threading,time,types,unittest
ROOT=pathlib.Path(str(__import__("pathlib").Path(__file__).resolve().parents[1]))
path=pathlib.Path(__file__).resolve().parent/'v6_idle_wait_update/helpers/idle_contemplation.py'
if not path.exists():path=ROOT/'helpers/idle_contemplation.py'
tree=ast.parse(path.read_text(encoding='utf-8-sig'))
cls=next(node for node in tree.body if isinstance(node,ast.ClassDef))
method=next(node for node in cls.body if isinstance(node,ast.FunctionDef) and node.name=='_contemplation_loop')
# Load just this trusted repository method; no model, tool or daemon imports.
namespace={};exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),str(path),'exec'),namespace)
class IdleWaitTests(unittest.TestCase):
    def test_active_worker_sleeps_and_stop_wakes_it(self):
        calls=[];stop=threading.Event()
        obj=types.SimpleNamespace(_stop_event=stop,is_user_idle=lambda:calls.append('idle') or False)
        obj._sleep_with_preemption=lambda seconds:calls.append('preempt') or True
        worker=threading.Thread(target=namespace['_contemplation_loop'],args=(obj,),daemon=True);worker.start()
        time.sleep(0.05)
        self.assertEqual(calls,[])
        start=time.monotonic();stop.set();worker.join(0.5)
        self.assertFalse(worker.is_alive());self.assertLess(time.monotonic()-start,0.5)
    def test_idle_worker_still_starts_memory_stage(self):
        class StopEvent:
            stopped=False
            def is_set(self):return self.stopped
            def wait(self,seconds):self.waited=seconds;return False
        stop=StopEvent();stages=[]
        obj=types.SimpleNamespace(_stop_event=stop,is_user_idle=lambda:True,_lock=threading.RLock(),away_start_time=0,is_contemplating=False)
        obj._stage_consolidate_memory=lambda:stages.append('memory')
        def preempt(seconds):stop.stopped=True;return True
        obj._sleep_with_preemption=preempt
        namespace['_contemplation_loop'](obj)
        self.assertEqual(stages,['memory']);self.assertEqual(stop.waited,2.0)


class BackgroundGgufGatingTests(unittest.TestCase):
    def test_fast_weights_async_skips_gguf_disk_write_and_live_embedding(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import fast_weights, lora_manager
        from unittest.mock import patch, MagicMock

        fw = fast_weights.FastWeightsEngine()
        mock_llm = MagicMock()
        fw.attach_llm(mock_llm)
        self.assertFalse(fw.persist_gguf_per_turn)

        with patch.object(lora_manager.lora_manager, "create_micro_lora") as mock_create_lora, \
             patch.object(lora_manager.lora_manager, "load_adapter") as mock_load_adapter:
            fw.record_interaction_async("Test user prompt", "Test assistant response")
            for _ in range(30):
                if len(fw.turn_history) >= 1 and not fw._bg_worker_active:
                    break
                time.sleep(0.02)

            self.assertEqual(len(fw.turn_history), 1)
            self.assertIsNotNone(fw.latest_factors)
            mock_create_lora.assert_not_called()
            mock_load_adapter.assert_not_called()
            mock_llm.create_embedding.assert_not_called()

    def test_auto_tuner_async_skips_gguf_disk_write_and_live_adapter_swap(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import auto_tuner, lora_manager
        from unittest.mock import patch, MagicMock

        tuner = auto_tuner.MetacognitiveAutoTuner()
        tuner.min_interval_seconds = 0.0
        mock_llm = MagicMock()
        tuner.attach_llm(mock_llm)
        tuner.evo_engine.attach_llm(mock_llm)
        self.assertFalse(tuner.persist_gguf_per_turn)

        with patch.object(lora_manager.lora_manager, "create_micro_lora") as mock_create_lora, \
             patch.object(lora_manager.lora_manager, "load_adapter") as mock_load_adapter, \
             patch.object(lora_manager.lora_manager, "set_adapter_scale") as mock_set_scale:
            tuner.record_and_tune_async(
                user_input="Please write a Python function to sort a list",
                assistant_reply="def sort_list(x): return sorted(x)",
                tool_calls=["run_command"],
                duration_ms=200.0,
            )
            for _ in range(30):
                if len(tuner.reflection_log) >= 1 and not tuner._bg_worker_active:
                    break
                time.sleep(0.02)

            self.assertGreaterEqual(len(tuner.reflection_log), 1)
            mock_create_lora.assert_not_called()
            mock_load_adapter.assert_not_called()
            mock_set_scale.assert_not_called()

    def test_idle_contemplation_neuroevolution_skips_gguf_disk_write(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import idle_contemplation, lora_manager
        from unittest.mock import patch

        daemon = idle_contemplation.IdleContemplationDaemon()
        with patch.object(lora_manager.lora_manager, "create_micro_lora") as mock_create_lora:
            daemon._stage_neuroevolution()
            mock_create_lora.assert_not_called()

    def test_desktop_awareness_preserves_external_window_across_terminal_focus(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import desktop_awareness

        with desktop_awareness._FOCUS_LOCK:
            desktop_awareness._LAST_EXTERNAL_WINDOW.update({"title": "", "process": "", "pid": 0, "timestamp": 0.0})
            desktop_awareness._RECENT_WINDOWS.clear()

        desktop_awareness.record_window_observation({"title": "main.py - Visual Studio Code", "process": "Code.exe", "pid": 1001})
        desktop_awareness.record_window_observation({"title": "YouTube - Google Chrome", "process": "chrome.exe", "pid": 1002})
        # User Alt-Tabs to V6 terminal to ask "what am I doing?"
        terminal_win = {"title": "Windows PowerShell", "process": "WindowsTerminal.exe", "pid": 1003}
        desktop_awareness.record_window_observation(terminal_win)

        ext = desktop_awareness.get_last_external_window_info()
        self.assertEqual(ext["title"], "YouTube - Google Chrome")
        self.assertEqual(ext["process"], "chrome.exe")

        live_ctx = desktop_awareness.get_live_focus_context(win=terminal_win)
        self.assertIn("Active Focus: [Windows PowerShell (WindowsTerminal.exe)]", live_ctx)
        self.assertIn("Active User App: [YouTube - Google Chrome (chrome.exe)]", live_ctx)
        self.assertIn("Recent Activity: [main.py - Visual Studio Code (Code.exe)]", live_ctx)

    def test_sentinel_syntax_check_uses_mtime_cache_without_reparsing(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import sentinel_repair
        from unittest.mock import patch

        sentinel_repair.SentinelDiagnosticEngine._SYNTAX_CACHE.clear()
        res1 = sentinel_repair.SentinelDiagnosticEngine.check_code_syntax()
        self.assertEqual(res1["status"], "OK")
        self.assertGreater(res1["scanned"], 10)

        with patch.object(sentinel_repair.ast, "parse") as mock_parse:
            res2 = sentinel_repair.SentinelDiagnosticEngine.check_code_syntax()
            self.assertEqual(res2["status"], "OK")
            self.assertEqual(res2["scanned"], res1["scanned"])
            mock_parse.assert_not_called()

    def test_intent_router_includes_control_desktop_and_vision_for_what_am_i_doing(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import intent_router

        tools = {"control_desktop": {"description": "Desktop and screen vision", "arguments": "action: str"}, "unrelated": {}}
        selected = intent_router.filter_relevant_tools("can you see what I'm doing right now?", tools, top_k=0)
        self.assertIn("control_desktop", selected)

        route = intent_router.route_query_complexity("what am I doing right now?")
        self.assertEqual(route["mode"], "VISION")
        self.assertIsNone(route["max_tokens"])

    def test_visual_computer_use_smooth_mouse_and_takeover(self):
        import os
        import sys
        from unittest.mock import patch
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        os.environ["V6_DISABLE_VISUAL_OVERLAY"] = "1"
        os.environ["V6_FAST_TEST_MOUSE"] = "1"
        from helpers import visual_computer_use

        visited_points = []
        current_pos = [100, 100]

        def fake_get_cursor():
            return (current_pos[0], current_pos[1])

        def fake_set_cursor(x, y):
            current_pos[0] = x
            current_pos[1] = y
            visited_points.append((x, y))

        with patch.object(visual_computer_use, "get_cursor_pos", side_effect=fake_get_cursor), \
             patch.object(visual_computer_use, "_set_cursor_pos", side_effect=fake_set_cursor), \
             patch.object(visual_computer_use, "is_escape_pressed", return_value=False):
            end_pt = visual_computer_use.smooth_move_mouse(500, 400, duration=0.1, label="Test Move")
            self.assertEqual(end_pt, (500, 400))
            self.assertGreater(len(visited_points), 5)
            self.assertEqual(visited_points[-1], (500, 400))

        # Test user takeover by moving mouse away mid-flight
        def tugged_get_cursor():
            if len(visited_points) >= 3:
                return (999, 999)  # User tugged mouse far from trajectory
            return (current_pos[0], current_pos[1])

        visited_points.clear()
        current_pos = [100, 100]
        with patch.object(visual_computer_use, "get_cursor_pos", side_effect=tugged_get_cursor), \
             patch.object(visual_computer_use, "_set_cursor_pos", side_effect=fake_set_cursor), \
             patch.object(visual_computer_use, "is_escape_pressed", return_value=False):
            with self.assertRaises(visual_computer_use.UserTakeoverInterrupted):
                visual_computer_use.smooth_move_mouse(500, 400, duration=0.1, label="Test Tug")

    def test_control_desktop_visible_actions_and_abort(self):
        import os
        import sys
        from unittest.mock import patch
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        os.environ["V6_DISABLE_VISUAL_OVERLAY"] = "1"
        os.environ["V6_FAST_TEST_MOUSE"] = "1"
        from tools import control_desktop
        from helpers import visual_computer_use

        with patch.object(visual_computer_use, "visual_click", return_value=(320, 240)) as mock_click:
            res = control_desktop.execute({"action": "click_screen_coordinate", "x": 320, "y": 240, "click_type": "double"})
            self.assertIn("Double-clicked at (320, 240)", res)
            mock_click.assert_called_once()

        with patch.object(visual_computer_use, "visual_type_text", return_value="Typed: hello {world} + Enter") as mock_type:
            res = control_desktop.execute({"action": "type_text", "target": "hello {world}", "press_enter": True})
            self.assertIn("Typed: hello {world}", res)
            mock_type.assert_called_once_with("hello {world}", press_enter=True, clear_first=False)

        with patch.object(
            visual_computer_use,
            "visual_click",
            side_effect=visual_computer_use.UserTakeoverInterrupted("User moved the mouse cursor (human takeover detected)."),
        ):
            res = control_desktop.execute({"action": "click_screen_coordinate", "x": 500, "y": 500})
            self.assertIn("[ABORTED BY USER]", res)

    def test_unlimited_output_routing_and_mtp_max_tokens(self):
        import sys
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import intent_router, mtp_backend

        for query in (
            "what are the lyrics for this onee",
            "for the whole song please",
            "hi",
            "write a full essay on distributed systems",
        ):
            route = intent_router.route_query_complexity(query)
            self.assertIsNone(route.get("max_tokens"), f"Expected max_tokens=None for {query!r}, got {route.get('max_tokens')}")

        tools = {
            "get_lyrics": {"description": "Fetches full song lyrics", "arguments": "query: str"},
            "unrelated_a": {"description": "Unrelated A", "arguments": ""},
            "unrelated_b": {"description": "Unrelated B", "arguments": ""},
        }
        selected = intent_router.filter_relevant_tools("what are the lyrics for this onee", tools, top_k=1)
        self.assertIn("get_lyrics", selected)

        seen_bodies = []

        class DummyServer:
            url = "http://127.0.0.1:18087"
            def start(self): pass
            def stop(self): pass

        class DummyTransport:
            def json(self, path, body=None, timeout=None):
                seen_bodies.append((path, dict(body or {})))
                return {"choices": [{"message": {"content": "full lyrics"}}], "timings": {"predicted_n": 100, "predicted_ms": 1000}}
            def stream(self, body):
                seen_bodies.append(("stream", dict(body or {})))
                yield {"choices": [{"delta": {"content": "full lyrics"}, "finish_reason": "stop"}]}

        backend = mtp_backend.MtpBackend(
            str(ROOT),
            {"enabled": True},
            "model.gguf",
            "clip.gguf",
            {"n_ctx": 16384},
            lambda: None,
            server=DummyServer(),
            transport=DummyTransport(),
        )
        self.addCleanup(backend.close)

        backend.create_chat_completion(messages=[{"role": "user", "content": "for the whole song please"}], max_tokens=None)
        self.assertNotIn("max_tokens", seen_bodies[-1][1])

        list(backend.create_chat_completion(messages=[{"role": "user", "content": "for the whole song please"}], max_tokens=None, stream=True))
        self.assertNotIn("max_tokens", seen_bodies[-1][1])

    def test_minecraft_open_and_create_world_routing_and_menu_ocr(self):
        import sys
        from unittest.mock import patch
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from helpers import intent_router, agentic_loop, tool_executor, vision_ocr
        from tools import control_desktop

        query = "can you open minecraft for me and create a world for me"
        route = intent_router.route_query_complexity(query)
        self.assertEqual(route["mode"], "ACTION")
        self.assertTrue(route["is_action"])

        is_goal, _ = agentic_loop.detect_autonomous_goal(query)
        self.assertTrue(is_goal)

        tools = {
            "control_desktop": {"description": "Desktop and game UI control", "arguments": "action: str"},
            "unrelated_tool": {"description": "Unrelated", "arguments": ""},
        }
        selected = intent_router.filter_relevant_tools(query, tools, top_k=0)
        self.assertIn("control_desktop", selected)

        # Verify Fallback 3 intercepts a Step 1 refusal for opening an app/game
        refusal = "I can't directly open games or interact with their internal menus to create worlds for you."
        calls = tool_executor.find_and_execute_tool_calls(refusal, tools, user_query=query)
        self.assertEqual(calls, [("control_desktop", {"action": "open_app", "target": "minecraft"})])

        # Verify StartApps matching prefers 'Minecraft for Windows' for 'minecraft'
        fake_apps = [
            ("Minecraft Launcher", "Microsoft.4297127D64EC6_8wekyb3d8bbwe!Minecraft"),
            ("Minecraft for Windows", "Microsoft.MinecraftUWP_8wekyb3d8bbwe!Game"),
        ]
        with patch.object(control_desktop, "_get_installed_start_apps", return_value=fake_apps):
            matched = control_desktop._match_start_app("minecraft")
            self.assertEqual(matched, ("Minecraft for Windows", "Microsoft.MinecraftUWP_8wekyb3d8bbwe!Game"))

        # Verify multi-word OCR button matching does not false-match short words like 'a'
        ocr_words = [
            {"text": "a", "x": 10, "y": 10, "w": 10, "h": 14, "cx": 15, "cy": 17},
            {"text": "Create", "x": 880, "y": 310, "w": 70, "h": 24, "cx": 915, "cy": 322},
            {"text": "New", "x": 960, "y": 310, "w": 50, "h": 24, "cx": 985, "cy": 322},
        ]
        coords, _ = vision_ocr.find_target_click_coordinates("Create New World", ocr_words)
        self.assertEqual(coords, (945, 322))


if __name__=='__main__':unittest.main()


