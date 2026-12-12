'use strict';
(()=>{
  const el=id=>document.getElementById(id);let dirty=false,lastActivity=0,loading=false,lastEvents='',starting=false;
  const stages={exploration:'Exploring in the sandbox',training:'Practicing',lesson:'Screening candidate lessons',validation:'Checking fresh cases',completed:'Session finished',paused:'Practice paused',failed:'Practice stopped'};
  const skillNames={'arithmetic-verification':'arithmetic checks','structured-output':'reliable JSON','tool-recovery':'tool recovery','task-evidence':'verifying completed work','stack-language':'step-by-step state','string-program':'text transformations','relational-order':'ordering constraints','boolean-composition':'logic checks'};
  function showLive(data){
    const live=data.live||{},running=data.running,dialog=el('learningLiveDialog');
    el('learningLiveButton').hidden=!running&&!data.repeat;
    el('learningBadge').textContent=running?'Practicing':data.settings.enabled||data.repeat?'Waiting':'Idle';el('learningBadge').classList.toggle('is-active',running);
    el('learningLiveStatus').textContent=data.phase;
    el('learningStartNow').disabled=running||starting;el('learningStopNow').disabled=!running&&!data.repeat;
    el('learningRepeat').setAttribute('aria-pressed',String(!!data.repeat));
    el('learningRepeat').textContent=data.repeat?'Repeat on':'Repeat practice';
    el('learningLiveTimer').textContent=live.elapsed_seconds!=null?`${Math.floor(live.elapsed_seconds/60)}:${String(live.elapsed_seconds%60).padStart(2,'0')} · ${data.calls} requests`:'';
    el('learningLiveStage').textContent=stages[live.stage]||'Waiting to begin';
    el('learningLiveRound').textContent=running&&live.round?`Round ${live.round} of ${live.rounds}`:'';
    el('learningLiveProgress').max=live.total||43;el('learningLiveProgress').value=live.completed||0;
    el('learningLiveProgressText').textContent=live.total?`${live.completed||0} of ${live.total} checks and preparation steps complete`:'Start a session or wait for idle practice.';
    el('learningLiveProblem').hidden=!running||!live.problem;el('learningLiveProblem').textContent=live.problem||'';
    el('learningLiveReceiving').textContent=running?(live.active_tool?'Running sandbox tool · '+live.active_tool:live.received_chars?`Receiving the result · ${live.received_chars.toLocaleString()} characters`:'Waiting for the model’s result…'):'';
    el('learningLiveTraining').textContent=live.training_done?`${live.training_passed}/${live.training_done}`:'—';
    el('learningLiveBaseline').textContent=live.baseline_done?`${live.baseline_passed}/${live.baseline_done}`:'—';
    el('learningLiveCandidate').textContent=live.candidate_done?`${live.candidate_passed}/${live.candidate_done}`:'—';
    el('learningLiveLesson').hidden=!live.lesson;el('learningLiveLesson').textContent=live.lesson?'Verified lesson\n'+live.lesson:'';
    const events=data.events||[],key=(data.current||'last')+':'+events.map(e=>e.seq).join(',');
    if(key!==lastEvents){
      lastEvents=key;const list=el('learningLiveEvents'),nearBottom=list.scrollHeight-list.scrollTop-list.clientHeight<50;list.replaceChildren();
      for(const event of events){const row=document.createElement('li'),stamp=document.createElement('time'),label=document.createElement('span');
        stamp.textContent=new Date(event.time*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});
        const condition=event.condition==='learned'?'candidate':event.condition;
        label.textContent=event.label+(event.tool?' · '+event.tool:'')+(event.case?` · case ${event.case}`:'')+(condition?' · '+condition:'')+(event.round?' · round '+event.round:'')+(typeof event.passed==='boolean'?(event.passed?' · passed':' · needs improvement'):'')+(event.answer?' · '+event.answer:'')+(event.result?' · '+event.result:'')+(event.error?' · '+event.error:'');
        if(typeof event.passed==='boolean')row.dataset.result=event.passed?'passed':'failed';row.append(stamp,label);list.append(row);
      }
      if(!events.length){const row=document.createElement('li');row.textContent='Checked results will appear here as practice runs.';list.append(row);}
      if(nearBottom&&dialog.open)list.scrollTop=list.scrollHeight;
    }
  }
  function show(data){
    showLive(data);
    el('learningBenefitNotice').textContent='Focus: '+(data.focus||[]).map(name=>skillNames[name]||name).join(', ')+'. '+(data.retained_lessons||0)+' verified lessons available.'+(data.resume_available?' Checked progress will resume next time.':'');
    if(!dirty){
      el('learningEnabled').checked=data.settings.enabled;
      el('learningIdle').value=data.settings.idle_minutes;
      el('learningRounds').value=data.settings.review_rounds;
      el('learningCodebase').checked=!!data.settings.codebase_practice;
      el('learningSkillTransfer').checked=!!data.settings.skill_transfer;
      const model=el('learningModel'), key=data.settings.model_id||'';
      if(key&&![...model.options].some(option=>option.value===key))model.add(new Option('Configured practice model',key));
      model.value=key;
      el('learningContext').value=data.settings.context_tokens??'';
    }
    el('learningNotice').textContent=data.phase+(data.running?' · '+data.calls+' model requests':'');
    el('learningPause').disabled=!data.settings.enabled;
    el('learningUndo').disabled=!data.reports.some(r=>r.promoted&&!r.revoked);
    const list=el('learningReports');
    const openReports=new Set([...list.querySelectorAll('details[open]')].map(item=>item.dataset.report));
    list.replaceChildren();
    if(!data.reports.length){const p=document.createElement('p');p.textContent='No practice sessions yet. Connect V6 and enable idle learning to begin.';list.append(p);}
    for(const report of data.reports){const p=document.createElement('p'),summary=report.gate?.summary;
      p.textContent=new Date(report.created*1000).toLocaleString()+' · '+(report.revoked?'Lesson undone':report.promoted?'Lesson saved':report.state==='completed'?'Candidate did not pass':report.state)+(summary?` · baseline ${summary.baseline}/${summary.total}, candidate ${summary.learned}/${summary.total}`:'')+(report.error?' · '+report.error:'');list.append(p);
      if(summary&&report.gate.rule){
        p.textContent+=` · ${summary.wins}/${report.gate.rule.minimum_wins} fixes required · ${summary.regressions} regressions`;
      }
      if(!report.focused_replay||!report.rows?.length)continue;
      const details=document.createElement('details'), heading=document.createElement('summary');
      details.dataset.report=report.id;details.open=openReports.has(report.id);
      heading.textContent=(skillNames[report.improvement_target]||report.improvement_target||'Practice')+' · Replay cases';
      details.append(heading);
      if(report.benchmark_failure){
        const source=document.createElement('p');
        source.textContent='Training included benchmark case '+report.benchmark_failure.case+
          ' ('+report.benchmark_failure.failed_checks+' failed artifact checks).';
        details.append(source);
      }
      if(report.lesson){
        const lesson=document.createElement('p');
        lesson.textContent='Tested lesson: '+report.lesson;
        details.append(lesson);
      }
      for(const id of new Set(report.rows.map(row=>row.id))){
        const rows=report.rows.filter(row=>row.id===id), entry=document.createElement('p');
        entry.textContent=rows[0].prompt+' Expected: '+JSON.stringify(rows[0].expected)+' · '+rows.map(row=>
          (row.condition==='baseline'?'Baseline':'Candidate')+' '+(row.passed?'passed':'failed')+' ('+row.answer+')').join(' · ');
        details.append(entry);
      }
      list.append(details);
    }
  }
  async function load(){if(loading)return;loading=true;try{show(await json(el('learningLiveDialog').open?'/api/learning/watch':'/api/learning',el('learningLiveDialog').open?{method:'POST'}:undefined));}catch(error){el('learningNotice').textContent=error.message;if(el('learningLiveDialog').open)el('learningLiveStatus').textContent='Reconnecting to learning status…';}finally{loading=false;}}
  function openLive(){if(el('settingsDialog').open)el('settingsDialog').close();if(!el('learningLiveDialog').open)el('learningLiveDialog').showModal();load();}
  el('learningLiveButton').onclick=openLive;el('learningWatchSettings').onclick=openLive;
  el('learningStartNow').onclick=async()=>{if(starting)return;starting=true;el('learningStartNow').disabled=true;try{show(await json('/api/learning/start',{method:'POST'}));el('learningLiveNotice').textContent='One practice session started. Chatting or Stop practice pauses it. Your idle-learning setting is unchanged.';}catch(error){el('learningLiveNotice').textContent=error.message;}finally{starting=false;load();}};
  el('learningStopNow').onclick=async()=>{try{show(await json('/api/learning/stop',{method:'POST'}));el('learningLiveNotice').textContent='Practice paused. Checked progress is kept for the next session; unfinished lessons do not enter memory.';}catch(error){el('learningLiveNotice').textContent=error.message;}};
  el('learningRepeat').onclick=async event=>{
    const button=event.currentTarget,enabled=button.getAttribute('aria-pressed')!=='true';
    button.disabled=true;
    try{
      show(await json('/api/learning/repeat?enabled='+enabled,{method:'PUT'}));
      el('learningLiveNotice').textContent=enabled?'Repeat is on. V6 starts the next round automatically when it can.':'Repeat is off.';
    }catch(error){el('learningLiveNotice').textContent=error.message;}
    finally{button.disabled=false;}
  };
  el('learningForm').addEventListener('input',()=>dirty=true);
  el('learningForm').onsubmit=async event=>{event.preventDefault();try{const data=await json('/api/learning/settings',{method:'POST',body:JSON.stringify({enabled:el('learningEnabled').checked,idle_minutes:Number(el('learningIdle').value),review_rounds:Number(el('learningRounds').value),model_id:el('learningModel').value,context_tokens:el('learningContext').valueAsNumber||null,codebase_practice:el('learningCodebase').checked,skill_transfer:el('learningSkillTransfer').checked})});dirty=false;show(data);}catch(error){el('learningNotice').textContent=error.message;}};
  document.addEventListener('v6-models-loaded',()=>{
    const model=el('learningModel'),selected=model.value;
    model.replaceChildren(new Option('Use chat model',''),...modelInventory.map(item=>new Option(item.name,item.id)));
    if(selected&&![...model.options].some(option=>option.value===selected))model.add(new Option('Configured practice model',selected));
    model.value=selected;
    model.disabled=el('learningContext').disabled=el('modelSelect').disabled;
  });
  for(const [id,route] of [['learningPause','pause'],['learningUndo','undo']])el(id).onclick=async()=>{try{const data=await json('/api/learning/'+route,{method:'POST'});dirty=false;show(data);}catch(error){el('learningNotice').textContent=error.message;}};
  async function loadChatLearning(){try{const data=await json('/api/chat-learning');el('chatLearningEnabled').checked=data.enabled;el('chatLearningNotice').textContent=data.enabled?data.notes+' saved preferences and corrections available for relevant recall.':'Saved-chat learning is off.';}catch(error){el('chatLearningNotice').textContent=error.message;}}
  el('chatLearningEnabled').onchange=async()=>{try{await json('/api/chat-learning',{method:'POST',body:JSON.stringify({enabled:el('chatLearningEnabled').checked})});}finally{loadChatLearning();}};
  document.addEventListener('v6-settings-open',loadChatLearning);
  document.addEventListener('v6-settings-open',load);
  document.addEventListener('v6-settings-section',event=>{if(event.detail==='learning')load();});
  function activity(event){if(event.target.closest?.('#learningLiveDialog,#learningLiveButton,#learningWatchSettings'))return;const now=Date.now();if(now-lastActivity<3000)return;lastActivity=now;json('/api/learning/activity',{method:'POST'}).catch(()=>{});}
  for(const event of ['keydown','pointerdown','wheel'])document.addEventListener(event,activity,{passive:true});
  load();setInterval(()=>{if(el('learningLiveDialog').open||el('settingsDialog').open&&!el('settings-panel-learning').hidden)load();},1000);
  setInterval(()=>{if(!el('learningLiveDialog').open)load();},10000);
})();
