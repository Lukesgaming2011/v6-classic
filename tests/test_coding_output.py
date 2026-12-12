import importlib.util,pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('coding_output',ROOT/'helpers/coding_output.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class CodingOutput(unittest.TestCase):
 def test_question_is_visible(self):
  out=module.format_coding_result('What would you like me to code?')
  self.assertIn('Gemma: What would you like me to code?',out);self.assertNotIn('Done!',out)
 def test_code_and_full_saved_path_are_visible(self):
  reply='```python\nprint("hello")\n```';path=r'C:\project\hello.py'
  out=module.format_coding_result(reply,path,{'syntax_checked':True,'behavior_tested':False},debug=True)
  self.assertIn(reply,out);self.assertIn(path,out);self.assertIn('behavioral tests were not run',out)
 def test_empty_response_is_explicit(self):
  out=module.format_coding_result('');self.assertIn('No response',out);self.assertNotIn('Done!',out)
 def test_failure_is_visible(self):
  out=module.format_coding_result('Error: MTP and original model failed');self.assertIn('Error:',out);self.assertNotIn('Done!',out)
class CodingCallback(unittest.TestCase):
 def test_callback_displays_question_and_keeps_original_query(self):
  import ast,sys
  from types import SimpleNamespace
  sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
  import helpers
  sys.modules['helpers.coding_output']=module
  tree=ast.parse((ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8'))
  callback=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='_on_code_complete')
  output=[];recorded=[]
  ns={'messages':[],'user_input':'original coding request','TTS_ENABLED':False,'VOICE_SUPPORT':False,'VERBOSE':False,
      'safe_print':lambda value,**kw:output.append(value),
      'fast_weights':SimpleNamespace(fast_weights=SimpleNamespace(record_interaction_async=lambda *a:recorded.append(a))),
      'auto_tuner':SimpleNamespace(auto_tuner=SimpleNamespace(record_and_tune_async=lambda *a,**kw:None)),
      'project_copilot':SimpleNamespace(smart_boy_worker=SimpleNamespace(last_verification=None))}
  exec(compile(ast.Module(body=[callback],type_ignores=[]),'trusted_callback','exec'),ns)
  ns['user_input']='a later message while coding'
  ns['_on_code_complete']('What would you like me to code?',None)
  self.assertIn('What would you like me to code?',output[0]);self.assertEqual(recorded[0][0],'original coding request')
  self.assertEqual(ns['messages'][0]['content'],'What would you like me to code?')

if __name__=='__main__':unittest.main()
