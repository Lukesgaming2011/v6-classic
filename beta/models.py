"""Local GGUF inventory and workspace selection, independent of private config."""
import hashlib
import json
import threading
from pathlib import Path

HAUHAU_MODELS = Path('models/HauhauCS-Gemma4-12B-QAT')
HAUHAU_MODEL = 'Gemma4-12B-QAT-Uncensored-HauhauCS-Balanced-Q4_K_M.gguf'
HAUHAU_PROJECTOR = 'mmproj-Gemma4-12B-QAT-Uncensored-HauhauCS-Balanced-BF16.gguf'
MINI_PROJECTOR = 'mmproj-gemma-4-E2B-it-BF16.gguf'
MINI_MODEL = Path('models/Gemma 4 Mini/gemma-4-E2B-it-Q4_K_M.gguf')
MINI_Q2_MODEL = MINI_MODEL.with_name('Gemma-4-E2B-Uncensored-HauhauCS-Aggressive-Q2_K_P.gguf')

def is_image_encoder(path,meta):
    return (path.name.casefold().startswith('flux2-klein-4b-uncensored-')
            or str(meta.get('general.name','')).casefold()=='flux2 klein 4b uncensored text encoder')


class ModelCatalog:
    def __init__(self, root, settings):
        self.root=Path(root);self.settings=Path(settings)
        try: self.saved=json.loads(self.settings.read_text(encoding='utf-8'))
        except (OSError,ValueError): self.saved={}
        if not isinstance(self.saved,dict):self.saved={}
        self.lock=threading.RLock()
        paths=self.saved.get('paths',[])
        self.extra=[p for p in paths if isinstance(p,str)] if isinstance(paths,list) else []
        self.selected=self.saved.get('selected')
        removed=self.saved.get('removed',[])
        self.removed={key for key in removed if isinstance(key,str)} if isinstance(removed,list) else set()
        self.contexts=self.saved.get('contexts',{}) if isinstance(self.saved.get('contexts',{}),dict) else {}
        self.options=self.saved.get('options',{}) if isinstance(self.saved.get('options',{}),dict) else {}
        self.sampling=self.saved.get('sampling',{}) if isinstance(self.saved.get('sampling',{}),dict) else {}
        self.assets=[p for p in self.saved.get('assets',[]) if isinstance(p,str)] if isinstance(self.saved.get('assets',[]),list) else []
        recent=self.saved.get('recent',[])
        self.recent=list(dict.fromkeys(key for key in recent if isinstance(key,str)))[:3] if isinstance(recent,list) else []
        aliases=self.saved.get('aliases',{})
        self.aliases={key:value for key,value in aliases.items() if isinstance(value,str) and value.strip()} if isinstance(aliases,dict) else {}

    def record(self, path):
        path=self.validate_asset(path)
        if any(word in path.name.lower() for word in ('mmproj','mtp-')):
            raise ValueError('Choose a language model, not a projector or draft model')
        default=path==(self.root/'models/gemma-4-12b-it-Q4_K_M.gguf').resolve()
        mini=path in ((self.root/MINI_MODEL).resolve(),(self.root/MINI_Q2_MODEL).resolve())
        hauhau=path==(self.root/HAUHAU_MODELS/HAUHAU_MODEL).resolve()
        key=hashlib.sha256(str(path).lower().encode()).hexdigest()[:20]
        from helpers.model_context import metadata
        meta=metadata(path);arch=meta.get('general.architecture','unknown')
        if is_image_encoder(path,meta):raise ValueError('Use this text encoder in Settings → AI images.')
        if arch=='qwen_image21':raise ValueError('Add this diffusion model under Settings → AI images.')
        if arch=='clip' or 'draft' in str(arch) or str(arch).endswith('_mtp'):raise ValueError('Choose a language model instead of an auxiliary GGUF')
        options=self.configuration(key,default)
        saved_options=self.options.get(key,{})
        dimension=meta.get(f'{arch}.embedding_length')
        if mini or hauhau:
            def compatible_projector(candidate):
                try:
                    projection=metadata(candidate)
                except (OSError,ValueError):
                    return None
                if dimension and projection.get('general.architecture')=='clip' and (
                        projection.get('clip.vision.projection_dim') or projection.get('clip.audio.projection_dim'))==dimension:
                    return projection
                return None

            if 'projector' not in saved_options or (mini and options['projector'] and not compatible_projector(options['projector'])):
                candidate=path.with_name(MINI_PROJECTOR if mini else HAUHAU_PROJECTOR)
                projection=compatible_projector(candidate)
                options['projector']=''
                options['audio']=False
                if projection:
                    options['projector']=str(candidate)
                    options['audio']=saved_options.get('audio',True) and bool(projection.get('clip.has_audio_encoder') and
                                                                            projection.get('clip.audio.projection_dim')==dimension)
        if str(arch).startswith('gemma') and 'reasoning' not in self.options.get(key,{}):options['reasoning']='off'
        projector=options.get('projector','')
        template=meta.get('tokenizer.chat_template')
        inputs=['text']+(['image','video'] if projector else [])+(['audio'] if projector and options.get('audio') else [])
        original_name=('Gemma 4 · 12B' if default else 'Gemma 4 Mini · E2B Q2 HauhauCS' if path.name==MINI_Q2_MODEL.name else
                       'Gemma 4 Mini · E2B' if mini else
                       'Gemma 4 · 12B HauhauCS QAT' if hauhau else path.stem)
        return dict(id=key,original_name=original_name,
                    name=self.display_name(key,original_name),
                    path=str(path),size=path.stat().st_size,media=bool(projector),default=default,
                    architecture=arch,inputs=inputs,options=options,sampling=self.sampling.get(key,{}),
                    thinking_supported=bool(isinstance(template,str) and 'enable_thinking' in template),
                    embedding_dimension=meta.get(str(arch)+'.embedding_length'),
                    builtin_mtp=any(k.endswith('.nextn_predict_layers') and isinstance(v,int) and v>0 for k,v in meta.items()))

    def display_name(self, key, original_name):
        return self.aliases.get(key,original_name)

    def configuration(self,key,default=False):
        from helpers.model_context import runtime_config
        mtp=runtime_config(self.root).get('mtp_backend',{})
        defaults=dict(family='auto',projector=str(self.root/'models/mmproj-BF16.gguf') if default else '',audio=default,
                      speculation='draft-mtp' if default and mtp.get('enabled',False) else 'none',
                      draft=str(self.root/mtp.get('draft_model','models/mtp-gemma-4-12B-it-BF16.gguf')) if default and mtp.get('enabled',False) else '',
                      draft_tokens=3,reasoning='off' if default else 'auto')
        return {**defaults,**self.options.get(key,{})}

    def asset_items(self):
        paths=set(self.assets)
        directories={self.root/'models',self.root/'models/Gemma 4 Mini',self.root,self.root/HAUHAU_MODELS}
        directories.update(Path(p).parent for p in self.extra)
        for directory in directories:paths.update(str(p) for p in directory.glob('*.gguf'))
        for cfg in self.options.values():paths.update(cfg.get(k,'') for k in ('projector','draft'))
        found=[]
        for path in sorted(paths):
            try:
                p=self.validate_asset(path)
                from helpers.model_context import metadata
                meta=metadata(p)
                if is_image_encoder(p,meta) or meta.get('general.architecture')=='qwen_image21':continue
                projector='mmproj' in p.name.lower() or meta.get('general.architecture')=='clip'
                found.append(dict(path=str(p),name=p.name,kind='projector' if projector else 'draft',size=p.stat().st_size,architecture=meta.get('general.architecture','unknown'),projection_dimension=meta.get('clip.vision.projection_dim') or meta.get('clip.audio.projection_dim')))
            except (OSError,ValueError):continue
        return found

    @staticmethod
    def validate_asset(path):
        path=str(path).strip()
        if len(path)>=2 and path[0]==path[-1] and path[0] in ('"', "'"):
            path=path[1:-1]
        p=Path(path).expanduser()
        if p.suffix.lower()!='.gguf':raise ValueError('Choose a file ending in .gguf')
        p=p.resolve()
        if not p.is_file():raise ValueError('GGUF file not found. Check the full path and confirm the download finished.')
        with p.open('rb') as source:
            if source.read(4)!=b'GGUF':raise ValueError('This file is not a GGUF')
        return p

    def register_asset(self,path):
        p=str(self.validate_asset(path))
        with self.lock:
            if p not in self.assets:self.assets.append(p)
            self.save()
        return self.asset_items()

    def validate_options(self,key,options):
        item=self.get(key)
        if options.get('family') not in ('auto','gemma','qwen','deepseek','llama','mistral','phi','other'):raise ValueError('Unknown model family')
        if options.get('speculation') not in ('none','draft-simple','draft-mtp'):raise ValueError('Unknown acceleration mode')
        if options.get('reasoning','auto') not in ('auto','on','off'):raise ValueError('Unknown reasoning mode')
        if type(options.get('audio')) is not bool:raise ValueError('Audio support must be true or false')
        if type(options.get('draft_tokens')) is not int or not 1<=options['draft_tokens']<=16:raise ValueError('Draft tokens must be 1–16')
        result=dict(options)
        for name in ('projector','draft'):
            result[name]=str(self.validate_asset(options[name])) if options.get(name) else ''
            if result[name]==item['path']:raise ValueError('Use a separate matching projector/draft file, or select built-in MTP')
        if result['projector']:
            from helpers.model_context import metadata
            architecture=metadata(result['projector']).get('general.architecture')
            if architecture and architecture!='clip':raise ValueError('The selected projector is a language model. Choose its matching mmproj GGUF.')
            projector_meta=metadata(result['projector'])
            dimension=projector_meta.get('clip.vision.projection_dim') or projector_meta.get('clip.audio.projection_dim')
            if dimension and item.get('embedding_dimension') and dimension!=item['embedding_dimension']:raise ValueError('This projector’s output size does not match the model. Choose the projector released for this exact model.')
        if result['audio'] and not result['projector']:raise ValueError('Audio input requires a matching audio-capable projector')
        if result['speculation']=='draft-simple' and not result['draft']:raise ValueError('Speculative decoding needs a compatible draft model')
        if result['speculation']=='draft-mtp' and not result['draft'] and not item['builtin_mtp']:raise ValueError('This GGUF does not report built-in MTP heads. Choose its matching MTP draft file.')
        return result

    def set_options(self,key,options):
        options=self.validate_options(key,options)
        with self.lock:self.options[key]=options;self.save()
        return self.get(key)

    def items(self):
        paths=list((self.root/'models').glob('*.gguf'))+list((self.root/'models/Gemma 4 Mini').glob('*.gguf'))
        paths+=list(self.root.glob('*.gguf'))+[Path(p) for p in self.extra]
        paths.append(self.root/HAUHAU_MODELS/HAUHAU_MODEL)
        found={}
        for path in paths:
            try:
                item=self.record(path)
                if item['id'] not in self.removed:found[item['id']]=item
            except (OSError,ValueError): continue
        return sorted(found.values(),key=lambda m:(not m['default'],m['name']))

    def current(self):
        items=self.items()
        return next((m for m in items if m['id']==self.selected),None) or next(iter(items),None)

    def instant_model(self):
        for path in (MINI_Q2_MODEL,MINI_MODEL):
            try:
                item=self.record(self.root/path)
            except (OSError,ValueError):
                continue
            if item['id'] not in self.removed:return item
        return None

    def get(self, key):
        item=next((m for m in self.items() if m['id']==key),None)
        if item is None: raise ValueError('This model is no longer available on disk')
        return item

    def save(self):
        with self.lock:
            self.settings.parent.mkdir(parents=True,exist_ok=True)
            temporary=self.settings.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(selected=self.selected,paths=self.extra,removed=sorted(self.removed),contexts=self.contexts,options=self.options,sampling=self.sampling,assets=self.assets,recent=self.recent,aliases=self.aliases),indent=2),encoding='utf-8')
            temporary.replace(self.settings)

    def rename(self,key,name):
        with self.lock:
            self.get(key)
            if name.strip():
                self.aliases[key]=name.strip()
            else:
                self.aliases.pop(key,None)
            self.save()
            return self.get(key)

    def _recent_with(self,key):
        return [key,*[item for item in self.recent if item!=key]][:3]

    def note_use(self,key):
        with self.lock:
            recent=self._recent_with(key)
            if recent!=self.recent:
                self.recent=recent
                self.save()

    def register(self, path):
        item=self.record(path)
        with self.lock:
            self.removed.discard(item['id'])
            if item['path'] not in self.extra:self.extra.append(item['path'])
            self.save()
        return item

    def remove(self, key):
        with self.lock:
            item=self.get(key)
            self.removed.add(key)
            self.extra=[path for path in self.extra if path!=item['path']]
            self.recent=[recent for recent in self.recent if recent!=key]
            if self.selected==key:
                fallback=self.current()
                self.selected=fallback['id'] if fallback else None
            self.save()

    def select(self, key):
        with self.lock:
            item=self.get(key)
            recent=self._recent_with(item['id'])
            if self.selected!=item['id'] or self.recent!=recent:
                self.selected=item['id']
                self.recent=recent
                self.save()
            return item

    def set_sampling(self,key,settings):
        with self.lock:
            self.get(key)
            self.sampling[key]=settings
            self.save()
            return self.get(key)

    def context_info(self,key):
        from helpers.model_context import context_info
        return context_info(self.get(key),self.root,self.contexts.get(key))

    def set_context(self,key,tokens):
        from helpers.model_context import validate_context
        item=self.get(key);validate_context(item['path'],tokens)
        with self.lock:self.contexts[key]=tokens;self.save()
        return self.context_info(key)
