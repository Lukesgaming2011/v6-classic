import ast
import asyncio
import contextlib
import copy
import importlib.util
import io
import pathlib
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M = load('pane_clear_test', ROOT / 'helpers/live_code.py')
C = load('commands_clear_test', ROOT / 'helpers/cli_commands.py')


class ClearContinuity(unittest.TestCase):
    def setUp(self):
        M._session = None
        M.begin()
        M.toggle(False)

    def tearDown(self):
        M._session = None

    def test_panel_absent_until_f2_then_can_be_hidden_without_losing_input(self):
        from prompt_toolkit.input.defaults import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        def rendered(session):
            screen = session.app.renderer._last_screen
            return '\n'.join(''.join(c.char for _, c in sorted(row.items())) for _, row in sorted(screen.data_buffer.items()))

        async def exercise():
            with create_pipe_input() as pipe:
                session = M.create_session(input=pipe, output=DummyOutput())
                task = asyncio.create_task(session.prompt_async(lambda: M.prompt_message()))
                try:
                    await asyncio.sleep(.05)
                    self.assertIsNone(session.bottom_toolbar)
                    self.assertNotIn('F2: show/hide', rendered(session))
                    self.assertIn('[Working - Writing code...]', rendered(session))
                    pipe.send_text('keep typing')
                    pipe.send_text('\x1bOQ')
                    await asyncio.sleep(.05)
                    self.assertIn('F2: show/hide', rendered(session))
                    pipe.send_text('\x1bOQ')
                    await asyncio.sleep(.05)
                    self.assertIsNone(session.bottom_toolbar)
                    self.assertNotIn('F2: show/hide', rendered(session))
                    self.assertIn('[Working - Writing code...]', rendered(session))
                    self.assertEqual(session.default_buffer.text, 'keep typing')
                finally:
                    pipe.send_text('\r')
                    self.assertEqual(await asyncio.wait_for(task, 2), 'keep typing')

        asyncio.run(exercise())

    def test_clear_keeps_active_preview_and_view_preference(self):
        from prompt_toolkit.output import DummyOutput
        M._session = M.create_session(output=DummyOutput())
        M.preview('```python\nx=1')
        M.toggle(True)
        before = (M._text, M._status, M._saved, M._expanded, M._started, M._session)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(M.handle_clear_command('/clear'))
        self.assertEqual(before, (M._text, M._status, M._saved, M._expanded, M._started, M._session))
        self.assertEqual(output.getvalue(), 'Screen cleared. Conversation kept.\n')

    def test_slash_command_preserves_chat_and_context_without_tool_banner(self):
        import helpers
        ctx = {'messages': [{'role': 'user', 'content': 'continue my game'}], 'CODING_MODE': True,
               'registered_tools': {'private_tool': object()}}
        before = copy.copy(ctx)
        original_messages = ctx['messages']
        with patch.object(helpers, 'live_code', M, create=True), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(C.handle_slash_command('/clear', ctx), (True, False))
        self.assertEqual(ctx, before)
        self.assertIs(ctx['messages'], original_messages)
        self.assertNotIn('private_tool', output.getvalue())
        self.assertIn('Conversation kept', output.getvalue())

    def test_clear_is_routed_before_busy_companion_and_model_history(self):
        source = (ROOT / 'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig')
        tree = ast.parse(source)
        cli = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run_cli_interactive')
        branch = next(n for n in ast.walk(cli) if isinstance(n, ast.If) and 'live_code.handle_clear_command(user_input)' in ast.unparse(n.test))
        self.assertTrue(any(isinstance(n, ast.Continue) for n in branch.body))
        self.assertLess(source.index('live_code.handle_clear_command(user_input)'), source.index('companion_agent.handle_user_message(user_input'))


if __name__ == '__main__':
    unittest.main()
