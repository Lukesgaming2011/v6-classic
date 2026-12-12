import ast,importlib.util,pathlib,sys,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location('completion_tool_executor',ROOT/'helpers/tool_executor.py');T=importlib.util.module_from_spec(spec);spec.loader.exec_module(T)
REG={'control_lights':{'arguments':'action: power|brightness\ntarget: Room\nstate: on|off\nvalue: Percent'}}
class Completion(unittest.TestCase):
 def parse(self,text,query=None):return T.find_and_execute_tool_calls(text,REG,user_query=query)
 def test_completion_prose_never_dispatches(self):
  for text in ['All set, the lights are off.','Done! The lights are now off.','Lights are back on at 100%!','All set, the lights are back on!','Lights are back on!','I muted the volume.','I unmuted the volume.','I can make them brighter.']:
   with self.subTest(text=text):self.assertEqual(self.parse(text),[])
 def test_original_explicit_command_first_step_preserved(self):
  self.assertEqual(self.parse('All set.', 'can u turn off the lights'),[('control_lights',{'action':'power','state':'off','target':'all'})])
 def test_off_transcript_dispatches_once(self):
  replies=['<<TOOL:control_lights>>\naction: power\ntarget: all\nstate: off\n<<END_TOOL>>','All set, the lights are off.']
  calls=[c for i,r in enumerate(replies) for c in self.parse(r,'can u turn off the lights' if i==0 else None)]
  self.assertEqual(len(calls),1);self.assertEqual(calls[0][1]['state'],'off')
 def test_on_at_full_brightness_transcript_dispatches_once(self):
  replies=['<<TOOL:control_lights>>\naction: brightness\ntarget: all\nvalue: 100\n<<END_TOOL>>','Lights are back on at 100%!']
  calls=[c for i,r in enumerate(replies) for c in self.parse(r,'turn them back on plz 100%' if i==0 else None)]
  self.assertEqual(len(calls),1);self.assertEqual(calls[0][1]['action'],'brightness')
 def test_explicit_followup_tool_is_still_parsed(self):
  calls=self.parse('<<TOOL:control_lights>>\naction: power\nstate: on\ntarget: all\n<<END_TOOL>>')
  self.assertEqual(calls[0][1]['state'],'on')
 def test_cli_only_supplies_original_request_on_first_step(self):
  tree=ast.parse((ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig'))
  calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='find_and_execute_tool_calls' and any(k.arg=='user_query' for k in n.keywords)]
  self.assertEqual(len(calls),1);value=next(k.value for k in calls[0].keywords if k.arg=='user_query')
  expr=compile(ast.Expression(value),'trusted CLI query gating','eval')
  self.assertEqual(eval(expr,{'user_input':'turn off the lights','step_count':1}),'turn off the lights')
  self.assertEqual(eval(expr,{'user_input':'turn off the lights','step_count':2}),'')
 def test_unrelated_queries_with_light_substrings_never_dispatch(self):
  unrelated=[
   'From now on, always use Python 3.12 type hints.',
   'Let us get back on track with the API refactor.',
   'Use exponential back off when retrying HTTP requests.',
   'Hold on plz while I check the logs.',
   'The future looks brighter after fixing this bug.',
   'Explain how a dimmer switch works in AC circuits.',
   "Don't turn off the lights.",
  ]
  for query in unrelated:
   with self.subTest(query=query):
    self.assertEqual(self.parse('Sure, I will do that.',query),[])
if __name__=='__main__':unittest.main()
