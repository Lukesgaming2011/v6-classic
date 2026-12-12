import os
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

from helpers import subconscious_engine
from helpers import cli_commands


class TestSubconsciousEngine(unittest.TestCase):

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(subconscious_engine, 'JOURNAL_PATH', os.path.join(directory, 'journal.json')))
        self.enterContext(patch.object(subconscious_engine, 'get_shared_2b_cpu_model', return_value=None))
        self.engine = subconscious_engine.SubconsciousEngine()
        self.enterContext(patch.object(subconscious_engine, 'subconscious_daemon', self.engine))
        self.addCleanup(self.engine.stop)

    def test_engine_initialization(self):
        status = self.engine.get_status_dict()
        self.assertTrue(status["is_enabled"])
        self.assertFalse(status["is_running"])
        self.assertEqual(status["total_thoughts"], 0)
        self.assertEqual(status["history_count"], 0)

    def test_generate_thought_step_fallback(self):
        # Force fallback by mocking get_shared_2b_cpu_model to return None
        with patch("helpers.subconscious_engine.get_shared_2b_cpu_model", return_value=None):
            thought = self.engine.generate_thought_step()
            self.assertIsNotNone(thought)
            self.assertTrue(len(thought) > 5)
            self.assertEqual(self.engine.get_current_thought(), thought)
            self.assertEqual(len(self.engine.get_recent_thoughts()), 1)

    def test_generate_thought_step_with_mock_model(self):
        mock_model = MagicMock()
        mock_model.create_chat_completion.return_value = {
            "choices": [{
                "message": {"content": "Wondering if nocturnal quiet fosters deeper synthetic curiosity."}
            }]
        }
        with patch("helpers.subconscious_engine.get_shared_2b_cpu_model", return_value=mock_model):
            thought = self.engine.generate_thought_step(context_hint="Night time test")
            self.assertEqual(thought, "Wondering if nocturnal quiet fosters deeper synthetic curiosity.")
            self.assertEqual(self.engine.get_current_thought(), thought)
            self.assertIn("Wondering if nocturnal quiet", self.engine.get_context_metadata())

    def test_awakening_note_flow(self):
        # Before idle, awakening note should be None
        self.assertIsNone(self.engine.get_awakening_note())

        # Simulate user being idle (> 90s)
        self.engine.last_user_activity = 0.0
        with patch("helpers.subconscious_engine.get_shared_2b_cpu_model", return_value=None):
            t = self.engine.generate_thought_step()

        note = self.engine.get_awakening_note()
        self.assertIsNotNone(note)
        self.assertIn("Subconscious Awakening Note", note)
        self.assertIn(t, note)

        # Calling again should clear the note
        self.assertIsNone(self.engine.get_awakening_note())

    def test_pause_and_resume(self):
        self.assertFalse(self.engine.is_paused)
        self.engine.pause()
        self.assertTrue(self.engine.is_paused)
        self.engine.resume()
        self.assertFalse(self.engine.is_paused)

    def test_cli_command_thoughts_status_and_controls(self):
        ctx = {}
        # Test /thoughts
        handled, should_exit = cli_commands.handle_slash_command("/thoughts", ctx)
        self.assertTrue(handled)
        self.assertFalse(should_exit)

        # Test /thoughts run
        handled, should_exit = cli_commands.handle_slash_command("/thoughts run", ctx)
        self.assertTrue(handled)

        # Test /thoughts off
        handled, should_exit = cli_commands.handle_slash_command("/thoughts off", ctx)
        self.assertTrue(handled)
        self.assertFalse(subconscious_engine.subconscious_daemon.is_enabled)

        # Test /thoughts on
        handled, should_exit = cli_commands.handle_slash_command("/thoughts on", ctx)
        self.assertTrue(handled)
        self.assertTrue(subconscious_engine.subconscious_daemon.is_enabled)

        # Test /thoughts clear
        handled, should_exit = cli_commands.handle_slash_command("/thoughts clear", ctx)
        self.assertTrue(handled)


if __name__ == "__main__":
    unittest.main()
