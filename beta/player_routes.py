import asyncio
import mimetypes
from pathlib import Path
import secrets
import uuid
from typing import Literal
from fastapi import HTTPException,Request,UploadFile,File
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from .player import AUDIO,VIDEO


class FolderInput(BaseModel):
    path:str=Field(min_length=1,max_length=2000)
    recursive:bool=False
class CommandInput(BaseModel):
    action:Literal['play','pause','stop','next','previous','seek','volume','status']
    target:str=Field(default='',max_length=500)
    value:float=Field(default=0,ge=0,le=864000)
class ClientInput(BaseModel):client:str=Field(min_length=1,max_length=80)
class AckInput(ClientInput):
    id:str=Field(min_length=1,max_length=50)
    state:dict
    error:str|None=Field(default=None,max_length=500)
class StateInput(ClientInput):state:dict


def mount(app,library,commands):
    @app.get('/api/player/library')
    def items():return library.items()
    @app.post('/api/player/folders')
    async def folder(body:FolderInput):
        try:return await asyncio.to_thread(library.scan,body.path,body.recursive)
        except OSError as exc:raise HTTPException(400,'The media folder could not be read') from exc
    @app.post('/api/player/upload')
    async def upload(file:UploadFile=File(...)):
        name=Path((file.filename or '').replace('\\','/')).name
        suffix=Path(name).suffix.lower()
        if suffix not in AUDIO|VIDEO:raise HTTPException(400,'Choose an audio or video file')
        path=library.files/(uuid.uuid4().hex+suffix);size=0
        try:
            with path.open('wb') as output:
                while chunk:=await file.read(1024*1024):
                    size+=len(chunk)
                    if size>256*1024*1024:raise HTTPException(413,'Use Add folder for files larger than 256 MB')
                    output.write(chunk)
            if not size:raise HTTPException(400,'This file is empty')
            return dict(id=library.add(path,Path(name).stem))
        except Exception:path.unlink(missing_ok=True);raise
        finally:await file.close()
    @app.get('/api/player/files/{key}')
    def file(key:str):
        path=library.file(key)
        return FileResponse(path,media_type=mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
    @app.post('/api/player/claim')
    async def claim(body:ClientInput):commands.claim(body.client);return {'controller':True}
    @app.post('/api/player/state')
    async def state(body:StateInput):
        if commands.client==body.client:commands.state=body.state
        return {'ok':commands.client==body.client}
    @app.get('/api/player/events')
    async def events(client:str=''):
        if not client or len(client)>80:raise HTTPException(400,'Player client required')
        return commands.events(client)
    @app.post('/api/player/ack')
    async def ack(body:AckInput):return dict(accepted=commands.acknowledge(body.client,body.id,body.state,body.error))
    @app.post('/api/player/command')
    async def command(body:CommandInput):
        if body.action=='status':
            active=bool(commands.client and __import__('time').monotonic()-commands.seen<=8)
            return dict(status='success' if active else 'error',verified=active,state=commands.state,error=None if active else 'Open the V6 workspace player first')
        payload=body.model_dump()
        if body.action=='volume' and body.value>1:raise HTTPException(400,'Volume must be between 0 and 1')
        if body.action=='play' and body.target:
            matches=[m for m in library.items() if m['available'] and (body.target==m['id'] or body.target.casefold() in m['title'].casefold())]
            if not matches:return dict(status='error',verified=False,error='No matching item in the V6 Media library. Add files or a folder first.')
            payload['track_id']=matches[0]['id']
        return await commands.command(payload)
