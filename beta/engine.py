"""Own one authenticated V6 API subprocess, started only on demand."""
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import httpx

ROOT=Path(__file__).resolve().parents[1]


class Engine:
    def __init__(self, data_root=None):
        from .models import ModelCatalog
        settings = Path(data_root) if data_root is not None else ROOT/'data/beta'
        self.catalog=ModelCatalog(ROOT,settings/'models.json')
        self.log_dir = settings/'logs' if data_root is not None else ROOT/'logs/beta'
        self.process=None;self.log=None;self.lock=asyncio.Lock()
        self.loaded_model_id=None
        self.loaded_reasoning=None
        self.loaded_context=None
        self.loaded_options=None
        self.token=secrets.token_urlsafe(48)
        self.url=os.environ.get('V6_BETA_API_URL','')
        if self.url:
            from urllib.parse import urlparse
            parsed=urlparse(self.url)
            if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1'):
                raise ValueError('Beta connects only to a local V6 API')
            self.url=self.url.rstrip('/')
            self.token=os.environ.get('V6_API_TOKEN','')
            if len(self.token)<32: raise ValueError('Existing API connection needs its V6_API_TOKEN')
        self.external=bool(self.url)

    @property
    def headers(self): return {'Authorization':'Bearer '+self.token}

    @property
    def model(self): return None if self.external else self.catalog.current()

    async def select_model(self, key):
        async with self.lock:
            if self.external: raise RuntimeError('Model selection is managed by the connected API')
            self.catalog.get(key)
            current=self.model
            if current and current['id']==key:return self.catalog.select(key)
            await self.close()
            self.process=None;self.log=None;self.url=''
            return self.catalog.select(key)

    async def remove_model(self,key):
        async with self.lock:
            if self.external:raise RuntimeError('Model selection is managed by the connected API')
            self.catalog.get(key)
            if self.loaded_model_id==key:
                await self.close();self.process=None;self.log=None;self.url=''
            self.catalog.remove(key)

    async def set_context(self,key,tokens):
        async with self.lock:
            if self.external:raise RuntimeError('Context is managed by the connected API')
            from helpers.model_context import validate_context
            item=self.catalog.get(key);validate_context(item['path'],tokens)
            if self.loaded_model_id==key and self.catalog.context_info(key)['selected']!=tokens:
                await self.close();self.process=None;self.log=None;self.url=''
            return self.catalog.set_context(key,tokens)

    async def set_options(self,key,options):
        async with self.lock:
            if self.external:raise RuntimeError('Model setup is managed by the connected API')
            validated=self.catalog.validate_options(key,options)
            item=self.catalog.get(key)
            if self.loaded_model_id==key and item['options']!=validated:
                await self.close();self.process=None;self.log=None;self.url=''
            return self.catalog.set_options(key,validated)

    def training_running(self):
        import psutil
        jobs=sorted((ROOT/'logs/weight-training').glob('*/status.json'),reverse=True)
        if jobs:
            try:
                job=json.loads(jobs[0].read_text(encoding='utf-8-sig'))
                return job.get('status') in ('downloading','preflight','training-and-evaluation') and psutil.pid_exists(job.get('process_id',0))
            except (OSError,ValueError): pass
        return False

    async def status(self):
        if not self.url:
            return dict(state='training',label='Local training is using the GPU') if self.training_running() else dict(state='offline',label='Model is resting')
        try:
            async with httpx.AsyncClient(timeout=2,trust_env=False) as client:
                response=await client.get(self.url+'/health',headers=self.headers);response.raise_for_status()
                data=response.json()
            if data.get('model_error'):return dict(state='error',label='Model could not load: '+str(data['model_error'])[:700])
            return dict(state='ready' if data.get('model_ready') else 'loading',
                        label='V6 is ready' if data.get('model_ready') else 'Loading local model',
                        temporary_chat=data.get('temporary_chat',False))
        except Exception:
            return dict(state='offline',label='Local model is offline')

    async def start(self, model=None, context=None):
        async with self.lock:
            if self.external: return await self.status()
            requested=model or self.model
            if not requested:raise RuntimeError('No local GGUF model is available. Add one in Model settings.')
            tokens=context if context is not None else self.catalog.context_info(requested['id'])['selected']
            if self.process and self.process.poll() is None:
                if (requested['id'],requested['options'],tokens)==(self.loaded_model_id,self.loaded_options,self.loaded_context):
                    status=await self.status()
                    if status['state']!='error':return status
                await self.close();self.process=None;self.log=None;self.url=''
            # The earlier training request owns the next GPU session as well as the download.
            if self.training_running():
                raise RuntimeError('The local training job is still running. Chat can connect after it finishes.')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0));mtp_port=probe.getsockname()[1]
            self.url=f'http://127.0.0.1:{port}'
            folder=self.log_dir;folder.mkdir(parents=True,exist_ok=True)
            if self.log: self.log.close()
            self.log=(folder/'model-api.log').open('a',encoding='utf-8')
            env=dict(os.environ,V6_API_TOKEN=self.token,V6_API_HOST='127.0.0.1',V6_API_MTP_PORT=str(mtp_port),PYTHONUNBUFFERED='1')
            if getattr(self,'agent_data_root',None):
                env['V6_AGENT_DATA_ROOT']=str(self.agent_data_root)
            if getattr(self,'player_url',None):
                env['V6_PLAYER_URL']=self.player_url;env['V6_PLAYER_TOKEN']=self.player_token
            model=requested
            env['V6_API_MODEL_PATH']=model['path']
            env['V6_API_MODEL_ID']=model['id']
            env['V6_API_MODEL_DEFAULT']='1' if model['default'] else '0'
            env['V6_API_MODEL_OPTIONS']=json.dumps(model['options'])
            env['V6_API_CONTEXT_TOKENS']=str(tokens)
            # A dedicated free MTP port avoids colliding with another V6 client.
            # The API itself retains all configured model, memory and tool policies.
            self.process=subprocess.Popen([sys.executable,str(ROOT/'api_server.py'),str(port)],cwd=ROOT,
                env=env,stdout=self.log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.loaded_model_id=model['id']
            self.loaded_reasoning=model['options']['reasoning']
            self.loaded_context=tokens
            self.loaded_options=dict(model['options'])
            return dict(state='loading',label='Starting V6 locally')

    async def ensure_ready(self, model=None, context=None):
        await self.start(model or self.model,context)
        for _ in range(180):
            status=await self.status()
            if status['state']=='ready': return
            if status['state']=='error':raise RuntimeError(status['label'])
            if self.process and self.process.poll() is not None:
                raise RuntimeError('V6 could not start. See logs/beta/model-api.log.')
            await asyncio.sleep(1)
        raise RuntimeError('The local model is taking longer than expected to load. Try again shortly.')

    async def close(self):
        if self.process and self.process.poll() is None:
            import psutil
            try: children=[p for p in psutil.Process(self.process.pid).children(recursive=True) if p.name().lower()=='llama-server.exe']
            except psutil.Error: children=[]
            self.process.terminate()
            try: await asyncio.to_thread(self.process.wait,10)
            except subprocess.TimeoutExpired:
                self.process.kill();await asyncio.to_thread(self.process.wait,10)
            for child in children:
                try: child.terminate()
                except psutil.Error: pass
            if children: await asyncio.to_thread(psutil.wait_procs,children,timeout=10)
        if self.log: self.log.close()
        self.loaded_model_id=None
        self.loaded_reasoning=None
        self.loaded_context=None
        self.loaded_options=None
