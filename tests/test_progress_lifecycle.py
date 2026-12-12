import ast,contextlib,importlib.util,io,pathlib,sys,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('lifecycle_mode',ROOT/'helpers/output_mode.py');M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
class ProgressLifecycle(unittest.TestCase):
 def tearDown(self):
  with contextlib.redirect_stdout(io.StringIO()):M.clear_progress()
 def test_transient_status_replaces_and_clears(self):
  with contextlib.redirect_stdout(io.StringIO()) as out:
   M.show_progress('Working',transient=True);M.show_progress('Adjusting lights',transient=True);M.clear_progress()
  self.assertEqual(out.getvalue(),'\r\033[2K[Working…]\r\033[2K[Adjusting lights…]\r\033[2K');self.assertIsNone(M._ACTIVE_PROGRESS)
 def test_same_status_is_not_repeated(self):
  with contextlib.redirect_stdout(io.StringIO()) as out:
   M.show_progress('Adjusting lights',transient=True);M.show_progress('Adjusting lights',transient=True)
  self.assertEqual(out.getvalue().count('Adjusting lights'),1)
 def test_background_status_keeps_separate_lines(self):
  with contextlib.redirect_stdout(io.StringIO()) as out:M.show_progress('Writing code');M.show_progress('Saving code')
  self.assertEqual(out.getvalue(),'\n[Writing code…]\n\n[Saving code…]\n')
 def test_cli_continuation_does_not_reset_status_to_working(self):
  tree=ast.parse((ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig'))
  call=next(n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='stream_and_render_response' and any(k.arg=='show_progress' for k in n.keywords))
  expr=compile(ast.Expression(next(k.value for k in call.keywords if k.arg=='show_progress')),'trusted continuation gating','eval')
  self.assertTrue(eval(expr,{'step_count':1}));self.assertFalse(eval(expr,{'step_count':2}))
 def test_loading_message_precedes_model_start_and_ready_precedes_input(self):
  source=(ROOT/'Gemma 4 multimodel.py').read_text(encoding='utf-8-sig');tree=ast.parse(source)
  loading=source.index("print('Loading models...',flush=True)");start=source.index('threading.Thread(target=initialize_model_background, daemon=True, name="EarlyModelLoader").start()')
  self.assertLess(loading,start)
  cli=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run_cli_interactive')
  ready=next(n.lineno for n in ast.walk(cli) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='ensure_model_ready')
  prompt=next(n.lineno for n in ast.walk(cli) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='read_input')
  self.assertLess(ready,prompt);self.assertIn('prompt_label =',source)
class TransferStopTests(unittest.TestCase):
    def test_stop_during_move_preserves_source_and_previous_destination(self):
        import tempfile
        import threading
        import time
        from unittest.mock import patch
        from helpers import task_runtime
        from helpers.network_transfer import NetworkTransferManager

        with tempfile.TemporaryDirectory() as root:
            folder = pathlib.Path(root)
            source = folder / 'payload.bin'
            source.write_bytes(b'x' * (12 * 1024**2))
            destination = folder / 'destination'
            destination.mkdir()
            existing = destination / source.name
            existing.write_bytes(b'previous verified output')
            manager = NetworkTransferManager()
            copying, resume = threading.Event(), threading.Event()
            checkpoint = manager._checkpoint
            def pause_mid_copy(job):
                if job.transferred_bytes >= 2 * 1024**2 and not copying.is_set():
                    copying.set()
                    resume.wait(5)
                checkpoint(job)
            task = task_runtime.Task('transfer-test')
            with patch.object(manager, '_checkpoint', side_effect=pause_mid_copy):
                token = task_runtime.CURRENT.set(task)
                try:
                    manager.submit_transfer(str(source), str(destination), action='move')
                finally:
                    task_runtime.CURRENT.reset(token)
                self.assertTrue(copying.wait(5))
                task.finish()
                self.assertGreater(task.snapshot()['active_actions'], 0)
                self.assertEqual(task.cancel()['state'], 'stopping')
                resume.set()
                deadline = time.monotonic() + 5
                while task.state != 'stopped' and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertEqual(task.state, 'stopped')
            self.assertEqual(source.stat().st_size, 12 * 1024**2)
            self.assertEqual(existing.read_bytes(), b'previous verified output')
            self.assertEqual(list(destination.iterdir()), [existing])
            self.assertEqual(manager.get_all_jobs()[0].status, 'cancelled')


if __name__=='__main__':unittest.main()
