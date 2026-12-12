"""Native adapter for the same persistent WASM tool registry used by idle learning."""
import asyncio
import json
name='sandbox_tools'
description='Create, test, inspect, list and call reusable JavaScript tools in the learning WebAssembly sandbox. Use this for self-made pure computation tools; native tools handle image/file/media actions. Tools persist across restarts and can be called only after real test cases pass. No Python or shell execution.'
arguments='action: create, test, inspect, list, call. name: unique snake_case tool name. For create: code defining function execute(args), description, arguments (input description), tests (at least three distinct {arguments:{...},expected:JSON} cases). For call: arguments JSON object. Failed revisions leave the active tested revision unchanged.'

def execute(args):
    from helpers.learning_sandbox import LearningSandbox
    from helpers.agent_settings import data_root
    from helpers.task_runtime import checkpoint
    async def run():
        sandbox=LearningSandbox(data_root()/'idle-learning/sandbox')
        job=asyncio.create_task(sandbox.tools.execute(args.get('action','list'),args))
        try:
            while not job.done():checkpoint();await asyncio.wait({job},timeout=.2)
            return await job
        finally:
            if not job.done():
                job.cancel()
                try:await job
                except asyncio.CancelledError:pass
    try:return json.dumps(asyncio.run(run()),ensure_ascii=True)
    except Exception as exc:return json.dumps(dict(status='error',error=str(exc)[:600]))
