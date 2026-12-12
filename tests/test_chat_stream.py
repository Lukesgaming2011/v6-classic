import ast
import io
import json
from pathlib import Path
import threading
import unittest
from helpers.chat_stream import VisibleChatStream


class ChatStreamTests(unittest.TestCase):
    def test_split_internal_channels_and_tool_calls_never_display(self):
        source='Hello. <think>private</think>Visible. <<TOOL:write_file>>args<<END_TOOL>> Done.'
        for size in (1,2,7,1000):
            parser=VisibleChatStream()
            result=''.join(parser.feed(source[i:i+size]) for i in range(0,len(source),size))+parser.finish()
            self.assertEqual(result,'Hello. Visible.  Done.')
    def test_native_channels_case_and_partial_markers(self):
        parser=VisibleChatStream()
        self.assertEqual(parser.feed('<|channel>thoughtsecret<channel|>Hi <|tool_call>call:x{}<tool_call|>there <THINK>secret</THINK>!')+parser.finish(),'Hi there !')
        parser=VisibleChatStream();self.assertEqual(parser.feed('Hello <thi')+parser.finish(),'Hello ')
        parser=VisibleChatStream();self.assertEqual(parser.feed('<think>secret')+parser.finish(),'')
        self.assertEqual(VisibleChatStream().feed(None),'')

    def test_learning_keeps_tool_protocol_but_still_hides_thoughts(self):
        source='<think>private</think><<TOOL:run_code>>{"code":"1+2"}<<END_TOOL>>'
        for size in (1,2,9,1000):
            parser=VisibleChatStream(allow_tool_blocks=True)
            result=''.join(parser.feed(source[i:i+size]) for i in range(0,len(source),size))+parser.finish()
            self.assertEqual(result,'<<TOOL:run_code>>{"code":"1+2"}<<END_TOOL>>')

    def test_learning_api_stream_preserves_sandbox_call_without_executing_host_tools(self):
        tree=ast.parse((Path(__file__).resolve().parents[1]/'scripts/api_server.py').read_text(encoding='utf-8-sig'))
        function=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='_stream_chat_turn')
        class Model:
            def create_chat_completion(self,**kwargs):
                for token in ('<think>private</think>','<<TOOL:run_code>>','{"code":"6*7"}','<<END_TOOL>>'):
                    yield {'choices':[{'delta':{'content':token}}]}
        env=dict(json=json,_llm=Model(),_llm_lock=threading.Lock(),STOP_TOKENS=[],MODEL_ID='fixture')
        exec(compile(ast.Module(body=[function],type_ignores=[]),'<stream>','exec'),env)
        sink=type('Handler',(),{'wfile':io.BytesIO()})()
        env['_stream_chat_turn'](sink,[],0,None,'fixture',0,temporary=True,learning=True)
        frames=[json.loads(line[6:]) for line in sink.wfile.getvalue().decode().splitlines() if line.startswith('data: ') and line!='data: [DONE]']
        text=''.join(frame['choices'][0]['delta'].get('content','') for frame in frames)
        self.assertIn('<<TOOL:run_code>>',text);self.assertNotIn('private',text)
    def test_api_chat_path_emits_deltas_without_running_tools(self):
        path=Path(__file__).resolve().parents[1]/'scripts/api_server.py'
        tree=ast.parse(path.read_text(encoding='utf-8-sig'))
        function=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='_stream_chat_turn')
        class Model:
            def create_chat_completion(self,**kwargs):
                assert kwargs['stream'] is True
                yield {'choices':[{'delta':{'role':'assistant','content':None},'finish_reason':None}]}
                for token in ['Hi ','<think>secret</think>','there.']:
                    yield {'choices':[{'delta':{'content':token},'finish_reason':None}]}
                yield {'choices':[{'delta':{},'finish_reason':'stop'}]}
        environment=dict(json=json,_llm=Model(),_llm_lock=threading.Lock(),STOP_TOKENS=['<eos>'],MODEL_ID='fixture-model')
        exec(compile(ast.Module(body=[function],type_ignores=[]),str(path),'exec'),environment)
        sink=type('Handler',(),{'wfile':io.BytesIO()})()
        environment['_stream_chat_turn'](sink,[],.65,64,'fixture',0)
        frames=[line[6:] for line in sink.wfile.getvalue().decode().splitlines() if line.startswith('data: ')]
        self.assertEqual(frames[-1],'[DONE]')
        deltas=[json.loads(f)['choices'][0]['delta'].get('content','') for f in frames[:-1]]
        self.assertEqual(''.join(deltas),'Hi there.')
        self.assertGreaterEqual(sum(bool(d) for d in deltas),2)


if __name__=='__main__': unittest.main()
