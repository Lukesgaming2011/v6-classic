"""Read the local NAS dashboard and manage titles through the two Arr APIs."""
import json
import os
import re
import threading
import time
from uuid import uuid4
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from .nas_dashboard import dashboard_snapshot

SERVICES = {'sonarr': ('series', 'tvdbId'), 'radarr': ('movie', 'tmdbId')}
CONNECTION_FIELDS = ('dashboard','sonarr','radarr','media_mount','photo_mount','movie_folders')
MOVIE_EXTENSIONS={'.mkv','.mp4','.avi','.m4v','.mov','.mpg','.mpeg','.wmv','.iso','.vob','.m2ts','.webm','.ts'}


class NasContext:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.cached = None
        self.checked = 0
        self.weather_current_cache=None
        self.snapshot_connection=None

    def connection(self):
        with self.lock:
            try:
                data=json.loads((self.root/'nas-connection.json').read_text(encoding='utf-8'))
            except (ValueError,OSError):
                data={}
            return {name:str(data.get(name,'') or '') for name in CONNECTION_FIELDS}

    def save_connection(self, values):
        values={name:values.get(name,'').strip() for name in CONNECTION_FIELDS}
        for name in ('dashboard',*SERVICES):
            values[name]=url=values[name].rstrip('/')
            if url:
                parts=urlsplit(url)
                if (parts.scheme not in ('http','https') or not parts.hostname or parts.username is not None
                        or parts.password is not None or parts.query or parts.fragment
                        or re.search(r'[\s\\]',url)):
                    raise ValueError(f'Enter an HTTP or HTTPS base URL for {name}, without credentials.')
                _=parts.port
        if any(not Path(folder.strip()).is_absolute() for folder in values['movie_folders'].split(';') if folder.strip()):
            raise ValueError('Movie folders must be absolute paths separated by semicolons.')
        with self.lock:
            previous=self.connection()
            for name in SERVICES:
                if previous[name]!=values[name] and self._key(name):
                    raise ValueError(f'Disconnect the {name.title()} API key before changing its URL.')
            for name in SERVICES:
                if previous[name]!=values[name]:
                    (self.root/f'{name}-defaults.json').unlink(missing_ok=True)
            if previous['dashboard']!=values['dashboard']:
                (self.root/'nas-weather.json').unlink(missing_ok=True)
                self.weather_current_cache=None
            self.root.mkdir(parents=True,exist_ok=True)
            path=self.root/'nas-connection.json'
            temporary=path.with_suffix(f'.{uuid4().hex}.tmp')
            try:
                temporary.write_text(json.dumps(values),encoding='utf-8')
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            self.cached=None
            return values

    def movie_files(self, *, directories=False, sort='path'):
        connection=self.connection()
        roots=[folder.strip() for folder in connection['movie_folders'].split(';') if folder.strip()]
        if directories:
            roots.extend(connection[name] for name in ('media_mount','photo_mount')
                         if connection[name] and Path(connection[name]).is_absolute())
        roots=list(dict.fromkeys(roots))
        if not roots:
            return {'verified':False,'files':[],'roots':[],'errors':['Choose movie folders in Settings → NAS → NAS dashboard.']}
        files=set()
        errors=[]
        def error(exc):
            if len(errors)<20:errors.append(str(exc.filename or 'A folder')+' could not be read.')
        for root in roots:
            if not Path(root).is_dir():
                error(OSError(0,'Unavailable',root))
                continue
            for folder,dirs,names in os.walk(root,followlinks=False,onerror=error):
                dirs[:]=[name for name in dirs if not (getattr(os.path,'isjunction',lambda _:False)(os.path.join(folder,name)))]
                if directories:files.add(folder)
                else:files.update(os.path.join(folder,name) for name in names if Path(name).suffix.lower() in MOVIE_EXTENSIONS)
        def sort_key(value):
            path=Path(value)
            if sort=='name':return (path.name.casefold(),value.casefold(),value)
            if sort=='year':
                match=re.search(r'\(((?:18|19|20|21)\d{2})\)',path.name) or re.search(r'\(((?:18|19|20|21)\d{2})\)',path.parent.name)
                return (int(match[1]) if match else 9999,path.name.casefold(),value)
            return (value.casefold(),value)
        return {'verified':not errors,'files':sorted(files,key=sort_key),'roots':roots,'errors':errors}
    def _key(self, service):
        configured = os.environ.get('V6_'+service.upper()+'_API_KEY')
        if configured:
            return configured
        path = self.root / f'{service}.dpapi'
        if not path.exists():
            return ''
        import win32crypt
        return win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)[1].decode()

    def configure(self, service, key):
        import win32crypt
        with self.lock:
            if key:
                self._arr(service, 'system/status', key=key)
                data = win32crypt.CryptProtectData(key.encode(), 'V6 NAS integration', None, None, None, 1)
                path = self.root / f'{service}.dpapi'
                temp = path.with_suffix('.tmp')
                temp.write_bytes(data)
                temp.replace(path)
            else:
                (self.root / f'{service}.dpapi').unlink(missing_ok=True)
            self.cached = None

    def weather_location(self):
        path = self.root / 'nas-weather.json'
        with self.lock:
            try:
                dashboard=self.connection()['dashboard']
                if not dashboard:return None
                widgets = self._get(dashboard+'/api/widgets')
                options = next(item['options'] for item in widgets if item.get('type')=='openmeteo')
                weather = {key:options[key] for key in ('label','latitude','longitude','units')}
            except (ValueError, KeyError, StopIteration, TypeError):
                try:
                    return json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    return None
            temporary = path.with_suffix(f'.{uuid4().hex}.tmp')
            try:
                temporary.write_text(json.dumps(weather),encoding='utf-8')
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            return weather

    def current_weather(self):
        with self.lock:
            now=time.monotonic()
            if self.weather_current_cache and now<self.weather_current_cache[0]:
                return self.weather_current_cache[1]
            result={'available':False}
            try:
                location=self.weather_location()
                if location:
                    data=self._get('https://api.open-meteo.com/v1/forecast',{
                        'latitude':float(location['latitude']),'longitude':float(location['longitude']),
                        'current':'temperature_2m,weather_code,is_day','temperature_unit':'fahrenheit'})['current']
                    result={'available':True,'temperature':round(float(data['temperature_2m'])),
                            'code':int(data['weather_code']),'day':bool(data['is_day']),
                            'location':str(location['label'])[:100]}
            except (ValueError,TypeError,KeyError,OverflowError):
                pass
            self.weather_current_cache=(now+(600 if result['available'] else 60),result)
            return result

    def choices(self, service):
        return dict(folders=[{'id':item['id'],'path':item['path']} for item in self._arr(service,'rootfolder')],
                    profiles=[{'id':item['id'],'name':item['name']} for item in self._arr(service,'qualityprofile')])

    def service_status(self, service):
        return {'health':self._arr(service,'health'),'folders':self._arr(service,'rootfolder')}

    def defaults(self, service, values=None):
        path=self.root/f'{service}-defaults.json'
        with self.lock:
            if values is not None:
                choices=self.choices(service)
                if any(values[key] not in {entry['id'] for entry in choices[group]}
                       for key,group in (('folder','folders'),('profile','profiles'))):
                    raise ValueError('Choose an available root folder and quality profile.')
                temporary=path.with_suffix('.tmp')
                temporary.write_text(json.dumps(values),encoding='utf-8')
                temporary.replace(path)
                return values
            try:
                return json.loads(path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                return {}

    @staticmethod
    def _get(url, params=None, headers=None, payload=None):
        try:
            with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
                result = (client.get(url, params=params, headers=headers) if payload is None
                          else client.post(url, json=payload, headers=headers))
                result.raise_for_status()
                return result.json()
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise ValueError(f'NAS service returned HTTP {code}.') from None
        except (httpx.HTTPError, ValueError):
            raise ValueError('NAS service is unreachable or returned invalid data.') from None

    def _arr(self, service, endpoint, *, key=None, params=None, payload=None):
        with self.lock:
            base=self.connection()[service]
            key = self._key(service) if key is None else key
            if not base or not key:
                raise ValueError(f'Connect {service.title()} in Settings → NAS first.')
            return self._get(base+'/api/v3/'+endpoint, params, {'X-Api-Key':key}, payload)

    def snapshot(self, refresh=False):
        with self.lock:
            settings=self.connection()
            if not refresh and self.cached is not None and self.snapshot_connection==settings and time.monotonic()-self.checked < 90:
                return self.cached
            alerts, drives, services = [], [], {}
            weather = self.weather_location()
            dashboard=settings['dashboard']
            dashboard_state=dashboard_snapshot(dashboard,self._get,(settings['media_mount'],settings['photo_mount'])) if dashboard else None
            if dashboard_state:
                if not dashboard_state['available']:alerts.append('NAS dashboard is unavailable.')
                labels={settings['media_mount']:'Media drive',settings['photo_mount']:'Photo backup drive'}
                for drive in dashboard_state.pop('drives'):
                    label=labels.get(drive['mount'],drive['mount'])
                    drives.append({'name':label,**drive})
                    if drive['use']>=90:alerts.append(f'{label} is {drive["use"]:.1f}% full.')
                for row in dashboard_state['services']:
                    if row.get('health')=='unhealthy' or row.get('container') in ('created','exited','dead','restarting'):
                        alerts.append(f'{row["name"]}: {row.get("health") or row["container"]}.')
                    elif 'http' in row and (row['http'] is None or row['http']>=500):
                        alerts.append(f'{row["name"]}: dashboard monitor unavailable or reporting an error.')
            for name in SERVICES:
                try:
                    key = self._key(name)
                    connected = bool(key and settings[name])
                    services[name] = {'configured':connected,'checked':False}
                    if not connected:
                        continue
                    health = self._arr(name,'health')
                    if not isinstance(health,list):
                        raise ValueError('Invalid health response.')
                    services[name]['checked'] = True
                    for issue in health[:8]:
                        message=str(issue.get('message','Health warning')).replace(key,'[redacted]')
                        alerts.append(f'{name.title()}: {message[:260]}')
                    try:
                        updates = self._arr(name,'update')
                        for update in updates if isinstance(updates,list) else []:
                            if update.get('latest') is True and update.get('installed') is False:
                                alerts.append(f'{name.title()} update available: {str(update.get("version","new version"))[:32]}.')
                    except ValueError:
                        alerts.append(f'{name.title()} update status is unavailable.')
                except (ValueError, OSError, RuntimeError):
                    services.setdefault(name,{'configured':True,'checked':False})
                    alerts.append(f'{name.title()} health could not be checked.')
            self.cached = dict(observed_at=time.time(),weather=weather,drives=drives,services=services,alerts=alerts,dashboard=dashboard_state)
            self.snapshot_connection=settings
            self.checked = time.monotonic()
            return self.cached

    def lookup(self, service, title):
        kind, id_key = SERVICES[service]
        results = self._arr(service,kind+'/lookup',params={'term':title})
        return [{key:item.get(key) for key in ('title','year',id_key)}
                for item in results[:8] if item.get(id_key)]

    def library(self, service, sort='name'):
        kind,id_key=SERVICES[service]
        fields=('id',id_key,'title','year','path','monitored','hasFile','statistics')
        records=[{key:item[key] for key in fields if key in item} for item in self._arr(service,kind)]
        def sort_key(item):
            title=str(item.get('title','')).casefold()
            if sort=='year':return (item.get('year') or 9999,title)
            if sort=='path':return (str(item.get('path','')).casefold(),title)
            return (title,item.get('year') or 0)
        return sorted(records,key=sort_key)

    def add(self, service, title, year=None):
        kind, id_key = SERVICES[service]
        def normalized(value):
            return re.sub(r'[^\w]+',' ',str(value).casefold()).strip()
        with self.lock:
            results = self._arr(service,kind+'/lookup',params={'term':title})
            matches = {item[id_key]:item for item in results if item.get(id_key) and normalized(item.get('title'))==normalized(title)
                       and (year is None or item.get('year')==year)}
            if len(matches)!=1:
                raise ValueError('No unique exact title matched. Look up the title and specify the year if needed.')
            item = next(iter(matches.values()))
            existing = self._arr(service,kind)
            if any(record.get(id_key)==item[id_key] for record in existing):
                return dict(status='success',verified=True,already_added=True,title=item['title'])
            choices=self.choices(service)
            defaults=self.defaults(service)
            def selected(key, entries):
                if key in defaults:
                    return next((entry for entry in entries if entry['id']==defaults[key]),None)
                return entries[0] if len(entries)==1 else None
            folder=selected('folder',choices['folders'])
            profile=selected('profile',choices['profiles'])
            if not folder or not profile:
                raise ValueError(f'Choose a {service.title()} root folder and quality profile in Settings → NAS before adding this title.')
            fields = ('title','titleSlug','images','year',id_key) + (('seasons','seasonFolder','seriesType') if kind=='series' else ())
            payload = {key:item[key] for key in fields if key in item}
            payload.update(qualityProfileId=profile['id'],rootFolderPath=folder['path'],monitored=True,
                           addOptions={'searchForMissingEpisodes':False} if kind=='series' else {'searchForMovie':False})
            created = self._arr(service,kind,payload=payload)
            record_id = created.get('id') if isinstance(created,dict) else None
            if not isinstance(record_id,int) or record_id<=0:
                raise ValueError('The service did not return a valid entry ID. Check its library before retrying.')
            observed = self._arr(service,f'{kind}/{record_id}')
            if observed.get(id_key)!=item[id_key]:
                raise ValueError('The add response could not be verified. Check the service before retrying.')
            return dict(status='success',verified=True,title=observed.get('title',item['title']),id=record_id)


def movie_list_intent(text):
    text=str(text).casefold()
    return bool(re.search(r'\b(?:list|show|what|which|how many|give me|sort)\b',text) and
                re.search(r'\b(?:movies?|films?)\b',text) and
                re.search(r'\b(?:nas|network share|storage volume)\b',text) and
                not re.search(r'\b(?:delete|remove|move|download|add)\b',text))


def directory_list_intent(text):
    return bool(re.search(r'\b(?:list|show|what|which|how many|sort)\b',text,re.I)
                and re.search(r'\b(?:directories|directory|dirs?|folders?)\b',text,re.I)
                and re.search(r'\b(?:nas|network share|storage volume)\b',text,re.I)
                and not re.search(r'\b(?:delete|remove|move|download|add|create|rename)\b',text,re.I))


def add_intent(prompt):
    """Limit model additions to a single title expressly named by the user."""
    lead=r'\s*(?:(?:please|can you|could you)\s+)*add\s+'
    match = re.fullmatch(lead+r'(.+?)\s+to\s+(sonarr|radarr)[.!?\s]*',prompt,re.I)
    if match:
        title=re.sub(r'^(?:the )?(?:movie|show|series)\s+', '',match[1],flags=re.I)
        service=match[2].lower()
    else:
        match=re.fullmatch(lead+r'(?:the\s+)?(movie|show|series)\s+(.+?)[.!?\s]*',prompt,re.I)
        if not match:
            return None
        service='radarr' if match[1].lower()=='movie' else 'sonarr'
        title=match[2]
    title=title.strip().strip('"')
    dated=re.fullmatch(r'(.+?)\s*\((\d{4})\)',title)
    return (service,dated[1].strip().strip('"'),int(dated[2])) if dated else (service,title,None)
