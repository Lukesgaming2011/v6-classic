import json
import unittest
from helpers.bounded_reasoning import run
from tools.reasoning_check import execute
from helpers.action_observation import ActionObservationGuard
from helpers.tool_executor import find_and_execute_tool_calls


class ReasoningTests(unittest.TestCase):
    def test_filter_index_and_logic(self):
        self.assertEqual(run({'variables':{'xs':[5,-8,6,9], 'skip':[1,3]},
            'expression':'sum([p[1] for p in enumerate(xs) if p[0] not in skip])'})['result'],11)
        self.assertIs(run({'expression':'(True and not False) != (False or True)'})['result'],False)
        self.assertEqual(run({'expression':' sum([i+x for i,x in enumerate([2,3])]) '})['result'],6)
        self.assertEqual(run({'expression':'sum(range(4))'})['result'],6)
        self.assertEqual(run({'expression':'"-".join(["a","b"])'})['result'],'a-b')

    def test_strings_and_mapping(self):
        self.assertEqual(run({'variables':{'m':{'ab':'R','cd':'T'}},
            'expression':'join("", [m[x] for x in split("cd-ab-cd", "-")])'})['result'],'TRT')
        self.assertEqual(run({'expression':'reverse("abc")[1:]'})['result'],'ba')

    def test_trace_and_stop(self):
        result=run({'state':{'n':0,'value':2},'steps':[
            '{"n":state["n"]+1,"value":state["value"]*3}']*5,'stop_when':'state["n"] == 2'})
        self.assertEqual(result['result'],{'n':2,'value':18})
        self.assertEqual(len(result['trace']),3)
        folded=run({'state':[], 'items':[3,7,2], 'update':'state+[item*2]', 'stop_when':'step == 1'})
        self.assertEqual(folded,{'result':[6,14],'trace':[[],[6],[6,14]]})
        self.assertEqual(run({'variables':{'m':{'R':'ab','T':'cd'}},'expression':'invert(m)["cd"]'})['result'],'T')

    def test_reject_host_access_and_expansion(self):
        for expression in ['__import__("os")','(1).__class__','open("x")','2**999999',
                           '"a"*99999999','[x for x in [1] for y in [2]]','"Describe a plan"',
                           'range(1000000000)','"x".__getattribute__("upper")']:
            self.assertEqual(json.loads(execute({'expression':expression}))['status'],'error',expression)
        self.assertEqual(json.loads(execute({'steps':['state']*41,'state':0}))['status'],'error')

    def test_numeric_evidence_and_temporary_rules(self):
        guard=ActionObservationGuard({'calculate':{},'reasoning_check':{}})
        messages=[{'role':'user','content':'Compute total of 2 and 4. Return a JSON number.'}]
        guard.install(messages)
        guard.observe([('reasoning_check',{})],[execute({'expression':'2+4'})],None)
        self.assertEqual(guard.completion_feedback('6'),'')
        self.assertIn('temporary inputs',messages[0]['content'])
        self.assertTrue(guard.completion_feedback('7'))

    def test_structured_tool_arguments(self):
        args={'state':[1,2], 'steps':['state+[3]'], 'variables':{'flag':False}}
        registry={'reasoning_check':{'arguments':'expression: expression'}}
        calls=find_and_execute_tool_calls('<<TOOL:reasoning_check>>\n'+json.dumps(args)+'\n<<END_TOOL>>',registry)
        self.assertEqual(calls,[('reasoning_check',args)])

    def test_resource_bounds(self):
        self.assertEqual(json.loads(execute({'variables':{'xs':list(range(200))},
            'expression':'[sum([y for y in xs]) for x in xs]'}))['status'],'error')
        self.assertEqual(json.loads(execute({'expression':'"x"*4001'}))['status'],'error')

    def test_maintained_api_uses_actual_reasoning_result(self):
        from test_agentic_reliability import api_namespace
        observed=[]
        def runner(name,args):
            value=execute(args);observed.append(json.loads(value));return value
        env=api_namespace(iter([
            '<<TOOL:reasoning_check>>\n{"expression":"sum([x for x in [2,8,3] if x > 4])"}\n<<END_TOOL>>',
            '8']),runner)
        env['registered_tools']={'calculate':{},'reasoning_check':{}}
        reply=env['run_agentic_turn']([{'role':'user','content':'Compute the sum of values above 4 in [2,8,3]. Return a JSON number.'}],max_steps=4)
        self.assertEqual(reply,'8')
        self.assertEqual(observed,[{'status':'success','result':8}])


if __name__=='__main__':unittest.main()
