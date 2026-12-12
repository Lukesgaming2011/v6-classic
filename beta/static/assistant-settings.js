'use strict';
(()=>{
  const root=document.documentElement;
  const nameInput=document.getElementById('assistantName');
  const promptInput=document.getElementById('assistantSystemPrompt');
  const savePrompt=document.getElementById('assistantSavePrompt');
  const status=document.getElementById('assistantSettingsStatus');
  let savedName=root.dataset.assistantName||'V6';
  let pendingName=Promise.resolve();

  function showName(value){
    root.dataset.assistantName=value;
    document.querySelectorAll('.assistant .message-author').forEach(label=>{label.textContent=value;});
  }

  nameInput.value=savedName;
  nameInput.addEventListener('input',()=>showName(nameInput.value.trim()||'V6'));
  nameInput.addEventListener('change',()=>{
    const value=nameInput.value.trim()||'V6';
    nameInput.value=value;
    pendingName=pendingName.then(async()=>{
      try{
        const saved=await json('/api/appearance',{method:'POST',body:JSON.stringify({assistant_name:value})});
        savedName=saved.assistant_name;
        status.textContent='Assistant name saved.';
      }catch(error){
        if(nameInput.value===value){nameInput.value=savedName;showName(savedName);}
        status.textContent=error.message;
      }
    });
  });

  document.getElementById('assistantPromptSettings').addEventListener('toggle',async event=>{
    if(!event.currentTarget.open||!promptInput.disabled)return;
    try{
      const saved=await json('/api/appearance');
      promptInput.value=saved.system_prompt;
      promptInput.disabled=false;
      savePrompt.disabled=false;
    }catch(error){status.textContent=error.message;}
  });

  savePrompt.addEventListener('click',async()=>{
    promptInput.disabled=true;
    savePrompt.disabled=true;
    try{
      const saved=await json('/api/appearance',{method:'POST',body:JSON.stringify({system_prompt:promptInput.value})});
      promptInput.value=saved.system_prompt;
      status.textContent='System prompt saved for the next reply.';
    }catch(error){status.textContent=error.message;}
    finally{promptInput.disabled=false;savePrompt.disabled=false;}
  });
})();
