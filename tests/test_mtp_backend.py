import array,base64,importlib.util,io,pathlib,tempfile,unittest,wave
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('mtp_backend',ROOT/'helpers/mtp_backend.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
def chunk(text='',finish=None):return {'choices':[{'delta':{'content':text},'finish_reason':finish}]}
class Server:
    url='http://127.0.0.1:18087'
    def __init__(self,events,fail=False):self.events=events;self.fail=fail
    def start(self):
        self.events.append('start')
        if self.fail:raise module.BackendUnavailable('start failed')
    def stop(self):self.events.append('stop')
class Original:
    chat_handler=None
    def __init__(self,events):self.events=events;self.requests=[]
    def create_chat_completion(self,**kwargs):
        self.requests.append(kwargs)
        if kwargs.get('stream'):return iter([chunk('original'),chunk(finish='stop')])
        return {'choices':[{'message':{'content':'original'}}]}
    def tokenize(self,text,**kwargs):return [7,8]
    def close(self):self.events.append('close_original')
class Transport:
    def __init__(self):self.fail=None;self.stream_fail=None;self.seen=[]
    def json(self,path,body=None,timeout=None):
        self.seen.append((path,body))
        if self.fail:raise self.fail
        if path=='/apply-template':return {'prompt':'rendered exact template'}
        if path=='/tokenize':return {'tokens':[1,2,3]}
        return {'choices':[{'message':{'content':'mtp'}}],'timings':{'predicted_n':10,'predicted_ms':100}}
    def stream(self,body):
        self.seen.append(('stream',body))
        if self.stream_fail=='before':raise module.BackendUnavailable('early')
        yield chunk('partial' if self.stream_fail else 'mtp')
        if self.stream_fail=='after':raise module.BackendUnavailable('late')
        yield chunk(finish='stop')
        yield {'choices':[],'timings':{'predicted_n':10,'predicted_ms':100}}
class BackendTests(unittest.TestCase):
    def setUp(self):
        self.events=[];self.transport=Transport();self.original=Original(self.events);self.server=Server(self.events)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
    def build(self):
        def loader():self.events.append('load_original');return self.original
        backend=module.MtpBackend(self.temp.name,{'enabled':True},'model.gguf','missing.gguf',{'n_ctx':16384},loader,server=self.server,transport=self.transport)
        self.addCleanup(backend.close);return backend
    def test_healthy_backend_never_loads_original(self):
        backend=self.build();value=backend.create_chat_completion(messages=[{'role':'user','content':'original request'}])
        self.assertEqual(value['choices'][0]['message']['content'],'mtp');self.assertNotIn('load_original',self.events)
    def test_startup_failure_loads_original_after_stop(self):
        self.server.fail=True;backend=self.build();self.assertEqual(backend.backend_name,'Original Python');self.assertLess(self.events.index('stop'),self.events.index('load_original'))
    def test_generation_failure_retries_preserved_input_once(self):
        backend=self.build();self.transport.fail=module.BackendUnavailable('down');messages=[{'role':'user','content':'keep this request'}]
        result=backend.create_chat_completion(messages=messages);self.assertEqual(result['choices'][0]['message']['content'],'original')
        self.assertEqual(self.original.requests[0]['messages'],messages);self.assertEqual(self.events.count('load_original'),1)
        backend.create_chat_completion(messages=messages);self.assertEqual(self.events.count('load_original'),1)
    def test_client_error_does_not_load_original(self):
        backend=self.build();self.transport.fail=module.BackendRequestError('invalid input')
        with self.assertRaises(module.BackendRequestError):backend.create_chat_completion(messages=[])
        self.assertNotIn('load_original',self.events)
    def test_stream_failure_before_content_retries(self):
        backend=self.build();self.transport.stream_fail='before'
        content=''.join(c['choices'][0]['delta'].get('content','') for c in backend.create_chat_completion(messages=[],stream=True))
        self.assertEqual(content,'original')
    def test_partial_stream_is_not_silently_mixed(self):
        backend=self.build();self.transport.stream_fail='after';stream=backend.create_chat_completion(messages=[],stream=True)
        self.assertEqual(next(stream)['choices'][0]['delta']['content'],'partial')
        with self.assertRaises(module.MtpStreamInterrupted):next(stream)
        self.assertEqual(backend.backend_name,'Original Python');self.assertEqual(self.original.requests,[])
    def test_usage_only_event_is_skipped_and_timings_recorded(self):
        backend=self.build();chunks=list(backend.create_chat_completion(messages=[],stream=True))
        self.assertEqual(len(chunks),2);self.assertEqual(backend.decode_snapshot(),(10,100.))
    def test_exact_chat_token_count(self):
        backend=self.build();self.assertEqual(backend.count_chat_tokens([{'role':'user','content':'x'}]),3)
        self.assertEqual(self.transport.seen[1][1]['parse_special'],True)
        self.assertEqual(self.transport.seen[1][1]['add_special'],True)
    def test_tokenizer_failure_activates_original(self):
        backend=self.build();self.transport.fail=module.BackendUnavailable('down')
        self.assertEqual(backend.tokenize(b'abc'),[7,8]);self.assertEqual(backend.backend_name,'Original Python')
    def test_raw_audio_is_converted_without_mutating_history(self):
        raw=b'RAW_AUDIO_FLOATS:'+array.array('f',[0,.5,-.5]).tobytes();url='data:application/octet-stream;base64,'+base64.b64encode(raw).decode()
        messages=[{'role':'user','content':[{'type':'image_url','image_url':{'url':url}}]}]
        converted=module.native_messages(messages)
        self.assertEqual(messages[0]['content'][0]['type'],'image_url')
        audio=converted[0]['content'][0]['input_audio']
        with wave.open(io.BytesIO(base64.b64decode(audio['data']))) as wav:self.assertEqual(wav.getnframes(),3);self.assertEqual(wav.getframerate(),16000)
    def test_disabled_factory_uses_only_original(self):
        result=module.create_backend(self.temp.name,{},'model','clip',{},lambda:self.original);self.assertIs(result,self.original)
if __name__=='__main__':unittest.main()
