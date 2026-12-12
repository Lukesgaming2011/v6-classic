"""Command and multi-monitor integration without controlling the user's desktop."""
import ast
from contextlib import nullcontext
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.fast_commands import parse_command, try_execute
from helpers.monitor_capture import select_monitors, capture_monitors, load_tool_media
from helpers.api_security import authorized


class FastCommandMonitorTests(unittest.TestCase):
    history = [{"role": "user", "content": "play some music for meh plz"},
               {"role": "assistant", "content": "Music tool result: 88 tracks queued."}]

    def test_music_commands_and_followups(self):
        self.assertEqual(parse_command("play some music for meh plz"),
                         ("play_music", {"action": "play", "target": ""}))
        self.assertEqual(parse_command("pause", self.history), ("play_music", {"action": "pause"}))
        self.assertEqual(parse_command("could you resume the music please"),
                         ("play_music", {"action": "resume"}))
        self.assertEqual(parse_command("skip plz", self.history), ("play_music", {"action": "next"}))
        self.assertEqual(parse_command("play sum music"), ("play_music", {"action": "play", "target": ""}))
        self.assertEqual(parse_command("play again", self.history), ("play_music", {"action": "resume"}))
        self.assertIsNone(parse_command("play again"))

    def test_ambiguous_compound_and_quoted_requests_do_not_execute(self):
        for request in ("pause", "pause downloads", "stop the server", "play music then delete files",
                        "don't pause music", 'explain what "pause" means', "play next video"):
            self.assertIsNone(parse_command(request))
        self.assertIsNone(parse_command("pause music and turn off lights", self.history))

    def test_volume_shortcuts_validate_range(self):
        self.assertEqual(parse_command("set volume to 45% plz"),
                         ("control_desktop", {"action": "volume_set", "value": 45}))
        self.assertEqual(parse_command("mute"), ("control_desktop", {"action": "volume_mute", "value": True}))
        self.assertEqual(parse_command("unmute"), ("control_desktop", {"action": "volume_mute", "value": False}))
        self.assertIsNone(parse_command("set volume to 150"))
        self.assertIsNone(parse_command("mute notifications"))

    def test_normal_executor_called_once_and_failure_retained(self):
        execute = Mock(return_value="Error: player is unavailable")
        result = try_execute("pause", self.history, execute, {"play_music": {}})
        execute.assert_called_once_with("play_music", {"action": "pause"})
        self.assertIn("Error:", result["reply"])
        self.assertNotIn("Paused for you", result["reply"])
        execute.reset_mock()
        self.assertIsNone(try_execute("pause", self.history, execute, {}))
        execute.assert_not_called()

    def test_timing_includes_input_to_dispatch_and_restores_context(self):
        from helpers.command_timing import active, mark, format_timing
        def execute(name, args):
            mark("player_send")
            mark("player_return")
            return "Resumed"
        result = try_execute("play again", self.history, execute, {"play_music": {}}, received_at=time.perf_counter()-.1)
        events = result["timing"]["events"]
        self.assertEqual([e["stage"] for e in events], ["executor_start", "player_send", "player_return", "executor_end"])
        self.assertGreaterEqual(events[0]["ms"], 100)
        self.assertIsNone(active.get())
        self.assertIn("command launch", format_timing(result["timing"]))

    def test_http_shortcuts_skip_model_for_stream_and_nonstream(self):
        tree = ast.parse((ROOT / "scripts/api_server.py").read_text(encoding="utf-8-sig"))
        classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and
                   n.name in ("ThreadedHTTPServer", "OpenAIHandler")]
        execute, ready = Mock(return_value="Paused: test track"), Mock(side_effect=AssertionError("model accessed"))
        namespace = dict(HTTPServer=HTTPServer, BaseHTTPRequestHandler=BaseHTTPRequestHandler,
            ThreadingMixIn=ThreadingMixIn, json=json, os=os, time=time, authorized=authorized,
            registered_tools={"play_music": {}}, execute_tool_call=execute, MODEL_ID='fixture-model',
            _ensure_ready=ready, get_local_ip=lambda: "127.0.0.1")
        exec(compile(ast.Module(body=classes, type_ignores=[]), "<HTTP classes>", "exec"), namespace)
        server = namespace["ThreadedHTTPServer"](("127.0.0.1", 0), namespace["OpenAIHandler"])
        server.api_token = "x" * 32
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            for streaming in (False, True):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
                try:
                    connection.request("POST", "/v1/chat/completions", json.dumps({"stream": streaming,
                        "messages": self.history + [{"role": "user", "content": "pause"}]}),
                        {"Authorization": "Bearer " + server.api_token, "Content-Type": "application/json"})
                    response = connection.getresponse(); payload = response.read().decode()
                    self.assertEqual(response.status, 200)
                    if streaming:
                        self.assertIn("Paused: test track", payload)
                        self.assertEqual(payload.count("data: [DONE]"), 1)
                    else:
                        self.assertEqual(json.loads(payload)["choices"][0]["message"]["content"], "Paused: test track")
                finally: connection.close()
            self.assertEqual(execute.call_count, 2)
            ready.assert_not_called()
        finally:
            server.shutdown(); server.server_close(); thread.join(2)

    def test_monitor_selection_handles_negative_origins(self):
        displays = [{"id": 1, "primary": True, "bounds": [0, 0, 2560, 1440]},
                    {"id": 2, "primary": False, "bounds": [-3840, -711, 0, 1449]}]
        self.assertEqual(select_monitors(displays, "all monitors"), displays)
        self.assertEqual(select_monitors(displays, "monitor 2"), [displays[1]])
        self.assertEqual(select_monitors(displays, "primary"), [displays[0]])
        with self.assertRaises(ValueError): select_monitors(displays, "monitor 7")
        self.assertEqual(select_monitors(displays, "left monitor"), [displays[1]])
        self.assertEqual(select_monitors(displays, "the right monitor"), [displays[0]])
        self.assertEqual(select_monitors(displays, "smaller monitor"), [displays[0]])
        self.assertEqual(select_monitors(displays, "larger monitor"), [displays[1]])
        tied = [displays[0], dict(displays[1], bounds=[-2560, 0, 0, 1440])]
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            select_monitors(tied, "smaller monitor")

    def test_separate_capture_uses_exact_bounds_without_downsampling(self):
        from PIL import Image
        displays = [{"id": 1, "primary": True, "bounds": [0, 0, 20, 10], "width": 20, "height": 10},
                    {"id": 2, "primary": False, "bounds": [-30, -5, 0, 10], "width": 30, "height": 15}]
        with tempfile.TemporaryDirectory() as directory, \
                patch("helpers.monitor_capture.get_monitors", return_value=displays), \
                patch("helpers.monitor_capture.dpi_aware", side_effect=lambda: nullcontext()), \
                patch("PIL.ImageGrab.grab", side_effect=[Image.new("RGB", (20, 10)), Image.new("RGB", (30, 15))]) as grab:
            captures = capture_monitors(directory, "all")
            self.assertEqual(grab.call_args_list[1].kwargs, {"bbox": (-30, -5, 0, 10), "all_screens": True})
            self.assertEqual(len(captures), 2)
            for capture in captures:
                with Image.open(capture["path"]) as image:
                    self.assertEqual(image.size, (capture["width"], capture["height"]))

    def test_all_media_markers_loaded_in_order(self):
        result = "Monitor 1\n__LOAD_MEDIA_SUCCESS__:C:/one.png\nMonitor 2\n__LOAD_MEDIA_SUCCESS__:C:/two.png"
        loader = Mock(side_effect=[{"type": "image_url", "image_url": {"url": "one"}},
                                  {"type": "image_url", "image_url": {"url": "two"}}])
        clean, media = load_tool_media(result, loader)
        self.assertEqual([item["image_url"]["url"] for item in media], ["one", "two"])
        self.assertNotIn("__LOAD_MEDIA_SUCCESS__", clean)
        self.assertIn("Monitor 2", clean)

    def test_unavailable_media_does_not_claim_attachment(self):
        for unavailable in (None, (None, "disabled")):
            clean, media = load_tool_media("__LOAD_MEDIA_SUCCESS__:C:/one.png", lambda path: unavailable)
            self.assertEqual(media, [])
            self.assertIn("Media unavailable", clean)


if __name__ == "__main__": unittest.main()
