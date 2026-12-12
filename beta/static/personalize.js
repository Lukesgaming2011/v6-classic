'use strict';
(()=>{
  const choices=[...document.querySelectorAll('[data-accent-option]')];
  function show(){for(const button of choices)button.setAttribute('aria-pressed',String(button.dataset.accentOption===(document.documentElement.dataset.accent||'green')));}
  for(const button of choices)button.onclick=async()=>{
    choices.forEach(b=>b.disabled=true);
    try{
      const look=await json('/api/appearance',{method:'POST',body:JSON.stringify({accent:button.dataset.accentOption})});
      document.documentElement.dataset.accent=look.accent;show();document.getElementById('accentNotice').textContent='Accent saved for this workspace.';
    }catch(error){document.getElementById('accentNotice').textContent=error.message;}
    finally{choices.forEach(b=>b.disabled=false);}
  };
  show();
  const root=document.documentElement;
  function updateDesktopCaption(){
    window.pywebview?.api?.style_caption?.(root.dataset.theme,root.dataset.customBackground).catch(()=>{});
  }
  window.addEventListener('pywebviewready',updateDesktopCaption);
  new MutationObserver(updateDesktopCaption).observe(root,{attributes:true,attributeFilter:['data-theme','data-custom-background']});
  updateDesktopCaption();
  for(const [id,setting,key,optionsId] of [
    ['showYouTubeDownloads','youtube_downloads','youtubeDownloads'],
    ['showPhoneControls','phone_controls','phoneControls','phoneAppearanceOptions'],
    ['showPhoneMirror','phone_mirror','phoneMirror'],
    ['showPhoneHandoff','phone_handoff','phoneHandoff'],
    ['showSidebarMedia','media_player','mediaPlayer','mediaAppearanceOptions'],
    ['showSidebarExtras','sidebar_extras','sidebarExtras','sidebarAppearanceOptions'],
    ['showMediaLyrics','media_lyrics','mediaLyrics'],
    ['showSidebarWeather','sidebar_weather','sidebarWeather'],
    ['showWeatherEffects','weather_effects','weatherEffects'],
    ['showSidebarClock','sidebar_clock','sidebarClock'],
  ]){
    const toggle=document.getElementById(id);
    const options=optionsId?document.getElementById(optionsId):null;
    const syncToggle=()=>{
      toggle.checked=root.dataset[key]!=='false';
      if(options)options.disabled=!toggle.checked;
    };
    syncToggle();
    toggle.onchange=async()=>{
      toggle.disabled=true;
      try{
        const look=await json('/api/appearance',{method:'POST',body:JSON.stringify({[setting]:toggle.checked})});
        root.dataset[key]=String(look[setting]);
        document.dispatchEvent(new Event('v6-media-appearance'));
      }catch(error){toast(error.message);}
      finally{syncToggle();toggle.disabled=false;}
    };
  }
  const workspaceForm=document.getElementById('workspaceProfileForm');
  const workspaceName=document.getElementById('workspaceName');
  const avatarImage=document.getElementById('workspaceAvatarImage');
  const avatarInitial=document.getElementById('workspaceAvatarInitial');
  const avatarFile=document.getElementById('workspaceAvatarFile');
  const removeAvatar=document.getElementById('removeWorkspaceAvatar');
  const profileStatus=document.getElementById('workspaceProfileStatus');
  function showWorkspaceName(name){
    workspaceName.value=name;
    const label=document.getElementById('workspaceProfileName');
    label.textContent=label.title=name;
    avatarInitial.textContent=Array.from(name)[0].toLocaleUpperCase();
  }
  function showWorkspaceAvatar(active){
    avatarImage.hidden=!active;
    avatarInitial.hidden=active;
    removeAvatar.hidden=!active;
    if(active)avatarImage.src='/api/appearance/avatar?v='+Date.now();
    else avatarImage.removeAttribute('src');
  }
  showWorkspaceName(root.dataset.workspaceName||'Local workspace');
  showWorkspaceAvatar(root.dataset.workspaceAvatar==='true');
  workspaceForm.onsubmit=async event=>{
    event.preventDefault();
    const submit=workspaceForm.querySelector('button');
    submit.disabled=true;
    try{
      const look=await json('/api/appearance',{method:'POST',body:JSON.stringify({workspace_name:workspaceName.value})});
      showWorkspaceName(look.workspace_name);profileStatus.textContent='Workspace name saved.';
    }catch(error){profileStatus.textContent=error.message;}
    finally{submit.disabled=false;}
  };
  const chooseAvatar=document.getElementById('chooseWorkspaceAvatar');
  chooseAvatar.onclick=()=>avatarFile.click();
  async function updateAvatar(method,body){
    chooseAvatar.disabled=removeAvatar.disabled=true;
    try{
      await json('/api/appearance/avatar',{method,body});
      showWorkspaceAvatar(method==='POST');
      profileStatus.textContent=method==='POST'?'Profile picture saved.':'Profile picture removed.';
    }catch(error){profileStatus.textContent=error.message;}
    finally{chooseAvatar.disabled=removeAvatar.disabled=false;}
  }
  avatarFile.onchange=()=>{
    const file=avatarFile.files[0];
    avatarFile.value='';
    if(!file)return;
    const form=new FormData();form.append('file',file);
    updateAvatar('POST',form);
  };
  removeAvatar.onclick=()=>updateAvatar('DELETE');
  getClock();
  function getClock(){
    const select=document.getElementById('uiClockFormat'), display=document.getElementById('sidebarClock');
    let format='12h';
    function draw(){
      const now=new Date();
      display.textContent=new Intl.DateTimeFormat('en-US',{hour:'numeric',minute:'2-digit',hourCycle:format==='24h'?'h23':'h12'}).format(now);
      display.dateTime=now.toISOString();
    }
    json('/api/appearance').then(look=>{select.value=format=look.clock_format||'12h';draw();}).catch(()=>{});
    select.onchange=async()=>{
      try{
        const look=await json('/api/appearance',{method:'POST',body:JSON.stringify({clock_format:select.value})});
        format=look.clock_format;draw();
      }catch(error){select.value=format;toast(error.message);}
    };
    draw();setInterval(draw,1000);
  }
  const typography=[['font',document.getElementById('uiFont')],['weight',document.getElementById('uiWeight')]];
  const typographyStatus=document.getElementById('typographyStatus');
  for(const [field,select] of typography){
    select.value=root.dataset[field]||(field==='font'?'default':'normal');
    select.onchange=async()=>{
      const previous=root.dataset[field];
      root.dataset[field]=select.value;
      select.disabled=true;
      try{
        const look=await json('/api/appearance',{method:'POST',body:JSON.stringify({[field]:select.value})});
        root.dataset[field]=look[field];typographyStatus.textContent='Typography saved.';
      }catch(error){root.dataset[field]=select.value=previous;typographyStatus.textContent=error.message;}
      finally{select.disabled=false;}
    };
  }
  const zoom=document.getElementById('uiZoom');
  const zoomValue=document.getElementById('uiZoomValue');
  const zoomReset=document.getElementById('uiZoomReset');
  const zoomOut=document.getElementById('uiZoomOut');
  const zoomIn=document.getElementById('uiZoomIn');
  const zoomStatus=document.getElementById('uiZoomStatus');
  let savedZoom=parseInt(root.style.zoom,10)||100;
  // Chromium may normalize CSS zoom percentages to a multiplier.
  if(!root.style.zoom.endsWith('%'))savedZoom=Math.round((Number(root.style.zoom)||1)*100);
  function previewZoom(value){
    zoom.value=value;
    root.style.zoom=value+'%';
    root.style.setProperty('--ui-scale',value/100);
    zoomValue.value=value+'%';
    zoom.setAttribute('aria-valuetext',value+' percent');
  }
  async function saveZoom(value){
    zoom.disabled=zoomReset.disabled=zoomOut.disabled=zoomIn.disabled=true;
    try{
      const look=await json('/api/appearance',{method:'POST',body:JSON.stringify({zoom:value})});
      savedZoom=look.zoom;
      zoomStatus.textContent='Zoom saved.';
    }catch(error){
      previewZoom(savedZoom);
      zoomStatus.textContent=error.message;
    }finally{zoom.disabled=zoomReset.disabled=zoomOut.disabled=zoomIn.disabled=false;}
  }
  previewZoom(savedZoom);
  zoom.oninput=()=>previewZoom(zoom.valueAsNumber);
  zoom.onchange=()=>saveZoom(zoom.valueAsNumber);
  zoomReset.onclick=()=>{previewZoom(100);saveZoom(100);};
  function stepZoom(direction){
    const value=Math.max(Number(zoom.min),Math.min(Number(zoom.max),zoom.valueAsNumber+direction*Number(zoom.step)));
    if(value!==zoom.valueAsNumber){previewZoom(value);saveZoom(value);}
  }
  zoomOut.onclick=()=>stepZoom(-1);
  zoomIn.onclick=()=>stepZoom(1);
})();
