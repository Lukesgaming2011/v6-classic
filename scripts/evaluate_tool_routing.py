"""Measure full versus scoped catalogs through both maintained API agent loops."""
import argparse
import ast
import io
import json
from pathlib import Path
import re
import socket
import statistics
import sys
import threading
import time
from types import MethodType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from helpers import agentic_loop, prompt_builder, tool_executor
from helpers.mtp_backend import MtpBackend
from scripts.benchmark_memory import build_plan, listening

SCHEMAS = {
    'file_management': ('Read a file', 'action: read\npath: exact filename'),
    'file_search': ('Find which files contain text', 'query: search text'),
    'network_transfer': ('Transfer a file', 'source: file path\ndestination: folder path'),
    'control_desktop': ('Inspect a monitor or desktop window', 'action: inspect_screen\ntarget: monitor name'),
    'control_browser': ('Inspect the current browser page', 'action: inspect'),
    'media_menu': ('Read the media player or download status', 'action: status or download_status\njob_id: download ID'),
    'play_music': ('Play a requested song', 'query: song title'),
    'control_supersonic': ('Control Supersonic playback', 'action: pause or resume'),
    'get_lyrics': ('Look up song lyrics', 'title: exact song title'),
    'get_weather': ('Look up the weather forecast', 'location: place name'),
    'web_search': ('Search public web pages', 'query: search terms'),
    'control_lights': ('Control a room light', 'target: room name\naction: on or off'),
    'manage_memory': ('Search saved preferences', 'query: memory search terms'),
    'calculate': ('Calculate arithmetic', 'expression: arithmetic expression'),
}
CASES = (
    ('file', 'Read the file notes.txt and return its reference code.', 'file_management', {'action': 'read', 'path': 'notes.txt'}, 'PEBBLE-31'),
    ('file', 'Read the status field in invoice.json and report its value.', 'file_management', {'action': 'read', 'path': 'invoice.json'}, 'ULTRAMARINE'),
    ('file', 'Read the contents of the file roster.md. Who is listed as the coordinator?', 'file_management', {'action': 'read', 'path': 'roster.md'}, 'MARLOWE'),
    ('media', 'Check the current media playback status. What track is playing?', 'media_menu', {'action': 'status'}, 'CITRUS PARADE'),
    ('media', 'Check the download status for job_id v6-lantern.', 'media_menu', {'action': 'download_status', 'job_id': 'v6-lantern'}, 'CANCELLED'),
    ('desktop', 'Inspect screen monitor 2 and tell me the visible label.', 'control_desktop', {'action': 'inspect_screen', 'target': 'monitor 2'}, 'NORTH GALLERY'),
    ('desktop', 'Inspect screen monitor 1 and tell me its visible label.', 'control_desktop', {'action': 'inspect_screen', 'target': 'monitor 1'}, 'SOUTH LIBRARY'),
)


def api_runtime(model, runner, scoped):
    registry = {name: dict(description=description, arguments=arguments)
                for name, (description, arguments) in SCHEMAS.items()}
    builder = prompt_builder if scoped else SimpleNamespace(
        build_base_system_prompt=prompt_builder.build_base_system_prompt,
        build_turn_tool_context=prompt_builder.build_turn_tool_context)
    path = ROOT / 'scripts/api_server.py'
    names = {'run_agentic_turn', '_extract_last_user_query', '_prepare_agentic_messages',
             '_execute_agentic_step_tools', '_stream_agentic_turn'}
    nodes = [node for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig')))
             if isinstance(node, ast.FunctionDef) and node.name in names]
    env = dict(json=json, time=time, _llm=model, _llm_lock=threading.Lock(), MODEL_ID='routing-eval',
               STOP_TOKENS=['<turn|>', '<|turn>', '<end_of_turn>', '<eos>'],
               tool_executor=tool_executor, agentic_loop=agentic_loop, prompt_builder=builder,
               memory_helpers=None, _memory_ok=False, intent_router=None,
               registered_tools=registry, execute_tool_call=runner)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), env)
    return env


def run_case(model, case, scoped, stream):
    domain, prompt, tool, arguments, answer = case
    calls = []

    def fixture(name, args):
        match = name == tool and all(str(args.get(key, '')).casefold() == value.casefold()
                                     for key, value in arguments.items())
        calls.append(dict(tool=name, arguments=args, correct_target=match))
        if match:
            return json.dumps({'status': 'success', 'observed': answer})
        return '{"status":"error","message":"This tool or target does not match the fixture."}'

    api = api_runtime(model, fixture, scoped)
    messages = [{'role': 'system', 'content': 'You are V6. Use the available tool to observe the requested fact. '
                 'Use <<TOOL:name>> followed by JSON arguments and <<END_TOOL>>. Report the actual observation briefly.'},
                {'role': 'user', 'content': prompt}]
    start = time.perf_counter()
    if stream:
        handler = SimpleNamespace(wfile=io.BytesIO())
        for name in ('_extract_last_user_query', '_prepare_agentic_messages', '_execute_agentic_step_tools'):
            setattr(handler, name, MethodType(api[name], handler))
        api['_stream_agentic_turn'](handler, messages, 0, 144, 'routing-eval', 0, max_steps=4)
        events = [json.loads(line[6:]) for line in handler.wfile.getvalue().decode().splitlines()
                  if line.startswith('data: {')]
        reply = ''.join(choice.get('delta', {}).get('content') or ''
                        for event in events for choice in event.get('choices', []))
    else:
        reply = api['run_agentic_turn'](messages, temperature=0, max_tokens=144, max_steps=4, sampling={'seed': 42})
    return dict(domain=domain, prompt=prompt, streaming=stream, scoped=scoped, calls=calls,
                first_target_correct=bool(calls and calls[0]['correct_target']),
                passed=bool(any(call['correct_target'] for call in calls) and re.search(re.escape(answer), reply, re.I)),
                reply=reply, seconds=time.perf_counter()-start)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'logs/tool-routing-workload.json')
    args = parser.parse_args()
    import psutil
    config = json.loads((ROOT / 'config.json').read_text(encoding='utf-8-sig'))
    if listening(config['mtp_backend'].get('port', 18087)) or any(
            (p.info['name'] or '').casefold() in ('llama-server.exe', 'llama-server')
            for p in psutil.process_iter(['name'])):
        raise RuntimeError('An existing V6 model server is active.')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    _, server = build_plan(config, port)[1]

    def unavailable():
        raise RuntimeError('Dedicated MTP backend unavailable.')

    model = MtpBackend(ROOT, server.settings, server.model_path, server.clip_path,
                       server.hardware, unavailable, server=server)
    rows = []
    try:
        for index, case in enumerate(CASES):
            for stream in (False, True):
                for scoped in ((False, True) if index % 2 == 0 else (True, False)):
                    result = run_case(model, case, scoped, stream)
                    rows.append(result)
                    print(result['domain'], stream, scoped, result['passed'], flush=True)
    finally:
        model.close()
    summary = []
    for stream in (False, True):
        for scoped in (False, True):
            group = [row for row in rows if row['streaming'] == stream and row['scoped'] == scoped]
            summary.append(dict(streaming=stream, scoped=scoped, cases=len(group),
                                correct_first_target=sum(row['first_target_correct'] for row in group),
                                passed=sum(row['passed'] for row in group),
                                median_seconds=statistics.median(row['seconds'] for row in group)))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'summary': summary, 'cases': rows}, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == '__main__':
    main()
