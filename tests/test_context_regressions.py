import importlib.util
import pathlib
import sys
import threading
import time
import types
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
def load(relative):
    spec=importlib.util.spec_from_file_location('isolated_'+pathlib.Path(relative).stem,ROOT/relative)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

class FakeModel:
    chat_handler=None
    def n_ctx(self): return 16384
    def count_chat_tokens(self,messages):return 12+sum(len(str(m['content']))+8 for m in messages)

class ContextTests(unittest.TestCase):
    def setUp(self):
        self.context=load('helpers/context_manager.py');self.model=FakeModel()
        with patch.dict(sys.modules,{'helpers':types.SimpleNamespace(context_manager=self.context,context_matrix=getattr(self,"matrix",None))}):
            self.matrix=load('helpers/context_matrix.py')
    def test_16k_budget_has_no_8k_ceiling(self):
        self.assertEqual(self.context.get_safe_context_token_budget(self.model),14208)
    def test_large_current_request_preserved_exactly(self):
        messages=[{'role':'system','content':'rules'},{'role':'user','content':'x'*12000}]
        kept,excluded=self.context.prune_messages(messages,target_llm=self.model)
        self.assertEqual(kept,messages);self.assertFalse(excluded)
    def test_old_exchanges_removed_but_latest_and_all_systems_kept(self):
        messages=[{'role':'system','content':'rules'}, {'role':'user','content':'old '*3000},
                  {'role':'assistant','content':'old response'}, {'role':'system','content':'more rules'},
                  {'role':'user','content':'latest '*1000}]
        kept,excluded=self.context.prune_messages(messages,target_llm=self.model)
        self.assertEqual([m['content'] for m in kept if m['role']=='system'],['rules','more rules'])
        self.assertEqual(excluded,messages[1:3])
        self.assertIn('latest '*1000,kept[-1]['content'])
        self.assertLessEqual(self.context.count_prompt_tokens(kept,self.model),14208)
    def test_oversized_current_request_rejected_without_data_loss(self):
        messages=[{'role':'system','content':'rules'},{'role':'user','content':'x'*16000}]
        with self.assertRaises(self.context.ContextWindowError):self.context.prune_messages(messages,target_llm=self.model)
        self.assertEqual(len(messages[-1]['content']),16000)
    def test_native_media_counter_used(self):
        self.model.chat_handler=types.SimpleNamespace(count_prompt_tokens=lambda llm,msgs:12000)
        messages=[{'role':'user','content':[{'type':'image_url','image_url':{'url':'test'}}]}]
        self.assertEqual(self.context.count_prompt_tokens(messages,self.model),12000)
    def test_template_tokenizer_includes_special_and_role_tokens(self):
        def formatter(messages):return types.SimpleNamespace(prompt='rendered',added_special=True)
        def handler():return formatter
        self.model=types.SimpleNamespace(chat_handler=None,chat_format='test',_chat_handlers={'test':handler},
            tokenize=lambda raw,add_bos,special: [1,2,3] if raw==b'rendered' and not add_bos and special else [])
        # Build the exact closure name used by llama-cpp-python.
        def make(chat_formatter):
            def closure():return chat_formatter
            return closure
        self.model._chat_handlers['test']=make(formatter)
        self.assertEqual(self.context.count_prompt_tokens([{'role':'user','content':'hi'}],self.model),3)
    def test_guard_applies_to_streaming_and_nonstreaming(self):
        with patch.dict(sys.modules,{'helpers':types.SimpleNamespace(context_manager=self.context,context_matrix=getattr(self,"matrix",None))}):
            guard=load('helpers/inference_guard.py')
        calls=[]
        self.model.create_chat_completion=lambda **kwargs: calls.append(kwargs) or (iter([{'answer':'ok'}]) if kwargs.get('stream') else {'answer':'ok'})
        guard.install_context_guard(self.model)
        messages=[{'role':'user','content':'hello'}]
        self.assertEqual(list(self.model.create_chat_completion(messages=messages,stream=True,max_tokens=512)),[{'answer':'ok'}])
        self.assertEqual(self.model.create_chat_completion(messages,stream=False),{'answer':'ok'})
        self.assertEqual(len(calls),2)
        with self.assertRaises(self.context.ContextWindowError):
            list(self.model.create_chat_completion(messages=[{'role':'user','content':'x'*16000}],stream=True))
        self.assertEqual(len(calls),2)
    def test_guard_serializes_concurrent_streams(self):
        with patch.dict(sys.modules,{'helpers':types.SimpleNamespace(context_manager=self.context,context_matrix=getattr(self,"matrix",None))}):guard=load('helpers/inference_guard.py')
        calls=[];release=threading.Event();entered=threading.Event()
        def original(**kwargs):
            calls.append('enter');entered.set();release.wait(2);yield {'answer':'ok'}
        self.model.create_chat_completion=original;guard.install_context_guard(self.model)
        def run():list(self.model.create_chat_completion(messages=[{'role':'user','content':'hi'}],stream=True))
        first=threading.Thread(target=run);second=threading.Thread(target=run)
        first.start();self.assertTrue(entered.wait(1));second.start();time.sleep(.03)
        self.assertEqual(len(calls),1);release.set();first.join(1);second.join(1);self.assertEqual(len(calls),2)

class RoutingTests(unittest.TestCase):
    def test_coding_word_boundaries_and_attachment_paths(self):
        import ast,re
        tree=ast.parse((ROOT/'helpers/intent_router.py').read_text(encoding='utf-8'))
        function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='is_coding_query')
        namespace={'re':re};exec(compile(ast.Module(body=[function],type_ignores=[]),'router','exec'),namespace)
        classify=namespace['is_coding_query']
        self.assertFalse(classify('What is the capital of France?'))
        self.assertFalse(classify('Describe "C:\\Users\\ExampleUser\\Documents\\Codex\\image.png"'))
        self.assertTrue(classify('Write a Python function to call an API'))

if __name__=='__main__':unittest.main()
