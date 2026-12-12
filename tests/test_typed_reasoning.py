import io
import json
import types
import unittest
from helpers.typed_reasoning import run
from tools.reasoning_check import execute
from test_agentic_reliability import api_namespace


class TypedTests(unittest.TestCase):
    def test_named_stack_program_tracks_each_state_and_does_not_mutate_inputs(self):
        args={'action':'sequence','state':[3,8],
            'operations':{'copy':{'op':'duplicate'},'plus':{'op':'increment','amount':4},
                          'flip':{'op':'swap'},'sum':{'op':'add_top'}},
            'program':['copy','plus','flip','sum']}
        result=run(args)
        self.assertEqual(result,{'result':[3,20],'trace':[[3,8],[3,8,8],[3,8,12],[3,12,8],[3,20]]})
        self.assertEqual(args['state'],[3,8])

    def test_simultaneous_substitution_rotation_and_reverse(self):
        self.assertEqual(run({'action':'sequence','state':'ABCA','steps':[
            {'op':'substitute','mapping':{'A':'B','B':'C','C':'A'}},
            {'op':'rotate_left','count':2},{'op':'reverse'}]})['trace'],['ABCA','BCAB','ABBC','CBBA'])

    def test_decode_preserves_token_boundaries(self):
        args={'action':'sequence','state':'x/xx/x','steps':[{'op':'decode','separator':'/',
              'mapping':{'M':'x','N':'xx'}}]}
        self.assertEqual(run(args)['result'],'MNM')
        args['steps'][0]['mapping']['N']='x'
        self.assertEqual(json.loads(execute(args))['status'],'error')

    def machine(self,events,**extra):
        return dict(action='transition',state='waiting',events=events,
            transitions={'waiting':{'retry':'waiting','accept':'finished','deny':'blocked'}},
            terminal=['finished','blocked'],max_steps=3,on_limit='expired',**extra)

    def test_terminal_event_wins_at_limit_and_ignores_later_unknown_events(self):
        result=run(self.machine(['retry','retry','accept','unknown']))
        self.assertEqual(result['result'],{'state':'finished','steps':3})
        self.assertEqual(result['trace'],['waiting','waiting','waiting','finished'])

    def test_limit_and_initial_terminal(self):
        self.assertEqual(run(self.machine(['retry']*5))['result'],{'state':'expired','steps':3})
        args=self.machine(['unknown']);args['state']='blocked'
        self.assertEqual(run(args)['result'],{'state':'blocked','steps':0})

    def test_rejects_unknown_symbols_fields_types_and_oversized_work(self):
        for args in [
            {'action':'sequence','state':[1],'steps':[{'op':'swap'}]},
            {'action':'sequence','state':[True],'steps':[{'op':'increment','amount':1}]},
            {'action':'sequence','state':[],'steps':[{'op':'push'}]},
            {'action':'sequence','state':[],'operations':{},'program':['missing']},
            {'action':'sequence','state':[],'steps':[{'op':'open','path':'x'}]},
            {'action':'sequence','state':[],'steps':[{'op':'reverse','code':'bad'}]},
            {'action':'sequence','state':[],'steps':[{'op':'reverse'}]*41},
            self.machine(['unknown']),
        ]:
            with self.subTest(args=args):self.assertEqual(json.loads(execute(args))['status'],'error')

    def test_api_requires_final_sequence_answer_to_match_observation(self):
        call='<<TOOL:reasoning_check>>\n'+json.dumps({'action':'sequence','state':'abcd',
              'steps':[{'op':'rotate_left'},{'op':'reverse'}]})+'\n<<END_TOOL>>'
        for streaming in (False,True):
            env=api_namespace(iter([call,'"invented"','"adcb"']),lambda n,a:execute(a))
            env['registered_tools']={'reasoning_check':{}}
            messages=[{'role':'user','content':'Rotate abcd left, then reverse. Return a JSON string.'}]
            if not streaming:reply=env['run_agentic_turn'](messages,max_steps=4)
            else:
                handler=types.SimpleNamespace(wfile=io.BytesIO())
                for name in ('_extract_last_user_query','_prepare_agentic_messages','_execute_agentic_step_tools'):
                    setattr(handler,name,types.MethodType(env[name],handler))
                env['_stream_agentic_turn'](handler,messages,0,256,'id',1,max_steps=4)
                chunks=[json.loads(l[6:]) for l in handler.wfile.getvalue().decode().splitlines() if l.startswith('data: {')]
                reply=''.join(c['choices'][0].get('delta',{}).get('content','') for c in chunks)
            self.assertEqual(reply,'"adcb"')


if __name__=='__main__':unittest.main()
