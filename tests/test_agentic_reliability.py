"""Deterministic agent runtime regressions; no models or live host tools loaded."""
import ast
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers import agentic_loop as loop, tool_executor as executor
from helpers.tool_outcomes import tool_result_is_error
from tools import run_command


class Outcomes(unittest.TestCase):
    def test_structured_failures_and_long_command_output(self):
        for value in [
            {"status": "error", "message": "busy"},
            {"error_type": "TimeoutError", "execution_may_continue": True},
            {"syntax_checked": False},
            {"tests_run": 3, "tests_passed": False},
            {"exit_code": -9}, {"success": False},
            {"status": "failed"},
        ]:
            with self.subTest(value=value):
                self.assertTrue(tool_result_is_error(value))
                self.assertTrue(tool_result_is_error(json.dumps(value)))
        self.assertTrue(tool_result_is_error('x' * 20000 + '\nReturn code: 7'))
        self.assertTrue(tool_result_is_error('{"syntax_checked":false}\n[Coding repair: fix source.]'))

    def test_success_logs_and_source_examples(self):
        for value in ['if error: return False', 'Found an error: example in file',
                      '--- stderr ---\nerror: old log\nReturn code: 0',
                      {"status": "success", "output": "Error: example"},
                      {"syntax_checked": True, "tests_run": 0, "tests_passed": False}]:
            with self.subTest(value=value):
                self.assertFalse(tool_result_is_error(value))

    def test_failure_streak_is_tool_local_and_resets(self):
        tracker = loop.LoopSafetyTracker()
        for _ in range(2):
            self.assertFalse(tracker.record_tool_result('bad', {}, '{"status":"error"}')[0])
            tracker.record_tool_result('good', {}, 'OK')
        self.assertEqual(tracker.consecutive_error_count['good'], 0)
        self.assertTrue(tracker.record_tool_result('bad', {}, 'Error executing tool: failed')[0])
        tracker.record_tool_result('bad', {}, 'OK')
        self.assertEqual(tracker.consecutive_error_count['bad'], 0)

    def test_hash_preserves_payload_semantics(self):
        tracker = loop.LoopSafetyTracker()
        values = [{'content': 'A'}, {'content': 'a'}, {'content': ' a'}]
        for args in values:
            tracker.record_call('file_management', args)
        self.assertFalse(tracker.is_trapped_in_loop())
        self.assertEqual(len(set(tracker.call_history)), 3)
        self.assertEqual(tracker._normalize_args({'a': 1, 'b': [2, 3]}),
                         tracker._normalize_args({'b': [2, 3], 'a': 1}))

    def test_repeated_cycles(self):
        for width in range(1, 5):
            tracker = loop.LoopSafetyTracker()
            for _ in range(3):
                for index in range(width):
                    tracker.record_call('read', {'path': str(index)})
            self.assertTrue(tracker.is_trapped_in_loop())


class Scheduling(unittest.TestCase):
    def test_mutations_are_barriers_for_reads(self):
        state = {'value': 0}
        def runner(name, args):
            if name == 'write':
                state['value'] = args['value']
            return name, state['value']
        calls = [('read', {}), ('write', {'value': 1}), ('read', {}),
                 ('read', {}), ('write', {'value': 2}), ('read', {})]
        result = executor.execute_ordered_tool_calls(calls, runner, lambda n, a: n == 'read')
        self.assertEqual([v for _, v in result], [0, 1, 1, 1, 2, 2])

    def test_adjacent_reads_actually_overlap(self):
        barrier = threading.Barrier(2)
        def runner(name, args):
            barrier.wait(timeout=2)
            return name, args['id']
        result = executor.execute_ordered_tool_calls(
            [('read', {'id': 1}), ('read', {'id': 2})], runner, lambda *a: True)
        self.assertEqual(result, [('read', 1), ('read', 2)])

    def test_exception_keeps_other_results(self):
        def runner(name, args):
            if name == 'bad':
                raise ValueError('failure')
            return name, 'OK'
        result = executor.execute_ordered_tool_calls([('bad', {}), ('good', {})], runner, lambda *a: True)
        self.assertTrue(tool_result_is_error(result[0][1]))
        self.assertEqual(result[1], ('good', 'OK'))


class CommandArguments(unittest.TestCase):
    def test_real_command_observes_requested_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_command.execute({
                'command': f'"{sys.executable}" -c "import os; print(os.getcwd())"',
                'cwd': directory, 'timeout': 10,
            })
            self.assertFalse(tool_result_is_error(result))
            self.assertIn(directory, result)

    def test_working_directory_timeout_and_false_elevation(self):
        done = subprocess.CompletedProcess('test', 7, stdout='output', stderr='')
        with patch.object(run_command.subprocess, 'run', return_value=done) as mock:
            result = run_command.execute({'command': 'example', 'cwd': str(ROOT),
                                          'timeout': '120', 'elevated': 'false'})
        self.assertEqual(mock.call_args.kwargs['cwd'], str(ROOT))
        self.assertEqual(mock.call_args.kwargs['timeout'], 120)
        self.assertEqual(mock.call_args.args, ('example',))
        self.assertTrue(tool_result_is_error(result))

    def test_invalid_arguments_never_launch_commands(self):
        with patch.object(run_command.subprocess, 'run') as mock:
            for value in ['nan', 'inf', '-1', '0', '601', 'bad']:
                self.assertTrue(tool_result_is_error(run_command.execute({'command': 'x', 'timeout': value})))
            self.assertTrue(tool_result_is_error(run_command.execute({'command': 'x', 'cwd': str(ROOT / 'does-not-exist')})))
            mock.assert_not_called()

    def test_malformed_tool_arguments_are_observations(self):
        runner = unittest.mock.Mock()
        self.assertFalse(executor.is_read_only_tool_call('sample', ['invalid']))
        result = executor.execute_tool('sample', ['invalid'], {'sample': {'execute': runner}})
        self.assertTrue(tool_result_is_error(result))
        runner.assert_not_called()


def api_namespace(outputs, tool_runner):
    """Extract maintained API methods without its import-time model/repair setup."""
    tree = ast.parse((ROOT / 'scripts/api_server.py').read_text(encoding='utf-8-sig'))
    names = {'run_agentic_turn', '_extract_last_user_query', '_prepare_agentic_messages',
             '_execute_agentic_step_tools', '_stream_agentic_turn'}
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in names]
    class Model:
        def n_ctx(self):
            return 16384
        def count_chat_tokens(self, messages):
            return 100
        def create_chat_completion(self, **kwargs):
            text = next(outputs)
            if kwargs.get('stream'):
                prefix, marker, rest = text.partition('<<TOOL:')
                chunks = [prefix, marker + rest] if prefix and marker else [text]
                return iter([{'choices': [{'delta': {'content': chunk}}]} for chunk in chunks])
            return {'choices': [{'message': {'content': text}}]}
    env = dict(json=json, time=__import__('time'), _llm=Model(), _llm_lock=threading.Lock(),
               STOP_TOKENS=[], MODEL_ID='fixture-model', tool_executor=executor, agentic_loop=loop,
               registered_tools={'sample': {'arguments': 'query: text'}},
               execute_tool_call=tool_runner, prompt_builder=None, intent_router=None,
               memory_helpers=None, _memory_ok=False)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), '<API runtime tests>', 'exec'), env)
    return env


class ApiRuntime(unittest.TestCase):
    tool = '<<TOOL:sample>>\nquery: {value}\n<<END_TOOL>>'

    def run_turn(self, replies, runner, streaming=False, steps=8):
        env = api_namespace(iter(replies), runner)
        messages = [{'role': 'user', 'content': 'perform sample'}]
        if not streaming:
            return env['run_agentic_turn'](messages, max_steps=steps)
        handler = types.SimpleNamespace(wfile=io.BytesIO())
        for name in ('_extract_last_user_query', '_prepare_agentic_messages', '_execute_agentic_step_tools'):
            setattr(handler, name, types.MethodType(env[name], handler))
        env['_stream_agentic_turn'](handler, messages, 0.7, 100, 'id', 1, max_steps=steps)
        events = [json.loads(line[6:]) for line in handler.wfile.getvalue().decode().splitlines()
                  if line.startswith('data: {')]
        return ''.join(e['choices'][0].get('delta', {}).get('content', '') for e in events)

    def test_duplicate_guard_in_both_modes(self):
        for streaming in (False, True):
            calls = []
            result = self.run_turn([self.tool.format(value='same')] * 8,
                                   lambda n, a: calls.append(a) or 'OK', streaming)
            self.assertEqual(len(calls), 2)
            self.assertIn('kept repeating', result)

    def test_structured_failures_stop_in_both_modes(self):
        for streaming in (False, True):
            calls = []
            result = self.run_turn([self.tool.format(value=i) for i in range(8)],
                                   lambda n, a: calls.append(a) or '{"status":"error"}', streaming)
            self.assertEqual(len(calls), 3)
            self.assertIn("couldn't complete", result)

    def test_limit_is_honest_in_both_modes(self):
        for streaming in (False, True):
            result = self.run_turn([self.tool.format(value='once')], lambda *a: 'OK', streaming, steps=1)
            self.assertIn('execution limit', result)
            self.assertNotIn('<<TOOL:', result)

    def test_normal_final_reply_in_both_modes(self):
        for streaming in (False, True):
            self.assertEqual(self.run_turn([self.tool.format(value='once'), 'Verified result.'],
                                          lambda *a: 'OK', streaming), 'Verified result.')

    def test_mixed_batch_results_do_not_share_failure_status(self):
        for streaming in (False, True):
            tracker = loop.LoopSafetyTracker()
            reply = self.tool.format(value='bad') + '\n' + self.tool.format(value='good')
            with patch.object(loop, 'LoopSafetyTracker', return_value=tracker):
                self.run_turn([reply], lambda n, a: 'Error: failed' if a['query'] == 'bad' else 'OK',
                              streaming, steps=1)
            self.assertEqual(tracker.consecutive_error_count['sample'], 0)

    def test_stream_reports_abort_and_discards_unapproved_tool_turn_prose(self):
        replies = ['Working on it.\n' + self.tool.format(value='same')] * 8
        result = self.run_turn(replies, lambda *a: 'OK', streaming=True)
        self.assertNotIn('Working on it.', result)
        self.assertIn('kept repeating', result)

    def test_goals_get_request_local_planning_and_budget(self):
        messages = [{'role': 'user', 'content': '/goal build a report'}]
        self.assertEqual(loop.prepare_agentic_turn(messages, '/goal build a report'), loop.MAX_GOAL_STEPS)
        self.assertIn('AUTONOMOUS GOAL DIRECTIVE', messages[0]['content'])
        self.assertEqual(loop.prepare_agentic_turn(messages, '/goal build a report', 3), 3)
        self.assertEqual(sum(bool(m.get('_v6_goal_context')) for m in messages), 1)
        self.assertEqual(loop.prepare_agentic_turn(messages, 'hello'), loop.MAX_AGENTIC_STEPS)
        self.assertEqual(len(messages), 1)


if __name__ == '__main__':
    unittest.main()
