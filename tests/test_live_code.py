import ast
import asyncio
import importlib.util
import pathlib
import sys
import threading
import time
import types
import typing
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
spec = importlib.util.spec_from_file_location('live_preview_test', ROOT / 'helpers/live_code.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class Preview(unittest.TestCase):
    def setUp(self):
        M.begin()
        M.toggle(False)

    def test_collapsed_pane_does_not_show_code(self):
        M.preview('```python\nprivate_code = 1\n```')
        self.assertNotIn('private_code', M.toolbar()[0][1])

    def test_expanded_pane_shows_latest_code_and_real_line_numbers(self):
        M.toggle(True)
        M.preview('Here you go\n```python\n' + '\n'.join('x = ' + str(i) for i in range(30)))
        text = M.toolbar(width=100, height=30)[0][1]
        self.assertIn('30 x = 29', text)
        self.assertNotIn('Here you go', text)
        self.assertNotIn('x = 0\n', text)

    def test_terminal_controls_removed_and_narrow_pane_clipped(self):
        M.toggle(True)
        M.preview('\x1b[2Jabcdef\x00\r\x1b[31m')
        text = M.toolbar(width=15, height=20)[0][1]
        self.assertNotIn('\x1b', text)
        self.assertNotIn('\x00', text)
        self.assertTrue(all(len(line) <= 14 for line in text.splitlines()))

    def test_retry_replaces_partial_preview_and_new_task_clears_saved_path(self):
        M.preview('bad partial')
        M.preview('')
        self.assertEqual(M.code_lines(M._text), [])
        M.finish('old.py')
        M.begin()
        self.assertIsNone(M._saved)

    def test_keyboard_toggle_and_streaming_preserve_typed_input(self):
        from prompt_toolkit.input.defaults import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        async def exercise():
            with create_pipe_input() as pipe:
                session = M.create_session(input=pipe, output=DummyOutput())
                task = asyncio.create_task(session.prompt_async('You: '))
                await asyncio.sleep(.05)
                pipe.send_text('hello')
                await asyncio.sleep(.05)
                pipe.send_text('\x1bOQ')  # F2.
                await asyncio.sleep(.05)
                M.preview('```python\nx = 1')
                session.app.invalidate()
                await asyncio.sleep(.05)
                self.assertTrue(M._expanded)
                screen = session.app.renderer._last_screen
                rendered = '\n'.join(''.join(cell.char for _, cell in sorted(row.items())) for _, row in sorted(screen.data_buffer.items()))
                self.assertIn('Coding v', rendered)
                self.assertIn('x = 1', rendered)
                self.assertEqual(session.default_buffer.text, 'hello')
                pipe.send_text(' world\r')
                self.assertEqual(await asyncio.wait_for(task, 2), 'hello world')

        asyncio.run(exercise())

    def test_code_command_bypasses_busy_companion_route(self):
        source = (ROOT / 'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig')
        self.assertLess(source.index('live_code.handle_command(user_input)'), source.index('companion_agent.handle_user_message(user_input'))

    def test_background_worker_streams_before_completion_and_resets_on_retry(self):
        tree = ast.parse((ROOT / 'helpers/project_copilot.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'launch_coding_task')
        env = dict(Callable=typing.Callable, List=typing.List, Dict=typing.Dict, threading=threading, time=time)
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'worker', 'exec'), env)
        from helpers.mtp_backend import MtpStreamInterrupted
        emitted, completed = [], []
        release = threading.Event()
        first = threading.Event()

        class Model:
            attempts = 0

            def create_chat_completion(self, **kwargs):
                self.attempts += 1
                if self.attempts == 1:
                    yield {'choices': [{'delta': {'content': 'discarded partial'}}]}
                    raise MtpStreamInterrupted('fixture')
                yield {'choices': [{'delta': {'content': '```python\nx = '}}]}
                first.set()
                release.wait(2)
                yield {'choices': [{'delta': {'content': '1\n```'}}]}

        board = types.SimpleNamespace(is_active=lambda: False, start_project=lambda _: 'test', update_step=lambda *a, **k: None,
                                      mark_completed=lambda _: None, mark_failed=lambda e: completed.append(e))
        worker = types.SimpleNamespace(_lock=threading.RLock(), _stop_event=threading.Event(), board=board, llm=Model())
        env['launch_coding_task'](worker, 'code', [], on_preview=emitted.append, on_complete=lambda r, p: completed.append(r))
        try:
            self.assertTrue(first.wait(1))
            self.assertEqual(completed, [])
            self.assertEqual(emitted[:4], ['', 'discarded partial', '', '```python\nx = '])
        finally:
            release.set()
            worker._worker_thread.join(3)
    def test_read_input_falls_back_cleanly_on_no_console_buffer_error(self):
        from unittest.mock import patch
        from prompt_toolkit.output.win32 import NoConsoleScreenBufferError

        class MockSession:
            def prompt(self, *args, **kwargs):
                raise NoConsoleScreenBufferError()

        M._session = MockSession()
        M._unavailable = False
        with patch('builtins.input', return_value='fallback text') as mock_input, \
             patch('sys.stdin.isatty', return_value=True), \
             patch('sys.stdout.isatty', return_value=True):
            result = M.read_input('You: ')
            self.assertEqual(result, 'fallback text')
            mock_input.assert_called_once_with('You: ')
            self.assertTrue(M._unavailable)
            self.assertIsNone(M._session)

    def test_create_session_exception_falls_back_to_input(self):
        from unittest.mock import patch
        from prompt_toolkit.output.win32 import NoConsoleScreenBufferError

        M._session = None
        M._unavailable = False
        with patch.object(M, 'create_session', side_effect=NoConsoleScreenBufferError()), \
             patch('builtins.input', return_value='fallback create') as mock_input, \
             patch('sys.stdin.isatty', return_value=True), \
             patch('sys.stdout.isatty', return_value=True):
            result = M.read_input('You: ')
            self.assertEqual(result, 'fallback create')
            mock_input.assert_called_once_with('You: ')
            self.assertTrue(M._unavailable)

    def test_clear_screen_safely_handles_output_exception(self):
        class BadOutput:
            def erase_screen(self):
                raise RuntimeError("Console buffer detached")

        class BadApp:
            output = BadOutput()

        class BadSession:
            app = BadApp()

        M._session = BadSession()
        try:
            # Should not raise any exception
            M.clear_screen()
        finally:
            M._session = None


if __name__ == '__main__':
    unittest.main()
