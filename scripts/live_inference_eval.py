import sys,pathlib,json,time,subprocess,base64,traceback,re,ast
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from helpers.mtp_backend import create_backend
from helpers.inference_guard import install_context_guard
from helpers.sliding_cache_guard import install_sliding_cache_guard
from helpers.multimodal_helpers import CustomGemma4ChatHandler
from llama_cpp import Llama
cfg=json.loads((ROOT/'config.json').read_text(encoding='utf-8-sig'))
hw=dict(n_ctx=16384,n_gpu_layers=-1,n_batch=2048,n_ubatch=512,n_threads=6,flash_attn=True)
report={'tests':[]};OUT=ROOT/'logs/inference_eval.json'
def save():OUT.write_text(json.dumps(report,indent=2),encoding='utf-8')
def gpu():return subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,memory.free','--format=csv,noheader'],text=True).strip()
def original():
 report['fallback_load_gpu_before']=gpu()
 return install_sliding_cache_guard(Llama(model_path=str(ROOT/'models/gemma-4-12b-it-Q4_K_M.gguf'),n_gpu_layers=-1,n_ctx=16384,n_batch=2048,n_ubatch=512,n_threads=6,flash_attn=True,swa_full=False,verbose=False))
began=time.perf_counter();model=create_backend(ROOT,cfg,ROOT/'models/gemma-4-12b-it-Q4_K_M.gguf',ROOT/'models/mmproj-BF16.gguf',hw,original)
report['backend_start_s']=time.perf_counter()-began;report['backend']=model.backend_name;report['gpu_mtp']=gpu();save()
install_context_guard(model)
def request(kind,messages,limit=160,stream=True):
 test={'kind':kind,'backend_before':model.backend_name};report['tests'].append(test);began=time.perf_counter();text=''
 try:
  result=model.create_chat_completion(messages=messages,max_tokens=limit,temperature=0,stream=stream)
  if stream:
   for chunk in result:
    content=chunk['choices'][0].get('delta',{}).get('content') or ''
    if content and 'ttft_s' not in test:test['ttft_s']=time.perf_counter()-began
    text+=content
  else:text=result['choices'][0]['message']['content']
  test.update(total_s=time.perf_counter()-began,text=text,backend_after=model.backend_name,context_stats=model._v6_last_context_stats)
  test['native_timings']=model.last_timings if model.backend_name=='MTP' else {}
  if kind=='coding':
   blocks=re.findall(r'```(?:python)?\s*(.*?)```',text,re.S)
   try:ast.parse(blocks[0]);test['syntax_passed']=True
   except (SyntaxError,IndexError):test['syntax_passed']=False
   test['behavior_tested']=False
  elif kind=='grounded_settings':test['fact_check_passed']='16384' in text and '3' in text and 'src-' in text
  elif kind=='image':test['fact_check_passed']=all(word in text.lower() for word in ('red','square','blue','circle'))
  elif kind=='audio':test['fact_check_passed']=re.sub(r'[^a-z ]','',text.lower()).strip()=='the blue bicycle is parked beside the yellow house'
  elif kind=='video_frames':test['fact_check_passed']='right' in text.lower() and ('green' in text.lower() or 'circle' in text.lower())
  elif kind=='fallback_repeat':test['fact_check_passed']=text.strip()=='15' 
 except Exception as exc:test.update(error=repr(exc),traceback=traceback.format_exc(),total_s=time.perf_counter()-began)
 save();print('LIVE',kind,json.dumps({k:v for k,v in test.items() if k not in ('text','traceback','context_stats') }),flush=True)
 return test
try:
 request('coding',[{'role':'user','content':'Write a simple Python function using collections.Counter to return the three most frequent words from text, ignoring case. Include an example. Do not call tools.'}],384)
 request('grounded_settings',[{'role':'user','content':'What are V6 context, MTP draft tokens, and batch settings? Cite the supplied local evidence.'}],220,False)
 fixture=ROOT/'tests/fixtures/inference'
 image='data:image/png;base64,'+base64.b64encode((fixture/'shapes.png').read_bytes()).decode()
 request('image',[{'role':'user','content':[{'type':'text','text':'Describe the visible shapes and colors briefly.'},{'type':'image_url','image_url':{'url':image}}]}],80)
 import wave,array
 with wave.open(str(fixture/'speech.wav'),'rb') as w:
  raw=w.readframes(w.getnframes());rate=w.getframerate();width=w.getsampwidth()
 import numpy as np,librosa
 samples=np.frombuffer(raw,dtype=np.int16).astype(np.float32)/32768
 if rate!=16000:samples=librosa.resample(samples,orig_sr=rate,target_sr=16000)
 audio='data:audio/wav;base64,'+base64.b64encode(b'RAW_AUDIO_FLOATS:'+samples.tobytes()).decode()
 request('audio',[{'role':'user','content':[{'type':'text','text':'Transcribe this short audio.'},{'type':'image_url','image_url':{'url':audio}}]}],100)
 import cv2
 cap=cv2.VideoCapture(str(fixture/'motion.mp4'));frames=[]
 for pos in (0,8,16):
  cap.set(cv2.CAP_PROP_POS_FRAMES,pos);ok,frame=cap.read()
  if ok:
   ok,buf=cv2.imencode('.jpg',frame);frames.append({'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+base64.b64encode(buf).decode()}})
 cap.release()
 request('video_frames',[{'role':'user','content':[{'type':'text','text':'Describe how the object moves across these video frames.'}]+frames}],100)
 # Execute read-only tool paths through the installed tool executor.
 from tools.search_project_evidence import execute as search
 from tools.verify_code import execute as verify
 report['evidence_tool']=json.loads(search({'query':'urllib.request.urlopen signature'}))
 report['verification_tool']=json.loads(verify({'path':'helpers/mtp_backend.py'}));save()
 if model.backend_name!='MTP':raise RuntimeError('MTP failed before forced fallback test')
 report['killed_owned_server_pid']=model.server.process.pid
 model.server.process.terminate();model.server.process.wait(timeout=15)
 request('forced_server_failure',[{'role':'user','content':'Reply with one brief friendly greeting.'}],40,False)
 report['gpu_fallback']=gpu();report['fallback_events']=model.events
 request('fallback_repeat',[{'role':'user','content':'What is 7 plus 8? Give only the number.'}],20,False)
finally:
 model.close();report['gpu_after_close']=gpu();save()
if any(t.get('error') or t.get('fact_check_passed') is False or t.get('syntax_passed') is False for t in report['tests']):raise SystemExit(1)
if report['tests'][-1]['backend_after']!='Original Python':raise SystemExit(1)
