import json
from pathlib import Path
import uuid
from fastapi import HTTPException
from pydantic import BaseModel,Field
from helpers.persistent_lock import PersistentLock

NAMES={'quick':'Quick chat','coding':'Coding','images':'Images & media'}


class Profiles:
    def __init__(self,path,engine):self.path=Path(path);self.engine=engine;self.lock=PersistentLock(str(self.path)+'.lock')
    def read(self):
        try:
            data=json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data,dict) and isinstance(data.get('models',{}),dict) else dict(models={},active=None)
        except (OSError,ValueError):return dict(models={},active=None)
    def list(self):
        saved=self.read();models=getattr(self.engine,'catalog',None);items=models.items() if models else []
        default=next((m for m in items if m['default']),next(iter(items),None));quick=next((m for m in items if 'Mini' in m['name']),default);images=next((m for m in items if m['media']),None)
        defaults=dict(quick=quick,coding=default,images=images)
        return [dict(id=key,name=name,model_id=saved.get('models',{}).get(key) or (defaults[key]['id'] if defaults[key] else None),requires_media=key=='images',active=saved.get('active')==key and getattr(self.engine,'model',None) is not None and self.engine.model['id']==saved.get('models',{}).get(key)) for key,name in NAMES.items()]
    def save(self,key,model,active=False):
        with self.lock:return self._save(key,model,active)
    def _save(self,key,model,active=False):
        if key not in NAMES:raise KeyError('Profile not found')
        if not hasattr(self.engine,'catalog'):raise HTTPException(409,'Model profiles are unavailable for this connection')
        item=self.engine.catalog.get(model)
        if key=='images' and not item['media']:raise ValueError('The Images profile needs a model with media support')
        saved=self.read();saved.setdefault('models',{})[key]=model
        if active:saved['active']=key
        self.path.parent.mkdir(parents=True,exist_ok=True);tmp=self.path.with_suffix('.'+uuid.uuid4().hex+'.tmp');tmp.write_text(json.dumps(saved,indent=2),encoding='utf-8');tmp.replace(self.path)
        return self.list()


class ProfileInput(BaseModel):model_id:str=Field(min_length=1,max_length=100)


def mount(app,profiles,select):
    @app.get('/api/profiles')
    def list_profiles():return profiles.list()
    @app.post('/api/profiles/{key}')
    def save(key:str,body:ProfileInput):return profiles.save(key,body.model_id)
    @app.post('/api/profiles/{key}/apply')
    async def apply(key:str):
        profile=next((p for p in profiles.list() if p['id']==key),None)
        if not profile or not profile['model_id']:raise HTTPException(409,'Assign an available model to this profile first')
        await select(profile['model_id']);profiles.save(key,profile['model_id'],True)
        return dict(profile=key,model_id=profile['model_id'])
