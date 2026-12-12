import unittest
import unittest.mock
import io
import contextlib
import helpers
from helpers import output_mode
from helpers import cli_commands
from helpers import intent_router

class WorkingExpandTests(unittest.TestCase):
    @property
    def om(self):
        return getattr(helpers, 'output_mode', output_mode)

    def setUp(self):
        self.om.set_debug(False)
        self.om.set_expanded(False)
        self.om.clear_recent_activity()

    def tearDown(self):
        self.om.set_debug(False)
        self.om.set_expanded(False)
        self.om.clear_recent_activity()

    def test_expanded_mode_toggle_and_state(self):
        self.assertFalse(self.om.is_expanded())
        self.om.set_expanded(True)
        self.assertTrue(self.om.is_expanded())
        self.om.toggle_expanded()
        self.assertFalse(self.om.is_expanded())

    def test_check_expand_key_two_way_toggle(self):
        class MockMsvcrt:
            def __init__(self, key):
                self.key = key
                self.called = False
            def kbhit(self):
                if not self.called:
                    return True
                return False
            def getch(self):
                self.called = True
                return self.key

        orig = getattr(self.om, 'msvcrt', None)
        try:
            self.om.msvcrt = MockMsvcrt(b'e')
            self.assertFalse(self.om.is_expanded())
            # Press 'e': toggles ON
            with contextlib.redirect_stdout(io.StringIO()):
                with unittest.mock.patch.object(unittest.mock.sys.stdin, 'isatty', return_value=True):
                    toggled = self.om.check_expand_key()
            self.assertTrue(toggled)
            self.assertTrue(self.om.is_expanded())

            # Press 'e' again: toggles OFF
            self.om.msvcrt = MockMsvcrt(b'e')
            with contextlib.redirect_stdout(io.StringIO()):
                with unittest.mock.patch.object(unittest.mock.sys.stdin, 'isatty', return_value=True):
                    toggled2 = self.om.check_expand_key()
            self.assertTrue(toggled2)
            self.assertFalse(self.om.is_expanded())
        finally:
            self.om.msvcrt = orig

    def test_rich_tool_progress_music_and_desktop(self):
        # Music play
        p = self.om.tool_progress("play_music", {"action": "play", "target": "This Love by Maroon 5"})
        self.assertIn("This Love by Maroon 5", p)
        self.assertIn("Finding & playing music", p)

        # Desktop click
        p_desk = self.om.tool_progress("control_desktop", {"action": "see_and_click", "target": "Create New World"})
        self.assertIn("Create New World", p_desk)
        self.assertIn("Finding & clicking", p_desk)

        # Web search
        p_web = self.om.tool_progress("web_search", {"query": "Maroon 5 discography"})
        self.assertIn("Maroon 5 discography", p_web)

    def test_record_and_format_recent_activity(self):
        self.om.record_tool_activity(1, "play_music", {"action": "play", "target": "This Love"}, result="Playback requested in Supersonic: 'This Love'", duration=0.35)
        recent = self.om.get_recent_activity()
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["tool"], "play_music")

        formatted = self.om.format_recent_activity()
        self.assertIn("Recent Working Activity", formatted)
        self.assertIn("play_music", formatted)
        self.assertIn("This Love", formatted)
        self.assertIn("Playback requested", formatted)

    def test_expand_slash_command_workflow(self):
        ctx = {}
        # 1. Turn on
        with contextlib.redirect_stdout(io.StringIO()):
            handled, should_exit = cli_commands.handle_slash_command("/expand on", ctx)
            self.assertTrue(handled)
            self.assertFalse(should_exit)
            self.assertTrue(self.om.is_expanded())

        # 2. Turn off
        with contextlib.redirect_stdout(io.StringIO()):
            handled, _ = cli_commands.handle_slash_command("/expand off", ctx)
            self.assertTrue(handled)
            self.assertFalse(self.om.is_expanded())

        # 3. Recap when activity exists
        self.om.record_tool_activity(1, "play_music", {"action": "play", "target": "This Love"}, result="Success", duration=0.2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            handled, _ = cli_commands.handle_slash_command("/working", ctx)
            self.assertTrue(handled)
            self.assertIn("Recent Working Activity", out.getvalue())
            self.assertIn("play_music", out.getvalue())

    def test_play_this_love_routing_and_tool_boost(self):
        # 1. Complexity routing routes "play this love" to ACTION
        route = intent_router.route_query_complexity("play this love")
        self.assertEqual(route["mode"], "ACTION")
        self.assertTrue(route["is_action"])

        # 2. Follow-up "okay find itt" routes to ACTION
        route_followup = intent_router.route_query_complexity("okay find itt")
        self.assertEqual(route_followup["mode"], "ACTION")

        # 3. filter_relevant_tools prioritizes play_music for "play this love"
        registered = {
            "play_music": {"description": "Plays music through Supersonic desktop app", "arguments": "action, target"},
            "control_lights": {"description": "Controls lights", "arguments": "action"},
            "system_monitor": {"description": "System stats", "arguments": ""},
        }
        filtered = intent_router.filter_relevant_tools("play this love", registered, top_k=1)
        self.assertIn("play_music", filtered)

    def test_thinking_expand_mode_renders_reasoning(self):
        import ast, pathlib
        ROOT = pathlib.Path(__file__).resolve().parents[1]
        tree = ast.parse((ROOT / "Gemma 4 multimodel.py").read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "stream_and_render_response")

        class ThoughtModel:
            _v6_remote_backend = True
            def decode_snapshot(self): return 1, 10
            def create_chat_completion(self, **kwargs):
                chunks = ["<thought>", "Analyzing ", "desktop ", "window", "</thought>", "Opening ", "Minecraft!"]
                for c in chunks:
                    yield {"choices": [{"delta": {"content": c}}]}

        env = {
            "ensure_model_ready": lambda: None, "llm": None, "chat_handler": None, "project_copilot": None,
            "LLM_LOCK": contextlib.nullcontext(), "suppress_stdout_stderr": lambda **k: contextlib.nullcontext(),
            "STOP_TOKENS": [], "time": unittest.mock.MagicMock(perf_counter=lambda: 1.0), "re": __import__("re"),
            "find_and_execute_tool_calls": lambda text: [], "copy_to_clipboard": lambda text: True,
            "output_mode": self.om, "COLOR_GRAY": "", "COLOR_RESET": "", "COLOR_RED": "", "COLOR_CYAN": ""
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), "stream_renderer_test", "exec"), env)

        # 1. Clean mode (collapsed)
        self.om.set_expanded(False)
        out_clean = io.StringIO()
        with contextlib.redirect_stdout(out_clean):
            reply, _ = env["stream_and_render_response"](ThoughtModel(), [], None, verbose=False, routing_config={})
        self.assertEqual(reply, "<thought>Analyzing desktop window</thought>Opening Minecraft!")
        self.assertIn("[Thinking...", out_clean.getvalue())
        self.assertIn("Opening Minecraft!", out_clean.getvalue())

        # 2. Expanded mode
        self.om.set_expanded(True)
        out_exp = io.StringIO()
        with contextlib.redirect_stdout(out_exp):
            reply_exp, _ = env["stream_and_render_response"](ThoughtModel(), [], None, verbose=False, routing_config={})
        self.assertIn("Reasoning & Thinking", out_exp.getvalue())
        self.assertIn("Analyzing desktop window", out_exp.getvalue())
        self.assertIn("Opening Minecraft!", out_exp.getvalue())

if __name__ == "__main__":
    unittest.main()
