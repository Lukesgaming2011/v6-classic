"""Regression checks without loading models, tools, or background repair daemons."""
import ast
import concurrent.futures
import http.client
import importlib.util
import json
import pathlib
import threading
import time
import sys
import unittest
import os
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from typing import Dict, Tuple, Optional

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers.api_security import authorized

def load_pure_module(relative):
    spec = importlib.util.spec_from_file_location('regression_module', ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class WorkflowRegressions(unittest.TestCase):
    def test_aliases_preserve_input_and_resolve_actions(self):
        executor = load_pure_module('helpers/tool_executor.py')
        original = {'target': 'Bedroom'}
        self.assertEqual(executor.resolve_tool_alias('turn_on_lights', original),
                         ('control_lights', {'target': 'Bedroom', 'value': 'Bedroom',
                                             'action': 'power', 'state': 'on'}))
        self.assertEqual(original, {'target': 'Bedroom'})
        self.assertEqual(executor.resolve_tool_alias('turn_off_lights', {})[1]['state'], 'off')
        self.assertEqual(executor.resolve_tool_alias('movie_mode', {})[1]['value'], 'movie')
        self.assertEqual(executor.resolve_tool_alias('weather', {'action': 'custom'})[1]['action'], 'custom')
        self.assertEqual(executor.resolve_tool_alias('unknown', {}), ('unknown', {}))
        self.assertEqual(executor.resolve_tool_alias('weather', {}, {'weather': {}}), ('weather', {}))

    def test_timeout_returns_and_blocks_overlapping_retry(self):
        sandbox = load_pure_module('helpers/tool_sandbox.py')
        release, finished = threading.Event(), threading.Event()
        def slow(args):
            release.wait(3)
            finished.set()
            return 'done'
        try:
            start = time.monotonic()
            result = json.loads(sandbox.execute_sandboxed('slow', slow, {}, 0.02))
            self.assertLess(time.monotonic() - start, 0.5)
            self.assertEqual(result['error_type'], 'TimeoutError')
            self.assertTrue(result['execution_may_continue'])
            busy = json.loads(sandbox.execute_sandboxed('slow', slow, {}, 0.02))
            self.assertEqual(busy['error_type'], 'ToolBusyError')
        finally:
            release.set()
            self.assertTrue(finished.wait(1))
        deadline = time.monotonic() + 1
        while 'slow' in sandbox._ACTIVE_TOOLS and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertEqual(sandbox.execute_sandboxed('slow', lambda args: 'ready', {}, 1), 'ready')

    def test_success_exception_and_unlimited_tools(self):
        sandbox = load_pure_module('helpers/tool_sandbox.py')
        self.assertEqual(sandbox.execute_sandboxed('transcode_movie', lambda args: 'done', {}), 'done')
        def fail(args):
            raise ValueError('test failure')
        result = json.loads(sandbox.execute_sandboxed('failure', fail, {}, 1))
        self.assertEqual(result['error_type'], 'ValueError')
        self.assertNotIn('failure', sandbox._ACTIVE_TOOLS)

    def test_api_reads_root_configuration(self):
        tree = ast.parse((ROOT / 'scripts/api_server.py').read_text(encoding='utf-8-sig'))
        assignment = next(n for n in ast.walk(tree) if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == 'cfg_file' for t in n.targets))
        import os
        path = eval(compile(ast.Expression(assignment.value), '<config path>', 'eval'),
                    {'os': os, 'parent_dir': str(ROOT), 'script_dir': str(ROOT / 'scripts')})
        self.assertEqual(pathlib.Path(path), ROOT / 'config.json')

    def test_http_streaming_and_nonstreaming_each_respond_once(self):
        tree = ast.parse((ROOT / 'scripts/api_server.py').read_text(encoding='utf-8-sig'))
        classes = [n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name in ('ThreadedHTTPServer', 'OpenAIHandler')]
        calls = []
        class FakeModel:
            def n_ctx(self): return 16384
            def count_chat_tokens(self, messages): return 32 + sum(len(str(m.get("content", ""))) for m in messages)
            def create_chat_completion(self, **kwargs):
                calls.append('stream')
                return iter([{'choices': [{'delta': {'content': 'stream answer'}}]}])
        def agentic(messages, **kwargs):
            calls.append('agentic')
            return 'normal answer'
        namespace = dict(MODEL_ID='fixture-model', HTTPServer=HTTPServer, BaseHTTPRequestHandler=BaseHTTPRequestHandler,
                         ThreadingMixIn=ThreadingMixIn, json=json, time=time,
                         get_local_ip=lambda: '127.0.0.1', _ensure_ready=lambda: None,
                         _memory_ok=False, _llm=FakeModel(), _llm_lock=threading.Lock(),
                         STOP_TOKENS=[], run_agentic_turn=agentic, os=os, authorized=authorized)
        exec(compile(ast.Module(body=classes, type_ignores=[]), '<HTTP handler>', 'exec'), namespace)
        server = namespace['ThreadedHTTPServer'](('127.0.0.1', 0), namespace['OpenAIHandler'])
        server.api_token = 'x' * 32
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for streaming in (False, True):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=2)
                try:
                    connection.request('POST', '/v1/chat/completions',
                                       json.dumps({'stream': streaming, 'messages': [{'role': 'user', 'content': 'hi'}]}),
                                       {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + server.api_token})
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    if streaming:
                        lines = []
                        while True:
                            line = response.readline().decode()
                            self.assertTrue(line, 'Stream ended before DONE')
                            lines.append(line)
                            if line.strip() == 'data: [DONE]':
                                break
                        received = ''.join(lines)
                        self.assertEqual(received.count('data: [DONE]'), 1)
                        self.assertIn('stream answer', received)
                        self.assertNotIn('HTTP/1.', received)
                    else:
                        self.assertEqual(json.loads(response.read())['choices'][0]['message']['content'], 'normal answer')
                finally:
                    connection.close()
            self.assertEqual(calls, ['agentic', 'stream'])
            for streaming in (False, True):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=2)
                try:
                    connection.request('POST', '/v1/chat/completions',
                        json.dumps({'stream': streaming, 'messages': [{'role': 'user', 'content': 'x'*18000}]}),
                        {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + server.api_token})
                    response = connection.getresponse()
                    self.assertEqual(response.status, 400)
                    self.assertEqual(json.loads(response.read())['error']['type'], 'context_length_exceeded')
                finally:
                    connection.close()
            self.assertEqual(calls, ['agentic', 'stream'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

    def test_http_streaming_executes_multistep_tool_calls_without_leaking_tags(self):
        tree = ast.parse((ROOT / 'scripts/api_server.py').read_text(encoding='utf-8-sig'))
        classes = [n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name in ('ThreadedHTTPServer', 'OpenAIHandler')]
        executor = load_pure_module('helpers/tool_executor.py')
        executed_tools = []
        step_streams = [
            [
                "<|thought>\nChecking Seattle weather first...\n<channel|>",
                "<<TOOL:get_",
                "weather>>\ncity: Seattle\n",
                "<<END_TOOL>>",
            ],
            [
                "<<TOOL:control_lights>>\n",
                "action: power\nstate: on\n",
                "<<END_TOOL>>",
            ],
            [
                "It is 62F in Seattle, ",
                "and I turned your lights on!",
            ],
        ]

        class MultiStepStreamModel:
            def __init__(self):
                self.step = 0
                self.seen_messages = []

            def n_ctx(self):
                return 16384

            def count_chat_tokens(self, messages):
                return 32 + sum(len(str(m.get("content", ""))) for m in messages)

            def create_chat_completion(self, **kwargs):
                self.seen_messages.append([dict(m) for m in kwargs.get("messages", [])])
                chunks = step_streams[self.step]
                self.step += 1
                return iter([{"choices": [{"delta": {"content": c}}]} for c in chunks])

        def fake_execute_tool(name, args):
            executed_tools.append((name, dict(args)))
            if name == "get_weather":
                return "Seattle: 62F, Sunny"
            if name == "control_lights":
                return "Lights turned ON"
            return "OK"

        fake_registered_tools = {
            "get_weather": {"description": "Get weather", "arguments": "city: City name"},
            "control_lights": {"description": "Control lights", "arguments": "action: power\nstate: on|off"},
        }
        model = MultiStepStreamModel()
        namespace = dict(MODEL_ID='fixture-model', 
            HTTPServer=HTTPServer, BaseHTTPRequestHandler=BaseHTTPRequestHandler,
            ThreadingMixIn=ThreadingMixIn, json=json, time=time,
            get_local_ip=lambda: '127.0.0.1', _ensure_ready=lambda: None,
            _memory_ok=False, _llm=model, _llm_lock=threading.Lock(),
            STOP_TOKENS=["<turn|>", "<|turn>", "<end_of_turn>", "<eos>"],
            tool_executor=executor, registered_tools=fake_registered_tools,
            execute_tool_call=fake_execute_tool, os=os, authorized=authorized,
        )
        exec(compile(ast.Module(body=classes, type_ignores=[]), '<HTTP multistep stream>', 'exec'), namespace)
        server = namespace['ThreadedHTTPServer'](('127.0.0.1', 0), namespace['OpenAIHandler'])
        server.api_token = 'x' * 32
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=4)
            try:
                connection.request(
                    'POST', '/v1/chat/completions',
                    json.dumps({
                        'stream': True,
                        'messages': [{'role': 'user', 'content': 'Check the weather in Seattle and turn on my lights'}],
                    }),
                    {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + server.api_token},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                streamed_deltas = []
                finish_reasons = []
                done_count = 0
                while True:
                    line = response.readline().decode()
                    self.assertTrue(line, 'Stream ended before DONE')
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if stripped == 'data: [DONE]':
                        done_count += 1
                        break
                    if stripped.startswith('data: '):
                        payload = json.loads(stripped[6:])
                        choice = payload['choices'][0]
                        if choice.get('delta', {}).get('content'):
                            streamed_deltas.append(choice['delta']['content'])
                        if choice.get('finish_reason'):
                            finish_reasons.append(choice['finish_reason'])

                full_streamed_text = ''.join(streamed_deltas)
                self.assertEqual(done_count, 1)
                self.assertEqual(finish_reasons, ['stop'])
                self.assertEqual(full_streamed_text, 'It is 62F in Seattle, and I turned your lights on!')
                self.assertNotIn('<<TOOL:', full_streamed_text)
                self.assertNotIn('<|thought>', full_streamed_text)
                self.assertEqual(executed_tools, [
                    ('get_weather', {'city': 'Seattle'}),
                    ('control_lights', {'action': 'power', 'state': 'on'}),
                ])
                self.assertEqual(model.step, 3)
            finally:
                connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

    def test_http_streaming_suppresses_embedded_json_tool_call_and_streams_final_answer(self):
        tree = ast.parse((ROOT / 'scripts/api_server.py').read_text(encoding='utf-8-sig'))
        classes = [n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name in ('ThreadedHTTPServer', 'OpenAIHandler')]
        executor = load_pure_module('helpers/tool_executor.py')
        executed_tools = []
        step_streams = [
            ['{"tool": "get_weather", ', '"city": "Tokyo"}'],
            ['Tokyo is currently 70F and clear.'],
        ]

        class JsonToolStreamModel:
            def __init__(self):
                self.step = 0

            def n_ctx(self):
                return 16384

            def count_chat_tokens(self, messages):
                return 32 + sum(len(str(m.get("content", ""))) for m in messages)

            def create_chat_completion(self, **kwargs):
                chunks = step_streams[self.step]
                self.step += 1
                return iter([{"choices": [{"delta": {"content": c}}]} for c in chunks])

        def fake_execute_tool(name, args):
            executed_tools.append((name, dict(args)))
            return "Tokyo: 70F, Clear"

        fake_registered_tools = {
            "get_weather": {"description": "Get weather", "arguments": "city: City name"},
        }
        model = JsonToolStreamModel()
        namespace = dict(MODEL_ID='fixture-model', 
            HTTPServer=HTTPServer, BaseHTTPRequestHandler=BaseHTTPRequestHandler,
            ThreadingMixIn=ThreadingMixIn, json=json, time=time,
            get_local_ip=lambda: '127.0.0.1', _ensure_ready=lambda: None,
            _memory_ok=False, _llm=model, _llm_lock=threading.Lock(),
            STOP_TOKENS=["<turn|>", "<|turn>", "<end_of_turn>", "<eos>"],
            tool_executor=executor, registered_tools=fake_registered_tools,
            execute_tool_call=fake_execute_tool, os=os, authorized=authorized,
        )
        exec(compile(ast.Module(body=classes, type_ignores=[]), '<HTTP json stream>', 'exec'), namespace)
        server = namespace['ThreadedHTTPServer'](('127.0.0.1', 0), namespace['OpenAIHandler'])
        server.api_token = 'x' * 32
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=4)
            try:
                connection.request(
                    'POST', '/v1/chat/completions',
                    json.dumps({
                        'stream': True,
                        'messages': [{'role': 'user', 'content': 'Weather in Tokyo?'}],
                    }),
                    {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + server.api_token},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                streamed_deltas = []
                while True:
                    line = response.readline().decode()
                    self.assertTrue(line, 'Stream ended before DONE')
                    stripped = line.strip()
                    if stripped == 'data: [DONE]':
                        break
                    if stripped.startswith('data: '):
                        payload = json.loads(stripped[6:])
                        delta_text = payload['choices'][0].get('delta', {}).get('content', '')
                        if delta_text:
                            streamed_deltas.append(delta_text)
                self.assertEqual(''.join(streamed_deltas), 'Tokyo is currently 70F and clear.')
                self.assertEqual(executed_tools, [('get_weather', {'city': 'Tokyo'})])
            finally:
                connection.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)

if __name__ == '__main__':
    unittest.main()

