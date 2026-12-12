import json
import re
from pathlib import Path
import uuid
from helpers.persistent_lock import PersistentLock
 
BUBBLES=('default','none','imessage','google','heart-frog','frog-chick','dino','doge')
FONTS=('default','system','sf-pro','segoe','arial','verdana','georgia','mono')
WEIGHTS=('normal','thin','bold','gothic')
VISIBILITY=('media_player','sidebar_weather','sidebar_clock','nas_alerts','media_lyrics','phone_mirror','phone_handoff','sidebar_extras')
THEMES=('light','dark','black','custom')
BACKGROUND_MODES=('gradient','solid','image')
CUSTOM_COLORS={'custom_background':'#191c20','custom_accent':'#92bcff'}
HEX_COLOR=re.compile(r'#[0-9a-fA-F]{6}')


def wallpaper_type(header):
    if header[:6] in (b'GIF87a', b'GIF89a'):return 'image/gif'
    if header[:4]==b'RIFF' and header[8:12]==b'WEBP':return 'image/webp'
    if header[4:8]==b'ftyp':return 'video/mp4'
    if header[:4]==b'\x1a\x45\xdf\xa3' and b'webm' in header:return 'video/webm'
    return ''


class Appearance:
    def __init__(self,root):
        self.path=Path(root)/'appearance.json';self.lock=PersistentLock(lambda:str(self.path)+'.lock')
        self.avatar=self.path.with_name('workspace-avatar.png')
        self.background=self.path.with_name('workspace-background.webp')

    def background_type(self):
        try:
            with self.background.open('rb') as asset:return wallpaper_type(asset.read(96))
        except OSError:return ''

    def get(self):
        try:data=json.loads(self.path.read_text(encoding='utf-8'))
        except (ValueError,OSError):data={}
        if not isinstance(data,dict):data={}
        theme=data.get('theme','dark') if isinstance(data,dict) else 'dark'
        accent=data.get('accent','green') if isinstance(data,dict) else 'green'
        bubble=data.get('bubble','default') if isinstance(data,dict) else 'default'
        zoom=data.get('zoom',100) if isinstance(data,dict) else 100
        font=data.get('font') if isinstance(data,dict) else None
        weight=data.get('weight') if isinstance(data,dict) else None
        mode=data.get('custom_background_mode')
        return {'theme':theme if theme in THEMES else 'dark','accent':accent if accent in ('green','blue','violet','rose','amber','teal','silver') else 'green',
                'custom_background_mode':mode if mode in BACKGROUND_MODES else 'gradient',
                **{key:value.lower() if isinstance(value:=data.get(key),str) and HEX_COLOR.fullmatch(value) else default
                   for key,default in CUSTOM_COLORS.items()},
                'bubble':bubble if bubble in BUBBLES else 'default',
                'zoom':zoom if type(zoom) is int and 75<=zoom<=150 else 100,
                'font':font if font in FONTS else 'default',
                'weight':weight if weight in WEIGHTS else 'normal',
                'clock_format':'24h' if isinstance(data,dict) and data.get('clock_format')=='24h' else '12h',
                'youtube_downloads':not isinstance(data,dict) or data.get('youtube_downloads') is not False,
                'phone_controls':not isinstance(data,dict) or data.get('phone_controls') is not False,
                'weather_effects':data.get('weather_effects') is True,
                **{field:not isinstance(data,dict) or data.get(field) is not False for field in VISIBILITY},
                'workspace_name':(data.get('workspace_name') or 'Local workspace') if isinstance(data,dict) else 'Local workspace',
                'tts_provider':'windows' if isinstance(data,dict) and data.get('tts_provider')=='windows' else 'kokoro',
                'tts_voice':data.get('tts_voice','') if isinstance(data,dict) else '',
                'assistant_name':data.get('assistant_name') or 'V6' if isinstance(data,dict) else 'V6',
                'system_prompt':data.get('system_prompt','') if isinstance(data,dict) else ''}

    def set(self,theme=None,accent=None,bubble=None,assistant_name=None,system_prompt=None,zoom=None,font=None,weight=None,tts_provider=None,tts_voice=None,clock_format=None,youtube_downloads=None,phone_controls=None,workspace_name=None,media_player=None,sidebar_weather=None,sidebar_clock=None,nas_alerts=None,custom_background=None,custom_accent=None,custom_background_mode=None,media_lyrics=None,phone_mirror=None,phone_handoff=None,sidebar_extras=None,weather_effects=None):
        if theme is not None and theme not in THEMES:raise ValueError('Choose Light, Dark, Black, or Custom.')
        if custom_background_mode is not None and custom_background_mode not in BACKGROUND_MODES:raise ValueError('Choose Gradient, Solid, or Image.')
        colors={'custom_background':custom_background,'custom_accent':custom_accent}
        if any(value is not None and not HEX_COLOR.fullmatch(value) for value in colors.values()):raise ValueError('Choose valid six-digit hex colors.')
        if accent is not None and accent not in ('green','blue','violet','rose','amber','teal','silver'):raise ValueError('Unknown accent color')
        if bubble is not None and bubble not in BUBBLES:raise ValueError('Unknown message bubble style')
        if font is not None and font not in FONTS:raise ValueError('Unknown interface font')
        if weight is not None and weight not in WEIGHTS:raise ValueError('Unknown font style')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.lock:
            data=self.get()
            data.update({key:value.lower() for key,value in colors.items() if value is not None})
            if custom_background_mode is not None:data['custom_background_mode']=custom_background_mode
            if theme is not None:data['theme']=theme
            if accent is not None:data['accent']=accent
            if bubble is not None:data['bubble']=bubble
            if assistant_name is not None:data['assistant_name']=assistant_name.strip() or 'V6'
            if system_prompt is not None:data['system_prompt']=system_prompt.strip()
            if zoom is not None:data['zoom']=zoom
            if font is not None:data['font']=font
            if weight is not None:data['weight']=weight
            if clock_format is not None:data['clock_format']=clock_format
            if youtube_downloads is not None:data['youtube_downloads']=youtube_downloads
            if phone_controls is not None:data['phone_controls']=phone_controls
            if weather_effects is not None:data['weather_effects']=weather_effects
            if workspace_name is not None:data['workspace_name']=workspace_name.strip() or 'Local workspace'
            for field,value in zip(VISIBILITY,(media_player,sidebar_weather,sidebar_clock,nas_alerts,media_lyrics,phone_mirror,phone_handoff,sidebar_extras)):
                if value is not None:data[field]=value
            if tts_provider is not None:data['tts_provider']=tts_provider
            if tts_voice is not None:data['tts_voice']=tts_voice
            temp=self.path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
            temp.write_text(json.dumps(data),encoding='utf-8');temp.replace(self.path)
        return self.get()
