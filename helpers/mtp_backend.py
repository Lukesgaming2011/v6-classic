"""Managed local MTP inference with a lazy original-engine circuit breaker."""
try:
    from helpers.output_mode import debug_print as print
except ImportError:
    def print(*args,**kwargs):pass  # Standalone test/embedding defaults to quiet.
import http.client
import atexit,array,base64,copy,io,json,pathlib,socket,subprocess,threading,time,urllib.error,urllib.request,wave

STARTER_RUNTIME_DIR = 'runtime/starter-llama-win-x64'

class BackendUnavailable(RuntimeError):pass
class BackendRequestError(ValueError):pass
class MtpStreamInterrupted(RuntimeError):
    """Partial output must be discarded before retrying the original engine."""

def has_media(messages):
    return any(isinstance(m.get('content'),list) and any(isinstance(p,dict) and p.get('type') in ('image_url','audio_url','input_audio') for p in m['content']) for m in messages)

def native_messages(messages):
    result=copy.deepcopy(messages)
    for message in result:
        if not isinstance(message.get('content'),list):continue
        for index,part in enumerate(message['content']):
            url=part.get('image_url',{}).get('url','') if isinstance(part,dict) else ''
            if not url.startswith('data:') or ',' not in url:continue
            raw=base64.b64decode(url.split(',',1)[1])
            if not raw.startswith(b'RAW_AUDIO_FLOATS:'):continue
            samples=array.array('f');samples.frombytes(raw[len(b'RAW_AUDIO_FLOATS:'):])
            pcm=array.array('h',(max(-32768,min(32767,round(value*32767))) for value in samples))
            handle=io.BytesIO()
            with wave.open(handle,'wb') as wav:
                wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(pcm.tobytes())
            message['content'][index]={'type':'input_audio','input_audio':{'data':base64.b64encode(handle.getvalue()).decode(),'format':'wav'}}
    return result

class HttpTransport:
    def __init__(self,url,timeout=120,api_key=None):self.url=url;self.timeout=timeout;self.api_key=api_key
    def open(self,path,body=None,timeout=None):
        headers={'Content-Type':'application/json'}
        if self.api_key:headers['Authorization']='Bearer '+self.api_key
        req=urllib.request.Request(self.url+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:return urllib.request.urlopen(req,timeout=timeout or self.timeout)
        except urllib.error.HTTPError as exc:
            if exc.code in (400,401,403,413,422):raise BackendRequestError(f'MTP rejected the request: HTTP {exc.code}') from exc
            raise BackendUnavailable(f'MTP HTTP {exc.code}') from exc
        except (urllib.error.URLError,TimeoutError,OSError) as exc:raise BackendUnavailable(type(exc).__name__) from exc
    def json(self,path,body=None,timeout=None):
        try:
            with self.open(path,body,timeout) as response:return json.load(response)
        except (ValueError,OSError,TimeoutError,http.client.HTTPException) as exc:
            if isinstance(exc,BackendRequestError):raise
            raise BackendUnavailable('Invalid or interrupted MTP JSON response') from exc
    def stream(self,body):
        try:
            with self.open('/v1/chat/completions',body) as response:
                finished=False;done=False
                for line in response:
                    if not line.startswith(b'data:'):continue
                    data=line[5:].strip()
                    if data==b'[DONE]':done=True;break
                    chunk=json.loads(data)
                    if not isinstance(chunk,dict) or 'error' in chunk:raise BackendUnavailable('Invalid MTP stream event')
                    choices=chunk.get('choices',[])
                    if choices:
                        if not isinstance(choices[0],dict) or not isinstance(choices[0].get('delta',{}),dict):raise BackendUnavailable('Invalid MTP delta')
                        if choices[0].get('finish_reason') is not None:finished=True
                    yield chunk
                if not done or not finished:raise BackendUnavailable('MTP stream ended before completion')
        except (ValueError,OSError,TimeoutError,urllib.error.URLError,http.client.HTTPException) as exc:
            if isinstance(exc,BackendRequestError):raise
            raise BackendUnavailable('Invalid or interrupted MTP stream') from exc

class ManagedServer:
    def __init__(self,root,settings,model_path,clip_path,hardware):
        self.root=pathlib.Path(root);self.settings=settings;self.model_path=str(model_path);self.clip_path=str(clip_path);self.hardware=hardware
        self.process=None;self.log=None
        self.port=int(settings.get('port',18087));self.url=f'http://127.0.0.1:{self.port}'
    def command(self):
        """Build the launch command without changing model/context/cache precision."""
        executable=self.root/self.settings.get('runtime_dir','runtime/mtp')/'llama-server.exe'
        spec_type=self.settings.get('spec_type','draft-mtp')
        if spec_type not in ('none','draft-simple','draft-mtp'):raise ValueError('Unsupported speculative decoding mode')
        draft_name=self.settings.get('draft_model','models/mtp-gemma-4-12B-it-BF16.gguf')
        draft=self.root/draft_name if draft_name else None
        if not executable.is_file():raise BackendUnavailable('The local llama.cpp runtime is missing')
        if self.settings.get('generic') and self.clip_path and not pathlib.Path(self.clip_path).is_file():raise BackendUnavailable('The selected projector file is missing')
        if spec_type=='draft-simple' and draft is None or spec_type!='none' and draft is not None and not draft.is_file():raise BackendUnavailable('The selected draft file is missing')
        cache_ram=int(self.settings.get('cache_ram_mib',8192))
        checkpoints=int(self.settings.get('ctx_checkpoints',32))
        batch=int(self.hardware['n_batch']);ubatch=int(self.hardware['n_ubatch'])
        if pathlib.Path(self.clip_path).is_file():
            ubatch = max(2048, ubatch)
            batch = max(batch, ubatch)
        if cache_ram < -1 or checkpoints < 0 or not 1 <= ubatch <= batch:
            raise ValueError('Invalid MTP cache limits or batch sizes')
        args=[str(executable),'-m',self.model_path,'--host','127.0.0.1','--port',str(self.port),
              '-c',str(self.hardware['n_ctx']),'-np','1','-ngl',str(999 if self.hardware['n_gpu_layers']==-1 else self.hardware['n_gpu_layers']),
              '-b',str(batch),'-ub',str(ubatch),'-t',str(self.hardware.get('n_threads',6)),
              '-fa','on' if self.hardware.get('flash_attn',True) else 'off','-ctk','f16','-ctv','f16',
              '--fit','off','--no-context-shift','--jinja','--reasoning',self.settings.get('reasoning','off'),'--no-ui',
              '--cache-ram',str(cache_ram),'--ctx-checkpoints',str(checkpoints),
              '--spec-type',spec_type]
        if spec_type!='none':
            args+=['--spec-draft-n-max',str(self.settings.get('draft_tokens',3))]
            if draft is not None:args+=['-md',str(draft),'-ngld','999']
        if self.hardware.get('swa_full',False):args+=['--swa-full']
        if pathlib.Path(self.clip_path).is_file():args+=['--mmproj',self.clip_path]
        if self.settings.get('api_key'):args+=['--api-key',self.settings['api_key']]
        return args
    def start(self):
        args=self.command()
        executable=pathlib.Path(args[0])
        with socket.socket() as probe:
            port_busy = (probe.connect_ex(('127.0.0.1',self.port))==0)
        if port_busy:raise BackendUnavailable('The local inference port is already occupied; choose a free port or stop its owner.')
        logs=self.root/'logs';logs.mkdir(exist_ok=True)
        self.log=(logs/f'mtp-{time.time_ns()}.log').open('w',encoding='utf-8')
        self.process=subprocess.Popen(args,stdout=self.log,stderr=subprocess.STDOUT,cwd=executable.parent,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        deadline=time.monotonic()+float(self.settings.get('startup_timeout',45))
        transport=HttpTransport(self.url,api_key=self.settings.get('api_key'))
        while time.monotonic()<deadline:
            if self.process.poll() is not None:raise BackendUnavailable('MTP server exited during startup')
            try:
                if transport.json('/health',timeout=1).get('status')=='ok':return
            except (BackendUnavailable,BackendRequestError):pass
            time.sleep(.25)
        raise BackendUnavailable('MTP startup timed out')
    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=10)
        if self.log is not None:self.log.close();self.log=None

class MtpBackend:
    _v6_remote_backend=True
    def __init__(self,root,settings,model_path,clip_path,hardware,fallback_loader,server=None,transport=None):
        self.root=pathlib.Path(root);self.settings=settings;self.model_path=str(model_path);self.clip_path=str(clip_path);self.hardware=hardware
        self._fallback_loader=fallback_loader;self._fallback=None;self._lock=threading.RLock();self._token_model=None
        self.chat_handler=None;self._mode='mtp';self._decode_tokens=0;self._decode_ms=0.;self.last_timings={};self.events=[]
        self.server=server or ManagedServer(root,settings,model_path,clip_path,hardware)
        self.transport=transport or HttpTransport(self.server.url,float(settings.get('request_timeout',120)),settings.get('api_key'))
        atexit.register(self.close)
        try:
            if not settings.get('enabled',False):raise BackendUnavailable('MTP disabled by configuration')
            self.server.start()
        except Exception as exc:self._activate_fallback(type(exc).__name__)
    @property
    def backend_name(self):return ('llama.cpp' if self.settings.get('spec_type')=='none' else 'MTP' if self.settings.get('spec_type','draft-mtp')=='draft-mtp' else 'Speculative draft') if self._mode=='mtp' else 'Original Python'
    def n_ctx(self):return int(self.hardware['n_ctx'])
    def __getattr__(self,name):
        fallback=self.__dict__.get('_fallback')
        if fallback is not None:return getattr(fallback,name)
        raise AttributeError(name)
    def _activate_fallback(self,reason):
        if self._mode=='python':return
        # Only this process's managed server is stopped; never kill an unrelated listener.
        self.server.stop()
        if self.settings.get('require_native'):
            raise BackendUnavailable('The configured llama.cpp model setup could not run. Check the model, matching projector/draft, context and logs; no Gemma-specific fallback was used.')
        if self._token_model is not None:self._token_model.close();self._token_model=None
        self._mode='python'
        self._v6_token_counts={}
        self.events.append({'event':'fallback','reason':reason,'time':time.time()})
        print(f'[Backend] MTP unavailable ({reason}); loading the original Python engine.',flush=True)
        self._fallback=self._fallback_loader()
    def _original(self):
        if self._fallback is None:raise RuntimeError('Original engine failed to load')
        return self._fallback
    def _media_handler(self,model):
        if self.chat_handler is not None:return self.chat_handler
        from helpers.multimodal_helpers import CustomGemma4ChatHandler
        self.chat_handler=CustomGemma4ChatHandler(self.clip_path,verbose=False)
        return self.chat_handler
    def _sync_handler(self,messages):
        model=self._original();model.chat_handler=self._media_handler(model) if has_media(messages) else None
        return model
    def _timings(self,chunk):
        value=chunk.get('timings') or {}
        if value:
            self.last_timings=value;self._decode_tokens+=int(value.get('predicted_n',0));self._decode_ms+=float(value.get('predicted_ms',0))
    def decode_snapshot(self):
        if self._mode=='mtp':return self._decode_tokens,self._decode_ms
        from helpers.response_metrics import decode_snapshot
        return decode_snapshot(self._original())
    @staticmethod
    def _tokens(result):
        tokens=result.get('tokens') if isinstance(result,dict) else None
        if not isinstance(tokens,list) or any(not isinstance(t,int) for t in tokens):raise BackendUnavailable('Invalid MTP tokenization')
        return tokens
    def tokenize(self,text,add_bos=True,special=False):
        with self._lock:
            if self._mode=='python':return self._original().tokenize(text,add_bos=add_bos,special=special)
            try:return self._tokens(self.transport.json('/tokenize',{'content':text.decode('utf-8') if isinstance(text,bytes) else text,'add_special':add_bos,'parse_special':special}))
            except (BackendUnavailable, KeyError, TypeError) as exc:
                self._activate_fallback(type(exc).__name__);return self._original().tokenize(text,add_bos=add_bos,special=special)
    def count_chat_tokens(self,messages):
        with self._lock:
            if self._mode=='python':
                from helpers.context_manager import _count_prompt_tokens_uncached
                return _count_prompt_tokens_uncached(messages,self._sync_handler(messages))
            try:
                if has_media(messages):
                    if self.settings.get('generic'):
                        # Ask this model's own multimodal backend for exact
                        # prompt usage; never tokenize Qwen/DeepSeek as Gemma.
                        probe=self.transport.json('/v1/chat/completions',dict(messages=native_messages(messages),max_tokens=1,temperature=0,stream=False,cache_prompt=True))
                        count=probe.get('usage',{}).get('prompt_tokens')
                        if type(count) is not int or count<1:raise BackendUnavailable('Native media token usage is unavailable')
                        return count
                    # Vocab-only CPU model supplies native media preflight, not a second GPU model.
                    if self._token_model is None:
                        from llama_cpp import Llama
                        self._token_model=Llama(model_path=self.model_path,vocab_only=True,n_gpu_layers=0,verbose=False)
                    from helpers.multimodal_helpers import CustomGemma4ChatHandler
                    handler=CustomGemma4ChatHandler(self.clip_path,verbose=False,use_gpu=False)
                    return handler.count_prompt_tokens(self._token_model,messages)
                rendered=self.transport.json('/apply-template',{'messages':messages})['prompt']
                return len(self._tokens(self.transport.json('/tokenize',{'content':rendered,'add_special':True,'parse_special':True})))
            except (BackendUnavailable, KeyError, TypeError, RuntimeError) as exc:
                self._activate_fallback(type(exc).__name__)
                from helpers.context_manager import _count_prompt_tokens_uncached
                return _count_prompt_tokens_uncached(messages,self._sync_handler(messages))
    def create_chat_completion(self,*args,**kwargs):
        if args:
            if len(args)!=1 or 'messages' in kwargs:raise TypeError('Pass messages once')
            kwargs['messages']=args[0]
        if kwargs.get('stream'):
            def generate():
                with self._lock:
                    if self._mode=='python':yield from self._sync_handler(kwargs['messages']).create_chat_completion(**kwargs);return
                    body=dict(kwargs,messages=native_messages(kwargs['messages']),stream_options={'include_usage':True})
                    if body.get('max_tokens') is None or (isinstance(body.get('max_tokens'), int) and body['max_tokens'] <= 0):
                        body.pop('max_tokens', None)
                    emitted=False
                    try:
                        for chunk in self.transport.stream(body):
                            self._timings(chunk)
                            if not chunk.get('choices'):continue
                            delta=chunk['choices'][0].get('delta',{})
                            emitted=emitted or bool(delta.get('content') or delta.get('tool_calls'))
                            yield chunk
                    except BackendUnavailable as exc:
                        self._activate_fallback(type(exc).__name__)
                        if emitted:raise MtpStreamInterrupted('MTP interrupted after partial output; discard it before retrying.') from exc
                        yield from self._sync_handler(kwargs['messages']).create_chat_completion(**kwargs)
            return generate()
        with self._lock:
            if self._mode=='python':return self._sync_handler(kwargs['messages']).create_chat_completion(**kwargs)
            try:
                body=dict(kwargs,messages=native_messages(kwargs['messages']))
                if body.get('max_tokens') is None or (isinstance(body.get('max_tokens'), int) and body['max_tokens'] <= 0):
                    body.pop('max_tokens', None)
                result=self.transport.json('/v1/chat/completions',body)
                if not isinstance(result,dict) or not result.get('choices') or not isinstance(result['choices'][0].get('message'),dict):raise BackendUnavailable('Invalid MTP completion')
                self._timings(result);return result
            except BackendUnavailable as exc:
                self._activate_fallback(type(exc).__name__);return self._sync_handler(kwargs['messages']).create_chat_completion(**kwargs)
    def close(self):
        with self._lock:
            self.server.stop()
            if self._token_model is not None:self._token_model.close();self._token_model=None
            if self._fallback is not None:self._fallback.close();self._fallback=None

def create_backend(root,app_config,model_path,clip_path,hardware,fallback_loader):
    settings=app_config.get('mtp_backend',{})
    if settings.get('enabled',False):return MtpBackend(root,settings,model_path,clip_path,hardware,fallback_loader)
    return fallback_loader()
