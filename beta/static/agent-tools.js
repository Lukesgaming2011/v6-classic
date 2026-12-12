'use strict';
(()=>{
  const get=id=>document.getElementById(id), path='/api/agent-tools';
  const panel=get('settings-panel-agent'), status=get('agentStatus');
  get('hubspaceConnect').onsubmit=async event=>{
    event.preventDefault();
    const button=event.submitter,username=get('hubspaceUsername'),password=get('hubspacePassword'),message=get('hubspaceStatus');
    button.disabled=true;message.textContent='Checking your Hubspace sign-in…';
    try{
      const result=await json(path+'/hubspace',{method:'PUT',body:JSON.stringify({username:username.value,password:password.value})});
      message.textContent=result.devices?`Connected. Found ${result.devices} Hubspace devices.`:'Signed in, but this account has no Hubspace devices.';
    }catch(error){message.textContent=error.message;}
    finally{password.value='';button.disabled=false;}
  };
  let inventory,loading=false,building=false;
  const access=get('agentAccess'),accessStatus=get('agentAccessStatus');
  function renderAccess(){
    access.querySelector('input[value="'+inventory.access+'"]').checked=true;
    access.disabled=false;
  }
  access.onchange=async event=>{
    access.disabled=true;accessStatus.textContent='Saving…';
    try{
      const result=await json(path+'/access',{method:'PUT',body:JSON.stringify({access:event.target.value})});
      inventory.access=result.access;
      accessStatus.textContent='Saved. Start a new reply to use the selected access level.';
    }catch(error){accessStatus.textContent=error.message;}
    finally{renderAccess();}
  };
  const expandedGroups=new Set();
  function node(tag,value){const el=document.createElement(tag);if(value)el.textContent=value;return el;}
  function render(){
    const filter=get('agentFilter').value.trim().toLowerCase();
    const native=get('agentNative'), reusable=get('agentReusable');
    native.replaceChildren();reusable.replaceChildren();
    const groups=new Map();
    for(const item of inventory.native){
      const title=item.label;
      if(filter&&!(title+' '+item.name+' '+item.description+' '+item.group+' '+(item.dependencies||[]).map(p=>p.name).join(' ')).toLowerCase().includes(filter))continue;
      if(!groups.has(item.group)){
        const section=node('details');section.className='agent-tool-group';
        section.open=!!filter||expandedGroups.has(item.group);
        section.addEventListener('toggle',()=>{
          if(filter)return;
          if(section.open)expandedGroups.add(item.group);
          else expandedGroups.delete(item.group);
        });
        section.append(node('summary',item.group));native.append(section);groups.set(item.group,section);
      }
      const row=node('label'), input=node('input'), copy=node('span'), heading=node('strong',title);
      row.className='agent-tool-row';input.type='checkbox';input.checked=item.enabled;input.disabled=!inventory.managed;
      input.setAttribute('role','switch');input.setAttribute('aria-label',title);
      heading.className='agent-tool-name';copy.append(heading,node('small',item.description||item.name));
      const toggle=node('span'),track=node('span');
      toggle.className='settings-switch';track.setAttribute('aria-hidden','true');
      toggle.append(input,track);row.append(copy,toggle);groups.get(item.group).append(row);
      const dependencies=node('details');dependencies.className='agent-dependencies';
      groups.get(item.group).append(dependencies);
      function showDependencies(){
        const packages=item.dependencies||[];
        const missing=packages.filter(entry=>!entry.installed);
        dependencies.replaceChildren(node('summary',packages.length?`Python packages · ${packages.length}${missing.length?` · ${missing.length} missing`:' · installed'}`:'Python packages · none required'));
        if(!packages.length){
          dependencies.append(node('small','This tool has no listed pip packages. It may still require a separate app or device.'));
          return;
        }
        const list=node('ul');
        for(const entry of packages)list.append(node('li',entry.name+(entry.installed?' · installed':' · missing')));
        dependencies.append(list);
        const command=node('code','python -m pip install '+(missing.length?missing:packages).map(p=>p.name).join(' '));command.className='agent-pip-command';
        dependencies.append(command);
        if(inventory.managed&&missing.length){
          const button=node('button','Install missing packages');button.type='button';button.className='subtle-button';
          dependencies.append(button);
          button.onclick=async()=>{
            button.disabled=true;status.textContent='Installing packages for '+title+'…';
            try{
              const result=await json(path+'/native/'+encodeURIComponent(item.name)+'/dependencies',{method:'POST'});
              item.dependencies=result.dependencies;showDependencies();
              status.textContent=item.dependencies.every(entry=>entry.installed)?'Packages installed. Restart V6 if the tool was already loaded.':'Installation finished. Restart V6 to refresh availability.';
            }catch(error){status.textContent=error.message;button.disabled=false;}
          };
        }
      }
      showDependencies();
      input.onchange=async()=>{
        const enabled=input.checked;input.disabled=true;
        try{
          await json(path+'/native/'+encodeURIComponent(item.name),{method:'POST',body:JSON.stringify({enabled})});
          item.enabled=enabled;status.textContent=title+(enabled?' enabled.':' disabled.');
          syncCreator();
        }catch(error){input.checked=item.enabled;status.textContent=error.message;}
        finally{input.disabled=false;}
      };
    }
    if(!native.childElementCount)native.append(node('p','No tools match your search.'));
    for(const tool of inventory.reusable){
      const row=node('div');row.className='agent-tool-row';
      const copy=node('span');copy.append(node('strong',tool.name),node('small',tool.description));
      row.append(copy,node('small',`v${tool.revision} · ${tool.test_count} tests`));reusable.append(row);
    }
    if(!reusable.childElementCount)reusable.append(node('p','No tested tools saved yet.'));
    syncCreator();
  }
  function syncCreator(){
    const enabled=inventory?.native.find(item=>item.name==='sandbox_tools')?.enabled;
    get('agentDraftTool').disabled=building||!enabled||!inventory.managed;
    get('agentSaveTool').disabled=!enabled;
  }
  async function load(){
    if(loading)return;loading=true;
    try{inventory=await json(path);renderAccess();render();if(!inventory.managed)status.textContent='The external engine manages its own tool permissions. In Limited access, V6 handles current weather and public page lookups directly.';}
    catch(error){status.textContent=error.message;}finally{loading=false;}
  }
  document.addEventListener('v6-settings-tab-changed',event=>{if(event.detail==='agent')load();});
  get('agentFilter').oninput=()=>{if(inventory)render();};
  get('agentDraftTool').onclick=async()=>{
    const request=get('agentToolIdea').value.trim(),resultBox=get('agentBuildResult');
    if(!request){get('agentToolIdea').focus();return;}
    building=true;syncCreator();resultBox.hidden=true;status.textContent='Local model is preparing the proposal…';
    try{
      const result=await json(path+'/build',{method:'POST',body:JSON.stringify({idea:request})});
      if(result.kind==='draft'){
        resultBox.textContent=result.plan;resultBox.hidden=false;status.textContent='Integration draft ready for review.';
      }else if(result.verified){
        status.textContent=`Saved ${result.name}. ${result.test_count} sandbox tests passed.`;await load();
      }else status.textContent=result.error||'The proposed tool did not pass validation.';
    }catch(error){status.textContent=error.message;}
    finally{building=false;syncCreator();}
  };
  get('agentSaveTool').onclick=async()=>{
    const button=get('agentSaveTool');button.disabled=true;status.textContent='Running tests in the sandbox…';
    try{
      const result=await json(path+'/reusable',{method:'POST',body:JSON.stringify({
        name:get('agentToolName').value.trim(),description:get('agentToolDescription').value.trim(),
        code:get('agentToolCode').value,tests:JSON.parse(get('agentToolTests').value)
      })});
      if(!result.verified){
        const failure=result.tests?.find(test=>!test.passed);
        status.textContent=(result.error||'Tests failed.')+(failure?` Expected ${JSON.stringify(failure.expected)}; observed ${JSON.stringify(failure.observed?.result??failure.observed?.error??null)}.`:'');
        return;
      }
      status.textContent=`Saved ${result.name} (revision ${result.revision}). ${result.test_count} tests passed.`;await load();
    }catch(error){status.textContent=error.message;}finally{syncCreator();}
  };
})();
