"""Read the status and activity that Homepage exposes to the workspace."""
from concurrent.futures import ThreadPoolExecutor
from math import isfinite


WIDGET_ENDPOINTS = {
    'customapi': ('',),
    'jellyseerr': ('request/count',),
    'seerr': ('request/count',),
    'lidarr': ('queue/status', 'wanted/missing', 'artist'),
    'prowlarr': ('indexerstats',),
    'qbittorrent': ('torrents',),
    'slskd': ('application', 'downloads', 'uploads'),
}


def numbers(data, fields):
    if not isinstance(data,dict):return {}
    return {key:value for key in fields if type(value := data.get(key)) in (int, float) and isfinite(value)}


def dashboard_snapshot(base, get, mounts=()):
    def read(path, params=None):
        try:
            value=get(base+path,params)
            if isinstance(value,(list,dict)) and not (isinstance(value,dict) and value.get('error')):
                return value
        except (ValueError,TypeError):
            pass
        return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        groups=pool.submit(read,'/api/services')
        widgets=pool.submit(read,'/api/widgets')
        groups=groups.result()
        widgets=widgets.result()
        if not isinstance(groups,list):
            return {'available':False,'services':[],'resources':{},'drives':[]}
        services=[]
        def collect(group):
            if not isinstance(group,dict):return
            services.extend((group.get('name',''),s) for s in (group.get('services') or [])[:80] if isinstance(s,dict))
            for child in (group.get('groups') or [])[:30]:collect(child)
        for group in groups[:30]:collect(group)
        services=services[:80]

        resources=next((w.get('options',{}) for w in widgets or [] if isinstance(w,dict) and w.get('type')=='resources'),{})
        targets=list(dict.fromkeys([*(resources.get('disk') or []),*mounts]))[:12] if isinstance(resources.get('disk'),list) else list(mounts)
        disks={mount:pool.submit(read,'/api/widgets/resources',{'type':'disk','target':mount}) for mount in targets if isinstance(mount,str) and mount}
        stats={kind:pool.submit(read,'/api/widgets/resources',{'type':kind}) for kind in ('cpu','memory') if resources.get(kind)}
        servers={name:pool.submit(read,'/api/docker/statuses',{'server':name})
                 for name in {item['server'] for _,item in services if item.get('server')}}
        weather_index=next((w['options']['index'] for w in widgets or [] if isinstance(w,dict) and w.get('type')=='customapi'
                            and 'index' in w.get('options',{})
                            and any(isinstance(m,dict) and m.get('field')=='conditions' for m in w['options'].get('mappings',[]))),None)
        conditions=pool.submit(read,'/api/widgets/customapi',{'index':weather_index}) if weather_index is not None else None
        observations=[]
        for group, service in services:
            name=service.get('name')
            if not isinstance(name,str) or not name:continue
            checks={}
            params={'groupName':group,'serviceName':name}
            if service.get('siteMonitor'):checks['http']=pool.submit(read,'/api/siteMonitor',params)
            elif service.get('ping'):checks['ping']=pool.submit(read,'/api/ping',params)
            activity=[]
            for widget in service.get('widgets') or []:
                if not isinstance(widget,dict):continue
                kind=widget.get('type')
                endpoints=WIDGET_ENDPOINTS.get(kind,())
                params={'group':group,'service':name,'index':widget.get('index',0)}
                if kind=='customapi' and not name.startswith('Top '):continue
                if endpoints:
                    activity.append((kind,{endpoint:pool.submit(read,'/api/services/proxy',
                                     {**params,**({'endpoint':endpoint} if endpoint else {})}) for endpoint in endpoints}))
            observations.append((group,name,service,checks,activity))

        results=[]
        for group,name,service,checks,activity in observations:
            row={'group':str(group)[:100],'name':name[:120]}
            server=servers.get(service.get('server'))
            if server and service.get('container'):
                state=(server.result() or {}).get('statuses',{}).get(service['container'],{})
                row['container']=state.get('status','unavailable')
                if state.get('health'):row['health']=state['health']
            for kind, job in checks.items():
                result=job.result() or {}
                if kind=='http':row['http']=result.get('status')
                elif isinstance(result.get('alive'),bool):row['ping']=result['alive']
            for kind,jobs in activity:
                data={endpoint:job.result() for endpoint,job in jobs.items()}
                row.update(widget_activity(kind,name,data))
            results.append(row)

        drives=[]
        for mount,job in disks.items():
            drive=(job.result() or {}).get('drive',{})
            values=numbers(drive,('size','used','available','use'))
            if len(values)==4 and drive.get('mount')==mount:
                drives.append({'mount':mount,**values})
        summary={kind:numbers((job.result() or {}).get(kind,{}),fields) for kind,job in stats.items()
                 for fields in [('usage',) if kind=='cpu' else ('total','used','available')]}
        weather=(conditions.result() or {}).get('conditions') if conditions else None
        return {'available':True,'services':results,'resources':summary,'drives':drives,
                'conditions':weather[:160] if isinstance(weather,str) else None}


def widget_activity(kind,name,data):
    if kind=='customapi':
        metric='memory' if 'memory' in name.casefold() else 'cpu'
        rows=(data[''] or {}).get(metric)
        if isinstance(rows,list):
            return {'processes':[{'name':str(row['name'])[:80],'usage':row.get('usage')} for row in rows[:5]
                                if isinstance(row,dict) and 'name' in row and isinstance(row.get('usage'),(str,int,float))]}
    if kind in ('jellyseerr','seerr'):
        return {'activity':numbers(data['request/count'] or {},('pending','approved','processing','available','total'))}
    if kind=='lidarr':
        result={}
        if isinstance(data['artist'],list):result['artists']=len(data['artist'])
        for endpoint, field, label in [('queue/status','totalCount','queued'),('wanted/missing','totalRecords','missing')]:
            result.update({label:value for value in numbers(data[endpoint] or {},(field,)).values()})
        return {'activity':result}
    if kind=='prowlarr':
        indexers=(data['indexerstats'] or {}).get('indexers')
        if isinstance(indexers,list):
            fields=('numberOfQueries','numberOfGrabs','numberOfFailedQueries','numberOfFailedGrabs')
            return {'activity':{'indexers':len(indexers),**{k:sum(numbers(row,(k,)).get(k,0) for row in indexers if isinstance(row,dict)) for k in fields}}}
    if kind=='qbittorrent' and isinstance(data['torrents'],list):
        rows=[row for row in data['torrents'] if isinstance(row,dict)]
        return {'activity':{'torrents':len(rows),'incomplete':sum(numbers(row,('progress',)).get('progress',1)<1 for row in rows),
                            **{label:sum(numbers(row,(key,)).get(key,0) for row in rows)
                               for key,label in [('dlspeed','download_bytes_per_sec'),('upspeed','upload_bytes_per_sec')]}}}
    if kind=='slskd':
        state=(data['application'] or {}).get('server',{}).get('isConnected')
        activity={key+'_peers':len(data[key]) for key in ('downloads','uploads') if isinstance(data[key],list)}
        if isinstance(state,bool):activity['connected']=state
        return {'activity':activity}
    return {}
