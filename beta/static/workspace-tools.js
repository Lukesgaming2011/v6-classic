'use strict';
(()=>{
  const get=id=>document.getElementById(id),watchers=new Map();
  const terminal=run=>['completed','failed','stopped','interrupted'].includes(run.state)&&!run.active_actions;
  const labels={starting:'Connecting to the model',running:'Working',stopping:'Stopping — waiting for the current action',stopped:'Task stopped',completed:'Reply finished',failed:'Task failed',interrupted:'Task interrupted'};
  function taskView(node,run,message){
    const coding=!!(message?.coding||run.coding);
    const codingLive=coding&&message?.status==='streaming'&&!['stopping','stopped','failed'].includes(run.state);
    const hasAction=run.active_actions>0||(run.events||[]).some(event=>event.tool||String(event.kind||'').startsWith('tool_')||event.kind==='recovery');
    if(!hasAction&&!coding){node.querySelector('.task-progress')?.remove();return;}
    let panel=node.querySelector('.task-progress');if(!panel){panel=document.createElement('details');panel.className='task-progress';panel.innerHTML='<summary></summary><div class="task-content"><ol></ol><pre class="live-code" aria-label="Generated code so far" hidden></pre><p></p><button class="subtle-button">Stop task</button></div>';node.append(panel);}
    const header=node.querySelector('.message-meta');
    if(coding&&header.nextElementSibling!==panel)header.after(panel);
    panel.dataset.task=run.id;panel.classList.toggle('coding-progress',coding);
    panel.querySelector('summary').textContent=(codingLive?'Coding…':coding&&message?.status==='complete'?'Coding activity':labels[run.state]||run.state)+(['completed','failed'].includes(run.state)&&run.active_actions?' — an action is still running':'');
    const preview=panel.querySelector('.live-code');
    const fragments=codingLive?String(message.text||'').split('```'):[];
    const codeIndex=fragments.length-1-((fragments.length-1)%2===0?1:0);
    const code=message?.saved_code_preview?message.code_preview:
      codingLive?(message.code_preview||(codeIndex>=1?fragments[codeIndex].replace(/^[^\n]*\n/,'').trimEnd():'')):'';
    if(message?.saved_code_preview&&!panel.dataset.savedPreview){panel.dataset.savedPreview='true';panel.open=true;}
    preview.hidden=!code;
    if(preview.textContent!==code.slice(-4000)){
      const following=preview.scrollHeight-preview.clientHeight-preview.scrollTop<20;
      preview.textContent=code.slice(-4000);
      if(following)preview.scrollTop=preview.scrollHeight;
    }
    const list=panel.querySelector('ol');list.replaceChildren();for(const event of run.events||[]){const item=document.createElement('li');item.textContent=event.label+(event.action?' · '+event.action:'')+('verified' in event?(event.verified===true?' · verified':' · outcome not independently verified'):'');item.dataset.kind=event.kind;list.append(item);}
    panel.querySelector('p').textContent=codingLive&&!code?'Code will appear here as V6 writes it.':run.state==='stopping'?'V6 will not start another action. An action already in progress may need to finish.':['completed','failed'].includes(run.state)&&run.active_actions?'The reply ended, but an action is still running. Its result remains unconfirmed until it finishes.':run.telemetry_unavailable&&!coding?'Detailed runtime status is unavailable.':!run.events?.length&&!coding?'Waiting for runtime progress…':'';
    const stop=panel.querySelector('button');stop.hidden=terminal(run)||(message?.status==='complete'&&!run.active_actions);stop.disabled=run.state==='stopping';stop.onclick=()=>cancelTask(run.id);
    let recover=panel.querySelector('.recover-task');
    if(!recover){
      recover=document.createElement('button');recover.type='button';recover.className='subtle-button recover-task';
      recover.textContent='Check saved files';stop.after(recover);
    }
    recover.hidden=!terminal(run)||run.state==='completed'||!coding;
    recover.onclick=async()=>{
      recover.disabled=true;
      try{
        const result=await json('/api/tasks/'+run.id+'/recover',{method:'POST'});
        panel.querySelector('p').textContent=result.files.length?result.files.map(file=>
          file.path+' · '+file.state+(file.python_syntax===true?' · Python syntax checked':'')).join('\n'):'No saved file receipt is available for this task.';
      }catch(error){toast(error.message);}
      finally{recover.disabled=false;}
    };
  }
  async function cancelTask(id){
    try{const run=await json('/api/tasks/'+id+'/cancel',{method:'POST'});for(const entry of watchers.values())if(entry.id===id)taskView(entry.node,run,entry.message);if(state.activeAssistant?.task_id===id)stopGeneration();}
    catch(error){toast(error.message);}
  }
  document.addEventListener('v6-stop-task',event=>{json('/api/tasks/'+event.detail.id+'/cancel',{method:'POST'}).catch(error=>toast('Stop was requested, but runtime confirmation is unavailable: '+error.message));});
  document.addEventListener('v6-message-rendered',event=>{
    const {node,message}=event.detail;if(!message.task_id)return;
    const cached=message.task_trace||{id:message.task_id,state:{streaming:'starting',complete:'completed',error:'failed'}[message.status]||'interrupted',events:[]};taskView(node,cached,message);
    if(watchers.has(message.task_id)||terminal(cached)&&message.status!=='streaming')return;
    const entry={id:message.task_id,node,message};watchers.set(entry.id,entry);
    const poll=async()=>{
      if(!node.isConnected){clearInterval(entry.timer);watchers.delete(entry.id);return;}
      if(entry.polling)return;entry.polling=true;
      try{const run=await json('/api/tasks/'+entry.id);message.task_trace=run;taskView(node,run,message);renderReplyDuration(node,message);if(terminal(run)){clearInterval(entry.timer);watchers.delete(entry.id);}}
      catch(error){const notice=node.querySelector('.task-progress p');if(notice)notice.textContent=error.message;}finally{entry.polling=false;}
    };
    entry.timer=setInterval(poll,1400);setTimeout(poll,0);
  });

  const categoryNames={user_facts:'Facts',preferences:'Preferences',interests:'Interests',moods:'Mood notes',relationships:'People',events:'Events',learnings:'Lessons',past_conversations:'Conversation summaries',rules:'Personal rules'};
  let memoryData={items:[],revision:''},undoToken=null,memoryLimit=40;
  for(const [value,label] of Object.entries(categoryNames)){const option=document.createElement('option');option.value=value;option.textContent=label;get('memoryCategory').append(option);}
  async function loadMemory(){memoryData=await json('/api/memory');renderMemory();}
  function renderMemory(){
    const query=get('memorySearch').value.toLocaleLowerCase(),category=get('memoryCategory').value;
    const matches=memoryData.items.filter(item=>(!category||item.category===category)&&item.text.toLocaleLowerCase().includes(query));const container=get('memoryItems');container.replaceChildren();
    get('memoryNotice').textContent=`${matches.length} ${matches.length===1?'memory':'memories'}`;get('memoryMore').hidden=matches.length<=memoryLimit;
    for(const item of matches.slice(0,memoryLimit)){
      const details=document.createElement('details');details.className='memory-item';const summary=document.createElement('summary');summary.textContent=(categoryNames[item.category]||item.category)+' · '+item.text.slice(0,120);details.append(summary);
      const form=document.createElement('form');const inputs={};
      for(const [key,value] of Object.entries(item.fields)){
        const label=document.createElement('label');label.textContent={text:'Memory',problem:'Problem',solution:'Solution',summary:'Summary'}[key]||key;
        const input=document.createElement('textarea');input.value=value;input.rows=4;input.maxLength=30000;input.required=true;label.append(input);form.append(label);inputs[key]=input;
      }
      if(!item.editable){const p=document.createElement('p');p.textContent=item.text;form.append(p);}
      const actions=document.createElement('div');actions.className='memory-actions';const save=document.createElement('button');save.type='submit';save.className='primary-button';save.textContent='Save changes';save.hidden=!item.editable;
      const remove=document.createElement('button');remove.type='button';remove.className='subtle-button';remove.textContent='Remove';actions.append(save,remove);form.append(actions);details.append(form);container.append(details);
      const change=async fields=>{save.disabled=true;remove.disabled=true;try{const data=await json('/api/memory/change',{method:'POST',body:JSON.stringify({id:item.id,revision:memoryData.revision,fields})});undoToken=data.undo;get('memoryUndo').disabled=false;memoryData=data;renderMemory();toast(fields===null?'Memory removed. Undo is available.':'Memory updated. Undo is available.');}catch(error){toast(error.message);save.disabled=false;remove.disabled=false;}};
      form.onsubmit=event=>{event.preventDefault();change(Object.fromEntries(Object.entries(inputs).map(([key,input])=>[key,input.value])));};remove.onclick=()=>change(null);
    }
    if(!matches.length){const p=document.createElement('p');p.className='empty-workspace';p.textContent='No personal memories match this view.';container.append(p);}
  }
  async function openMemory(){closeSidebar();get('memoryDialog').showModal();get('memoryNotice').textContent='Loading personal memory…';try{await loadMemory();}catch(error){get('memoryNotice').textContent=error.message;}}
  get('memoryRefresh').onclick=()=>loadMemory().catch(error=>toast(error.message));
  get('conversationMemory').onclick=()=>{get('settingsDialog').close();openMemory();};
  for(const id of ['memorySearch','memoryCategory'])get(id).addEventListener(id==='memorySearch'?'input':'change',()=>{memoryLimit=40;renderMemory();});
  get('memoryMore').onclick=()=>{memoryLimit+=40;renderMemory();};
  get('memoryUndo').onclick=async()=>{if(!undoToken)return;try{memoryData=await json('/api/memory/undo',{method:'POST',body:JSON.stringify({token:undoToken})});undoToken=null;get('memoryUndo').disabled=true;renderMemory();toast('Memory change undone.');}catch(error){toast(error.message);}};

  let profiles=[];
  async function applyProfile(id){
    if(state.busy||state.preparing||state.live){toast('Finish the current task or Live voice before switching profiles.');return;}
    await json('/api/profiles/'+id+'/apply',{method:'POST'});await pollStatus();await loadModels();await profileSettings();toast('Model profile selected.');
  }
  async function profileSettings(){
    profiles=await json('/api/profiles');const inventory=await json('/api/models'),container=get('profileSettings');container.replaceChildren();
    for(const profile of profiles){
      const row=document.createElement('div');row.className='profile-row';const title=document.createElement('label');title.textContent=profile.name+(profile.active?' · active':'');
      const select=document.createElement('select');select.setAttribute('aria-label',profile.name+' model');
      for(const model of inventory.models.filter(m=>!profile.requires_media||m.media)){const option=document.createElement('option');option.value=model.id;option.textContent=model.name+' · '+(model.media?'text & media':'text');select.append(option);}
      select.value=profile.model_id||'';if(!select.value&&select.options.length)select.selectedIndex=0;title.append(select);row.append(title);
      const save=document.createElement('button');save.className='subtle-button';save.textContent='Save';save.disabled=!inventory.managed||!select.value;
      save.onclick=async()=>{try{await json('/api/profiles/'+profile.id,{method:'POST',body:JSON.stringify({model_id:select.value})});await profileSettings();toast('Profile saved.');}catch(error){toast(error.message);}};
      const apply=document.createElement('button');apply.className='subtle-button';apply.textContent='Use';apply.disabled=!inventory.managed||!inventory.models.some(m=>m.id===profile.model_id);apply.onclick=()=>applyProfile(profile.id).catch(error=>toast(error.message));row.append(save,apply);container.append(row);
    }
  }
  document.addEventListener('v6-settings-open',()=>profileSettings().catch(error=>toast(error.message)));

  async function loadDownloadSettings(){
    const data=await json('/api/media/download-settings');get('downloadFolder').value=data.folder;
    get('downloadAwareness').setAttribute('aria-checked',String(data.context_enabled));
    get('downloadFolderNotice').textContent='New downloads use this folder. Existing files stay where they are.';
    await loadDownloadActivity();
  }
  async function saveDownloadSettings(folder){
    get('saveDownloadFolder').disabled=true;get('resetDownloadFolder').disabled=true;
    try{const data=await json('/api/media/download-settings',{method:'POST',body:JSON.stringify({folder})});get('downloadFolder').value=data.folder;get('downloadFolderNotice').textContent='Saved. New downloads will use '+data.folder;}
    catch(error){get('downloadFolderNotice').textContent=error.message;}
    finally{get('saveDownloadFolder').disabled=false;get('resetDownloadFolder').disabled=false;}
  }
  get('downloadFolderForm').onsubmit=event=>{event.preventDefault();saveDownloadSettings(get('downloadFolder').value);};
  get('resetDownloadFolder').onclick=()=>saveDownloadSettings('');
  document.addEventListener('v6-settings-open',()=>loadDownloadSettings().catch(error=>{get('downloadFolderNotice').textContent=error.message;}));

  async function loadDownloadActivity(){
    const data=await json('/api/media/download-activity'),container=get('recentDownloads');container.replaceChildren();
    get('clearRecentDownloads').disabled=!data.items?.some(item=>!['queued','downloading','processing'].includes(item.state));
    if(!data.items?.length){const p=document.createElement('p');p.className='settings-caption';p.textContent='Your video downloads will appear here.';container.append(p);return;}
    const labels={completed:'Downloaded',file_missing:'File no longer found',downloading:'Downloading',queued:'Queued',processing:'Merging and verifying',failed:'Download failed',interrupted:'Interrupted'};
    for(const item of data.items){
      const row=document.createElement('div');row.className='recent-download';const title=document.createElement('strong');title.textContent=item.title;
      const status=document.createElement('small');status.textContent=(labels[item.state]||item.state)+(item.path?' · '+item.path:'');row.append(title,status);container.append(row);
    }
  }
  get('clearRecentDownloads').onclick=async()=>{
    const button=get('clearRecentDownloads');button.disabled=true;
    try{await json('/api/media/download-activity',{method:'DELETE'});await loadDownloadActivity();toast('Recent download history cleared. Files were kept.');}
    catch(error){button.disabled=false;toast(error.message);}
  };
  get('downloadAwareness').onclick=async()=>{
    const button=get('downloadAwareness');button.disabled=true;
    try{const data=await json('/api/media/download-awareness',{method:'POST',body:JSON.stringify({enabled:button.getAttribute('aria-checked')!=='true'})});button.setAttribute('aria-checked',String(data.context_enabled));}
    catch(error){toast(error.message);}finally{button.disabled=false;}
  };
  document.addEventListener('v6-download-updated',()=>{if(get('settingsDialog').open)loadDownloadActivity().catch(()=>{});});

  function settingsSection(key,focus=false){
    const tabs=[...document.querySelectorAll('[data-settings-tab]')];
    if(!tabs.some(tab=>tab.dataset.settingsTab===key))key='appearance';
    for(const tab of tabs){const active=tab.dataset.settingsTab===key;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;get(tab.getAttribute('aria-controls')).hidden=!active;if(active&&focus)tab.focus();}
    get('settingsDialog').querySelector('.settings-panels').scrollTop=0;
    if(key==='downloads')loadDownloadActivity().catch(()=>{});
    document.dispatchEvent(new CustomEvent('v6-settings-tab-changed',{detail:key}));
  }
  const settingsTabs=[...document.querySelectorAll('[data-settings-tab]')];
  settingsTabs.forEach(tab=>{
    tab.onclick=()=>settingsSection(tab.dataset.settingsTab);
    tab.onkeydown=event=>{
      const move=['ArrowDown','ArrowRight'].includes(event.key)?1:['ArrowUp','ArrowLeft'].includes(event.key)?-1:0;
      if(move||event.key==='Home'||event.key==='End'){
        event.preventDefault();
        const ordered=[...tab.closest('[role=tablist]').querySelectorAll('[data-settings-tab]')],index=ordered.indexOf(tab);
        const next=event.key==='Home'?0:event.key==='End'?ordered.length-1:(index+move+ordered.length)%ordered.length;
        settingsSection(ordered[next].dataset.settingsTab,true);
      }
    };
  });
  function settingsNavOrientation(){
    const compact=document.documentElement.dataset.v6Skin==='glass'?780:680;
    get('settingsDialog').querySelector('[role=tablist]').setAttribute('aria-orientation',innerWidth<=compact?'horizontal':'vertical');
  }
  settingsNavOrientation();window.addEventListener('resize',settingsNavOrientation);
  document.addEventListener('v6-settings-section',event=>settingsSection(event.detail));
  const settingsSearch=get('settingsSearch');
  const settingsResults=get('settingsSearchResults');
  const settingsEntries=settingsTabs.flatMap(tab=>{
    const panel=get(tab.getAttribute('aria-controls'));
    const section=tab.textContent.trim();
    const fields=[...panel.querySelectorAll('label[for], h3, h4, summary, .setting-row strong, select[aria-label], input[aria-label]')].map(target=>({
      target,label:target.getAttribute('aria-label')||target.textContent.trim(),
    }));
    return [{target:panel,label:section},...fields].filter(item=>item.label)
      .map(item=>({...item,section,key:tab.dataset.settingsTab}));
  });
  function activateSetting({target,key}){
    settingsSection(key,true);
    for(let parent=target.closest('details');parent;parent=parent.parentElement.closest('details'))parent.open=true;
    requestAnimationFrame(()=>{
      const visible=target.matches('[data-v6-settings-source]')?target.nextElementSibling:target;
      visible?.scrollIntoView({block:'nearest'});
    });
  }
  settingsSearch.addEventListener('v6-settings-search-index',event=>{
    event.detail(settingsEntries.map(entry=>({...entry,open:()=>activateSetting(entry)})));
  });
  settingsSearch.oninput=()=>{
    const words=settingsSearch.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    settingsResults.replaceChildren();
    settingsResults.hidden=!words.length;
    if(!words.length)return;
    const matches=settingsEntries.filter(({label,section})=>words.every(word=>(label+' '+section).toLowerCase().includes(word)));
    for(const {target,label,section,key} of matches.slice(0,10)){
      const result=document.createElement('button');
      result.type='button';
      result.textContent=label===section?label:label+' · '+section;
      result.onclick=()=>{
        settingsSearch.value='';
        settingsSearch.oninput();
        activateSetting({target,key});
      };
      settingsResults.append(result);
    }
    if(!matches.length)settingsResults.textContent='No settings found.';
  };
  get('settingsDialog').addEventListener('close',()=>{
    settingsSearch.value='';
    settingsSearch.oninput();
  });
  const themeRoot=document.documentElement;
  const themeButtons=[...document.querySelectorAll('[data-theme-option]')];
  const background=get('customBackground'),accent=get('customAccent');
  const backgroundLightness=get('customBackgroundLightness'),accentLightness=get('customAccentLightness');
  const modes=[...get('customBackgroundMode').querySelectorAll('[data-background-mode]')];
  const backgroundImageFile=get('backgroundImageFile');
  const chooseBackground=get('chooseBackgroundImage'),backgroundImageStatus=get('backgroundImageStatus');
  const wallpaperVideo=get('customWallpaperVideo');
  let backgroundImage=themeRoot.dataset.customBackgroundImage==='true'?'/api/appearance/background':'';
  let wallpaperKind=themeRoot.dataset.customWallpaperKind||'image';
  let backgroundMode=themeRoot.dataset.customBackgroundMode||'gradient';
  let savingTheme=false,themeTimer=null,pendingTheme=null,uploadingBackground=false,paletteVersion=0;
  const themeNotice=get('themeNotice');
  const colorControls=[
    {picker:background,slider:backgroundLightness,hex:get('customBackgroundHex'),rgb:get('customBackgroundRgb'),
      screen:get('pickBackgroundFromScreen')},
    {picker:accent,slider:accentLightness,hex:get('customAccentHex'),rgb:get('customAccentRgb'),
      screen:get('pickAccentFromScreen')},
  ];
  function colorChannels(hex){return hex.slice(1).match(/../g).map(part=>parseInt(part,16)/255);}
  function hasLightBackground(hex){
    const [r,g,b]=colorChannels(hex).map(value=>value<=.04045?value/12.92:((value+.055)/1.055)**2.4);
    return .2126*r+.7152*g+.0722*b>.179;
  }
  function hslOf(hex){
    const [r,g,b]=colorChannels(hex),max=Math.max(r,g,b),min=Math.min(r,g,b),span=max-min;
    const lightness=(min+max)/2;
    if(!span)return {hue:0,saturation:0,lightness};
    const hue=max===r?(g-b)/span:max===g?(b-r)/span+2:(r-g)/span+4;
    return {hue:(hue*60+360)%360,saturation:span/(1-Math.abs(2*lightness-1)),lightness};
  }
  function hueColor(hue,saturation,lightness){
    const amplitude=saturation*Math.min(lightness,1-lightness);
    return '#'+[0,8,4].map(channel=>{
      const phase=(channel+hue/30)%12;
      const value=lightness-amplitude*Math.max(-1,Math.min(phase-3,9-phase,1));
      return Math.round(255*value).toString(16).padStart(2,'0');
    }).join('');
  }
  function showTheme(theme=themeRoot.dataset.theme||'dark'){
    const custom=theme==='custom';
    themeRoot.dataset.theme=theme;
    themeRoot.dataset.customTone=hasLightBackground(background.value)?'light':'dark';
    document.querySelector('meta[name="color-scheme"]').content=theme==='light'||(custom&&themeRoot.dataset.customTone==='light')?'light':'dark';
    themeRoot.style.setProperty('--custom-background',background.value);
    themeRoot.style.setProperty('--custom-accent',accent.value);
    themeRoot.style.setProperty('--custom-accent-ink',hasLightBackground(accent.value)?'#000':'#fff');
    themeRoot.dataset.customBackgroundMode=backgroundMode;
    themeRoot.dataset.customBackgroundImage=String(!!backgroundImage);
    themeRoot.dataset.customWallpaperKind=wallpaperKind;
    if(backgroundImage&&wallpaperKind==='image')themeRoot.style.setProperty('--custom-image',`url("${backgroundImage}")`);
    else themeRoot.style.removeProperty('--custom-image');
    const videoVisible=custom&&backgroundMode==='image'&&!!backgroundImage&&wallpaperKind==='video';
    wallpaperVideo.hidden=!videoVisible;
    if(videoVisible){
      if(wallpaperVideo.getAttribute('src')!==backgroundImage)wallpaperVideo.src=backgroundImage;
      if(wallpaperVideo.paused)wallpaperVideo.play().catch(()=>{});
    }else if(!wallpaperVideo.paused)wallpaperVideo.pause();
    get('customBackgroundFile').hidden=backgroundMode!=='image';
    if(!uploadingBackground)backgroundImageStatus.textContent=backgroundImage?(wallpaperKind==='video'?'Video ready':'Image ready'):'Choose an image or video';
    for(const button of modes)button.setAttribute('aria-pressed',String(button.dataset.backgroundMode===backgroundMode));
    get('customThemeControls').hidden=!custom;
    get('presetAccents').hidden=custom;
    get('accentNotice').hidden=custom;
    for(const button of themeButtons){
      button.setAttribute('aria-pressed',String(button.dataset.themeOption===theme));
      if(button.dataset.themeOption==='custom')button.setAttribute('aria-expanded',String(custom));
    }
  }
  function asHex(channels){
    return '#'+channels.map(channel=>channel.toString(16).padStart(2,'0')).join('');
  }
  function syncColor(control,source){
    if(source!==control.hex){control.hex.value=control.picker.value;control.hex.removeAttribute('aria-invalid');}
    if(source!==control.rgb){
      control.rgb.value=colorChannels(control.picker.value).map(value=>Math.round(value*255)).join(', ');
      control.rgb.removeAttribute('aria-invalid');
    }
    if(source!==control.slider){
      control.hsl=hslOf(control.picker.value);
      control.slider.value=((1-control.hsl.lightness)*100).toFixed(1);
    }
    const darkness=Number(control.slider.value);
    const {hue,saturation}=control.hsl;
    const stops=[...new Set([0,50,100,darkness])].sort((a,b)=>a-b).map(position=>{
      const color=position===darkness?control.picker.value:hueColor(hue,saturation,1-position/100);
      return `${color} ${position}%`;
    });
    control.slider.setAttribute('aria-valuetext',`${(100-darkness).toFixed(1)}% lightness`);
    control.slider.style.setProperty('--lightness-track',`linear-gradient(90deg,${stops.join(',')})`);
    control.slider.style.setProperty('--lightness-thumb',control.picker.value);
    const channels=colorChannels(control.picker.value),value=Math.max(...channels),chroma=value-Math.min(...channels);
    control.spectrumSaturation=value?chroma/value:0;
    control.spectrumValue=value;
    if(chroma)control.spectrumHue=hslOf(control.picker.value).hue;
    const spectrumHue=control.spectrumHue||0;
    control.hueInput.value=Math.round(spectrumHue)%360;
    control.spectrum.style.setProperty('--spectrum-hue',hueColor(spectrumHue,1,.5));
    control.plane.style.setProperty('--spectrum-x',`${control.spectrumSaturation*100}%`);
    control.plane.style.setProperty('--spectrum-y',`${(1-value)*100}%`);
  }
  async function savePendingTheme(){
    clearTimeout(themeTimer);
    if(savingTheme||!pendingTheme)return;
    savingTheme=true;
    while(pendingTheme){
      const body=pendingTheme;pendingTheme=null;
      try{
        await json('/api/appearance',{method:'POST',body:JSON.stringify(body),keepalive:true});
        if(!pendingTheme)themeNotice.textContent='Theme saved.';
      }catch(error){if(!pendingTheme)themeNotice.textContent=error.message;}
    }
    savingTheme=false;
  }
  function queueTheme(delay=180){
    clearTimeout(themeTimer);
    pendingTheme={theme:themeRoot.dataset.theme,custom_background:background.value,custom_accent:accent.value,
      custom_background_mode:backgroundMode};
    themeNotice.textContent='Saving theme…';
    if(delay)themeTimer=setTimeout(savePendingTheme,delay);
    else void savePendingTheme();
  }
  function commitColor(control,value,source){
    paletteVersion++;
    control.picker.value=value;
    syncColor(control,source);
    showTheme('custom');queueTheme();
  }
  function parseColor(input,format){
    const text=input.trim().toLowerCase();
    if(format==='hex'){
      const digits=text.replace(/^#/,'');
      if(/^[0-9a-f]{6}$/.test(digits))return '#'+digits;
      if(/^[0-9a-f]{3}$/.test(digits))return '#'+[...digits].map(value=>value.repeat(2)).join('');
      return null;
    }
    const value=text.startsWith('rgb(')&&text.endsWith(')')?text.slice(4,-1):text;
    const channels=value.trim().split(/\s*,\s*|\s+/);
    return channels.length===3&&channels.every(channel=>/^\d{1,3}$/.test(channel)&&Number(channel)<=255)?asHex(channels.map(Number)):null;
  }
  async function pickScreenColor(control){
    const desktop=window.pywebview?.api;
    try{
      let color;
      if(desktop?.pick_screen_color){
        const result=await desktop.pick_screen_color();
        if(result?.error){themeNotice.textContent=result.error;return;}
        color=result;
      }else if(window.EyeDropper){
        color=(await new window.EyeDropper().open()).sRGBHex;
      }else{
        control.picker.click();return;
      }
      if(/^#[0-9a-f]{6}$/i.test(color||'')&&themeRoot.dataset.theme==='custom')commitColor(control,color);
    }catch(error){if(error.name!=='AbortError')themeNotice.textContent=error.message;}
  }
  async function sampleWallpaper(){
    if(!backgroundImage)return;
    const version=++paletteVersion;
    try{
      let image;
      if(wallpaperKind==='video'){
        image=wallpaperVideo;
        if(image.readyState<2)await new Promise((resolve,reject)=>{
          const timer=setTimeout(()=>reject(new Error('Video preview timed out.')),8000);
          image.addEventListener('loadeddata',()=>{clearTimeout(timer);resolve();},{once:true});
          image.addEventListener('error',()=>{clearTimeout(timer);reject(new Error('This video could not be played.'));},{once:true});
        });
      }else{
        image=new Image();image.src=backgroundImage;await image.decode();
      }
      if(version!==paletteVersion||backgroundMode!=='image'||themeRoot.dataset.theme!=='custom')return;
      const canvas=document.createElement('canvas');canvas.width=48;canvas.height=48;
      const context=canvas.getContext('2d',{willReadFrequently:true});
      context.drawImage(image,0,0,48,48);
      const pixels=context.getImageData(0,0,48,48).data,bins=new Map();
      for(let i=0;i<pixels.length;i+=4){
        const r=pixels[i],g=pixels[i+1],b=pixels[i+2];
        const key=(r>>5)*64+(g>>5)*8+(b>>5);
        const bin=bins.get(key)||{sum:[0,0,0],count:0};
        bin.sum[0]+=r;bin.sum[1]+=g;bin.sum[2]+=b;bin.count++;
        bins.set(key,bin);
      }
      const palette=[...bins.values()].sort((a,b)=>b.count-a.count)
        .map(bin=>({color:bin.sum.map(value=>Math.round(value/bin.count)),count:bin.count}));
      const base=palette[0].color;
      const score=entry=>{
        const distance=Math.hypot(...entry.color.map((value,index)=>value-base[index]));
        const saturation=Math.max(...entry.color)-Math.min(...entry.color);
        return distance+saturation*.65+Math.sqrt(entry.count)*3;
      };
      const highlight=palette.slice(1).filter(entry=>entry.count>=12).sort((a,b)=>score(b)-score(a))[0];
      background.value=asHex(base);
      accent.value=asHex(highlight?.color||base.map(value=>Math.round(value*.65+(hasLightBackground(background.value)?0:89))));
      for(const control of colorControls)syncColor(control);
      showTheme();queueTheme(0);
    }catch{if(version===paletteVersion)backgroundImageStatus.textContent='Could not sample colors from this wallpaper.';}
  }
  for(const button of themeButtons)button.onclick=()=>{
    paletteVersion++;
    showTheme(button.dataset.themeOption);queueTheme(0);
  };
  for(const control of colorControls){
    const {picker,slider,hex,rgb,screen}=control;
    control.spectrum=picker.closest('.custom-theme-color').querySelector('.custom-spectrum');
    control.plane=control.spectrum.querySelector('.spectrum-plane');
    control.hueInput=control.spectrum.querySelector('.spectrum-hue');
    const pickSpectrum=(saturation,value)=>{
      const hue=colorChannels(hueColor(control.spectrumHue||0,1,.5));
      commitColor(control,asHex(hue.map(channel=>Math.round(255*value*(1-saturation*(1-channel))))));
    };
    const pickPlane=event=>{
      const rect=control.plane.getBoundingClientRect();
      const clamp=value=>Math.max(0,Math.min(1,value));
      pickSpectrum(clamp((event.clientX-rect.left)/rect.width),clamp(1-(event.clientY-rect.top)/rect.height));
    };
    control.plane.onpointerdown=event=>{if(event.button===0){control.plane.setPointerCapture(event.pointerId);pickPlane(event);}};
    control.plane.onpointermove=event=>{if(control.plane.hasPointerCapture(event.pointerId))pickPlane(event);};
    control.plane.onkeydown=event=>{
      const delta={ArrowLeft:[-.02,0],ArrowRight:[.02,0],ArrowDown:[0,-.02],ArrowUp:[0,.02]}[event.key];
      if(!delta)return;
      event.preventDefault();
      pickSpectrum(Math.max(0,Math.min(1,control.spectrumSaturation+delta[0])),
        Math.max(0,Math.min(1,control.spectrumValue+delta[1])));
    };
    control.hueInput.oninput=()=>{control.spectrumHue=Number(control.hueInput.value);pickSpectrum(control.spectrumSaturation,control.spectrumValue);};
    picker.oninput=()=>commitColor(control,picker.value,picker);
    slider.oninput=()=>commitColor(control,hueColor(control.hsl.hue,control.hsl.saturation,1-Number(slider.value)/100),slider);
    screen.onclick=()=>pickScreenColor(control);
    for(const button of picker.closest('.custom-theme-color').querySelectorAll('[data-color]')){
      button.onclick=()=>commitColor(control,button.dataset.color);
    }
    for(const [field,format] of [[hex,'hex'],[rgb,'rgb']]){
      field.oninput=()=>{
        const color=parseColor(field.value,format);
        if(color){field.removeAttribute('aria-invalid');commitColor(control,color,field);}
      };
      field.onblur=()=>{
        if(!parseColor(field.value,format)){
          field.setAttribute('aria-invalid','true');
          themeNotice.textContent=format==='hex'?'Enter a hex color like #4d8eff.':'Enter three RGB values from 0 to 255.';
        }else syncColor(control);
      };
    }
  }
  for(const button of modes)button.onclick=()=>{
    if(backgroundMode===button.dataset.backgroundMode)return;
    paletteVersion++;
    backgroundMode=button.dataset.backgroundMode;
    showTheme('custom');queueTheme(0);
    if(backgroundMode==='image')void sampleWallpaper();
  };
  chooseBackground.onclick=()=>backgroundImageFile.click();
  backgroundImageFile.onchange=async()=>{
    const file=backgroundImageFile.files[0];
    if(!file||uploadingBackground)return;
    uploadingBackground=true;chooseBackground.disabled=true;
    backgroundImageStatus.textContent='Preparing wallpaper…';
    try{
      const form=new FormData();form.append('file',file);
      const result=await json('/api/appearance/background',{method:'POST',body:form});
      wallpaperKind=result.kind||'image';
      backgroundImage='/api/appearance/background?v='+Date.now();
      uploadingBackground=false;
      showTheme();
      if(backgroundMode==='image'&&themeRoot.dataset.theme==='custom')await sampleWallpaper();
    }catch(error){backgroundImageStatus.textContent=error.message;}
    finally{backgroundImageFile.value='';uploadingBackground=false;chooseBackground.disabled=false;}
  };
  get('settingsDialog').addEventListener('close',()=>{for(const control of colorControls)syncColor(control);void savePendingTheme();});
  window.addEventListener('pagehide',savePendingTheme);
  background.value=themeRoot.dataset.customBackground||background.value;
  accent.value=themeRoot.dataset.customAccent||accent.value;
  for(const control of colorControls)syncColor(control);
  showTheme();
  const bubbleSelect=get('bubbleStyle'),bubbleRoot=document.documentElement;
  bubbleSelect.value=bubbleRoot.dataset.bubble||'default';
  bubbleSelect.onchange=async()=>{
    const previous=bubbleRoot.dataset.bubble||'default';
    bubbleSelect.disabled=true;bubbleRoot.dataset.bubble=bubbleSelect.value;
    try{
      const data=await json('/api/appearance',{method:'POST',body:JSON.stringify({bubble:bubbleSelect.value})});
      bubbleRoot.dataset.bubble=data.bubble;bubbleSelect.value=data.bubble;get('bubbleNotice').textContent='Bubble style saved.';
    }catch(error){bubbleRoot.dataset.bubble=previous;bubbleSelect.value=previous;get('bubbleNotice').textContent=error.message;}
    finally{bubbleSelect.disabled=false;}
  };

  let contextData=null,contextRequest=0,contextSaving=false;
  function showContext(){
    if(!contextData)return;const choice=contextData.choices[Number(get('contextSlider').value)];if(!choice)return;
    get('contextTokens').textContent=choice.tokens.toLocaleString()+' tokens';
    get('contextSlider').setAttribute('aria-valuetext',choice.tokens.toLocaleString()+' tokens'+(choice.tokens===contextData.recommended?', recommended':''));
    get('contextRange').textContent=`V6 minimum ${contextData.minimum.toLocaleString()} · ${contextData.maximum_known?'Model maximum':'Conservative maximum'} ${contextData.maximum.toLocaleString()} · Recommended ${contextData.recommended.toLocaleString()}`;
    get('contextVram').textContent=({'within-budget':'Within estimated budget · ',tight:'Little headroom · ','over-budget':'Above working budget · ',unknown:'Fit unconfirmed · '}[choice.rating]||'')+(choice.vram_gib==null?'VRAM estimate unavailable':`Estimated VRAM: ${choice.vram_gib.toFixed(1)} GiB`)+(contextData.gpu_total_gib?` · GPU ${contextData.gpu_total_gib.toFixed(1)} GiB`:'')+(contextData.gpu_budget_gib!=null?` · Working budget ${contextData.gpu_budget_gib.toFixed(1)} GiB`:'');
    get('contextVram').classList.toggle('context-warning',choice.may_exceed_gpu||choice.untested_long_context||choice.rating==='unknown');
    get('contextEstimate').textContent=(choice.may_exceed_gpu?'Above the estimated working budget. Loading may run out of VRAM; Recommended leaves more room. ':'')+(choice.untested_long_context?'This long context has not been tested on your GPU. The model maximum is an architecture limit, not a fit guarantee. ':'')+contextData.estimate_note;
    get('contextSave').disabled=contextSaving||choice.tokens===contextData.selected;
  }
  async function loadContextSettings(){
    if(!get('settingsDialog').open)return;const id=get('modelSelect').value,request=++contextRequest;
    contextData=null;get('contextSlider').disabled=true;get('contextSave').disabled=true;get('contextRecommended').disabled=true;
    get('contextTokens').textContent='Loading…';
    try{
      if(!id)throw new Error('Choose a local model to configure its context.');
      const data=await json('/api/models/context?model_id='+encodeURIComponent(id));if(request!==contextRequest)return;
      contextData=data;get('contextSlider').max=data.choices.length-1;get('contextSlider').value=data.choices.findIndex(c=>c.tokens===data.selected);get('contextSlider').disabled=false;get('contextRecommended').disabled=false;
      const tick=document.createElement('option');tick.value=data.choices.findIndex(c=>c.tokens===data.recommended);tick.label='Recommended';get('contextTicks').replaceChildren(tick);
      get('contextNotice').textContent='Saved for '+data.model_name+'. Changes reload this model on its next message. Personal memory is separate.';showContext();
    }catch(error){if(request!==contextRequest)return;get('contextTokens').textContent='Unavailable';get('contextNotice').textContent=error.message;get('contextRange').textContent='';get('contextVram').textContent='';get('contextEstimate').textContent='';}
  }
  get('contextSlider').oninput=showContext;
  get('contextRecommended').onclick=()=>{if(!contextData)return;get('contextSlider').value=contextData.choices.findIndex(c=>c.tokens===contextData.recommended);showContext();};
  get('contextSave').onclick=async()=>{
    if(!contextData||contextSaving)return;
    if(state.busy||state.preparing||state.live){toast('Finish or stop the current reply and Live voice before changing context.');return;}
    const originalData=contextData,id=contextData.model_id,tokens=contextData.choices[Number(get('contextSlider').value)].tokens;
    contextSaving=true;get('contextSlider').disabled=true;get('contextRecommended').disabled=true;showContext();
    try{await json('/api/models/context',{method:'POST',body:JSON.stringify({id,tokens})});await pollStatus();if(contextData===originalData){get('contextNotice').textContent='Context saved. It will take effect the next time this model loads.';contextData.selected=tokens;}}
    catch(error){get('contextNotice').textContent=error.message;}
    finally{contextSaving=false;if(contextData===originalData){get('contextSlider').disabled=false;get('contextRecommended').disabled=false;showContext();}else loadContextSettings();}
  };
  get('modelSelect').addEventListener('change',loadContextSettings);
  document.addEventListener('v6-models-loaded',loadContextSettings);

  let commands=[],selected=0;
  async function openCommands(){
    if(document.querySelector('dialog[open]'))return;closeSidebar();get('commandDialog').showModal();get('commandInput').value='';selected=0;
    try{profiles=await json('/api/profiles');}catch{profiles=[];}renderCommands();get('commandInput').focus();
  }
  function choices(){
    const list=[
      {name:'New chat',hint:'Ctrl N',run:()=>newChat()},
      {name:'Temporary chat',hint:'Session only',run:()=>newChat(true)},
      {name:'Search chats',hint:'Ctrl K',run:()=>search()},
      {name:'Model settings',hint:'Models & profiles',run:()=>openSettings('models')},
      {name:'Now playing',hint:'Media controls',run:()=>{if(innerWidth<=780)document.body.classList.add('sidebar-open');else{document.body.classList.remove('sidebar-collapsed');localStorage.setItem('v6-beta-sidebar','false');}sidebarState();document.dispatchEvent(new Event('v6-now-playing-expand'));get('nowPlaying').querySelector('summary').focus();}},
      {name:'Play or pause current media',hint:'Selected source',run:()=>get('npToggle').click()},
      {name:'Next media track',hint:'Selected source',run:()=>get('npNext').click()}
    ];
    for(const profile of profiles)if(profile.model_id)list.push({name:'Use '+profile.name+' profile',hint:'Switch model',run:()=>applyProfile(profile.id)});
    for(const chat of state.chats)list.push({name:chat.title,hint:'Open chat',run:()=>openChat(chat.id)});
    const query=get('commandInput').value.toLocaleLowerCase();return list.filter(item=>(item.name+' '+item.hint).toLocaleLowerCase().includes(query)).slice(0,60);
  }
  function runCommand(index){const command=commands[index];if(!command)return;get('commandDialog').close();Promise.resolve(command.run()).catch(error=>toast(error.message));}
  function renderCommands(){
    commands=choices();selected=Math.min(selected,Math.max(0,commands.length-1));const container=get('commandResults');container.replaceChildren();
    commands.forEach((command,index)=>{const button=document.createElement('button');button.id='command-option-'+index;button.setAttribute('role','option');button.setAttribute('aria-selected',String(index===selected));button.tabIndex=-1;
      const name=document.createElement('span');name.textContent=command.name;const hint=document.createElement('small');hint.textContent=command.hint;button.append(name,hint);button.onclick=()=>runCommand(index);container.append(button);
    });
    get('commandInput').setAttribute('aria-activedescendant',commands.length?'command-option-'+selected:'');
    if(!commands.length){const p=document.createElement('p');p.className='empty-workspace';p.textContent='No matching commands or chats.';container.append(p);}
  }
  get('commandButton').onclick=openCommands;get('commandInput').oninput=()=>{selected=0;renderCommands();};
  get('commandInput').onkeydown=event=>{if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();selected=(selected+(event.key==='ArrowDown'?1:-1)+Math.max(1,commands.length))%Math.max(1,commands.length);renderCommands();get('commandResults').querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'});}if(event.key==='Enter'){event.preventDefault();runCommand(selected);}};
  document.addEventListener('keydown',event=>{if((event.ctrlKey||event.metaKey)&&event.shiftKey&&event.key.toLowerCase()==='p'){event.preventDefault();openCommands();}});
})();
