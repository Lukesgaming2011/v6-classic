import os
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.insert(0, project_dir)

from helpers import style_adaptation
from helpers import cli_commands


class TestStyleAdaptation(unittest.TestCase):

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(style_adaptation, 'PROFILE_PATH', os.path.join(directory, 'profile.json')))
        self.engine = style_adaptation.StyleAdaptationEngine()
        self.enterContext(patch.object(style_adaptation, 'style_engine', self.engine))

    def test_initial_defaults(self):
        metrics = self.engine.get_style_metrics()
        self.assertEqual(metrics["total_messages"], 0)
        self.assertTrue(metrics["is_enabled"])
        self.assertAlmostEqual(metrics["formality_score"], 0.95, places=2)

    def test_analyze_message_lowercase_and_slang(self):
        msg = "its goin finee and nth really much on meh mind really late tho lol"
        self.engine.analyze_message(msg)
        metrics = self.engine.get_style_metrics()

        self.assertEqual(metrics["total_messages"], 1)
        self.assertEqual(metrics["lowercase_ratio"], 1.0)
        self.assertEqual(metrics["elongated_ratio"], 1.0)
        self.assertIn("tho", metrics["top_slang"])
        self.assertIn("meh", metrics["top_slang"])
        self.assertIn("nth", metrics["top_slang"])
        self.assertIn("lol", metrics["top_slang"])

    def test_analyze_minimal_punctuation(self):
        msg_no_punct = "yo my guy whats good"
        self.engine.analyze_message(msg_no_punct)
        metrics = self.engine.get_style_metrics()
        self.assertEqual(metrics["minimal_punct_ratio"], 1.0)

        msg_with_punct = "Hello! How are you doing today?"
        self.engine.analyze_message(msg_with_punct)
        metrics2 = self.engine.get_style_metrics()
        self.assertEqual(metrics2["total_messages"], 2)
        self.assertLess(metrics2["minimal_punct_ratio"], 1.0)

    def test_formality_score_drops_on_casual_turns(self):
        casual_prompts = [
            "its goin finee and nth really much on meh mind really late tho lol",
            "do u think its late?",
            "i got school at 7:30 tho XP",
            "my guy shouldnt i get sum sleep?",
            "lolll",
            "what r u thinking about rnn"
        ]
        for p in casual_prompts:
            self.engine.analyze_message(p)

        metrics = self.engine.get_style_metrics()
        self.assertLess(metrics["formality_score"], 0.40)
        self.assertGreater(metrics["lowercase_ratio"], 0.80)

    def test_prompt_directive_generation(self):
        casual_prompts = [
            "its goin finee and nth really much on meh mind really late tho lol",
            "do u think its late?",
            "i got school at 7:30 tho XP"
        ]
        for p in casual_prompts:
            self.engine.analyze_message(p)

        directive = self.engine.get_prompt_directive("what r u doing")
        self.assertIn("[Adaptive Tone & Typing Style", directive)
        self.assertIn("Casing: Relax textbook capitalization", directive)
        self.assertIn("The user's writing style is casual and informal.", directive)

    def test_disabled_directive_returns_empty(self):
        self.engine.is_enabled = False
        self.engine.analyze_message("yo what is up tho lol")
        directive = self.engine.get_prompt_directive("yo what is up tho lol")
        self.assertEqual(directive, "")

    def test_reset_profile(self):
        self.engine.analyze_message("its goin finee lol")
        self.assertEqual(self.engine.total_analyzed, 1)
        self.engine.reset_profile()
        self.assertEqual(self.engine.total_analyzed, 0)
        self.assertEqual(len(self.engine.slang_hits), 0)

    def test_cli_slash_commands(self):
        # /style status
        handled, should_exit = cli_commands.handle_slash_command("/style", {})
        self.assertTrue(handled)
        self.assertFalse(should_exit)

        # /style off
        handled, _ = cli_commands.handle_slash_command("/style off", {})
        self.assertTrue(handled)
        self.assertFalse(style_adaptation.style_engine.is_enabled)

        # /style on
        handled, _ = cli_commands.handle_slash_command("/style on", {})
        self.assertTrue(handled)
        self.assertTrue(style_adaptation.style_engine.is_enabled)

        # /style intensity 0.70
        handled, _ = cli_commands.handle_slash_command("/style intensity 0.70", {})
        self.assertTrue(handled)
        self.assertAlmostEqual(style_adaptation.style_engine.mirror_intensity, 0.70, places=2)

        # /morph alias
        handled, _ = cli_commands.handle_slash_command("/morph", {})
        self.assertTrue(handled)

        # /style reset
        handled, _ = cli_commands.handle_slash_command("/style reset", {})
        self.assertTrue(handled)
        self.assertEqual(style_adaptation.style_engine.total_analyzed, 0)


if __name__ == "__main__":
    unittest.main()
