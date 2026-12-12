"""Regressions from the 2026-10-21 chat: a bare mention of "code" launched a
background coding job, auto coding mode stuck on, and the busy-companion
replied "Hey Luke, I'm ready when you are." with no conversation context."""
import ast
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from helpers import intent_router
from helpers.project_copilot import CompanionAgent


class ConversationalCodeMentions(unittest.TestCase):
    CHAT = [
        "it is possible for u to gain this skill tho with code",
        "wanna try it?",
        "go",
        "did u get that",
        "i gave u ablity's tools and helpers try to conjure somthing that might help",
        "what r u thinking about rnn",
        "i learned some coding at school today",
    ]
    REQUESTS = [
        "write a python script that sorts a list",
        "fix the bug in my code",
        "can you code me a snake game",
        "implement a cache for the api",
        "make a script that renames my photos",
        "why does main.py crash",
        "review this code",
    ]

    def test_chat_mentions_are_not_coding(self):
        for text in self.CHAT:
            with self.subTest(text=text):
                self.assertFalse(intent_router.is_coding_query(text))
                self.assertFalse(intent_router.route_query_complexity(text).get("is_coding", False))

    def test_real_requests_are_still_coding(self):
        for text in self.REQUESTS:
            with self.subTest(text=text):
                self.assertTrue(intent_router.is_coding_query(text))


class AutoCodingModeIsOneTurn(unittest.TestCase):
    def test_auto_mode_resets_on_next_non_coding_turn(self):
        source = (ROOT / "Gemma 4 multimodel.py").read_text(encoding="utf-8-sig")
        tree = ast.parse(source)
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run_cli_interactive")
        body = ast.get_source_segment(source, fn)
        self.assertIn("elif auto_code_active:", body)
        self.assertNotIn("non_coding_switches", body)


class CompanionContext(unittest.TestCase):
    def test_recent_turns_strip_metadata_and_tools(self):
        history = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "[System Metadata - Time: 1]\n[Directive: x]\n\nwhat r u thinking ] about"},
            {"role": "assistant", "content": "Just hanging out."},
            {"role": "user", "content": "[System Metadata]\n\nwanna try it?"},
            {"role": "assistant", "content": "<<TOOL:control_desktop>>\naction: x\n<<END_TOOL>>"},
            {"role": "user", "content": [{"type": "text", "text": "image turn"}]},
        ]
        turns = CompanionAgent._recent_turns(history)
        self.assertEqual(turns, [
            {"role": "user", "content": "what r u thinking ] about"},
            {"role": "assistant", "content": "Just hanging out."},
        ])

    def test_prompt_no_longer_forces_greeting(self):
        source = (ROOT / "helpers" / "project_copilot.py").read_text(encoding="utf-8")
        self.assertNotIn("Always greet", source)
        self.assertIn("self._recent_turns(messages_history)", source)


if __name__ == "__main__":
    unittest.main()
