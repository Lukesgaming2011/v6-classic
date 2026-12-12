import importlib.util,pathlib,sys,types,unittest
from unittest.mock import patch
path=pathlib.Path(__file__).resolve().parents[1]/'helpers/sliding_cache_guard.py'
if not path.exists():path=pathlib.Path(__file__).with_name('sliding_cache_guard.py')
spec=importlib.util.spec_from_file_location('sliding_guard',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class GuardTests(unittest.TestCase):
    def model(self,full=False):
        calls=[]
        llm=types.SimpleNamespace(context_params=types.SimpleNamespace(swa_full=full),metadata={'gemma4.attention.sliding_window':'2'},n_tokens=4,_input_ids=[1,2,3,4],_ctx=types.SimpleNamespace(ctx=object(),kv_cache_clear=lambda:calls.append('clear')))
        def reset():calls.append('reset');llm.n_tokens=0
        llm.reset=reset
        def generate(tokens,*args,**kwargs):calls.append(('generate',llm.n_tokens));yield 9
        llm.generate=generate
        return llm,calls
    def run_model(self,llm,tokens,minimum,**kwargs):
        fake=types.SimpleNamespace(llama_get_memory=lambda ctx:object(),llama_memory_seq_pos_min=lambda mem,seq:minimum)
        with patch.dict(sys.modules,{'llama_cpp':fake}):return list(llm.generate(tokens,**kwargs))
    def test_evicted_prefix_rewind_clears_before_generation(self):
        llm,calls=self.model();mod.install_sliding_cache_guard(llm)
        self.assertEqual(self.run_model(llm,[1,2,8],2),[9]);self.assertEqual(calls,['clear','reset',('generate',0)])
    def test_unchanged_complete_prefix_is_reused(self):
        llm,calls=self.model();mod.install_sliding_cache_guard(llm)
        self.run_model(llm,[1,2,3,4,5],2);self.assertEqual(calls,[('generate',4)])
    def test_no_eviction_keeps_prefix_reuse(self):
        llm,calls=self.model();mod.install_sliding_cache_guard(llm)
        self.run_model(llm,[1,8],0);self.assertEqual(calls,[('generate',4)])
    def test_recent_rewind_keeps_complete_attention_window(self):
        llm,calls=self.model();llm.n_tokens=8;llm._input_ids=list(range(8));mod.install_sliding_cache_guard(llm)
        self.run_model(llm,[0,1,2,3,4,5,99],2);self.assertEqual(calls,[('generate',8)])
    def test_full_cache_is_untouched(self):
        llm,calls=self.model(True);original=llm.generate;mod.install_sliding_cache_guard(llm)
        self.assertIs(llm.generate,original)
    def test_install_is_idempotent_and_no_reset_is_respected(self):
        llm,calls=self.model();mod.install_sliding_cache_guard(llm);original=llm.generate;mod.install_sliding_cache_guard(llm)
        self.assertIs(llm.generate,original);self.run_model(llm,[8],2,reset=False);self.assertEqual(calls,[('generate',4)])
if __name__=='__main__':unittest.main()
