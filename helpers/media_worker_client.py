"""Keep native WinRT media faults outside the assistant process."""
import atexit,json,pathlib,queue,subprocess,sys,threading,time
ROOT=pathlib.Path(__file__).resolve().parents[1]
class MediaWorkerClient:
 def __init__(self,root=ROOT,timeout=3):
  self.root=pathlib.Path(root);self.timeout=timeout;self.lock=threading.RLock();self.process=None;self.log=None;self.responses=None;self.cached=None;self.cache_until=0;self.failures=0
  atexit.register(self.close)
 def close(self):
  with self.lock:
   p=self.process;self.process=None
   if p is not None:
    if p.poll() is None:
     p.terminate()
     try:p.wait(timeout=2)
     except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)
    for stream in (p.stdin,p.stdout):
     if stream is not None:stream.close()
   if self.log is not None:self.log.close();self.log=None
 def start(self):
  logs=self.root/'logs';logs.mkdir(exist_ok=True);self.log=(logs/'media_worker.log').open('a',encoding='utf-8')
  self.process=subprocess.Popen([sys.executable,'-u',str(self.root/'helpers/media_worker.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),cwd=self.root)
  self.responses=queue.Queue();p=self.process;responses=self.responses
  def reader():
   try:
    for line in p.stdout:responses.put(line)
   except (OSError,ValueError):pass
   finally:responses.put(None)
  threading.Thread(target=reader,daemon=True,name='MediaWorkerOutput').start()
 def request(self,action,value=None):
  with self.lock:
   readonly=action in ('status','now_playing');structured=action in ('status','now_playing','session_control')
   if readonly and getattr(self,'cache_action',None)==action and self.cached is not None and time.monotonic()<self.cache_until:return dict(self.cached)
   if self.failures>=3:
    return self.failure(action,'Native media controller disabled after repeated failures; restart V6 to retry.')
   if not readonly:self.cached=None;self.cache_until=0
   try:
    if self.process is None or self.process.poll() is not None:self.close();self.start()
    self.process.stdin.write(json.dumps({'action':action,'value':value})+'\n');self.process.stdin.flush()
    wait_timeout=max(self.timeout,6) if action=='session_control' and (value or {}).get('action') in ('next','previous') else self.timeout
    line=self.responses.get(timeout=wait_timeout)
    if line is None:raise RuntimeError('Native media worker exited unexpectedly; exit code '+str(self.process.poll())+'.')
    response=json.loads(line)
    result=response['result']
    if not response.get('ok') or (structured and not isinstance(result,dict)) or (not structured and not isinstance(result,str)):raise RuntimeError('Invalid media worker response.')
    self.failures=0
    if readonly:self.cached=dict(result);self.cache_action=action;self.cache_until=time.monotonic()+1
    else:self.cached=None;self.cache_until=0
    return result
   except (OSError,ValueError,KeyError,TypeError,RuntimeError,queue.Empty) as exc:
    reason='Media worker timed out.' if isinstance(exc,queue.Empty) else str(exc)
    try:
     if self.log is not None:self.log.write(time.strftime('%Y-%m-%d %H:%M:%S')+' '+reason+'\n');self.log.flush()
    except OSError:pass
    self.failures+=1;self.close();result=self.failure(action,reason)
    if readonly:self.cached=dict(result);self.cache_action=action;self.cache_until=time.monotonic()+5
    return result
 @staticmethod
 def failure(action,reason):
  if action in ('status','now_playing'):return {'active':False,'status':'Unavailable','title':'','artist':'','sessions':[],'current':None,'error':reason}
  if action=='session_control':return dict(status='error',verified=False,error='Media command outcome is unknown. Check the player before retrying. '+reason)
  # Never replay an action after a timeout/crash: it may already have executed.
  return 'Error: Media controller unavailable; action outcome is unknown. Check the player before retrying. '+reason
_CLIENT=MediaWorkerClient()
def request(action,value=None):
 result=_CLIENT.request(action,value)
 if action=='session_control' and (value or {}).get('action') in ('next','previous') and isinstance(result,dict):
  from helpers.supersonic_queue import advance_single
  return advance_single(value['action'],value,result,_CLIENT.request)
 return result
