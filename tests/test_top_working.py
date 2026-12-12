import asyncio
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('top_status_test', ROOT / 'helpers/live_code.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class TopWorking(unittest.TestCase):
    def test_status_above_prompt_even_with_code_collapsed(self):
        M.begin()
        M.toggle(False)
        text = ''.join(part[1] for part in M.prompt_message())
        self.assertEqual(text, '[Working - Writing code...]\nYou: ')

    def test_terminal_states_clear_working_message(self):
        for state in ('Idle', 'Done', 'Failed', 'Cancelled'):
            M.begin()
            M._status = state
            self.assertEqual(''.join(p[1] for p in M.prompt_message()), 'You: ')

    def test_live_status_updates_and_completion_preserve_input(self):
        from prompt_toolkit.input.defaults import create_pipe_input
        from prompt_toolkit.output import DummyOutput

        def screen_text(session):
            screen = session.app.renderer._last_screen
            return '\n'.join(''.join(c.char for _, c in sorted(row.items())) for _, row in sorted(screen.data_buffer.items()))

        async def exercise():
            M.begin()
            M.toggle(False)
            with create_pipe_input() as pipe:
                session = M.create_session(input=pipe, output=DummyOutput())
                task = asyncio.create_task(session.prompt_async(lambda: M.prompt_message()))
                try:
                    await asyncio.sleep(.05)
                    pipe.send_text('still chatting')
                    await asyncio.sleep(.05)
                    self.assertIn('[Working - Writing code...]', screen_text(session))
                    M._status = 'Saving code'
                    session.app.invalidate()
                    await asyncio.sleep(.05)
                    self.assertIn('[Working - Saving code...]', screen_text(session))
                    M.finish('main.py')
                    session.app.invalidate()
                    await asyncio.sleep(.05)
                    self.assertNotIn('[Working', screen_text(session))
                    self.assertEqual(session.default_buffer.text, 'still chatting')
                finally:
                    pipe.send_text('\r')
                    self.assertEqual(await asyncio.wait_for(task, 2), 'still chatting')

        asyncio.run(exercise())


if __name__ == '__main__':
    unittest.main()
