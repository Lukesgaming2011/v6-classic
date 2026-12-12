"""Action/observation regressions with real temporary artifacts and fake inference."""
import io
import ast
import contextlib
import json
from pathlib import Path
import sys
import tempfile
import time
import types
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.action_observation import ActionObservationGuard, calls_for_history
from helpers import tool_executor
from test_agentic_reliability import api_namespace
from test_agentic_eval_sandbox import E


def block(**args):
    return '<<TOOL:file_management>>\n' + json.dumps(args) + '\n<<END_TOOL>>'


class ObservationGuard(unittest.TestCase):
    def test_duplicate_calls_in_one_reply_only_run_once(self):
        guard = ActionObservationGuard()
        read = ('file_management', {'action': 'read', 'path': 'a'})
        duplicate = ('file_management', {'path': 'a', 'action': 'read'})
        other = ('file_management', {'action': 'read', 'path': 'b'})
        self.assertEqual(guard.select([read, duplicate, read, other]), [read, other])
        self.assertFalse(guard.deferred)

    def test_reads_are_independent_but_mutations_wait_for_observation(self):
        guard = ActionObservationGuard()
        reads = [('file_management', {'action': 'read', 'path': name}) for name in ('a', 'b')]
        write = ('file_management', {'action': 'write', 'path': 'out', 'content': 'guessed'})
        self.assertEqual(guard.select(reads + [write]), reads)
        self.assertTrue(guard.deferred)
        history = calls_for_history(reads)
        self.assertNotIn('guessed', history)
        self.assertNotIn('"path": "out"', history)

    def test_directory_exploration_waits_for_actual_entries(self):
        guard = ActionObservationGuard()
        calls = [('file_management', {'action': 'list', 'path': p}) for p in ('.', 'invented')]
        self.assertEqual(guard.select(calls), calls[:1])

    def test_edit_is_replaced_by_source_inspection_then_regenerated(self):
        guard = ActionObservationGuard()
        edit = ('file_management', {'action': 'edit', 'path': 'settings', 'search': 'old', 'replace': 'new'})
        self.assertEqual(guard.select([edit])[0][1]['action'], 'read')
        guard.observe([('file_management', {'action': 'read', 'path': 'settings'})], ['old'], None)
        self.assertEqual(guard.select([edit]), [edit])

    def test_lying_write_success_cannot_clear_pending_verification(self):
        guard = ActionObservationGuard()
        call = ('file_management', {'action': 'write', 'path': 'out', 'content': 'intended'})
        feedback = guard.observe([call], ['Successfully wrote'], lambda *a: 'different')
        self.assertIn('NOT VERIFIED', feedback)
        self.assertIn('withheld', guard.completion_feedback())
        self.assertIn('withheld', guard.completion_feedback())
        self.assertIsNone(guard.completion_feedback())

    def test_partial_read_and_timeout_are_not_verification(self):
        for result in [json.dumps({'path': 'out', 'content': 'x', 'next_offset': 20}),
                       json.dumps({'status': 'error', 'error_type': 'TimeoutError'})]:
            guard = ActionObservationGuard()
            guard.observe([('file_management', {'action': 'write', 'path': 'out', 'content': 'x'})],
                          ['OK'], lambda *a: result)
            self.assertTrue(guard.pending)

    def test_delete_permission_failure_is_not_proof_of_absence(self):
        guard = ActionObservationGuard()
        call = ('file_management', {'action': 'delete', 'path': 'out'})
        guard.observe([call], ['OK'], lambda *a: 'Error: Access denied')
        self.assertTrue(guard.pending)

    def test_move_verifies_destination_content_and_source_absence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'old').write_text('KEEP')
            sandbox = E.FileSandbox(root, time.monotonic()+10)
            guard = ActionObservationGuard()
            reads = [('file_management', {'action': 'read', 'path': 'old'})]
            guard.observe(reads, [sandbox.execute(*reads[0])], sandbox.execute)
            move = ('file_management', {'action': 'move', 'path': 'old', 'destination': 'new'})
            guard.observe([move], [sandbox.execute(*move)], sandbox.execute)
            self.assertFalse(guard.pending)
            self.assertEqual((root/'new').read_text(), 'KEEP')
            self.assertFalse((root/'old').exists())

    def test_json_tool_arguments_preserve_exact_whitespace(self):
        content = '  hello\n\n'
        calls = tool_executor.find_and_execute_tool_calls(block(action='write', path='note', content=content),
                                                         {'file_management': {'arguments': E.TOOL_SCHEMA}})
        self.assertEqual(calls[0][1]['content'], content)

    def test_real_file_tool_preserves_submitted_newlines(self):
        from tools.file_management import execute_manage_files
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'note.txt'
            execute_manage_files({'action': 'write', 'path': str(path), 'content': '  hello\n\n'})
            self.assertEqual(path.read_text(), '  hello\n\n')

    def test_real_tool_metadata_distinguishes_error_shaped_file_data(self):
        from tools.file_management import execute_manage_files
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'result.json'
            content = '{"status":"error","message":"application data"}\r\n'
            call = ('file_management', {'action': 'write', 'path': str(path), 'content': content})
            guard = ActionObservationGuard()
            runner = lambda name, args: execute_manage_files(args)
            guard.observe([call], [runner(*call)], runner)
            self.assertEqual(path.read_bytes(), content.encode())
            self.assertFalse(guard.pending)

    def test_verification_feedback_is_bounded_after_comparing_full_content(self):
        guard = ActionObservationGuard()
        content = 'x' * 20000
        feedback = guard.observe([('file_management', {'action': 'write', 'path': 'out.txt', 'content': content})],
                                 ['OK'], lambda *a: content)
        self.assertFalse(guard.pending)
        self.assertLess(len(feedback), 13000)
        self.assertIn('Omitted', feedback)

    def test_real_tool_truncation_cannot_verify_large_file(self):
        from tools.file_management import execute_manage_files
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'large.txt'
            content = 'x' * 110000
            call = ('file_management', {'action': 'write', 'path': str(path), 'content': content})
            guard = ActionObservationGuard()
            runner = lambda name, args: execute_manage_files(args)
            guard.observe([call], [runner(*call)], runner)
            self.assertTrue(guard.pending)

    def test_internal_markers_are_not_a_completion(self):
        guard = ActionObservationGuard()
        self.assertIn('withheld', guard.completion_feedback('<|channel>thought\n<channel|>' * 20))
        self.assertIn('withheld', guard.completion_feedback('Partial output', 'length'))

    def test_invalid_json_is_not_verified_even_if_write_persisted_exactly(self):
        guard = ActionObservationGuard()
        content = '{\\n "value":1\\n}'
        feedback = guard.observe([('file_management', {'action': 'write', 'path': 'out.json', 'content': content})],
                                 ['OK'], lambda *a: content)
        self.assertIn('Invalid JSON', feedback)
        self.assertTrue(guard.pending)
        guard.observe([('file_management', {'action': 'read', 'path': 'out.json'})], [content], None)
        self.assertTrue(guard.pending)
        corrected = '{"value":1}'
        guard.observe([('file_management', {'action': 'write', 'path': 'out.json', 'content': corrected})],
                      ['OK'], lambda *a: corrected)
        self.assertFalse(guard.pending)

    def test_last_page_cannot_verify_a_mismatched_whole_file(self):
        guard = ActionObservationGuard()
        guard.observe([('file_management', {'action': 'write', 'path': 'out', 'content': 'last\n'})],
                      ['OK'], lambda *a: 'first\nlast\n')
        guard.observe([('file_management', {'action': 'read', 'path': 'out', 'offset': 1})],
                      ['last\n'], None)
        self.assertTrue(guard.pending)

    def test_cli_generation_can_be_held_private_until_guard_approval(self):
        tree = ast.parse((ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig'))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'stream_and_render_response')
        class Model:
            def decode_snapshot(self):
                return 1, 1.0
            def create_chat_completion(self, **kwargs):
                return iter([{'choices': [{'delta': {'content': 'Unapproved completion.'}}]},
                             {'choices': [{'delta': {}, 'finish_reason': 'stop'}]}])
        model = Model()
        env = dict(ensure_model_ready=lambda: None, llm=model, chat_handler=None,
                   suppress_stdout_stderr=lambda **k: contextlib.nullcontext(),
                   time=time, LLM_LOCK=threading.RLock(), STOP_TOKENS=[], project_copilot=None,
                   find_and_execute_tool_calls=lambda r: [],
                   output_mode=types.SimpleNamespace(show_progress=lambda *a, **k: None))
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<CLI generation>', 'exec'), env)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            reply, tagged = env['stream_and_render_response'](model, [{'role': 'user', 'content': 'hello'}],
                None, show_progress=False, defer_display=True)
        self.assertEqual(output.getvalue(), '')
        self.assertEqual(reply, 'Unapproved completion.')
        self.assertFalse(tagged)


class ApiObservationIntegration(unittest.TestCase):
    def run_turn(self, replies, runner, streaming, query=None):
        env = api_namespace(iter(replies), runner)
        env['registered_tools'] = {'file_management': {'arguments': E.TOOL_SCHEMA}}
        messages = [{'role': 'user', 'content': query or 'Read input.json and save the total to output.json.'}]
        if not streaming:
            return env['run_agentic_turn'](messages, max_steps=10)
        handler = types.SimpleNamespace(wfile=io.BytesIO())
        for name in ('_extract_last_user_query', '_prepare_agentic_messages', '_execute_agentic_step_tools'):
            setattr(handler, name, types.MethodType(env[name], handler))
        env['_stream_agentic_turn'](handler, messages, 0, 640, 'id', 1, max_steps=10)
        events = [json.loads(line[6:]) for line in handler.wfile.getvalue().decode().splitlines()
                  if line.startswith('data: {')]
        return ''.join(e['choices'][0].get('delta', {}).get('content', '') for e in events)

    def test_speculative_writes_never_execute_in_both_modes(self):
        for streaming in (False, True):
            with self.subTest(streaming=streaming), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root/'input.json').write_text('{"a":3,"b":4}')
                sandbox = E.FileSandbox(root, time.monotonic()+10)
                replies = [block(action='read', path='input.json') + '\nInvented tool result: 999\n' +
                           block(action='write', path='output.json', content='{"total":999}'),
                           block(action='write', path='output.json', content='{"total":7}'), 'Saved and checked the total.']
                result = self.run_turn(replies, sandbox.execute, streaming)
                self.assertEqual(json.loads((root/'output.json').read_text()), {'total': 7})
                writes = [e for e in sandbox.events if e['arguments'].get('action') == 'write']
                self.assertEqual(len(writes), 1)
                self.assertIn('7', writes[0]['arguments']['content'])
                self.assertEqual(sandbox.events[-1]['arguments']['action'], 'read')
                self.assertEqual(result, 'Saved and checked the total.')

    def test_failed_verification_withholds_claims_in_both_modes(self):
        for streaming in (False, True):
            def runner(name, args):
                if args['action'] == 'write':
                    return 'OK'
                return 'WRONG CONTENT'
            result = self.run_turn([block(action='write', path='output.json', content='correct'),
                                    'All done!', 'All done!', 'All done!'], runner, streaming)
            self.assertNotIn('All done!', result)
            self.assertIn("couldn't verify", result)


if __name__ == '__main__':
    unittest.main()
