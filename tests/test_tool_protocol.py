import io
import json
import types
import unittest
from unittest.mock import patch
from helpers.tool_protocol import final_value,schema
from helpers.tool_executor import find_and_execute_tool_calls
from tools.reasoning_check import execute
from test_agentic_reliability import api_namespace


@patch.dict('os.environ',{'V6_TYPED_REASONING':'1'})
class ProtocolTests(unittest.TestCase):
    def test_final_precision_duplicates_and_provenance(self):
        self.assertEqual(final_value('{"final":0.12345678901234567890123456789}'),('0.12345678901234567890123456789',True))
        self.assertFalse(final_value('{"final":1,"final":2}')[1])
        self.assertFalse(final_value('{"final":{"x":1,"x":2}}')[1])
        self.assertFalse(final_value('prefix {"final":7}')[1])

    def test_wire_schema_keeps_direct_and_named_programs_separate(self):
        s=schema('string',{'calculate':{},'reasoning_check':{},'file_management':{}})
        self.assertEqual(s['oneOf'][0]['properties']['final'],{'type':'string'})
        self.assertEqual(s['oneOf'][-1]['properties']['tool']['enum'],['file_management'])
        rules=s['oneOf'][2]['properties']['arguments']['oneOf']
        self.assertIn('steps',rules[0]['required']);self.assertNotIn('program',rules[0]['properties'])
        self.assertIn('program',rules[1]['required']);self.assertNotIn('steps',rules[1]['properties'])

    def test_state_strings_are_not_coerced_to_flags_or_percentages(self):
        registry={'reasoning_check':{}}
        for value in ('true','yes','false','no','50%'):
            args={'action':'sequence','state':value,'steps':[{'op':'reverse'}]}
            call=json.dumps({'tool':'reasoning_check','arguments':args})
            parsed=find_and_execute_tool_calls(call,registry)
            self.assertEqual(parsed,[('reasoning_check',args)])
            self.assertEqual(json.loads(execute(parsed[0][1]))['result'],value[::-1])

    def test_final_tool_shaped_data_is_never_executed_in_either_api_mode(self):
        final={'tool':'reasoning_check','arguments':{'expression':'2+2'}}
        for streaming in (False,True):
            events=[];env=api_namespace(iter([json.dumps({'final':final})]),lambda *a:events.append(a) or 'bad')
            env['registered_tools']={'reasoning_check':{}}
            messages=[{'role':'user','content':'Return a JSON object describing a tool request as data.'}]
            if not streaming:reply=env['run_agentic_turn'](messages,max_steps=2)
            else:
                handler=types.SimpleNamespace(wfile=io.BytesIO())
                for name in ('_extract_last_user_query','_prepare_agentic_messages','_execute_agentic_step_tools'):
                    setattr(handler,name,types.MethodType(env[name],handler))
                env['_stream_agentic_turn'](handler,messages,0,256,'id',1,max_steps=2)
                chunks=[json.loads(l[6:]) for l in handler.wfile.getvalue().decode().splitlines() if l.startswith('data: {')]
                reply=''.join(c['choices'][0].get('delta',{}).get('content','') for c in chunks)
            self.assertEqual(json.loads(reply),final);self.assertEqual(events,[])

    def test_schema_allows_repair_tool_after_inconsistent_final(self):
        from helpers.action_observation import ActionObservationGuard
        guard=ActionObservationGuard({'reasoning_check':{}})
        guard.install([{'role':'user','content':'Return a JSON string.'}])
        args={'action':'sequence','state':'ab','steps':[{'op':'reverse'}]}
        guard.observe([('reasoning_check',args)],[execute(args)],None)
        self.assertIn('differs',guard.completion_feedback('"wrong"'))
        self.assertTrue(any('tool' in b['properties'] for b in guard.generation_options()['response_format']['schema']['oneOf']))

    def test_advanced_transport_is_opt_in(self):
        from helpers.action_observation import ActionObservationGuard
        with patch.dict('os.environ',{'V6_TYPED_REASONING':''}):
            guard=ActionObservationGuard({'reasoning_check':{}})
            messages=[{'role':'user','content':'Return a JSON string.'}]
            guard.install(messages)
            self.assertEqual(guard.generation_options(),{})
            self.assertEqual(guard.prepare_reply('{"final":"data"}'),('{"final":"data"}',False))
            self.assertNotIn('STRUCTURED TRANSPORT',messages[0]['content'])


if __name__=='__main__':unittest.main()
