import ast,contextlib,importlib.util,io,pathlib,sys,threading,time,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from helpers import output_mode as M
from helpers import coding_output as C
from helpers import cli_commands as CMD
from helpers import cli_ui as UI
class CleanOutput(unittest.TestCase):
 def setUp(self):
  M.set_debug(False);M.set_expanded(False)
 def tearDown(self):
  M.set_debug(False);M.set_expanded(False)
 def test_normal_footer_has_only_rate(self):self.assertEqual(M.format_speed({'decode_tokens_per_second':99.2,'ttft_s':2,'total_s':3},debug=False,clipboard_note=' | Copied to clipboard'),'[99.20 tokens/sec]')
 def test_debug_footer_preserves_details(self):
  line=M.format_speed({'decode_tokens_per_second':99.2,'ttft_s':2,'total_s':3},debug=True)
  self.assertIn('TTFT: 2.0000s',line);self.assertIn('Total: 3.00s',line)
 def test_coding_normal_hides_internal_details(self):
  output=C.format_coding_result('```python\nx=1\n```','secret/path.py',{'syntax_checked':True},metrics={'decode_tokens_per_second':80},debug=False)
  self.assertIn('x=1',output);self.assertIn('[80.00 tokens/sec]',output);self.assertIn('Saved: secret/path.py',output);self.assertNotIn('Verification',output)
 def test_coding_debug_retains_diagnostics(self):self.assertIn('Saved: file.py',C.format_coding_result('x=1','file.py',debug=True))
 def test_debug_command_switches_without_inference(self):
  ctx={}
  with contextlib.redirect_stdout(io.StringIO()):
   self.assertEqual(CMD.handle_slash_command('/debug on',ctx),(True,False));self.assertTrue(ctx['VERBOSE']);self.assertTrue(M.is_debug())
   CMD.handle_slash_command('/debug off',ctx);self.assertFalse(ctx['VERBOSE']);self.assertFalse(M.is_debug())
 def test_tool_cards_are_debug_only(self):
  output=io.StringIO();M.set_debug(False)
  with contextlib.redirect_stdout(output):UI.print_tool_card('mock',{},'result')
  self.assertEqual(output.getvalue(),'');M.set_debug(True)
  with contextlib.redirect_stdout(output):UI.print_tool_card('mock',{},'result')
  self.assertIn('Tool: mock',output.getvalue())
 def test_real_stream_renderer_normal_output(self):
  tree=ast.parse((ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8'));node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='stream_and_render_response')
  class Model:
   _v6_remote_backend=True
   def __init__(self):self.count=0
   def decode_snapshot(self):return self.count,self.count*10
   def create_chat_completion(self,**kwargs):
    for word in ['Hello',' there','!']:
     self.count+=1;yield {'choices':[{'delta':{'content':word}}]}
  env={'ensure_model_ready':lambda:None,'llm':None,'chat_handler':None,'project_copilot':None,'LLM_LOCK':threading.RLock(),'suppress_stdout_stderr':lambda **k:contextlib.nullcontext(),'STOP_TOKENS':[],'time':time,'re':__import__('re'),'find_and_execute_tool_calls':lambda text:[],'copy_to_clipboard':lambda text:True,'output_mode':M,'COLOR_GRAY':'','COLOR_RESET':'','COLOR_RED':''}
  exec(compile(ast.Module(body=[node],type_ignores=[]),'trusted renderer','exec'),env)
  output=io.StringIO();model=Model()
  with contextlib.redirect_stdout(output):reply,_=env['stream_and_render_response'](model,[],None,verbose=False,routing_config={})
  self.assertEqual(reply,'Hello there!');self.assertIn('Gemma: Hello there!',output.getvalue());self.assertIn('tokens/sec',output.getvalue())
  self.assertIn('[Working',output.getvalue())
  for unwanted in ('TTFT','Total','Copied','Verification'):self.assertNotIn(unwanted,output.getvalue())
if __name__=='__main__':unittest.main()
