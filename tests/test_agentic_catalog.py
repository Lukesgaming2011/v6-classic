import io
import json
import types
import unittest
from helpers.agentic_prompt import prepare_tool_messages
from test_agentic_reliability import api_namespace


class CatalogTests(unittest.TestCase):
    def test_compact_catalog_keeps_actual_parameters_and_full_external_contract(self):
        from helpers import prompt_builder
        registry={'sample':{'description':'Read a source','arguments':'action: read or write\npath: source path\ncontent: saved content'}}
        compact=prompt_builder.build_compact_tool_context(registry,'Return a JSON number for 2+2.')
        self.assertIn('action, path, content',compact)
        self.assertNotIn('EXAMPLES:',compact)
        self.assertNotIn('EXAMPLES:',prompt_builder.build_compact_tool_context(registry,'Count service="api" records. Return a JSON number.'))
        full=prompt_builder.build_compact_tool_context(registry,'Read notes.txt')
        self.assertIn('path: source path',full)
        self.assertIn('EXAMPLES:',prompt_builder.build_compact_tool_context(registry,'Open https://example.com'))
    def builder(self):
        return types.SimpleNamespace(build_base_system_prompt=lambda **kw:'V6 base',
            build_turn_tool_context=lambda **kw:'Available sample: '+kw['user_query'])

    def test_preserves_client_policy_memory_and_rebuilds_one_catalog(self):
        policy={'role':'system','content':'Client policy'}
        memory={'role':'system','content':'Memory','_v6_dynamic_context':True}
        messages=[policy,memory,{'role':'user','content':'Read a file'}]
        for query in ('Read a file','Read another file'):
            prepare_tool_messages(messages,self.builder(),{'sample':{}},query)
        self.assertIs(messages[0],policy)
        self.assertIn(memory,messages)
        self.assertEqual([m['content'] for m in messages if m.get('_v6_tool_context')],['Available sample: Read another file'])
        self.assertEqual(messages[-1]['role'],'user')

    def test_both_maintained_api_modes_attach_catalog_to_beta_policy(self):
        for streaming in (False,True):
            env=api_namespace(iter(['Done']),lambda *a:'OK')
            env['prompt_builder']=self.builder()
            messages=[{'role':'system','content':'You are Gemma. Use tools when needed.'},
                      {'role':'user','content':'Read notes.txt'}]
            if streaming:
                handler=types.SimpleNamespace(wfile=io.BytesIO())
                for name in ('_extract_last_user_query','_prepare_agentic_messages','_execute_agentic_step_tools'):
                    setattr(handler,name,types.MethodType(env[name],handler))
                env['_stream_agentic_turn'](handler,messages,0,100,'id',1,max_steps=2)
            else:env['run_agentic_turn'](messages,max_steps=2)
            self.assertEqual(messages[0]['content'],'You are Gemma. Use tools when needed.')
            self.assertIn('Available sample: Read notes.txt',[m['content'] for m in messages])

    def test_no_tools_do_not_add_catalog(self):
        messages=[{'role':'user','content':'Hi'}]
        self.assertFalse(prepare_tool_messages(messages,self.builder(),{},'Hi'))
        self.assertEqual(len(messages),1)

    def test_scoped_catalog_widens_before_executing_an_unlisted_call(self):
        from helpers import prompt_builder

        for streaming in (False, True):
            with self.subTest(streaming=streaming):
                calls = []
                reply = '<<TOOL:control_desktop>>\n{"action":"inspect_screen"}\n<<END_TOOL>>'
                env = api_namespace(iter([reply, reply, 'The fixture screen was inspected.']),
                                    lambda name, args: calls.append((name, args)) or 'Fixture screen')
                env.update(prompt_builder=prompt_builder, registered_tools={
                    'file_management': {'description': 'Read or write files', 'arguments': 'action: read; path: path'},
                    'control_desktop': {'description': 'Inspect the desktop', 'arguments': 'action: inspect_screen'},
                })
                messages = [{'role': 'system', 'content': 'Use a tool when needed.'},
                            {'role': 'user', 'content': 'Read the file called notes.txt.'}]
                if streaming:
                    handler = types.SimpleNamespace(wfile=io.BytesIO())
                    for name in ('_extract_last_user_query', '_prepare_agentic_messages', '_execute_agentic_step_tools'):
                        setattr(handler, name, types.MethodType(env[name], handler))
                    env['_stream_agentic_turn'](handler, messages, 0, 100, 'id', 1, max_steps=3)
                else:
                    env['run_agentic_turn'](messages, max_steps=3)
                self.assertEqual(calls, [('control_desktop', {'action': 'inspect_screen'})])
                catalogs = [m for m in messages if m.get('_v6_tool_context')]
                self.assertEqual(len(catalogs), 1)
                self.assertIn('Inspect the desktop', catalogs[0]['content'])
                self.assertNotIn('_v6_scoped_tools', catalogs[0])


if __name__=='__main__':unittest.main()
