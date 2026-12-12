import ast,contextlib,importlib.util,io,pathlib,sys,tempfile,threading,time,types,typing,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from helpers import output_mode as M, coding_output as C
import helpers
helpers.output_mode = M
helpers.coding_output = C
class Progress(unittest.TestCase):
 def test_user_status_claim_corrected_without_touching_code(self):
  code='```python\nmessage="Behavior tested: Yes"\n```'
  reply=code+'\n**Status:**\n- Syntax checked: Yes\n- Behavior tested: Yes (Logic verified for movement)'
  output=C.ground_verification_status(reply,{'syntax_checked':True,'behavior_tested':False})
  self.assertIn(code,output);self.assertIn('Syntax checked: Yes',output);self.assertIn('Behavior tested: Not run',output);self.assertNotIn('Logic verified',output)
 def test_actual_failing_tests_are_not_reported_as_passed(self):
  out=C.ground_verification_status('- Behavior tested: Yes',{'behavior_tested':True,'tests_run':3,'tests_passed':False})
  self.assertIn('3 tests ran; failed',out)
 def test_unverified_syntax_claim_corrected(self):self.assertIn('Not verified',C.ground_verification_status('Syntax checked: Yes'))
 def test_brief_progress_not_debug_dump(self):
  with contextlib.redirect_stdout(io.StringIO()) as out:M.show_progress(M.tool_progress('verify_code',{}))
  self.assertIn('Checking code',out.getvalue());self.assertNotIn('verify_code',out.getvalue())
 def test_real_background_worker_acknowledges_before_finishing(self):
  tree=ast.parse((ROOT/'helpers/project_copilot.py').read_text(encoding='utf-8-sig'));node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='launch_coding_task')
  env={'Callable':typing.Callable,'List':typing.List,'Dict':typing.Dict,'threading':threading,'time':time}
  exec(compile(ast.Module(body=[node],type_ignores=[]),'trusted worker','exec'),env)
  progress=[];finished=[];started=threading.Event();release=threading.Event()
  class Model:
   count=0
   def decode_snapshot(self):return self.count,self.count*10
   def create_chat_completion(self,**k):
    release.wait(2);self.count+=1
    yield {'choices':[{'delta':{'content':'```python\nx=1\n```\n- Syntax checked: Yes\n- Behavior tested: Yes (Logic verified)'}}]}
  board=types.SimpleNamespace(is_active=lambda:False,start_project=lambda task:'task',update_step=lambda *a,**k:None,record_file_touch=lambda p:None,mark_completed=lambda reply:None,mark_failed=lambda error:finished.append(error))
  worker=types.SimpleNamespace(_lock=threading.RLock(),board=board,_stop_event=threading.Event(),llm=Model())
  def report(stage):progress.append(stage);started.set()
  with tempfile.TemporaryDirectory() as temp:
   destination=pathlib.Path(temp)/'output.py'
   def save(*a,**k):destination.write_text('x=1');return str(destination)
   from helpers.code_verification import verify
   verifier=types.SimpleNamespace(verify=lambda path:verify(path,root=temp))
   with patch.dict(sys.modules,{'helpers.code_verification':verifier}):
    env['launch_coding_task'](worker,'write Python',[],save_fn=save,on_progress=report,on_complete=lambda reply,path:finished.append(reply))
    self.assertTrue(started.wait(1));self.assertEqual(progress[0],'Writing code');self.assertEqual(finished,[])
    release.set();worker._worker_thread.join(3)
   self.assertFalse(worker._worker_thread.is_alive());self.assertEqual(progress,['Writing code','Saving code','Checking Python syntax'])
   self.assertIn('Behavior tested: Not run',finished[0]);self.assertTrue(worker.last_verification['syntax_checked']);self.assertFalse(worker.last_verification['behavior_tested']);self.assertTrue(destination.exists())
if __name__=='__main__':unittest.main()
