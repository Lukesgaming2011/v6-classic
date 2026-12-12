import asyncio
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel,Field


class MediaControl(BaseModel):
    action:Literal['play','pause','next','previous','seek','shuffle','repeat']
    session_id:str|None=Field(default=None,max_length=100)
    position:float=Field(default=0,ge=0,le=864000)
    expected_title:str|None=Field(default=None,max_length=350)
    expected_artist:str|None=Field(default=None,max_length=200)
    shuffle:bool|None=None
    repeat:Literal['off','one','all']|None=None


class VideoDownload(BaseModel):
    session_id:str=Field(min_length=1,max_length=100)
    expected_video_id:str|None=Field(default=None,pattern=r'^[A-Za-z0-9_-]{11}$')


class MediaHandoff(BaseModel):
    expected_title:str=Field(min_length=1,max_length=350)
    expected_artist:str=Field(default='',max_length=200)


class PhoneMirror(BaseModel):
    action:Literal['start','stop']='start'


class DownloadSettings(BaseModel):
    folder:str=Field(default='',max_length=2000)


class DownloadAwareness(BaseModel):
    enabled:bool=Field(strict=True)


def mount(app):
    from helpers.media_worker_client import request
    from helpers.browser_media import enrich
    from helpers.phone_media_details import desktop_cover
    from .video_downloads import VideoDownloads
    def media_request(action,value=None):
        result=request(action,value)
        if action=='now_playing':
            result=enrich(result)
            for session in result['sessions']:
                if session.get('source')=='Supersonic' and not session.get('artwork'):
                    session['artwork']=desktop_cover(session)
        return result
    app.state.media_request=media_request
    downloads=VideoDownloads(app.state.store.root);app.state.video_downloads=downloads
    from helpers.nas_music import library
    from helpers import phone_media
    @app.get('/api/media/library')
    async def library_status(session_id:str):
        session=await asyncio.to_thread(find,session_id)
        if session_id=='phone:symfonium':session=dict(await asyncio.to_thread(phone_media.execute,{'action':'status'}),kind='music')
        if not session or session.get('kind')!='music':return {'state':'unknown','label':'No selected song'}
        return await asyncio.to_thread(library.lookup,session.get('title',''),session.get('artist',''))
    @app.get('/api/media/phone')
    async def phone_status():return await asyncio.to_thread(phone_media.execute,{'action':'status'})
    @app.post('/api/media/phone')
    async def phone_control(body:MediaControl):
        if body.action in ('shuffle','repeat'):raise HTTPException(409,'Symfonium does not expose this control to V6.')
        return await asyncio.to_thread(phone_media.execute,body.model_dump())
    @app.post('/api/media/play-on-pc')
    async def play_on_pc(body:MediaHandoff):
        from helpers.media_handoff import execute
        return await asyncio.to_thread(execute,body.model_dump())
    @app.post('/api/media/phone-mirror')
    async def phone_mirror(body:PhoneMirror):
        from helpers.phone_mirror import execute
        return await asyncio.to_thread(execute,body.action)
    @app.get('/api/media/phone-mirror')
    async def phone_mirror_status():
        from helpers.phone_mirror import execute
        return await asyncio.to_thread(execute,'status')
    @app.get('/api/transcodes')
    async def transcodes():
        jobs=await asyncio.to_thread(app.state.transcodes.list)
        return {'jobs':[{k:v for k,v in job.items() if k not in ('payload','pid','process_created')} for job in jobs]}
    @app.post('/api/transcodes/{key}/cancel')
    async def cancel_transcode(key:str):
        try:
            job=await asyncio.to_thread(app.state.transcodes.cancel,key)
            return {'id':job['id'],'state':job['state'],'cancel_requested':True}
        except ValueError as exc:raise HTTPException(404,str(exc))
    @app.get('/api/media/download-settings')
    async def download_settings():return await asyncio.to_thread(downloads.get_settings)
    @app.post('/api/media/download-settings')
    async def save_download_settings(body:DownloadSettings):return await asyncio.to_thread(downloads.set_settings,body.folder)
    @app.post('/api/media/download-awareness')
    async def download_awareness(body:DownloadAwareness):return await asyncio.to_thread(downloads.set_awareness,body.enabled)
    @app.get('/api/media/download-activity')
    async def download_activity():return {'items':await asyncio.to_thread(downloads.recent_activity,'download',5)}
    @app.delete('/api/media/download-activity')
    async def clear_download_activity():
        await asyncio.to_thread(downloads.clear_activity)
        return {'items':await asyncio.to_thread(downloads.recent_activity,'download',5)}
    @app.get('/api/now-playing')
    async def status():return await asyncio.to_thread(app.state.media_request,'now_playing')
    @app.post('/api/now-playing/control')
    async def control(body:MediaControl):return await asyncio.to_thread(app.state.media_request,'session_control',body.model_dump())
    def find(key):
        state=app.state.media_request('now_playing')
        return next((s for s in state.get('sessions',[]) if s['id']==key),None)
    @app.get('/api/now-playing/lyrics')
    async def lyrics(session_id:str,expected_title:str,expected_artist:str):
        from helpers.now_playing_lyrics import lookup

        if session_id=='phone:symfonium':
            phone=await asyncio.to_thread(phone_media.execute,{'action':'status'})
            session={**phone,'kind':'music'} if phone.get('active') else None
        else:
            session=await asyncio.to_thread(find,session_id)
        if (not session or session.get('kind')!='music' or session.get('position_observed') is False
                or session.get('title')!=expected_title or session.get('artist','')!=expected_artist):
            return {'lines':[]}
        return {'lines':await asyncio.to_thread(lookup,session)}
    @app.get('/api/now-playing/video')
    async def video(session_id:str):
        session=await asyncio.to_thread(find,session_id)
        result=await asyncio.to_thread(downloads.candidate,session)
        if result.get('video'):result['video']={k:v for k,v in result['video'].items() if k!='artwork'}
        if result.get('job'):result['job']=downloads.public(result['job'])
        return result
    @app.post('/api/now-playing/download')
    async def download(body:VideoDownload):
        # Reinspect on click; never trust a client URL or a stale recognized title.
        session=await asyncio.to_thread(find,body.session_id)
        candidate=await asyncio.to_thread(downloads.candidate,session,True)
        if not candidate['available']:raise HTTPException(409,candidate['reason'])
        if body.expected_video_id and candidate['video']['video_id']!=body.expected_video_id:
            raise HTTPException(409,'The YouTube address changed. Wait for V6 to verify the new link.')
        # Ensure media did not change during the passive browser inspection.
        if await asyncio.to_thread(find,body.session_id) is None:raise HTTPException(409,'The playing media changed. Refresh and try again.')
        return await asyncio.to_thread(downloads.start,candidate['video'])
    @app.get('/api/now-playing/download/{key}')
    async def job(key:str):return downloads.get(key)

    @app.post('/api/now-playing/download/{key}/cancel')
    async def cancel_download(key: str):
        try:
            return await asyncio.to_thread(downloads.cancel, key)
        except KeyError:
            raise HTTPException(404, 'Download not found')
