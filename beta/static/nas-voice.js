'use strict';
(()=>{
  const get=id=>document.getElementById(id);
  const alertsButton=get('nasAlertsButton');
  const alertsSwitch=get('nasAlertsSwitch');
  const nasStatus=get('nasStatus');
  const nasAlerts=get('nasAlerts');
  const notificationDialog=get('nasNotificationDialog');
  const notificationList=get('nasNotificationList');
  const notificationState=get('nasNotificationState');
  const refreshNotifications=get('nasNotificationRefresh');
  const alertPollMs=10*60*1000;
  const alertToastCooldownMs=60*60*1000;
  let previousAlerts=new Set();
  let alertsEnabled=document.documentElement.dataset.nasAlerts!=='false';
  let mutePending=false;
  let lastAlertToastAt=0;
  try{lastAlertToastAt=Number(localStorage.getItem('v6.nas.lastAlertToastAt'))||0;}catch{}
  let checking=false;
  const connection=get('nasConnection'), connectionStatus=get('nasConnectionStatus');
  const connectionSave=connection.querySelector('button');
  const picker=get('nasServicePicker');
  function showService(){
    connection.hidden=!picker.value;
    for(const field of connection.querySelectorAll('[data-nas-field]'))field.hidden=field.dataset.nasField!==picker.value;
    for(const section of document.querySelectorAll('[data-nas-credential]'))section.hidden=section.dataset.nasCredential!==picker.value;
  }
  picker.onchange=()=>{showService();loadConnection();};
  async function loadConnection(){
    try{
      const data=await json('/api/nas/connection');
      for(const [key,value] of Object.entries(data))connection.elements.namedItem(key).value=value;
      connectionSave.disabled=false;
    }catch(error){connectionStatus.textContent=error.message;}
  }
  connection.onsubmit=async event=>{
    event.preventDefault();connectionSave.disabled=true;
    try{
      await json('/api/nas/connection',{method:'PUT',body:JSON.stringify(Object.fromEntries(new FormData(connection)))});
      connectionStatus.textContent='Connection settings saved on this computer.';
      await checkNas();
    }catch(error){connectionStatus.textContent=error.message;}
    finally{connectionSave.disabled=false;}
  };
  const engineForm=get('voiceEngineForm'), engine=get('voiceEngine'), voice=get('speechVoice'), engineStatus=get('voiceEngineStatus');
  const voiceSave=engineForm.querySelector('button');
  let voiceChoices={};
  function showVoices(selected=''){
    const choices=voiceChoices[engine.value]||[];
    voice.replaceChildren(new Option('Engine default',''),...choices.map(([id,label])=>new Option(label,id)));
    if([...voice.options].some(option=>option.value===selected))voice.value=selected;
    voiceSave.disabled=engine.value==='windows'&&!choices.length;
  }
  engine.onchange=()=>showVoices();
  async function loadVoiceEngine(){
    try{
      const data=await json('/api/voice/settings');
      voiceChoices=data.choices;engine.value=data.provider;showVoices(data.voice);
    }catch(error){engineStatus.textContent=error.message;}
  }
  engineForm.onsubmit=async event=>{
    event.preventDefault();voiceSave.disabled=true;
    try{
      await json('/api/voice/settings',{method:'PUT',body:JSON.stringify({provider:engine.value,voice:voice.value})});
      engineStatus.textContent='Spoken reply voice saved.';
    }catch(error){engineStatus.textContent=error.message;}
    finally{voiceSave.disabled=false;}
  };
  document.addEventListener('v6-settings-tab-changed',event=>{
    if(event.detail==='nas'){showService();loadConnection();}
    if(event.detail==='voice')loadVoiceEngine();
  });

  function label(tag,value){
    const element=document.createElement(tag);
    element.textContent=value;
    return element;
  }

  function updateAlertVisibility(){
    alertsSwitch.setAttribute('aria-checked',String(alertsEnabled));
    const show=alertsEnabled&&previousAlerts.size>0;
    nasAlerts.hidden=notificationList.hidden=alertsButton.hidden=!show;
    if(!alertsEnabled&&notificationDialog.open)notificationDialog.close();
  }

  alertsSwitch.onclick=async()=>{
    const enabled=!alertsEnabled;
    alertsSwitch.disabled=true;
    mutePending=!enabled;
    try{
      const saved=await json('/api/appearance',{method:'POST',body:JSON.stringify({nas_alerts:enabled})});
      alertsEnabled=saved.nas_alerts;
      updateAlertVisibility();
    }catch(error){toast(error.message);}
    finally{mutePending=false;alertsSwitch.disabled=false;}
  };
  updateAlertVisibility();

  async function checkNas(refresh=false){
    if(checking)return;
    checking=true;
    try{
      const snapshot=await json('/api/nas/status'+(refresh?'?refresh=true':''));
      const servicesOpen=nasStatus.querySelector('details')?.open;
      nasStatus.replaceChildren();
      const dashboard=snapshot.dashboard;
      if(dashboard?.available){
        const {cpu,memory}=dashboard.resources;
        const resource=[];
        if(Number.isFinite(cpu?.usage))resource.push(`CPU ${cpu.usage.toFixed(1)}%`);
        if(memory?.total>0&&Number.isFinite(memory.used))resource.push(`RAM ${(100*memory.used/memory.total).toFixed(1)}% used`);
        if(resource.length)nasStatus.append(label('p',resource.join(' · ')));
        if(dashboard.conditions)nasStatus.append(label('p',dashboard.conditions));
      }else if(dashboard)nasStatus.append(label('p','NAS dashboard unavailable'));
      for(const drive of snapshot.drives){
        const tb=bytes=>(bytes/1e12).toFixed(2)+' TB';
        const item=document.createElement('div');
        const meter=document.createElement('progress');
        meter.max=100;
        meter.value=drive.use;
        meter.setAttribute('aria-label',drive.name+' used');
        item.append(label('strong',drive.name),label('p',`${tb(drive.used)} used · ${tb(drive.available)} available · ${drive.use.toFixed(1)}% full`),meter);
        nasStatus.append(item);
      }
      nasStatus.append(label('small','Last checked '+new Date(snapshot.observed_at*1000).toLocaleTimeString()));
      if(dashboard?.services.length){
        const details=document.createElement('details');details.open=!!servicesOpen;
        details.append(label('summary',`Dashboard services and activity (${dashboard.services.length})`));
        let group;
        for(const item of dashboard.services){
          if(group!==item.group){group=item.group;details.append(label('h4',group));}
          const row=document.createElement('div');row.append(label('strong',item.name));
          const facts=[item.container,item.health,item.http?`HTTP ${item.http}`:null,
            typeof item.ping==='boolean'?(item.ping?'Ping reachable':'Ping unavailable'):null].filter(Boolean);
          for(const [key,value] of Object.entries(item.activity||{}))facts.push(`${key.replaceAll('_',' ')}: ${value}`);
          for(const process of item.processes||[])facts.push(`${process.name} ${process.usage}`);
          row.append(label('p',facts.length?facts.join(' · '):'Listed on the dashboard'));
          details.append(row);
        }
        nasStatus.append(details);
      }
      for(const [name,service] of Object.entries(snapshot.services)){
        get(name+'NasState').textContent=service.configured
          ? (service.checked?'Connected · health checked':'Connected · health unavailable')
          : 'API key needed for library and health';
        get(name+'NasDefaults').disabled=!service.configured;
        get(name+'NasDisconnect').hidden=!service.configured;
      }
      nasAlerts.replaceChildren(...snapshot.alerts.map(message=>label('li',message)));
      notificationList.replaceChildren(...snapshot.alerts.map(message=>label('li',message)));
      notificationState.textContent=snapshot.alerts.length?'Last checked '+new Date(snapshot.observed_at*1000).toLocaleTimeString():'No current NAS alerts.';
      alertsButton.textContent=snapshot.alerts.length?`NAS alerts (${snapshot.alerts.length})`:'NAS alerts';
      const fresh=snapshot.alerts.find(message=>!previousAlerts.has(message));
      const now=Date.now();
      if(alertsEnabled&&!mutePending&&fresh&&now-lastAlertToastAt>=alertToastCooldownMs){
        lastAlertToastAt=now;
        try{localStorage.setItem('v6.nas.lastAlertToastAt',String(now));}catch{}
        toast(fresh);
      }
      previousAlerts=new Set(snapshot.alerts);
      updateAlertVisibility();
    }catch(error){
      nasStatus.textContent=error.message;
      notificationState.textContent='Could not check NAS alerts: '+error.message;
    }finally{checking=false;}
  }
  alertsButton.onclick=()=>{notificationDialog.showModal();checkNas();};
  refreshNotifications.onclick=async()=>{
    refreshNotifications.disabled=true;
    try{await checkNas(true);}finally{refreshNotifications.disabled=false;}
  };
  get('nasNotificationSettings').onclick=()=>{notificationDialog.close();openSettings('nas');};
  setInterval(checkNas,alertPollMs);
  checkNas();

  const weather=get('sidebarWeather');
  const weatherLayer=get('workspaceWeather');
  const weatherParticles=weatherLayer.querySelector('.weather-particles');
  const weatherStatus=get('weatherSettingsCondition');
  let currentWeather=null;
  const weatherPaths={
    sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
    moon:'<path d="M20.5 15A8.5 8.5 0 0 1 9 3.5 8.5 8.5 0 1 0 20.5 15Z"/>',
    cloud:'<path d="M6 17a4 4 0 1 1 .5-8A6 6 0 0 1 18 11a3 3 0 0 1 0 6Z"/>',
    partly:'<path d="M4 9a4 4 0 0 1 7-2.5M6 2v2M2 5l1.5 1.5M5 18a3.5 3.5 0 0 1 0-7 5 5 0 0 1 9.5-1A4 4 0 1 1 18 18Z"/>',
    rain:'<path d="M6 15a3.5 3.5 0 1 1 .5-7A5.5 5.5 0 0 1 17 9a3 3 0 0 1 0 6ZM8 18l-1 3m6-3-1 3m6-3-1 3"/>',
    thunder:'<path d="M6 14a3.5 3.5 0 1 1 .5-7A5.5 5.5 0 0 1 17 8a3 3 0 0 1 0 6M13 13l-3 5h4l-3 4"/>',
    snow:'<path d="M6 15a3.5 3.5 0 1 1 .5-7A5.5 5.5 0 0 1 17 9a3 3 0 0 1 0 6ZM7 18v1m5 1v1m5-3v1"/>',
    fog:'<path d="M5 12a3 3 0 1 1 1-6 5 5 0 0 1 9-1 3.5 3.5 0 1 1 3 7M3 16h18M6 20h12"/>'
  };
  function condition(code,day){
    if(code===0)return day?['sun','Sunny']:['moon','Clear'];
    if(code===1||code===2)return ['partly','Partly cloudy'];
    if(code===3)return ['cloud','Cloudy'];
    if(code===45||code===48)return ['fog','Fog'];
    if(code>=95)return ['thunder','Thunderstorms'];
    if((code>=71&&code<=77)||code===85||code===86)return ['snow','Snow'];
    if(code>=51)return ['rain','Rain'];
    return ['cloud','Current weather'];
  }
  function showWeather(){
    const current=currentWeather;
    const available=current?.available&&!current.stale;
    weather.hidden=!available;
    if(available){
      const [name,labelText]=condition(current.code,current.day);
      const summary=[current.location,labelText,current.temperature+'°F'].filter(Boolean).join(' · ');
      get('sidebarWeatherIcon').innerHTML=weatherPaths[name];
      get('sidebarWeatherTemp').textContent=current.temperature+'°F';
      get('sidebarWeatherCondition').textContent=labelText;
      weather.title=summary;weatherStatus.textContent=summary;
      const effect=name==='partly'&&current.day?'sun':name;
      weatherLayer.hidden=document.documentElement.dataset.weatherEffects!=='true';
      if(!weatherLayer.hidden&&weatherLayer.dataset.effect!==effect){
        weatherLayer.dataset.effect=effect;
        const count=effect==='snow'?34:effect==='rain'||effect==='thunder'?38:0;
        weatherParticles.replaceChildren(...Array.from({length:count},(_,index)=>{
          const flake=document.createElement('i');
          flake.style.setProperty('--weather-x',`${(index*37+3)%100}%`);
          flake.style.setProperty('--weather-size',`${1+(index*7)%4}px`);
          flake.style.setProperty('--weather-duration',`${1.5+((index*11)%13)/9}s`);
          flake.style.setProperty('--weather-delay',`${-((index*17)%47)/7}s`);
          return flake;
        }));
      }
    }else{
      weatherLayer.hidden=true;
      weatherStatus.textContent='Local weather is unavailable. Check the weather location in your NAS dashboard.';
    }
  }
  document.addEventListener('v6-media-appearance',showWeather);
  async function pollWeather(){
    try{
      currentWeather=await json('/api/weather/current');
    }catch{currentWeather=null;}
    showWeather();
    setTimeout(pollWeather,currentWeather?.available&&!currentWeather.stale?600000:60000);
  }
  pollWeather();

  for(const name of ['sonarr','radarr']){
    const key=get(name+'NasKey');
    const state=get(name+'NasState');
    const defaults=get(name+'NasDefaults');
    const form=get(name+'NasOptions');
    get(name+'NasDisconnect').onclick=async()=>{
      try{
        await json('/api/nas/'+name+'/credential',{method:'PUT',body:JSON.stringify({key:''})});
        form.hidden=true;await checkNas(true);
      }catch(error){state.textContent=error.message;}
    };
    get(name+'NasConnect').onsubmit=async event=>{
      event.preventDefault();
      const button=event.submitter;
      button.disabled=true;
      try{
        await json('/api/nas/'+name+'/credential',{method:'PUT',body:JSON.stringify({key:key.value})});
        key.value='';
        form.hidden=true;
        state.textContent='Connection saved.';
        await checkNas();
      }catch(error){state.textContent=error.message;}
      finally{button.disabled=false;}
    };
    defaults.onclick=async()=>{
      try{
        const options=await json('/api/nas/'+name+'/defaults');
        for(const [field,items,description] of [['folder',options.folders,'path'],['profile',options.profiles,'name']]){
          const select=form.elements.namedItem(field);
          select.replaceChildren(new Option('Choose…',''),...items.map(item=>new Option(item[description],item.id)));
          select.value=String(options.selected[field]??(items.length===1?items[0].id:''));
        }
        form.hidden=false;
      }catch(error){state.textContent=error.message;}
    };
    form.onsubmit=async event=>{
      event.preventDefault();
      try{
        const values=Object.fromEntries([...new FormData(form)].map(([key,value])=>[key,Number(value)]));
        await json('/api/nas/'+name+'/defaults',{method:'PUT',body:JSON.stringify(values)});
        state.textContent='Library defaults saved.';
        form.hidden=true;
      }catch(error){state.textContent=error.message;}
    };
  }

  const voiceForm=get('voicePreviewForm');
  const voiceList=get('voicePreviewList');
  const voiceStatus=get('voicePreviewStatus');
  const exportButton=get('voicePreviewExport');
  async function loadVoices(){
    if(voiceList.childElementCount)return;
    try{
      const {voices}=await json('/api/voice/previews');
      for(const voice of voices){
        const row=document.createElement('label');
        const option=document.createElement('input');
        option.type='checkbox';
        option.name='voice';
        option.value=voice;
        row.append(option,document.createTextNode(' '+voice.slice(3).replaceAll('_',' ').replace(/^./,letter=>letter.toUpperCase())));
        voiceList.append(row);
      }
      voiceStatus.textContent=voices.length?'':'No installed preview voices were found.';
    }catch(error){voiceStatus.textContent=error.message;}
  }
  voiceForm.onchange=()=>{exportButton.disabled=!voiceList.querySelector(':checked');};
  voiceForm.onsubmit=async event=>{
    event.preventDefault();
    const form=new FormData(voiceForm);
    exportButton.disabled=true;
    voiceStatus.textContent='Generating voice samples…';
    try{
      const response=await api('/api/voice/previews',{method:'POST',body:JSON.stringify({sentence:form.get('sentence'),voices:form.getAll('voice')})});
      const url=URL.createObjectURL(await response.blob());
      const download=document.createElement('a');
      download.href=url;
      download.download=response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]||'V6-voice-previews.zip';
      download.click();
      setTimeout(()=>URL.revokeObjectURL(url),10000);
      voiceStatus.textContent='Voice samples exported.';
    }catch(error){voiceStatus.textContent=error.message;}
    finally{voiceForm.onchange();}
  };
  document.addEventListener('v6-settings-tab-changed',event=>{
    if(event.detail==='nas')checkNas();
    if(event.detail==='voice')loadVoices();
  });
})();
