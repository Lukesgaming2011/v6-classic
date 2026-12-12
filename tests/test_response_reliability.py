"""Behavioral regressions for final-output, arithmetic, and malformed-call recovery."""
import io
import json
from pathlib import Path
import sys
import types
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from helpers.response_contract import ResponseContract,calculate
from helpers.action_observation import ActionObservationGuard
from helpers.artifact_constraints import ArtifactConstraints
from helpers.tool_executor import find_and_execute_tool_calls
from test_agentic_reliability import api_namespace


class Reliability(unittest.TestCase):
    def run_turn(self,query,replies,stream=False,tools=True):
        events=[]
        env=api_namespace(iter(replies),lambda n,a:events.append((n,a)) or 'Visible value: 6')
        env['registered_tools']={'control_browser':{'arguments':'action: supported; target: selector; value: text'}} if tools else {}
        messages=[{'role':'user','content':query}]
        if not stream:return env['run_agentic_turn'](messages,max_steps=8),events
        handler=types.SimpleNamespace(wfile=io.BytesIO())
        for name in ('_extract_last_user_query','_prepare_agentic_messages','_execute_agentic_step_tools'):
            setattr(handler,name,types.MethodType(env[name],handler))
        env['_stream_agentic_turn'](handler,messages,0,640,'id',1,max_steps=8)
        chunks=[json.loads(line[6:]) for line in handler.wfile.getvalue().decode().splitlines() if line.startswith('data: {')]
        return ''.join(c['choices'][0].get('delta',{}).get('content','') for c in chunks),events

    def test_scalar_wrappers_normalize_in_both_api_modes(self):
        for stream in (False,True):
            for tools in (False,True):
                result,_=self.run_turn('Return only a JSON string.',['```json\n{"label":"AXIS-19"}\n```'],stream,tools)
                self.assertEqual(result,'"AXIS-19"')

    def test_wrong_type_retries_without_leaking_proposed_answer(self):
        for stream in (False,True):
            result,_=self.run_turn('Return a JSON number.',['{"a":18,"b":20}','18'],stream)
            self.assertEqual(result,'18')

    def test_plain_conversation_and_file_contracts_are_unchanged(self):
        for query in ('Save result.json as a JSON array.','Write a JSON array only to output.json.','Explain arithmetic.'):
            self.assertIsNone(ResponseContract(query).kind)
        self.assertEqual(ResponseContract('Explain this.').normalize('Normal prose.'),'Normal prose.')

    def test_boolean_is_not_a_number_and_nonfinite_is_invalid(self):
        c=ResponseContract('Return a JSON number.')
        for text in ('true','NaN','1e999','"12"'):
            self.assertTrue(c.error(c.normalize(text)))

    def test_no_ambiguous_field_or_prose_extraction(self):
        c=ResponseContract('Return a JSON string.')
        for text in ('{"a":"one","b":"two"}','The answer is "one".','0.25','{"a":"one","a":"two"}'):
            self.assertTrue(c.error(c.normalize(text)))
        guard=ActionObservationGuard()
        guard.install([{'role':'user','content':'Return a JSON string containing the literal <|channel> marker.'}])
        self.assertEqual(guard.completion_feedback('"<|channel>"'),'')

    def test_described_scalar_and_decimal_precision_are_preserved(self):
        c=ResponseContract('Return the computed total as a JSON number.')
        self.assertEqual(c.kind,'number')
        self.assertEqual(c.normalize('{"answer":0.12345678901234567890123456789}'),'0.12345678901234567890123456789')
        self.assertEqual(ResponseContract('Return a JSON object.').normalize('{"x":0.12345678901234567890123456789}'),'{"x":0.12345678901234567890123456789}')
        self.assertIsNone(ResponseContract('Compute 1 / 3 exactly. Return a JSON number.').expected_number)

    def test_constrained_retries_and_nested_envelopes(self):
        guard=ActionObservationGuard({'control_browser':{}})
        guard.install([{'role':'user','content':'Inspect the local page.'}])
        self.assertEqual(guard.generation_options(),{})
        guard.completion_feedback('<|channel>::tool_call\naction: extract_text\n<<END_TOOL>>')
        options=guard.generation_options()
        self.assertEqual(options['response_format']['schema']['properties']['tool']['enum'],['control_browser'])
        text=json.dumps({'tool':'control_browser','arguments':{'action':'fill','target':'#name','value':'Ira'}})
        calls=find_and_execute_tool_calls(text,{'control_browser':{}})
        self.assertEqual(calls,[('control_browser',{'action':'fill','target':'#name','value':'Ira'})])
        guard.select(calls)
        self.assertEqual(guard.generation_options(),{})
        guard.install([{'role':'user','content':'Return a JSON number.'}])
        guard.completion_feedback('Wrong prose.')
        self.assertEqual(guard.generation_options()['response_format']['schema'],{'type':'number'})
        direct=ActionObservationGuard({})
        direct.install([{'role':'user','content':'Return a JSON number.'}])
        direct.completion_feedback('<|channel>thought<channel|>')
        self.assertEqual(direct.generation_options()['response_format']['schema'],{'type':'number'})

    def test_calculator_tool_is_pure_and_reports_failures(self):
        from tools.calculate import execute
        self.assertEqual(json.loads(execute({'expression':'(9 * 0.15) + 0.05'}))['result'],'1.40')
        self.assertEqual(json.loads(execute({'expression':'open("anything")'}))['status'],'error')

    def test_numeric_answer_requires_and_matches_calculator_evidence(self):
        guard=ActionObservationGuard({'calculate':{}})
        guard.install([{'role':'user','content':'Compute the total for 4 items at 3 each. Return a JSON number.'}])
        self.assertIn('successful calculate',guard.completion_feedback('12'))
        self.assertEqual(guard.generation_options()['response_format']['schema']['properties']['tool']['enum'],['calculate'])
        calls=[('calculate',{'expression':'4*3'})]
        guard.select(calls)
        guard.observe(calls,[json.dumps({'status':'success','result':'12'})],None)
        self.assertIn('does not match',guard.completion_feedback('15'))
        self.assertEqual(guard.generation_options()['response_format']['schema']['enum'],[12])
        self.assertEqual(guard.completion_feedback('12'),'')
        guard.observe(calls,[json.dumps({'status':'error','message':'failed'})],None)
        self.assertIn('successful calculate',guard.completion_feedback('12'))
        optional=ActionObservationGuard({'calculate':{}})
        optional.install([{'role':'user','content':'Read the quoted count. Return a JSON number.'}])
        self.assertFalse(optional.require_calculation)
        optional.observe(calls,[json.dumps({'status':'success','result':'12'})],None)
        self.assertIn('does not match',optional.completion_feedback('15'))

    def test_decimal_arithmetic_is_checked_against_request_not_model_work(self):
        for query,answer in [('Compute 8 times 0.23 plus 4 times 1.15 exactly. Return a JSON number.','6.44'),
                             ('Calculate (18 - 3) / 5 exactly. Return a JSON number.','3')]:
            contract=ResponseContract(query)
            self.assertEqual(contract.error(answer),'')
            self.assertIn('Arithmetic verification failed',contract.error('999'))
        for stream in (False,True):
            result,_=self.run_turn('Compute 8 times 0.23 plus 4 times 1.15 exactly. Return a JSON number.',['6.14','6.44'],stream)
            self.assertEqual(result,'6.44')

    def test_calculator_rejects_execution_and_unbounded_operations(self):
        for expression in ('__import__("os").getcwd()','2**99999999','[1][0]','True','1/0','9'*400):
            with self.assertRaises((ValueError,SyntaxError,ArithmeticError)):calculate(expression)
        self.assertEqual(str(calculate('0.1 + 0.2')),'0.3')
        self.assertIsNone(ResponseContract('Calculate the cost of five blue widgets. Return a JSON number.').expected_number)

    def test_clock_arithmetic_wraps_midnight_and_declines_ambiguous_inputs(self):
        for duration,start,end in [(155,'22:47','01:22'),(20,'23:50','00:10'),(0,'08:12','08:12')]:
            c=ResponseContract(f'A {duration}-minute session starts at {start}. Return the ending 24-hour time as a JSON string.')
            self.assertEqual(c.expected_time,end)
            self.assertEqual(c.error(json.dumps(end)),'')
            self.assertIn('Clock arithmetic',c.error('"18:00"'))
        for query in ['A 20-minute session starts at 25:90. Return the ending time as a JSON string.',
                      'A 20-minute session starts at 12:30 or 13:00. Return the ending time as a JSON string.',
                      'If a 20-minute session starts at 12:30, return the ending time as a JSON string.']:
            self.assertIsNone(ResponseContract(query).expected_time)

    def test_compact_browser_schema_does_not_swallow_target(self):
        registry={'control_browser':{'arguments':'action: navigate/extract_text; target: CSS selector; value: text'}}
        calls=find_and_execute_tool_calls('<<TOOL:control_browser>>\naction: extract_text\ntarget: body\n<<END_TOOL>>',registry)
        self.assertEqual(calls,[('control_browser',{'action':'extract_text','target':'body'})])
        for text in ['true','003','50%']:
            calls=find_and_execute_tool_calls('<<TOOL:control_browser>>\naction: fill\ntarget: "#entry"\nvalue: '+text+'\n<<END_TOOL>>',registry)
            self.assertEqual(calls[0][1],{'action':'fill','target':'#entry','value':text})

    def test_missing_tool_name_is_retried_not_guessed_or_returned(self):
        malformed='<|channel>thought\n<channel|><|channel>::tool_call\naction: extract_text\ntarget: body\n<<END_TOOL>>'
        valid='<<TOOL:control_browser>>\naction: extract_text\ntarget: body\n<<END_TOOL>>'
        for stream in (False,True):
            result,events=self.run_turn('Inspect the fixture.',[malformed,valid,'Verified 6.'],stream)
            self.assertEqual(events,[('control_browser',{'action':'extract_text','target':'body'})])
            self.assertEqual(result,'Verified 6.')
        guard=ActionObservationGuard({'control_browser':{}})
        self.assertIn('no action was executed',guard.completion_feedback(malformed))
        guard.completion_feedback(malformed)
        self.assertIsNone(guard.completion_feedback(malformed))

    def test_grouped_totals_are_verified_from_new_csv_data(self):
        c=ArtifactConstraints('Read ledger.csv. Save totals.json as an object mapping each team to its total charge, units times rate. Use numeric totals.')
        csv='team,units,rate\nRed,3,0.25\nBlue,2,1.10\nRed,2,0.10\n'
        runner=lambda *a:json.dumps({'path':'ledger.csv','content':csv,'next_offset':None})
        self.assertEqual(c.validate('{"Red":0.95,"Blue":2.2}',['ledger.csv'],runner,'totals.json'),[])
        for wrong in ('{"Red":1,"Blue":2.2}','{"Red":0.95}','{"Red":0.95,"Blue":2.2,"Other":1}'):
            self.assertIn('Grouped arithmetic',c.validate(wrong,['ledger.csv'],runner,'totals.json')[0])
        self.assertEqual(c.validate('{"version":1}',['ledger.csv'],runner,'metadata.json'),[])
        self.assertTrue(c.validate('{"Red":0.95}',[],runner,'totals.json'))


if __name__=='__main__':unittest.main()
