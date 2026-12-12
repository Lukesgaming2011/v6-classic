'use strict';
const $ = selector => document.querySelector(selector);
const icons = {
  panel:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>',
  compose:'<path d="M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8M16 3l5 5M10 14l-1 4 4-1L22 8a2 2 0 0 0-5-5Z"/>',
  chat:'<path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l1.4-3.1A7.5 7.5 0 1 1 20 11.5Z"/>',
  more:'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  settings:'<path d="M5 3v6m0 4v8m7-18v10m0 4v4m7-18v2m0 4v12"/><circle cx="5" cy="11" r="2"/><circle cx="12" cy="15" r="2"/><circle cx="19" cy="7" r="2"/>',
  lock:'<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  code:'<path d="m8 7-5 5 5 5m8-10 5 5-5 5m-3-13-2 16"/>',
  image:'<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="1.5"/><path d="m3 17 5-5 4 4 4-6 5 7"/>',
  aspect:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 12V9h3m4 6h3v-3"/>',
  wave:'<path d="M3 10v4m4-7v10m5-14v18m5-14v10m4-7v4"/>',
  spark:'<path d="m12 3 2.3 6.7L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.3ZM20 3v4m-2-2h4"/>',
  arrowRight:'<path d="M4 12h15m-6-6 6 6-6 6"/>',
  arrowLeft:'<path d="M20 12H5m6-6-6 6 6 6"/>',
  arrowUp:'<path d="M12 20V4m-6 6 6-6 6 6"/>',
  arrowDown:'<path d="M12 4v16m-6-6 6 6 6-6"/>',
  retry:'<path d="M3 10a9 9 0 1 1 2 9M3 4v6h6"/>',
  plus:'<path d="M12 5v14M5 12h14"/>',
  chevron:'<path d="m7 10 5 5 5-5"/>',
  close:'<path d="m6 6 12 12M6 18 18 6"/>',
  mic:'<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/>',
  micOff:'<path d="m3 3 18 18M9 9v3a3 3 0 0 0 5 2m1-5V5a3 3 0 0 0-6 0M5 10v2a7 7 0 0 0 12 5m2-7v2M12 19v3m-4 0h8"/>',
  volume:'<path d="m11 4-6 5H2v6h3l6 5ZM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
  upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4"/>',
  file:'<path d="M14 2H5v20h14V7ZM14 2v6h5M8 13h8m-8 4h6"/>',
  folder:'<path d="M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
  video:'<rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-4v12l-6-4"/>',
  trash:'<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
  edit:'<path d="m14 4 6 6M4 20l2-7L16 3a2 2 0 0 1 5 5L11 18Z"/>',
  copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V3H3v13h5"/>',
  temporary:'<path d="M20 10a8 8 0 0 0-15-4M3 10a8 8 0 0 0 12 9l5 2-1-5" stroke-dasharray="2 3"/><path d="M12 6v6l3 2"/>',
  stop:'<rect x="6" y="6" width="12" height="12" rx="2"/>',
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name] || icons.file}</svg>`;
document.querySelectorAll('[data-icon]').forEach(node => node.innerHTML = icon(node.dataset.icon));
const state = { chats:[], current:null, temporary:false, messages:[], attachments:[], busy:false, uploading:0, abort:null,
  speak:localStorage.getItem('v6-beta-speak') === 'true', live:false, voiceToken:0, audio:null, recorder:null,
  mediaStream:null, audioContext:null, vadTimer:null, voicePhase:'', pendingDelete:null,
  ready:false, navigation:0, opening:null, creating:null, preparing:null, following:true, activeAssistant:null, connecting:false, supportsRetry:false };
let toastTimer;
function toast(text) { $('#toast').textContent = text; $('#toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(()=>$('#toast').hidden=true,6500); }
async function api(path, options={}) {
  const response = await fetch(path,{...options,headers:{'X-V6-Beta':'1',...(options.body && !(options.body instanceof FormData)?{'Content-Type':'application/json'}:{}),...options.headers}});
  if (!response.ok) { let body; try { body=await response.json(); } catch { body={detail:`Request failed (${response.status})`}; } throw new Error(typeof body.detail==='string'?body.detail:JSON.stringify(body.detail)); }
  return response;
}
async function json(path, options={}) { return (await api(path,options)).json(); }
function escape(text) { return String(text).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function inline(text) {
  const format=value=>escape(value).replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
  const links=/\[([^\]\n]+)\]\((https:\/\/[^\s()<>"']+|\/api\/nas\/movie-reports\/[a-f0-9]{32})\)/g;
  let out='',position=0;
  for(const match of String(text).matchAll(links)){
    out+=format(text.slice(position,match.index));
    out+='<a href="'+escape(match[2])+'" '+(match[2].startsWith('/')?'download':'target="_blank" rel="noopener noreferrer"')+'>'+escape(match[1])+'</a>';
    position=match.index+match[0].length;
  }
  return out+format(text.slice(position));
}
function markdown(text) {
  // All text is escaped before formatting. No raw HTML, external images, or scripts.
  const blocks=String(text).split(/```/);let output='';
  blocks.forEach((block,index)=>{
    if(index%2) { const newline=block.indexOf('\n');const lang=newline>=0?block.slice(0,newline).trim():'';const code=newline>=0?block.slice(newline+1):block;
      const content=code.replace(/\n$/,'');
      const lines=content.split('\n').length;
      const body=`<div class="code-heading"><span>${escape(lang||'code')}</span><button type="button" class="copy-code">Copy</button></div><pre><code>${escape(content)}</code></pre>`;
      output+=lines>16||content.length>1200
        ?`<details class="code-block" data-code-index="${index}"><summary>${escape(lang||'Code')} · ${lines} lines</summary>${body}</details>`
        :`<div class="code-block">${body}</div>`;
      return;
    }
    let list=null,paragraph=[];
    const flush=()=>{if(paragraph.length){output+=`<p>${paragraph.map(inline).join('<br>')}</p>`;paragraph=[];}};
    const close=()=>{if(list){output+=`</${list}>`;list=null;}};
    for(const line of block.split('\n')) {
      const heading=line.match(/^(#{1,4})\s+(.+)$/),bullet=line.match(/^\s*([-*]|\d+\.)\s+(.+)$/);
      if(heading){flush();close();const level=Math.min(4,heading[1].length+1);output+=`<h${level}>${inline(heading[2])}</h${level}>`;}
      else if(bullet){flush();const kind=/\d/.test(bullet[1])?'ol':'ul';if(list!==kind){close();list=kind;output+=`<${kind}>`;}output+=`<li>${inline(bullet[2])}</li>`;}
      else if(!line.trim()){flush();close();}else{close();paragraph.push(line);}
    }flush();close();
  });return output;
}
let stagingChat=null;
function draftKey(id=state.current===stagingChat?null:state.current){return 'v6-beta-draft:'+(id||'new');}
function saveDraft(){if(!state.ready||state.temporary||state.editing)return;try{const value=$('#prompt').value;if(value)localStorage.setItem(draftKey(),value);else localStorage.removeItem(draftKey());}catch{}}
function restoreDraft(){let value='';if(!state.temporary){try{value=localStorage.getItem(draftKey())||'';}catch{}}$('#prompt').value=value;fitPrompt();}
function fitPrompt(){const el=$('#prompt');el.style.height='auto';el.style.height=Math.min(el.scrollHeight,180)+'px';saveDraft();updateControls();}
const replyNotificationKey='v6-reply-notifications';
function replyNotificationsEnabled(){return localStorage.getItem(replyNotificationKey)==='true';}
function updateReplyNotificationToggle(){
  const button=$('#replyNotifications');
  button.setAttribute('aria-pressed',String(replyNotificationsEnabled()));
  button.textContent=replyNotificationsEnabled()?'Reply notifications on':'Enable reply notifications';
}
$('#replyNotifications').onclick=async()=>{
  try{
    if(replyNotificationsEnabled())localStorage.removeItem(replyNotificationKey);
    else{
      if(!window.pywebview?.api?.notify_reply){
        if(!window.Notification||await Notification.requestPermission()!=='granted'){
          toast('Allow notifications for V6 in your browser.');return;
        }
      }
      localStorage.setItem(replyNotificationKey,'true');
    }
    updateReplyNotificationToggle();
  }catch{toast('Reply notifications are unavailable on this device.');}
};
updateReplyNotificationToggle();
async function notifyFinishedReply(chatId,text){
  if(document.hasFocus()&&!document.hidden||!replyNotificationsEnabled()||!text.trim())return;
  const chat=state.chats.find(item=>item.id===chatId);
  const title=chat?.title&&chat.title!=='New chat'?'V6 · '+chat.title:'V6 · Reply ready';
  const body=text.trim().replace(/\s+/g,' ').slice(0,180);
  try{
    if(await window.pywebview?.api?.notify_reply?.(title,body))return;
    if(window.Notification?.permission==='granted'){
      const notice=new Notification(title,{body,tag:'v6-reply-'+chatId});
      notice.onclick=()=>{window.focus();openChat(chatId);notice.close();};
    }
  }catch{}
}
let replyClock=null;
function elapsedLabel(value){
  const seconds=Math.max(0,Math.floor(value));
  return Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
}
function renderReplyDuration(node,message){
  const timer=node.querySelector('.reply-duration');
  const completion=message.task_trace?.events?.findLast(event=>event.kind==='completed');
  const recorded=message.elapsed_seconds??message.task_trace?.elapsed_seconds
    ??(completion&&message.created?completion.time-message.created:undefined);
  const running=message.status==='streaming'&&Number.isFinite(message.started);
  timer.hidden=!running&&!Number.isFinite(recorded);
  if(!timer.hidden){
    const elapsed=running?(performance.now()-message.started)/1000:recorded;
    const mode={instant:'Instant',balanced:'Balanced',extended:'Extended thinking'}[message.thinking];
    const duration=elapsed<10?Math.max(0,elapsed).toFixed(1)+'s':elapsedLabel(elapsed);
    timer.textContent=(mode?mode+' · ':'')+(running?'Elapsed ':'Took ')+duration;
  }
}
function updateReplyTimer(){
  if(!state.busy){
    if(replyClock!==null)clearInterval(replyClock);
    replyClock=null;
    return;
  }
  if(replyClock!==null)return;
  replyClock=setInterval(()=>{
    const message=state.activeAssistant;
    if(!message)return;
    const node=document.querySelector(`[data-id="${message.id}"]`);
    if(node)renderReplyDuration(node,message);
  },250);
}
function drawTargetPreview(imageRequest=imageChatRequest($('#prompt').value)){
  const prompt=$('#prompt').value.trim(),player=$('#nowPlaying');
  const media=/^(?:(?:please |(?:can|could|would) you )+)?(?:pause (?:it|the music|playback)|resume (?:it|the music|playback)|skip (?:this track|this song|it)|(?:next|previous) (?:track|song))[.!?]*$/i.test(prompt);
  const file=/\b(?:save|write|create|edit)\b/i.test(prompt)&&prompt.match(/["']([a-z]:[\\/][^"'\r\n]+)["']/i);
  const target=$('#composerTarget');
  const reference=imageRequest?.reference;
  const label=reference ? (imageRequest.pinned||state.attachments.some(item=>item.id===reference.id)?'':'Image · '+reference.name)
    : media ? (player.dataset.mediaLabel||'Choose player')+(player.dataset.mediaTitle?' · '+player.dataset.mediaTitle:'')
    : file ? 'File · '+file[1] : '';
  target.hidden=!label;
  if(label){
    const button=target.querySelector('button');
    button.textContent=label;button.title=label;
    button.onclick=()=>{
      if(reference)$('#imageTargetDialog').showModal();
      else if(media&&!player.hidden){player.open=true;$('#npSource').focus();}
      else $('#prompt').focus();
    };
  }
  if(reference&&!$('#imageTargetDialog').open){
    const select=$('#imageTargetSelect');
    const images=[...new Map([...state.messages.flatMap(message=>message.attachments||[]),...state.attachments].filter(item=>item.kind==='image').map(item=>[item.id,item])).values()];
    select.replaceChildren(...images.map((item,index)=>new Option(item.name+' · '+(index+1),item.id)));
    select.value=reference.id;
  }
}
document.addEventListener('v6-player-target',()=>drawTargetPreview());
$('#imageModeReference').onclick=()=>$('#imageTargetDialog').showModal();
$('#imageTargetForm').onsubmit=event=>{
  event.preventDefault();
  composerImage.reference=$('#imageTargetSelect').value;
  saveComposerImage();$('#imageTargetDialog').close();updateControls();
};
function updateControls(){
  updateChatActivity();
  updateReplyTimer();
  const imageRequest=imageChatRequest($('#prompt').value);
  const imageMode=!!imageRequest?.explicitMode;
  drawTargetPreview(imageRequest);
  const editReference=imageRequest?.pinned?imageRequest.reference:null;
  const imageReference=imageRequest?.reference||(state.attachments.length===1&&state.attachments[0].kind==='image'?state.attachments[0]:null);
  const paintedArea=!!imageReference&&composerImage.regionReference===imageReference.id&&!!composerImage.mask;
  $('#composerPaintArea').hidden=!imageReference;
  $('#composerPaintArea').textContent=paintedArea?'Adjust painted area':'Paint area';
  $('#composerWholeImage').hidden=!paintedArea;
  $('#imageAspectMenu').hidden=paintedArea;
  const imageActive=state.imageBusy||Object.values(serverChatActivity).includes('image');
  const composingImage=!!(imageMode||imageRequest);
  $('#composer').classList.toggle('composing-image',composingImage);
  $('#thinkingMode').hidden=composingImage;
  if(composingImage)$('#thinkingMode').open=false;
  const imageBlocksComposer=imageActive&&(!state.imageChatModel||imageRequest||state.editing);
  const send=$('#sendButton'),pending=(!state.ready&&!imageMode&&!imageRequest)||!!state.preparing||!!state.opening||!!state.savingTemporary||imageBlocksComposer;
  $('#imageModeIndicator').hidden=!(imageMode||editReference)||!!state.imageBusy;
  $('#imageModeStatus').hidden=!!editReference;
  const referenceButton=$('#imageModeReference');
  referenceButton.hidden=!editReference;
  const editThumbnail=$('#imageEditThumbnail');
  if(editReference){
    const label=(paintedArea?'Editing painted area':'Editing')+' · '+editReference.name;
    $('#imageModeReferenceName').textContent=label;
    referenceButton.title='Change reference image · '+editReference.name;
    if(editThumbnail.getAttribute('src')!==editReference.url)editThumbnail.src=editReference.url;
  }
  const tray=$('#attachmentTray');
  for(const chip of tray.children)chip.hidden=!!editReference&&chip.dataset.attachmentId===editReference.id;
  tray.hidden=![...tray.children].some(chip=>!chip.hidden);
  $('#imageSizeControls').hidden=!(imageMode||imageRequest)||!!state.imageBusy;
  const editing=state.editing;
  $('#promptEditNotice').hidden=!editing;
  $('#cancelPromptEdit').disabled=state.busy;
  for(const id of ['attachButton','dictateButton','liveButton'])$('#'+id).disabled=!!editing;
  updateComposerModel();
  send.innerHTML=icon(state.busy?'stop':'arrowUp');send.classList.toggle('stop',state.busy);
  send.disabled=!state.busy&&(pending||(!$('#prompt').value.trim()&&(composingImage||editing||!state.attachments.length))||state.uploading>0);
  const sendLabel=state.busy?'Stop task':imageRequest?.edit?'Edit image':imageMode||imageRequest?'Create image':editing?'Save edit and regenerate':'Send message';
  send.setAttribute('aria-label',pending&&!state.busy?'Preparing conversation':sendLabel);
  send.title=sendLabel;$('#prompt').readOnly=!!state.preparing||!!state.opening||(!state.ready&&!imageMode&&!imageRequest)||!!(editing&&state.busy);
  $('#liveButton').classList.toggle('active',state.live);
  $('#liveButton').hidden=composingImage&&!state.live;
  $('#temporaryNotice').hidden=!state.temporary;$('#temporaryChat').classList.toggle('active',state.temporary);
  document.body.classList.toggle('temporary-chat',state.temporary);
  $('#saveTemporaryChat').hidden=!state.temporary;
  $('#saveTemporaryChat').disabled=!state.messages.length||!!(state.busy||state.imageBusy||state.uploading||state.opening||state.preparing||state.savingTemporary);
  $('#prompt').placeholder=editReference?'Describe what to change…':imageMode?'Describe an image or edit…':state.temporary?'A conversation just for now…':state.busy?'Draft your next thought…':"What's on your mind?";
  $('#speechSwitch').setAttribute('aria-checked',String(state.speak));
  $('#composerStatus').hidden = !state.temporary;
  const imageChatNotice=$('#imageChatNotice');
  imageChatNotice.hidden=!state.imageChatModel;
  const notice=state.imageChatModel?`While the image renders, text chat uses ${state.imageChatModel} with less conversation history.`:'';
  if(imageChatNotice.textContent!==notice)imageChatNotice.textContent=notice;
  $('#composerHint').textContent=state.busy?'Your next draft stays here while V6 replies.':'Enter to send · Tab or Shift Enter for a new line';
  $('#conversation').classList.toggle('switching',!!state.opening);$('#conversation').setAttribute('aria-busy',String(!!state.opening));
  const last=state.messages.at(-1);document.querySelectorAll('.retry-message').forEach(button=>{button.hidden=!state.supportsRetry||state.busy||pending||button.closest('.message').dataset.id!==last?.id||!['error','interrupted'].includes(last?.status);});
}
function updateScrollState(){const el=$('#conversation');state.following=el.scrollHeight-el.scrollTop-el.clientHeight<100;$('#jumpLatest').hidden=state.following||!state.messages.length;}
function scrollToBottom(force=false){const el=$('#conversation');if(force)state.following=true;if(state.following){el.scrollTop=el.scrollHeight;$('#jumpLatest').hidden=true;}else $('#jumpLatest').hidden=!state.messages.length;}
const scrollKey=id=>'v6-beta-scroll:'+id;
function saveChatPosition(){
  if(!state.current||state.temporary||state.opening)return;
  const el=$('#conversation');
  try{
    if(el.scrollHeight-el.scrollTop-el.clientHeight<100)localStorage.removeItem(scrollKey(state.current));
    else localStorage.setItem(scrollKey(state.current),String(el.scrollTop));
  }catch{}
}
function restoreChatPosition(id){
  let saved=null;
  try{if(!state.temporary)saved=localStorage.getItem(scrollKey(id));}catch{}
  if(saved===null){scrollToBottom(true);return;}
  const el=$('#conversation');
  el.scrollTo({top:Number(saved),behavior:'instant'});
  updateScrollState();
}
function jumpToChatMessage(id){
  const message=[...$('#messages').children].find(node=>node.dataset.id===id);
  if(!message)return;
  message.scrollIntoView({block:'center',behavior:'instant'});
  message.classList.add('chat-search-match');
  setTimeout(()=>message.classList.remove('chat-search-match'),2200);
  updateScrollState();
}
const sidebarReplies=new Map();
let serverChatActivity={};
function bindCurrentReply(){
  const run=sidebarReplies.get(state.current);
  state.abort=run?.abort||null;
  state.activeAssistant=run?.assistant||null;
  state.busy=!!run&&!run.abort.signal.aborted;
}
function updateChatActivity(){
  document.querySelectorAll('.chat-activity').forEach(indicator=>{
    const id=indicator.dataset.chatId;
    const activity=state.imageBusy&&state.imageChatId===id?'image':
      sidebarReplies.has(id)?'task':serverChatActivity[id];
    indicator.hidden=!activity;
    if(activity){
      indicator.title=activity==='image'?'Generating image':'Working on a reply';
      indicator.setAttribute('aria-label',activity==='image'?'Stop image generation':'Stop reply');
      indicator.disabled=indicator.dataset.stopping==='true';
    }
  });
}
let projects=[],newChatProject=null;
let chatSearchTimer,chatSearchVersion=0;
function renderChatSearch(nav,query){
  clearTimeout(chatSearchTimer);
  const version=++chatSearchVersion;
  const status=document.createElement('p');status.className='empty-chats';status.textContent='Searching chats…';nav.append(status);
  chatSearchTimer=setTimeout(async()=>{
    try{
      const hits=await json('/api/chat-search?q='+encodeURIComponent(query));
      if(version!==chatSearchVersion)return;
      if(!hits.length){status.textContent='No matches found.';return;}
      status.remove();
      for(const hit of hits){
        const button=document.createElement('button');button.type='button';button.className='chat-search-result';
        const title=document.createElement('strong'),snippet=document.createElement('small');
        title.textContent=hit.title;snippet.textContent=hit.kind+' · '+hit.snippet;
        button.append(title,snippet);
        button.onclick=()=>openChat(hit.chat_id,hit.message_id);
        nav.append(button);
      }
    }catch(error){if(version===chatSearchVersion)status.textContent=error.message;}
  },180);
}
const expandedProjects=new Set();
function renderChats(){
  const nav=$('#chats'),position=nav.scrollTop;nav.replaceChildren();const filter=$('#chatSearch').value.trim().toLowerCase();
  if(filter){renderChatSearch(nav,filter);return;}
  ++chatSearchVersion;clearTimeout(chatSearchTimer);
  const matches=chat=>chat.title.toLowerCase().includes(filter);
  const glass=document.documentElement.dataset.v6Skin==='glass';
  function chatRow(chat){
    const row=document.createElement('div');row.className='chat-item'+(chat.id===state.current?' selected':'');
    const select=document.createElement('button');select.className='chat-select';select.textContent=chat.title;select.title=chat.title;
    if(chat.id===state.current)select.setAttribute('aria-current','page');select.onclick=()=>openChat(chat.id);
    const menu=document.createElement('div');menu.className=glass?'glass-chat-menu':'chat-menu';
    let disclosure;
    if(glass){
      const glyph=document.createElement('span');glyph.className='glass-conversation-icon';glyph.innerHTML=icon('chat');
      const title=document.createElement('span');title.className='glass-conversation-title';title.textContent=chat.title;
      select.replaceChildren(glyph,title);
      disclosure=document.createElement('details');disclosure.className='glass-chat-actions';disclosure.name='glass-chat-actions';
      const summary=document.createElement('summary');
      summary.innerHTML=icon('more');summary.title='Chat actions';summary.setAttribute('aria-label','Actions for '+chat.title);
      disclosure.append(summary,menu);
      disclosure.addEventListener('toggle',()=>{
        if(!disclosure.open)return;
        const viewport=nav.getBoundingClientRect(),panel=menu.getBoundingClientRect();
        nav.scrollTop+=Math.min(panel.top-viewport.top,Math.max(0,panel.bottom-viewport.bottom+4));
      });
      disclosure.addEventListener('keydown',event=>{
        if(event.key==='Escape'&&disclosure.open){event.stopPropagation();event.preventDefault();disclosure.open=false;summary.focus();}
      });
    }
    [['folder','Move to project',()=>chooseChatProject(chat)],['edit','Rename chat',()=>renameChat(chat.id)],['trash','Delete chat',()=>deleteChat(chat.id)]].forEach(([name,label,action])=>{
      const button=document.createElement('button');button.type='button';button.innerHTML=icon(name);button.title=label;button.setAttribute('aria-label',label);
      if(glass)button.append(label);
      button.onclick=()=>{if(disclosure){disclosure.open=false;disclosure.firstElementChild.focus();}action();};menu.append(button);
    });
    const indicator=document.createElement('button');
    indicator.type='button';indicator.innerHTML=icon('stop');
    indicator.className='chat-activity';indicator.dataset.chatId=chat.id;
    indicator.hidden=true;
    indicator.onclick=async()=>{
      const reply=sidebarReplies.get(chat.id);
      if(reply){stopReply(chat.id);return;}
      indicator.dataset.stopping='true';indicator.disabled=true;
      try{await json('/api/chats/'+chat.id+'/stop',{method:'POST'});await pollStatus();}
      catch(error){toast(error.message);}
      finally{delete indicator.dataset.stopping;indicator.disabled=false;}
    };
    row.append(select,indicator,disclosure||menu);return row;
  }
  if(glass&&projects.length){
    const heading=document.createElement('h3');heading.className='chat-group';heading.textContent='Projects';nav.append(heading);
  }
  for(const project of projects){
    const projectChats=state.chats.filter(chat=>chat.project_id===project.id&&(matches(chat)||project.name.toLowerCase().includes(filter)));
    if(filter&&!projectChats.length&&!project.name.toLowerCase().includes(filter))continue;
    const details=document.createElement('details');details.className='sidebar-project';
    details.open=!!filter||expandedProjects.has(project.id);
    const summary=document.createElement('summary');
    summary.innerHTML=icon('folder');
    if(glass){
      const title=document.createElement('span');title.className='glass-project-title';title.textContent=project.name;
      const count=document.createElement('span');count.className='glass-project-count';count.textContent=projectChats.length;
      count.setAttribute('aria-label',`${projectChats.length} ${projectChats.length===1?'chat':'chats'}`);
      summary.append(title,count);
    }else summary.append(project.name);
    details.append(summary);
    details.ontoggle=()=>{if(!filter){if(details.open)expandedProjects.add(project.id);else expandedProjects.delete(project.id);}};
    for(const chat of projectChats)details.append(chatRow(chat));
    const add=document.createElement('button');add.className='project-new-chat';add.textContent='+ New chat';
    add.onclick=()=>{newChat();newChatProject=project.id;$('#chatTitle').textContent=project.name+' / New chat';};
    const context=document.createElement('button');context.className='project-new-chat';context.textContent='Shared context';
    context.onclick=()=>openProjectContext(project);
    if(glass){
      const actions=document.createElement('div');actions.className='glass-project-actions';actions.append(add,context);details.append(actions);
    }else details.append(add,context);
    nav.append(details);
  }
  const today=new Date();today.setHours(0,0,0,0);const yesterday=new Date(today);yesterday.setDate(yesterday.getDate()-1);const week=new Date(today);week.setDate(week.getDate()-7);let previous='';
  for(const chat of state.chats.filter(chat=>!chat.project_id&&matches(chat))){
    const updated=new Date(chat.updated*1000),group=filter?'Search results':updated>=today?'Today':updated>=yesterday?'Yesterday':updated>=week?'This week':'Earlier';
    if(group!==previous){const heading=document.createElement('h3');heading.className='chat-group';heading.textContent=group;nav.append(heading);previous=group;}
    nav.append(chatRow(chat));
  }
  if(!nav.children.length){const empty=document.createElement('div');empty.className='empty-chats';empty.textContent=filter?'No conversations found.':'Your conversations will appear here.';nav.append(empty);}
  nav.scrollTop=position;
  updateChatActivity();
}
async function loadChats(){
  [state.chats,projects]=await Promise.all([json('/api/chats'),json('/api/projects')]);
  const current=state.chats.find(c=>c.id===state.current);
  if(current?.id&&current.id===stagingChat){
    stagingChat=null;
    localStorage.setItem('v6-beta-chat',current.id);saveDraft();
    localStorage.removeItem(draftKey(null));
  }
  renderChats();$('#chatTitle').textContent=state.temporary?'Temporary chat':(current?.title||'New chat');
}
$('#newProject').onclick=()=>{$('#projectName').value='';$('#newProjectDialog').showModal();};
let sharedProjectFiles=[];
function drawProjectFiles(){
  const list=$('#projectFiles');list.replaceChildren();
  for(const file of sharedProjectFiles){
    const row=document.createElement('li'),remove=document.createElement('button');
    remove.type='button';remove.className='subtle-button';remove.textContent='Remove';
    remove.setAttribute('aria-label','Remove '+file.name);
    remove.onclick=()=>{sharedProjectFiles=sharedProjectFiles.filter(item=>item!==file);drawProjectFiles();};
    row.append(file.name+' ',remove);list.append(row);
  }
}
async function openProjectContext(project){
  try{
    const shared=await json('/api/projects/'+project.id+'/context');
    const dialog=$('#projectContextDialog');dialog.dataset.project=project.id;
    $('#projectContextTitle').textContent=project.name+' · Shared context';
    $('#projectInstructions').value=shared.instructions;$('#projectLinks').value=shared.links.join('\n');
    $('#projectFilesInput').value='';$('#projectContextStatus').textContent='';
    sharedProjectFiles=shared.files;drawProjectFiles();dialog.showModal();
  }catch(error){toast(error.message);}
}
$('#projectFilesInput').onchange=async event=>{
  const input=event.target,files=[...input.files],status=$('#projectContextStatus');
  input.value='';
  try{
    if(files.length+sharedProjectFiles.length>4||files.some(file=>file.size>24000))throw new Error('Choose up to four small text files.');
    const additions=await Promise.all(files.map(async file=>({name:file.name,text:await file.text()})));
    if([...sharedProjectFiles,...additions].reduce((total,file)=>total+file.text.length,0)>6000)throw new Error('Shared text files can contain up to 6,000 characters total.');
    sharedProjectFiles.push(...additions);drawProjectFiles();status.textContent='';
  }catch(error){status.textContent=error.message;}
};
$('#projectContextForm').onsubmit=async event=>{
  event.preventDefault();
  const dialog=$('#projectContextDialog'),status=$('#projectContextStatus');
  event.submitter.disabled=true;
  try{
    await json('/api/projects/'+dialog.dataset.project+'/context',{method:'PUT',body:JSON.stringify({
      instructions:$('#projectInstructions').value,links:$('#projectLinks').value.split('\n').map(link=>link.trim()).filter(Boolean),files:sharedProjectFiles
    })});
    dialog.close();
  }catch(error){status.textContent=error.message;}
  finally{event.submitter.disabled=false;}
};
$('#newProjectForm').onsubmit=async event=>{
  event.preventDefault();
  try{
    const project=await json('/api/projects',{method:'POST',body:JSON.stringify({name:$('#projectName').value})});
    expandedProjects.add(project.id);$('#newProjectDialog').close();await loadChats();
  }catch(error){toast(error.message);}
};
function chooseChatProject(chat){
  const select=$('#chatProject');
  select.replaceChildren(new Option('No project',''),...projects.map(project=>new Option(project.name,project.id)));
  select.value=chat.project_id||'';$('#moveChatDialog').dataset.chat=chat.id;$('#moveChatDialog').showModal();
}
$('#moveChatForm').onsubmit=async event=>{
  event.preventDefault();const project_id=$('#chatProject').value||null;
  try{
    await json('/api/chats/'+$('#moveChatDialog').dataset.chat+'/project',{method:'PUT',body:JSON.stringify({project_id})});
    if(project_id)expandedProjects.add(project_id);
    $('#moveChatDialog').close();await loadChats();
  }catch(error){toast(error.message);}
};
async function ensureChat(){
  if(state.current)return state.current;if(state.creating)return state.creating;
  const navigation=state.navigation,temporary=state.temporary;
  const creation=(async()=>{const chat=await json('/api/chats',{method:'POST',body:JSON.stringify({temporary,project_id:temporary?null:newChatProject})});
    if(navigation!==state.navigation){
      if(chat.temporary)discardTemporaryChat(chat.id);
      else discardEmptyChat(chat.id);
      throw new Error('Conversation changed.');
    }
    if(temporary&&!chat.temporary)throw new Error('Restart V6 Beta to enable temporary chats.');
    newChatProject=null;state.current=chat.id;if(!temporary){
      stagingChat=chat.id;
      saveComposerImage();
      try{localStorage.removeItem(composerImageKey(null));}catch{}
    }
    return chat.id;})();state.creating=creation;
  try{return await creation;}finally{if(state.creating===creation)state.creating=null;}
}
function sidebarState(){
  const mobile=innerWidth<=780,open=document.body.classList.contains('sidebar-open');
  const collapsed=document.body.classList.contains('sidebar-collapsed');
  $('#sidebarShade').hidden=!mobile||!open;$('#sidebar').inert=mobile?!open:collapsed;
  document.querySelector('main').inert=mobile&&open;
  $('#toggleSidebar').setAttribute('aria-expanded',String(mobile?open:!collapsed));
  const width=document.querySelector('.app').clientWidth||1;
  const sidebarPixels=$('#sidebar').offsetWidth;
  document.body.classList.toggle('sidebar-compact',!mobile&&!collapsed&&sidebarPixels<235);
  const percent=collapsed?0:Math.min(sidebarMaxPercent,Math.round(sidebarPixels/width*100));
  $('#sidebarResize').setAttribute('aria-valuenow',String(percent));
}
function closeSidebar(){document.body.classList.remove('sidebar-open');sidebarState();}
function discardTemporaryChat(id){
  if(!id)return;
  json('/api/chats/'+id+'/discard-temporary',{method:'POST',keepalive:true}).catch(error=>toast(error.message));
}
function discardEmptyChat(id){
  json('/api/chats/'+id+'/discard-empty',{method:'POST',keepalive:true}).catch(()=>{});
}
function leaveStagingChat(){
  if(stagingChat&&!state.messages.length&&!state.uploading&&state.imageChatId!==stagingChat)discardEmptyChat(stagingChat);
  stagingChat=null;
}
function leaveTemporaryChat(){
  if(!state.temporary)return;
  state.temporaryImageAbort?.abort();
  stopGeneration();
  discardTemporaryChat(state.current);
}
async function openChat(id,messageId=null){
  if(state.current===id&&!state.opening){closeSidebar();if(messageId)jumpToChatMessage(messageId);return;}
  saveChatPosition();clearPromptEdit();saveDraft();const navigation=++state.navigation;stopLive();state.preparing=null;state.opening=navigation;updateControls();
  try{const chat=await json('/api/chats/'+id);if(navigation!==state.navigation)return;
    leaveTemporaryChat();leaveStagingChat();
    newChatProject=null;
    if(chat.project_id)expandedProjects.add(chat.project_id);
    state.current=id;state.temporary=!!chat.temporary;state.messages=chat.messages.map(m=>{const task=chat.tasks?.find(t=>t.message_id===m.id);return {...m,status:m.status==='streaming'?'interrupted':m.status,...(task?{task_id:task.id,task_trace:task}:{})};});state.attachments=[];
    const reply=sidebarReplies.get(id);
    if(reply)state.messages=reply.messages;
    else if(state.imageChatId===id&&state.imageMessages)state.messages=state.imageMessages;
    bindCurrentReply();
    if(!state.temporary)localStorage.setItem('v6-beta-chat',id);$('#chatTitle').textContent=chat.title;
    restoreComposerImage();
    renderChats();renderMessages();renderAttachments();restoreDraft();closeSidebar();restoreChatPosition(id);
    if(messageId)jumpToChatMessage(messageId);
  }catch(error){if(navigation===state.navigation)toast(error.message);}finally{if(state.opening===navigation){state.opening=null;updateControls();}}
}
function newChat(temporary=false){
  saveChatPosition();
  newChatProject=null;
  const alreadyNew=(!state.current||state.current===stagingChat)&&!state.temporary;clearPromptEdit();saveDraft();++state.navigation;state.opening=null;state.preparing=null;stopLive();leaveTemporaryChat();leaveStagingChat();
  state.current=null;state.temporary=!!temporary;state.messages=[];state.attachments=[];localStorage.removeItem('v6-beta-chat');
  bindCurrentReply();
  if(alreadyNew&&!temporary){try{localStorage.removeItem(draftKey(null));localStorage.removeItem(composerImageKey(null));}catch{}}
  restoreComposerImage();
  $('#chatTitle').textContent=state.temporary?'Temporary chat':'New chat';restoreDraft();renderChats();renderMessages();renderAttachments();closeSidebar();scrollToBottom(true);$('#prompt').focus();
}
$('#saveTemporaryChat').onclick=async()=>{
  if(!state.temporary||$('#saveTemporaryChat').disabled)return;
  const navigation=state.navigation;
  state.savingTemporary=true;updateControls();
  try{
    const id=await ensureChat();
    if(state.navigation!==navigation)return;
    const chat=await json('/api/chats/'+id+'/save',{method:'POST'});
    if(state.current===id&&state.navigation===navigation){
      state.temporary=false;
      localStorage.setItem('v6-beta-chat',id);
      saveComposerImage();saveDraft();
      $('#chatTitle').textContent=chat.title;
    }
    await loadChats();
  }catch(error){toast(error.message);}
  finally{state.savingTemporary=false;updateControls();}
};
function renderMessages(){const container=$('#messages');container.replaceChildren();const empty=!state.messages.length;$('#welcome').hidden=!empty;$('#conversation').classList.toggle('empty',empty);state.messages.forEach(message=>container.append(messageNode(message)));updateControls();}
function clearPromptEdit(){
  if(!state.editing)return;
  const {draft}=state.editing;
  state.editing=null;
  $('#prompt').value=draft;
  fitPrompt();
}
function editPrompt(message){
  if(state.busy||state.preparing||state.opening||state.uploading)return;
  stopLive();
  const composer=$('#prompt');
  state.editing={id:message.id,draft:state.editing?.draft??composer.value};
  composer.value=message.text;
  fitPrompt();
  composer.focus();
}
function updateComposerModel(){
  const name=state.imageChatModel||state.configuredModelName||'Chat model';
  $('#modelName').textContent=name;
  const picker=$('#composerModelMenu summary');
  picker.title=state.imageChatModel||state.originalModelName||name;
  picker.setAttribute('aria-label','Choose chat model · '+name);
}
function messageNode(message){
  const node=document.createElement('article');node.className=`message ${message.role} ${message.status||''}`;node.dataset.id=message.id;
  const time=message.created?new Date(message.created*1000).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'}):'';
  const author=message.role==='user'?'You':document.documentElement.dataset.assistantName||'V6';
  const imageProgress=message.imageGenerating?'<span class="image-render-percent" role="status"></span>':'';
  node.innerHTML=`<div class="message-meta"><span class="message-author">${escape(author)}</span>${imageProgress}<span class="reply-duration" hidden></span><time>${escape(time)}</time></div><div class="message-bubble"></div><div class="message-status"></div>`;
  if(message.role==='assistant'){
    const actions=document.createElement('div');actions.className='message-actions';
    [['copy','Copy reply',()=>navigator.clipboard.writeText(message.text).then(()=>toast('Reply copied.')).catch(()=>toast('Clipboard is unavailable.'))],
     ['volume','Read reply aloud',()=>speak(message.text)],['retry','Try again',()=>send(message)]].forEach(([glyph,label,action])=>{
       const button=document.createElement('button');button.innerHTML=icon(glyph);button.title=label;button.setAttribute('aria-label',label);button.onclick=action;
       if(glyph==='volume')button.className='read-reply';
       if(glyph==='retry'){button.className='retry-message';button.append(document.createTextNode('Try again'));button.hidden=true;}actions.append(button);
     });
    for(const [rating,label] of [[1,'Thumbs up'],[-1,'Thumbs down']]){
      const button=document.createElement('button');
      button.type='button';button.dataset.rating=rating;button.title=label;
      button.setAttribute('aria-label',label);
      button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10v10H3V10zM7 10l5-7c2 0 3 1 2 4l-1 3h6a2 2 0 0 1 2 2l-2 7a2 2 0 0 1-2 1H7"/></svg>';
      button.onclick=async()=>{
        const chat=state.current;
        if(!chat||message.savingRating)return;
        message.savingRating=true;renderReplyRating(node,message);
        try{
          const result=await json('/api/chats/'+chat+'/messages/'+message.id+'/feedback',{
            method:'PUT',body:JSON.stringify({rating:message.rating===rating?null:rating})});
          message.rating=result.rating;
        }catch(error){toast(error.message);}
        finally{message.savingRating=false;renderReplyRating(node,message);}
      };
      actions.append(button);
    }
    node.append(actions);
  }else if(message.text){
    const actions=document.createElement('div');
    actions.className='message-actions prompt-actions';
    const copy=document.createElement('button');
    copy.type='button';copy.innerHTML=icon('copy');copy.title='Copy prompt';copy.setAttribute('aria-label','Copy prompt');
    copy.onclick=()=>navigator.clipboard.writeText(message.text).then(()=>toast('Prompt copied.')).catch(()=>toast('Clipboard is unavailable.'));
    const edit=document.createElement('button');
    edit.type='button';edit.innerHTML=icon('edit');edit.title='Edit prompt';edit.setAttribute('aria-label','Edit prompt');
    edit.onclick=()=>editPrompt(message);
    actions.append(copy,edit);node.append(actions);
  }
  renderBubble(node,message);return node;
}
function mediaReceipt(text){return /^(?:Favorites playlist playback requested in Supersonic\b|Playback requested in Supersonic:|Supersonic: (?:pause|resume|stop|next|skip|prev|previous) requested\.|Restart requested in Supersonic\.)/.test(String(text||'').trim());}
function renderReplyRating(node,message){
  node.querySelectorAll('button[data-rating]').forEach(button=>{
    button.hidden=message.status!=='complete'||!(message.text?.trim()||message.attachments?.length);
    button.disabled=!!message.savingRating;
    button.setAttribute('aria-pressed',String(message.rating===Number(button.dataset.rating)));
  });
}
function renderImageProgress(node,message){
  const status=node.querySelector('.message-status');
  const label=message.imagePhase==='loading'?(message.loadingDetail||''):message.label;
  if(status.textContent!==label)status.textContent=label;
  const progress=node.querySelector('.image-render-percent');
  const percent=message.imagePhase==='loading'?'Loading image model…':`${message.imagePercent}% rendered`;
  if(progress.textContent!==percent)progress.textContent=percent;
  if(!message.imagePreview)return;
  const bubble=node.querySelector('.message-bubble');
  let frame=bubble.querySelector('.live-image-preview');
  if(!frame){
    frame=document.createElement('img');
    frame.className='live-image-preview';frame.alt='In-progress image preview';frame.hidden=true;
    frame.addEventListener('load',()=>{frame.hidden=false;},{once:true});
    bubble.append(frame);
  }
  if(frame.getAttribute('src')!==message.imagePreview)frame.src=message.imagePreview;
}
function renderBubble(node,message){
  const bubble=node.querySelector('.message-bubble');
  const generatedImage=message.role==='assistant'&&message.attachments?.length===1
    &&message.attachments[0].kind==='image'&&message.attachments[0].name==='Generated image.png'
    &&(!message.text||message.text.trim()==='Created with FLUX.2 Klein 4B.');
  const openCode=new Set([...bubble.querySelectorAll('details.code-block[open]')].map(block=>block.dataset.codeIndex));
  bubble.innerHTML=generatedImage?'':message.role==='user'?escape(message.text):markdown(message.text||'');
  for(const block of bubble.querySelectorAll('details.code-block'))block.open=openCode.has(block.dataset.codeIndex);
  renderReplyDuration(node,message);
  if(message.role==='assistant'&&mediaReceipt(message.text)){const playback=/^(?:Favorites playlist playback requested|Playback requested|Restart requested|Supersonic: resume requested)/.test(message.text.trim());bubble.innerHTML='<details class=\"media-receipt\"'+(playback?' data-playback-request=\"true\"':'')+'><summary>'+(playback?'Music requested':'Music')+'</summary><p>'+escape(message.text)+'</p></details>';document.dispatchEvent(new CustomEvent('v6-media-receipt',{detail:message.text}));}
  if(!message.text&&message.status==='streaming')bubble.innerHTML='<div class="thinking" aria-label="Thinking"><i></i><i></i><i></i></div>';
  if(message.attachments?.length){const tray=document.createElement('div');tray.className='message-attachments';message.attachments.forEach(item=>tray.append(mediaCard(item,generatedImage)));bubble.append(tray);}
  const status=node.querySelector('.message-status');status.textContent=message.status==='streaming'?(message.coding?'':message.label||'V6 is thinking…'):message.status==='interrupted'?'Reply stopped. Your conversation is still here.':message.status==='error'?(state.supportsRetry?'This reply did not finish. You can try again.':'This reply did not finish.') :'';
  if(message.imageGenerating)renderImageProgress(node,message);
  node.className=`message ${message.role} ${message.status||''}`;
  node.classList.toggle('generated-image-message',!!generatedImage);
  node.querySelectorAll('.message-actions button:not(.retry-message)').forEach(button=>button.disabled=!message.text);
  renderReplyRating(node,message);
  const readReply=node.querySelector('.read-reply');
  if(readReply)readReply.hidden=!!generatedImage||!message.text?.trim();
  const retry=node.querySelector('.retry-message');if(retry)retry.hidden=!state.supportsRetry||state.busy||message.id!==state.messages.at(-1)?.id||!['error','interrupted'].includes(message.status);
  document.dispatchEvent(new CustomEvent('v6-message-rendered',{detail:{node,message}}));
  bubble.querySelectorAll('.copy-code').forEach(button=>button.onclick=()=>navigator.clipboard.writeText(button.closest('.code-block').querySelector('code').textContent).then(()=>{button.textContent='Copied';}).catch(()=>toast('Clipboard is unavailable.')));
}
function setImageDownload(link,item){
  link.href=item.url+'?download=true';
  link.download=item.name;
}
function pinImageEdit(item){
  if(state.busy||state.imageBusy||state.editing||state.opening||state.preparing||state.savingTemporary||state.live){
    toast('Finish the current task before editing an image.');return;
  }
  composerImage.reference=item.id;
  delete composerImage.region;delete composerImage.regionReference;delete composerImage.mask;delete composerImage.edgeBlend;
  saveComposerImage();updateControls();$('#prompt').focus();
}
function mediaCard(item,generated=false){const card=document.createElement('div');card.className='media-card';let preview;
  if(item.kind==='image'){
    const image=document.createElement('img');image.src=item.url;image.alt=item.name;image.loading='lazy';
    preview=document.createElement('button');preview.type='button';preview.className='media-image-open';
    preview.setAttribute('aria-label','Expand '+item.name);preview.append(image);
    preview.onclick=()=>{
      openImageViewer(item);
    };
  }
  else if(item.kind==='video'||item.kind==='audio'){preview=document.createElement(item.kind);preview.src=item.url;preview.controls=true;preview.preload='metadata';if(item.preview_url)preview.poster=item.preview_url;}
  if(preview)card.append(preview);const caption=document.createElement('div');caption.className='media-caption';caption.innerHTML=icon(item.kind==='audio'?'wave':item.kind==='video'?'video':item.kind==='image'?'image':'file');const link=document.createElement('a');link.href=item.url;link.textContent=item.name;link.target='_blank';link.rel='noopener';caption.append(link);
  if(item.kind==='image'){
    const actions=document.createElement('div');actions.className='media-image-actions';
    const edit=document.createElement('button');edit.type='button';edit.className='icon-button';
    edit.title='Edit this image';edit.setAttribute('aria-label',edit.title);edit.innerHTML=icon('edit');
    edit.onclick=()=>pinImageEdit(item);actions.append(edit);
    if(generated){
      const download=document.createElement('a');download.className='image-download icon-button';
      download.title='Download image';download.setAttribute('aria-label',download.title);download.innerHTML=icon('arrowDown');
      setImageDownload(download,item);actions.append(download);
    }
    caption.append(actions);
  }
  card.append(caption);if(item.note&&!generated){const note=document.createElement('span');note.className='media-note';note.textContent=item.note;card.append(note);}return card;}
const pendingAttachments=new Set();
function renderAttachments(){
  const tray=$('#attachmentTray');
  const pending=[...pendingAttachments].filter(item=>item.navigation===state.navigation);
  tray.replaceChildren();
  for(const item of [...state.attachments,...pending]){
    const chip=document.createElement('div');
    chip.className='attachment-chip';
    if(item.id)chip.dataset.attachmentId=item.id;
    if(item.kind==='image'&&item.url){
      const preview=document.createElement('img');
      preview.className='attachment-thumbnail';preview.src=item.url;preview.alt='Preview of '+item.name;
      if(item.pending)chip.append(preview);
      else{
        const open=document.createElement('button');
        open.type='button';open.className='attachment-preview';open.setAttribute('aria-label','Expand '+item.name);
        open.append(preview);open.onclick=()=>openImageViewer(item);chip.append(open);
      }
    }else{
      chip.innerHTML=icon(item.pending?'upload':item.kind==='audio'?'wave':item.kind==='video'?'video':'file');
    }
    const label=document.createElement('span');
    label.innerHTML=`<strong>${escape(item.name)}</strong><small>${escape(item.note||'Ready to send')}</small>`;
    chip.append(label);
    if(!item.pending){
      const remove=document.createElement('button');
      remove.type='button';remove.innerHTML=icon('close');remove.title='Remove attachment';
      remove.setAttribute('aria-label','Remove '+item.name);
      remove.onclick=()=>{state.attachments=state.attachments.filter(attachment=>attachment.id!==item.id);renderAttachments();};
      chip.append(remove);
    }
    tray.append(chip);
  }
  updateControls();
}
async function uploadFiles(files){
  if(state.editing){toast('Cancel the edit before adding attachments.');return;}
  if(state.busy||state.preparing||state.opening){toast('Wait for the reply before adding files.');return;}
  const selected=Array.from(files);
  if(!selected.length)return;
  if(state.attachments.length+state.uploading+selected.length>8){toast('Attach up to 8 files per message.');return;}
  const pending=selected.map(file=>{
    const isImage=file.type.startsWith('image/')||/\.(?:jpe?g|png|webp|gif|bmp|avif)$/i.test(file.name);
    return {file,name:file.name,kind:isImage?'image':'file',url:isImage?URL.createObjectURL(file):null,
      note:'Preparing attachment…',navigation:state.navigation,pending:true};
  });
  for(const item of pending)pendingAttachments.add(item);
  state.uploading+=pending.length;renderAttachments();
  const finish=item=>{
    if(!pendingAttachments.delete(item))return;
    if(item.url)URL.revokeObjectURL(item.url);
    state.uploading--;
  };
  let id;
  try{
    id=await ensureChat();
    for(const item of pending){
      try{
        if(state.navigation!==item.navigation)break;
        if(item.file.size>128*1024*1024)throw new Error(`${item.name} is larger than 128 MB.`);
        const form=new FormData();form.append('file',item.file);
        const attachment=await json(`/api/chats/${id}/attachments`,{method:'POST',body:form});
        if(state.current===id&&state.navigation===item.navigation)state.attachments.push(attachment);
      }catch(error){toast(error.message);}
      finally{finish(item);renderAttachments();}
    }
  }catch(error){
    if(state.navigation===pending[0].navigation)toast(error.message);
  }finally{
    for(const item of pending)finish(item);
    if(id&&state.current!==id)discardEmptyChat(id);
    $('#fileInput').value='';renderAttachments();
  }
}
function stopGeneration(){stopReply(state.current);}
function stopReply(chatId){
  const run=sidebarReplies.get(chatId);
  if(!run||run.abort.signal.aborted)return;
  const {assistant,abort}=run;
  if(assistant.task_id)document.dispatchEvent(new CustomEvent('v6-stop-task',{detail:{id:assistant.task_id}}));
  abort.abort();
}
function imagePromptRatio(text){
  const match=text.match(/(?<![\d:])([1-9]\d{0,3})\s*[:∶]\s*([1-9]\d{0,3})(?![\d:])/);
  return match?match[1]+':'+match[2]:null;
}
function imageChatRequest(prompt){
  if(state.editing)return null;
  const text=prompt.trim().replace(/^(?:(?:can|could|would) you\s+|please\s+)+/i,'');
  if(/^(?:write|create|make|build|code|generate)\s+(?:me\s+)?(?:an?\s+)?(?:(?:local|ai|python|powershell|javascript|terminal|cmd)\s+)*(?:script|program|app|application|cli)\b/i.test(text))return null;
  const request=inferImageRequest(text);
  return state.imageMode?{...request,explicitMode:true}:request;
}
function inferImageRequest(text){
  if(composerImage.reference){
    const attached=state.attachments.find(item=>item.id===composerImage.reference&&item.kind==='image');
    if(attached)return {edit:true,reference:attached,pinned:true};
    for(const message of state.messages){
      const reference=message.attachments?.find(item=>item.id===composerImage.reference&&item.kind==='image');
      if(reference)return {edit:true,reference,pinned:true};
    }
  }
  if(/^(?:generate|create|make|draw|render)\s+(?:me\s+)?(?:(?:an?|another|one|some)\s+)?(?:[\w-]+\s+){0,5}(?:image|picture|photo|illustration|drawing|artwork)\b\s+(?:of|showing|with|depicting|using|in|based on)\s+\S/i.test(text)
    && !/\b(?:version|edit|variation)\s+of\s+(?:this|that|the|my)\b/i.test(text)){
    return {edit:false};
  }
  const variation=/^(?:(?:generate|create|make|draw|render)\s+(?:me\s+)?(?:another|a (?:new |different )?(?:version|variation)|one)\b.*\b(?:like|of|with|using|based on)\b|(?:another|one)\s+like\b)/i.test(text)
    && (state.messages.some(message=>message.attachments?.some(item=>item.kind==='image'))||state.attachments.some(item=>item.kind==='image'));
  const edit=/^(?:edit|change|make|turn|crop|rotate|recolor|brighten|darken|enhance|restyle|resize)\b/i.test(text)
    || /^(?:add|remove|replace|put)\b/i.test(text);
  const ratioFollowUp=imagePromptRatio(text)&&(/^(?:[1-9]\d{0,3}\s*[:∶]|(?:set|change|make|switch|use)?\s*(?:the\s+)?aspect ratio\b)/i.test(text)
    || /^(?:set|switch|convert|reframe|make)\s+it\b/i.test(text));
  const history=ratioFollowUp||imagePromptRatio(text)?state.messages:state.messages.slice(-8);
  const previous=history.findLast(message=>message.status==='complete'&&message.attachments?.some(item=>item.kind==='image'));
  const attachedImages=state.attachments.filter(item=>item.kind==='image');
  const hasVisualContext=!!previous||attachedImages.length>0;
  const previousRequest=history.slice().reverse().find(message=>message.role==='user'&&message.status==='complete');
  const lightingEdit=/^(?:(?:make\s+(?:it|this|that|the\s+(?:image|photo|picture|scene)|the\s+background)(?:\s+look)?\s+|(?:same|again)\s+but\s+)?(?:slightly\s+|a\s+bit\s+)?(?:darker|brighter)\b|(?:darken|brighten)\b|(?:and\s+)?(?:add|remove)\s+(?:(?:some|the|more)\s+)?lights?\b)/i;
  const confirmsEdit=/^(?:(?:make|do|edit|try|go with)\s+(?:it\s+)?(?:(?:with|like)\s+)?that|(?:do|try)\s+it|go ahead)(?:\s+then)?[.!?]*$/i.test(text);
  const lightingFollowup=lightingEdit.test(text)||confirmsEdit&&lightingEdit.test(previousRequest?.text?.trim()||'');
  const widerImage=/^(?:zoom\s+(?:(?:a bit|slightly|even more)\s+)?out\b|(?:go|move|step|pull)\s+(?:the camera\s+)?back\s+(?:even\s+|a bit\s+|much\s+)?(?:farther|further|more)\b|(?:move|pull|pan)\s+the camera\s+back\b|(?:make|move|put)\s+(?:it|him|her|them|the camera)\s+(?:look\s+)?(?:\d+(?:\.\d+)?\s*(?:ft|feet|meters?|metres?|m)\b|farther|further)\s+(?:away|back)\b|(?:show|make|give)(?:\s+me)?\s+(?:(?:it|this|the shot)\s+)?(?:an?\s+)?wider\s+(?:shot|view|frame)\b)/i.test(text);
  const styleEdit=/^(?:(?:make|render)\s+(?:it|him|her|them|this|that|(?:this|that|the|my)\s+(?:image|picture|photo|portrait|character))(?:\s+look)?\s+(?:more\s+)?(?:photo[- ]?realistic|realistic|lifelike|like a (?:real )?photo)|(?:turn|convert|restyle)\s+(?:it|him|her|them|this|that|(?:this|that|the|my)\s+(?:image|picture|portrait|character))\s+(?:into|as)\s+a\s+(?:(?:photo[- ]?realistic|realistic|lifelike)\s+)?(?:photo|portrait))(?=$|[.!?,](?:\s|$)|\s+(?:but|while|and)\b)/i.test(text);
  const imageRewrite=/^(?:give|send|show)\s+(?:me\s+)?(?:this|that|the|my|your)\s+(?:image|picture|photo|portrait|one)(?:\s+back)?\s*,?\s+(?:but\b|(?:with|in|as)\s+\S)/i.test(text);
  const visualTarget=/^(?:make|change|paint|repaint|recolou?r|turn|give)\s+(?:it|him|her|them|this|that|the|my)\b/i.test(text);
  const colorEdit=visualTarget&&/(?:\b(?:blue|red|green|yellow|orange|purple|violet|pink|white|black|navy|teal|turquoise|brown|beige|silver|gold|gr[ae]y)\b|#[0-9a-f]{6}\b)/i.test(text)&&
    !/\b(?:caption|text reply|story|script|report|css|html|website|logo file)\b/i.test(text);
  if(hasVisualContext&&(styleEdit||imageRewrite||colorEdit||lightingFollowup||widerImage)){
    const images=attachedImages.length?attachedImages:previous.attachments.filter(item=>item.kind==='image');
    const reference=images.length===1?images[0]:null;
    return {edit:true,reference,useReference:!!reference};
  }
  const visualChange=hasVisualContext&&!/\?$|^(?:explain|describe|what|why|how|is|does|can)\b/i.test(text)&&
    /\b(?:make|give|having|have|with|set|change|add|replace|remove|turn)\b/i.test(text)&&
    /\b(?:it|him|her|them|this|that|the)\b/i.test(text)&&
    /\b(?:atmos(?:pher|her)e|mood|lighting|rainy|foggy|misty|hairstyle|hair|background|color palette|colou?r grading)\b/i.test(text);
  if(!edit&&!ratioFollowUp&&!variation&&!visualChange)return null;
  const refersToImage=visualChange||/\b(?:(?:this|that|the|previous|last|existing)\s+(?:image|picture|photo|one)|(?:in|to|from|on)\s+it)\b/i.test(text)
    || /^(?:edit|change|make|turn|crop|rotate|recolor|brighten|darken|enhance|restyle|resize)\s+it\b/i.test(text);
  const latest=state.messages.findLast(message=>message.status==='complete');
  const implicitEdit=latest?.role==='assistant'&&latest.attachments?.some(item=>item.kind==='image')&&
    /^(?:(?:make|change|turn|recolor|brighten|darken|enhance|restyle|resize|remove|replace|move)\s+(?:the|her|him|them|its|their|his)\b|(?:add|put)\b.+\b(?:in|on|into|to)\s+the\b)/i.test(text);
  if(variation)return {edit:false};
  if(state.attachments.length){
    const [item]=state.attachments;
    if(refersToImage||ratioFollowUp||/^(?:edit|change|crop|rotate|recolor|brighten|darken|restyle|resize)\b/i.test(text)){
      return {edit:true,reference:state.attachments.length===1&&item.kind==='image'?item:null};
    }
    return null;
  }
  if(!refersToImage&&!ratioFollowUp&&!implicitEdit)return null;
  if(!previous&&ratioFollowUp&&!refersToImage)return null;
  const images=previous?.attachments.filter(item=>item.kind==='image')||[];
  return {edit:true,reference:images.length===1?images[0]:null};
}

async function send(retryMessage=null){
  if(state.savingTemporary)return '';
  const imageRequest=imageChatRequest($('#prompt').value);
  if(state.busy){if(!retryMessage)stopGeneration();return '';}
  if((state.imageBusy||Object.values(serverChatActivity).includes('image'))&&(!state.imageChatModel||imageRequest||state.editing||retryMessage))return '';
  if(imageRequest&&!retryMessage&&!state.busy){
    return sendImagePrompt(imageRequest.reference,imageRequest.pinned,imageRequest.edit,imageRequest.useReference);
  }
  if(!state.ready||state.preparing||state.opening||state.uploading)return '';
  const retry=retryMessage?.role==='assistant';if(retry&&state.messages.at(-1)!==retryMessage)return '';
  if(retry&&state.editing)return '';
  const editing=state.editing;
  const editIndex=editing?state.messages.findIndex(message=>message.id===editing.id):-1;
  if(editing&&editIndex<0){clearPromptEdit();toast('That prompt is no longer in this chat.');return '';}
  const thinking=$('#thinkingMode input:checked').value;
  const text=retry?'':$('#prompt').value.trim(),attachments=retry||editing?[]:[...state.attachments];if(!retry&&!text&&!attachments.length)return '';
  const mediaTarget={...$('#nowPlaying').dataset};
  const preparation={navigation:state.navigation};state.preparing=preparation;updateControls();let chatId;
  try{chatId=await ensureChat();}catch(error){toast(error.message);return '';}finally{if(state.preparing===preparation){state.preparing=null;updateControls();}}
  if(preparation.navigation!==state.navigation)return '';
  const user=editing?{...state.messages[editIndex],text}:retry?[...state.messages].reverse().find(m=>m.role==='user'):{id:crypto.randomUUID(),role:'user',text,attachments,status:'complete',created:Date.now()/1000};
  const assistant={id:crypto.randomUUID(),role:'assistant',text:'',attachments:[],status:'streaming',thinking,created:Date.now()/1000,started:performance.now()};
  if(!retry&&!editing){state.messages.push(user);state.attachments=[];$('#prompt').value='';saveDraft();fitPrompt();renderAttachments();}
  if(!editing)state.messages.push(assistant);
  state.busy=true;state.activeAssistant=assistant;const abort=new AbortController();state.abort=abort;
  const run={abort,assistant,messages:state.messages};
  sidebarReplies.set(chatId,run);
  $('#welcome').hidden=true;$('#conversation').classList.remove('empty');const container=$('#messages');
  let userNode=retry?document.querySelector(`[data-id="${user.id}"]`):editing?null:messageNode(user);
  if(!retry&&!editing)container.append(userNode);
  const assistantNode=messageNode(assistant);
  if(!editing)container.append(assistantNode);
  scrollToBottom(true);updateControls();let finished=false,renderFrame=null;
  const draw=()=>{
    renderFrame=null;
    if(state.current!==chatId)return;
    const node=document.querySelector(`[data-id="${CSS.escape(assistant.id)}"]`);
    if(node){renderBubble(node,assistant);scrollToBottom();}
  };
  const schedule=()=>{if(renderFrame===null)renderFrame=requestAnimationFrame(draw);};
  try{
    const response=await api(`/api/chats/${chatId}/send`,{method:'POST',body:JSON.stringify({text,attachments:attachments.map(a=>a.id),retry,edit_message_id:editing?.id,thinking,mode:!state.temporary?'agent':'chat',media_source:mediaTarget.mediaSource||null,media_session_id:mediaTarget.mediaSession||null,media_title:mediaTarget.mediaTitle?.slice(0,350)||null}),signal:abort.signal});
    const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
    const dispatch=frame=>{
      if(abort.signal.aborted)return;let kind='message',data='';frame.split('\n').forEach(line=>{if(line.startsWith('event:'))kind=line.slice(6).trim();if(line.startsWith('data:'))data+=line.slice(5).trim();});if(!data)return;const body=JSON.parse(data);
      if(kind==='message'){
        const oldId=assistant.id,oldUserId=user.id;
        assistant.task_id=body.task_id;assistant.coding=body.coding;user.id=body.user_id;assistant.id=body.assistant_id;
        if(editing&&state.current===chatId){
          state.messages.splice(editIndex,state.messages.length-editIndex,user,assistant);
          while(container.children.length>editIndex)container.lastElementChild.remove();
          userNode=messageNode(user);
          container.append(userNode,assistantNode);
          clearPromptEdit();
          scrollToBottom(true);
        }
        if(editing&&state.current!==chatId)run.messages.splice(editIndex,run.messages.length-editIndex,user,assistant);
        if(userNode)userNode.dataset.id=user.id;
        if(state.current===chatId){
          const visible=document.querySelector(`[data-id="${CSS.escape(oldId)}"]`);
          if(visible)visible.dataset.id=assistant.id;
          const visibleUser=document.querySelector(`[data-id="${CSS.escape(oldUserId)}"]`);
          if(visibleUser)visibleUser.dataset.id=user.id;
        }
        assistantNode.dataset.id=assistant.id;
        if(body.model_name)assistantNode.querySelector('.message-author').title=body.model_name;
        if(state.current===chatId)$('#chatTitle').textContent=state.temporary?'Temporary chat':body.title;
        if(stagingChat===chatId)void loadChats().catch(()=>{});
      }
      else if(kind==='delta'){assistant.text+=body.text;assistant.coding=assistant.coding||assistant.text.includes('```');assistant.label='Writing a reply…';}
      else if(kind==='code_preview'){assistant.code_preview=body.text;assistant.coding=assistant.coding||!!body.text;assistant.saved_code_preview=body.saved===true;}
      else if(kind==='state')assistant.label=body.label;
      else if(kind==='artifacts')assistant.attachments=body.attachments||[];
      else if(kind==='done'){
        if(!finished&&state.chats.some(chat=>chat.id===chatId))void notifyFinishedReply(chatId,assistant.text);
        finished=true;assistant.status='complete';assistant.elapsed_seconds=body.elapsed_seconds;
      }
      else if(kind==='error'){assistant.status='error';if(!assistant.text)assistant.text=body.message;throw new Error(body.message);}
      schedule();
    };
    while(true){const {value,done}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true}).replace(/\r\n/g,'\n');let end;while((end=buffer.indexOf('\n\n'))>=0){const frame=buffer.slice(0,end);buffer=buffer.slice(end+2);dispatch(frame);}}
    if(!finished&&assistant.status!=='error')throw new Error('The reply ended early. You can try again.');
  }catch(error){if(error.name==='AbortError')assistant.status='interrupted';else{assistant.status='error';if(!assistant.text)assistant.text=error.message;toast(error.message);}}
  finally{
    assistant.elapsed_seconds??=(performance.now()-assistant.started)/1000;
    if(renderFrame!==null)cancelAnimationFrame(renderFrame);if(state.abort===abort){state.abort=null;state.busy=false;state.activeAssistant=null;}
    if(sidebarReplies.get(chatId)===run)sidebarReplies.delete(chatId);
    delete serverChatActivity[chatId];updateChatActivity();
    draw();if(state.current===chatId)updateControls();try{await loadChats();}catch{}
  }
  if(finished&&!mediaReceipt(assistant.text)&&state.current===chatId&&(state.live||state.speak)){const token=state.voiceToken;await speak(assistant.text);if(state.live&&state.voiceToken===token)capture(true);}
  else if(state.live&&state.current===chatId)setVoiceState('Paused','The reply did not finish. End Live to try again.');
  return assistant.text;
}
let modelChanging=false,modelInventory=[];
const composerModelMenu=$('#composerModelMenu');
async function loadRecentModels(){
  const {models,selected,managed,recent}=await json('/api/models');
  const container=$('#recentModelChoices');
  container.replaceChildren();
  const choices=(recent||[]).map(id=>models.find(model=>model.id===id)).filter(Boolean);
  if(!choices.length&&selected)choices.push(selected);
  for(const model of choices.slice(0,3)){
    const row=document.createElement('label'), radio=document.createElement('input'), copy=document.createElement('span');
    radio.type='radio';radio.name='recent-model';radio.value=model.id;radio.checked=model.id===selected?.id;radio.disabled=!managed;
    const title=document.createElement('strong');title.textContent=model.name;row.title=model.original_name||model.name;
    const detail=document.createElement('small');detail.textContent=radio.checked?'Selected':(model.inputs||['text']).join(' · ');
    copy.append(title,detail);row.append(radio,copy);container.append(row);
    radio.onchange=async()=>{
      await applySelectedModel(model.id);
      composerModelMenu.open=false;
      composerModelMenu.querySelector('summary').focus();
    };
  }
  if(!choices.length)container.textContent='Your recently used models will appear here.';
}
const refreshRecentModels=()=>loadRecentModels().catch(error=>toast(error.message));
composerModelMenu.addEventListener('v6:refresh-composer-choices',refreshRecentModels);
composerModelMenu.addEventListener('toggle',()=>{
  if(composerModelMenu.open)refreshRecentModels();
});
document.addEventListener('pointerdown',event=>{
  if(!composerModelMenu.contains(event.target))composerModelMenu.open=false;
});
composerModelMenu.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&composerModelMenu.open){
    event.stopPropagation();composerModelMenu.open=false;composerModelMenu.querySelector('summary').focus();
  }
});
async function loadModels(keepModelId){
  const data=await json('/api/models');modelInventory=data.models;const select=$('#modelSelect');
  select.replaceChildren();for(const model of data.models){const option=document.createElement('option');option.value=model.id;option.textContent=model.name;option.title=model.original_name||model.name;select.append(option);}
  if(keepModelId&&data.models.some(model=>model.id===keepModelId))select.value=keepModelId;
  else if(data.selected)select.value=data.selected.id;
  select.disabled=!data.managed||modelChanging;$('#applyModel').disabled=!data.managed||!data.models.length||modelChanging;
  $('#removeModel').disabled=!data.managed||!data.models.length||modelChanging;
  $('#modelPath').disabled=!data.managed||modelChanging;$('#addModelForm button').disabled=!data.managed||modelChanging;
  $('#modelDetail').textContent=data.managed?'Select a model for all chats.':'Model selection is managed by the connected API.';
  describeModel();document.dispatchEvent(new Event('v6-models-loaded'));
}
function describeModel(){const model=modelInventory.find(m=>m.id===$('#modelSelect').value);if(model)$('#modelDetail').textContent=`${(model.size/1024**3).toFixed(1)} GB · ${(model.inputs||['text']).map(v=>({text:'Text',image:'images',video:'video',audio:'audio'}[v]||v)).join(', ')}`;}
async function openSettings(section='appearance'){if(typeof section!=='string')section='appearance';document.dispatchEvent(new CustomEvent('v6-settings-section',{detail:section}));$('#settingsDialog').showModal();try{await loadModels();document.dispatchEvent(new Event('v6-settings-open'));}catch(error){$('#modelDetail').textContent=error.message;}}
$('#modelSelect').onchange=describeModel;
async function applySelectedModel(id){
  if(modelChanging)return;if(state.busy||state.preparing||state.uploading||state.live){toast('Finish or stop the current reply and Live voice before switching models.');return;}
  modelChanging=true;$('#applyModel').disabled=true;$('#modelSelect').disabled=true;
  try{await json('/api/models/select',{method:'POST',body:JSON.stringify({id})});toast('Model selected. It will load with your next message.');await pollStatus();}
  catch(error){toast(error.message);}finally{modelChanging=false;await loadModels().catch(error=>toast(error.message));}
}
$('#applyModel').onclick=()=>applySelectedModel($('#modelSelect').value);
$('#removeModel').onclick=async()=>{
  const id=$('#modelSelect').value;
  if(modelChanging||!id)return;
  modelChanging=true;$('#removeModel').disabled=true;
  try{await json('/api/models/'+encodeURIComponent(id),{method:'DELETE'});await pollStatus();toast('Model removed from the list.');}
  catch(error){toast(error.message);}
  finally{modelChanging=false;await loadModels().catch(error=>toast(error.message));}
};
$('#addModelForm').onsubmit=async event=>{
  event.preventDefault();if(modelChanging)return;modelChanging=true;$('#addModelForm button').disabled=true;
  try{await json('/api/models/register',{method:'POST',body:JSON.stringify({path:$('#modelPath').value.trim()})});$('#modelPath').value='';toast('Local model added. Choose it above to use it.');}
  catch(error){toast(error.message);}finally{modelChanging=false;await loadModels().catch(error=>toast(error.message));}
};
async function pollStatus(){try{
  const status=await json('/api/status'),button=$('#connection');button.dataset.state=status.state;state.supportsRetry=status.ui_capabilities?.retry===true;
  serverChatActivity=status.chat_activity||{};
  state.imageChatModel=status.image_chat_model||null;
  button.querySelector('.status-dot').className='status-dot '+(status.state==='ready'?'':status.state==='loading'?'loading':'resting');
  $('#connectionText').textContent=status.state==='ready'?'V6 is ready':status.state==='loading'?'Starting V6…':status.state==='training'?'Training':'Connect V6';
  state.configuredModelName=status.model;state.originalModelName=status.model_original_name;
  $('#selectedModelName').title=status.model_original_name||'';
  $('#selectedModelName').textContent=status.model||'V6 model';button.title=status.label;$('#startEngine').textContent=status.state==='ready'?'Connected':status.state==='loading'?'Starting…':'Connect V6';$('#startEngine').disabled=state.connecting||status.state==='loading'||status.state==='ready';updateControls();
}catch{$('#connectionText').textContent='Reconnecting…';}}
async function connect(){if(state.connecting)return;state.connecting=true;$('#startEngine').disabled=true;try{const status=await json('/api/engine/start',{method:'POST'});toast(status.label);}catch(error){toast(error.message);}finally{state.connecting=false;await pollStatus();}}
function toggleSpeech(){state.speak=!state.speak;localStorage.setItem('v6-beta-speak',state.speak);updateControls();}
function setVoiceState(label,detail){state.voicePhase=label;$('#liveState').textContent=label;$('#liveDetail').textContent=detail;}
function clearCapture(){clearInterval(state.vadTimer);state.vadTimer=null;if(state.recorder&&state.recorder.state!=='inactive'){state.recorder.onstop=null;state.recorder.stop();}state.recorder=null;if(state.mediaStream)state.mediaStream.getTracks().forEach(track=>track.stop());state.mediaStream=null;if(state.audioContext){state.audioContext.close().catch(()=>{});state.audioContext=null;}$('#voiceLevels').querySelectorAll('i').forEach(bar=>bar.style.height='5px');$('#dictateButton').classList.remove('active');}
function stopLive(){state.live=false;state.voiceToken++;clearCapture();if(state.audio){state.audio.pause();state.audio=null;}$('#livePanel').hidden=true;updateControls();}
async function toggleLive(){if(state.live){stopLive();return;}state.live=true;state.voiceToken++;$('#livePanel').hidden=false;updateControls();if(state.busy){setVoiceState('Thinking','V6 will speak when the reply is ready.');return;}await capture(true);}
async function capture(live=false){if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){toast('Microphone capture needs a supported browser on localhost.');stopLive();return;}clearCapture();const token=state.voiceToken;
  try{if(state.audio)state.audio.pause();setVoiceState('Enable microphone','Allow microphone access to start listening.');$('#livePanel').hidden=false;$('#dictateButton').classList.add('active');const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});if(token!==state.voiceToken){stream.getTracks().forEach(t=>t.stop());return;}setVoiceState('Listening','Go ahead. I’m listening.');state.mediaStream=stream;const context=new AudioContext();state.audioContext=context;const analyser=context.createAnalyser();analyser.fftSize=1024;context.createMediaStreamSource(stream).connect(analyser);const samples=new Float32Array(analyser.fftSize);const chunks=[];let heard=false,lastSound=Date.now(),started=Date.now(),stopping=false;const mime=['audio/webm;codecs=opus','audio/ogg;codecs=opus'].find(m=>MediaRecorder.isTypeSupported(m));const recorder=new MediaRecorder(stream,mime?{mimeType:mime}:undefined);state.recorder=recorder;
    recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};recorder.onstop=async()=>{clearCapture();if(token!==state.voiceToken)return;if(!heard){if(live&&state.live){setVoiceState('Listening','Still here. Say something when you’re ready.');setTimeout(()=>{if(state.live&&token===state.voiceToken)capture(true);},400);}else{$('#livePanel').hidden=true;toast('No speech detected.');}return;}
      try{setVoiceState('Transcribing','Turning your voice into words, locally.');const form=new FormData();form.append('file',new Blob(chunks,{type:recorder.mimeType}),'voice.webm');const result=await json('/api/voice/transcribe',{method:'POST',body:form});if(token!==state.voiceToken)return;if(!result.text){if(live&&state.live)capture(true);else $('#livePanel').hidden=true;return;}$('#prompt').value=result.text;fitPrompt();if(live&&state.live){setVoiceState('Thinking','V6 is working on your reply.');await send();}else{$('#livePanel').hidden=true;$('#prompt').focus();}}
      catch(error){toast(error.message);stopLive();}};
    recorder.start(200);state.vadTimer=setInterval(()=>{if(recorder.state!=='recording'||stopping)return;analyser.getFloatTimeDomainData(samples);const rms=Math.sqrt(samples.reduce((sum,x)=>sum+x*x,0)/samples.length);if(rms>.012){heard=true;lastSound=Date.now();}$('#voiceLevels').querySelectorAll('i').forEach((bar,i)=>bar.style.height=Math.max(4,Math.min(23,rms*400*(1+Math.sin(i))))+'px');const now=Date.now();if(now-started>30000||heard&&now-lastSound>1400||!heard&&now-started>6500){stopping=true;recorder.stop();}},80);
  }catch(error){toast(error.name==='NotAllowedError'?'Microphone permission was declined. You can still type or attach audio.':error.message);stopLive();}}
async function speak(text){if(!text.trim())return;if(state.audio)state.audio.pause();const token=state.voiceToken;if(state.live)setVoiceState('Speaking','Local voice, right here on your computer.');try{const result=await json('/api/voice/speak',{method:'POST',body:JSON.stringify({text:text.slice(0,6000),chat_id:state.current})});if(token!==state.voiceToken)return;await new Promise((resolve,reject)=>{const audio=new Audio(result.url);state.audio=audio;audio.onended=resolve;audio.onerror=()=>reject(new Error('Could not play the local voice.'));audio.onpause=resolve;audio.play().catch(reject);});}catch(error){toast('Voice: '+error.message);}finally{state.audio=null;}}
function renameChat(id){const chat=state.chats.find(c=>c.id===id);if(!chat)return;$('#renameDialog').dataset.chat=id;$('#renameInput').value=chat.title;$('#renameDialog').showModal();$('#renameInput').select();}
function deleteChat(id){state.pendingDelete=id;$('#deleteDialog').showModal();}
$('#renameForm').onsubmit=async event=>{event.preventDefault();try{await json('/api/chats/'+$('#renameDialog').dataset.chat,{method:'PATCH',body:JSON.stringify({title:$('#renameInput').value})});$('#renameDialog').close();await loadChats();}catch(error){toast(error.message);}};
$('#confirmDelete').onclick=async()=>{
  const id=state.pendingDelete;
  try{
    await json('/api/chats/'+id,{method:'DELETE'});
    if(state.current===id)newChat();
    try{localStorage.removeItem(draftKey(id));localStorage.removeItem(composerImageKey(id));localStorage.removeItem(scrollKey(id));}catch{}
    $('#deleteDialog').close();await loadChats();
  }catch(error){toast(error.message);}
};
$('#newChat').onclick=()=>newChat();$('#temporaryChat').onclick=()=>newChat(true);$('#sendButton').onclick=()=>send();$('#prompt').oninput=fitPrompt;
$('#prompt').onkeydown=event=>{
  if(event.isComposing)return;
  if(event.key==='Tab'&&!event.shiftKey&&!event.ctrlKey&&!event.altKey&&!event.metaKey&&!event.currentTarget.readOnly){
    event.preventDefault();
    const prompt=event.currentTarget;
    prompt.setRangeText('\n',prompt.selectionStart,prompt.selectionEnd,'end');
    fitPrompt();
  }else if(event.key==='Enter'&&!event.shiftKey){
    event.preventDefault();if(!state.busy&&!state.preparing)send();
  }
};
$('#chatTitle').onclick=()=>state.current&&renameChat(state.current);
const addMenu=$('#composerAddMenu'),addButton=$('#attachButton'),fileInput=$('#fileInput');
const defaultAccept=fileInput.accept;
function showAddMenu(open){
  addMenu.hidden=!open;addButton.setAttribute('aria-expanded',String(open));
  if(open)addMenu.querySelector('button').focus();
}
function chooseAttachment(accept){fileInput.accept=accept;fileInput.click();}
addButton.onclick=()=>showAddMenu(addMenu.hidden);
$('#suggestAttach').onclick=()=>chooseAttachment(defaultAccept);
fileInput.onchange=event=>uploadFiles(event.target.files).catch(error=>toast(error.message));
$('#folderInput').onchange=event=>{
  const input=event.target;
  const files=Array.from(input.files).filter(file=>file.type.startsWith('image/')||file.type.startsWith('video/')||file.type.startsWith('audio/')||/\.(txt|md|py|json|csv|js|ts|html|css)$/i.test(file.name));
  input.value='';
  if(!files.length){toast('No supported files were found in this folder.');return;}
  uploadFiles(files).catch(error=>toast(error.message));
};
addMenu.onclick=event=>{
  const button=event.target.closest('[data-add-kind]');
  if(!button)return;
  showAddMenu(false);
  const kind=button.dataset.addKind;
  if(kind==='folder')$('#folderInput').click();
  else if(kind==='image-beta'){
    if(state.imageBusy||state.busy||state.preparing||state.uploading||state.live){toast('Finish the current task before creating an image.');return;}
    delete composerImage.reference;
    state.imageMode=true;saveComposerImage();updateControls();$('#prompt').focus();
  }else chooseAttachment(kind==='video'?'video/*':kind==='audio'?'audio/*':defaultAccept);
};
document.addEventListener('pointerdown',event=>{if(!$('#composerAdd').contains(event.target))showAddMenu(false);});
$('#composerAdd').addEventListener('keydown',event=>{
  if(event.key==='Escape'&&!addMenu.hidden){event.stopPropagation();showAddMenu(false);addButton.focus();}
});
$('#exitImageMode').onclick=()=>{
  delete composerImage.reference;state.imageMode=false;saveComposerImage();updateControls();$('#prompt').focus();
};

const imageSettings=$('#imageSettings');
const imageSettingsKey='v6-beta-image-settings';
let savedImageSettings={};
try{savedImageSettings=JSON.parse(localStorage.getItem(imageSettingsKey))||{};}catch{}
const imageModel=imageSettings.elements.model;
const imageSettingsModelPicker=$('#imageSettingsModelPicker');
const imageSettingsModelSummary=imageSettingsModelPicker.querySelector('summary');
const imageDefaultResolution=imageSettings.elements.resolution;
const imageSteps=imageSettings.elements.steps;
const imageGpuMode=imageSettings.elements.gpuMode;
const allowQwenDownload=imageSettings.elements.allowQwenDownload;
const imageEncoder=imageSettings.elements.encoder;
const imageEncoderPath=imageSettings.elements.encoderPath;
const imageControls=['seed','guidance','strength'];
for(const key of imageControls){
  if(Number.isFinite(savedImageSettings[key]))imageSettings.elements[key].value=savedImageSettings[key];
}
const builtinImageModel=imageModel.value;
allowQwenDownload.checked=savedImageSettings.allowQwenDownload===true;
const builtinImageModels=new Map([...imageModel.options].map(option=>[option.value,option.textContent]));
const hiddenBuiltinImageModels=new Set((Array.isArray(savedImageSettings.hiddenBuiltinModels)?savedImageSettings.hiddenBuiltinModels:[])
  .filter(source=>builtinImageModels.has(source)));
for(const option of [...imageModel.options])if(hiddenBuiltinImageModels.has(option.value))option.remove();
const imageTimingsKey='v6-beta-image-timings';
let imageTimings={};
try{imageTimings=JSON.parse(localStorage.getItem(imageTimingsKey))||{};}catch{}
function addImageModelOption(source){
  if(![...imageModel.options].some(option=>option.value===source)){
    const name=builtinImageModels.get(source)||source.split(/[\\/]/).filter(Boolean).at(-1);
    imageModel.add(new Option(name,source));
  }
}
function renderImageSettingsModels(){
  const glass=document.documentElement.dataset.v6Skin==='glass';
  $('#imageSettingsModelValue').textContent=glass?'Manage image models':imageModel.selectedOptions[0]?.textContent||'No image models available';
  if(glass)imageSettingsModelSummary.setAttribute('aria-labelledby','imageSettingsModelValue');
  const choices=$('#imageSettingsModelChoices');
  choices.replaceChildren(...[...imageModel.options].map(option=>{
    const row=document.createElement('div');row.className='image-model-row';
    const choose=document.createElement(glass?'span':'button');choose.className='image-model-select';
    if(!glass){choose.type='button';choose.setAttribute('aria-pressed',String(option.selected));}
    choose.title=option.value;
    const name=document.createElement('span');name.textContent=option.textContent;
    const status=document.createElement('small');status.textContent=option.selected?'Selected':builtinImageModels.has(option.value)?'Built-in':'Custom';
    choose.append(name,status);row.append(choose);
    if(!glass)choose.onclick=()=>{
      imageModel.value=option.value;
      updateImageStepsHint();imageSettingsModelPicker.open=false;imageSettingsModelSummary.focus();
    };
    const remove=document.createElement('button');remove.type='button';remove.className='subtle-button';remove.textContent='Remove';
    remove.setAttribute('aria-label','Remove '+option.textContent+' from the list');
    remove.onclick=()=>{removeImageModelOption(option);imageSettingsModelSummary.focus();};
    row.append(remove);
    return row;
  }));
  for(const source of hiddenBuiltinImageModels){
    const restore=document.createElement('button');restore.type='button';restore.className='subtle-button';
    restore.textContent='Restore '+builtinImageModels.get(source);
    restore.onclick=()=>{
      hiddenBuiltinImageModels.delete(source);addImageModelOption(source);
      if(!imagePreferences.model)saveImageModelFallback(source);
      persistImageModels();updateImageStepsHint();updateImageStepCount();imageSettingsModelSummary.focus();
    };
    choices.append(restore);
  }
}
imageSettingsModelPicker.addEventListener('keydown',event=>{
  if(event.key!=='Escape'||!imageSettingsModelPicker.open)return;
  event.preventDefault();event.stopPropagation();imageSettingsModelPicker.open=false;imageSettingsModelSummary.focus();
});
document.addEventListener('pointerdown',event=>{
  if(imageSettingsModelPicker.open&&!imageSettingsModelPicker.contains(event.target))imageSettingsModelPicker.open=false;
});
if(Array.isArray(savedImageSettings.models)){
  savedImageSettings.models.filter(source=>typeof source==='string'&&source&&!hiddenBuiltinImageModels.has(source)).forEach(addImageModelOption);
}
// The old default was persisted even when saving unrelated image settings.
if(['unload','shared'].includes(savedImageSettings.gpuMode))imageGpuMode.value=savedImageSettings.gpuMode;
if([...imageEncoder.options].some(option=>option.value===savedImageSettings.encoder))imageEncoder.value=savedImageSettings.encoder;
if(typeof savedImageSettings.encoderPath==='string')imageEncoderPath.value=savedImageSettings.encoderPath;
const resolutionOptions=[...imageDefaultResolution.options].map(option=>[option.value,option.textContent]);
function supportedImageResolution(value){
  if(Number(value)>2048)return '2048';
  return resolutionOptions.find(([option])=>option===value)?.[0];
}
imageDefaultResolution.value=supportedImageResolution(savedImageSettings.resolution)||imageDefaultResolution.value;
if([...imageModel.options].some(option=>option.value===savedImageSettings.model)){
  imageModel.value=savedImageSettings.model;
}
if(Number.isInteger(savedImageSettings.steps)&&savedImageSettings.steps>=1&&savedImageSettings.steps<=Number(imageSteps.max)){
  imageSteps.value=savedImageSettings.steps;
}
function isQwenImageGGUF(source){return /^(?:[a-z]:[\\/]|\\\\|\/).+\.gguf$/i.test(source);}
function recommendedImageSteps(model=imageModel.value){return !model||builtinImageModels.has(model)?4:isQwenImageGGUF(model)?35:25;}
function imageTimingKey(model,gpuMode,encoder){
  const mode=gpuMode==='unload'?'exclusive':gpuMode;
  return JSON.stringify(encoder&&encoder!=='stock'?[model,mode,encoder]:[model,mode]);
}
function selectedImageEncoder(){return imageModel.value===builtinImageModel?imageEncoder.value:'stock';}
function updateImageTimeEstimate(){
  const estimate=$('#imageTimeEstimate');
  const timing=imageTimings[imageTimingKey(imageModel.value,imageGpuMode.value,selectedImageEncoder())];
  if(!timing){
    estimate.textContent='Render one text-to-image result with this model and GPU mode to estimate the time on your GPU.';
    return;
  }
  const edge=Number(imageDefaultResolution.value);
  const seconds=timing.seconds*imageSteps.valueAsNumber/timing.steps*(edge*edge)/timing.pixels;
  const range=new Intl.NumberFormat(undefined,{maximumFractionDigits:0}).formatRange(Math.max(1,seconds*.7),Math.max(2,seconds*1.5));
  estimate.textContent='Estimated square render on '+timing.gpu+' · '+range+' seconds, excluding model loading and saving.';
}
function updateImageStepCount(){
  const count=imageSteps.value;
  $('#imageStepCount').textContent=count+(count==='1'?' step':' steps');
  updateImageTimeEstimate();
}
function updateImageStepsHint(){
  const builtin=builtinImageModels.has(imageModel.value);
  const hasModel=!!imageModel.value;
  const gguf=isQwenImageGGUF(imageModel.value);
  const klein4b=imageModel.value===builtinImageModel;
  $('#imageEncoderSetting').hidden=!klein4b;
  $('#imageEncoderPathSetting').hidden=!(klein4b&&imageEncoder.value==='ponpoke-gguf');
  imageSettings.querySelectorAll('[data-custom-image-control]').forEach(label=>{
    const input=label.querySelector('input');
    label.hidden=!hasModel||builtin||(gguf&&input.name==='strength');
    input.disabled=label.hidden;
  });
  const access=$('#imageModelAccess');
  access.hidden=hasModel&&!(builtin&&!klein4b)&&!gguf;
  access.textContent=!hasModel?'Add an image model or restore one from the picker to create images.'
    :gguf?'Qwen needs its local text encoder and VAE. Automatic downloads are off by default.':'9B uses low-VRAM CPU offload. The first render downloads it if needed.';
  $('#qwenDownloadSetting').hidden=!gguf;
  renderImageSettingsModels();
  $('#imageStepsRecommended').textContent=`Use ${builtin?'model default':'starting point'} · ${recommendedImageSteps()} steps`;
  $('#imageStepsRecommended').disabled=!hasModel;
  $('#imageStepsHint').textContent=!hasModel?'':builtin?imageModel.selectedOptions[0].textContent+' is tuned for 4 steps.'
    :`${recommendedImageSteps()} steps is a starting point. Use the model’s recommended steps when available.`;
  updateImageTimeEstimate();
}
imageSteps.addEventListener('input',updateImageStepCount);
imageDefaultResolution.addEventListener('change',updateImageStepsHint);
imageModel.addEventListener('change',updateImageStepsHint);
imageEncoder.addEventListener('change',updateImageStepsHint);
imageGpuMode.addEventListener('change',updateImageTimeEstimate);
$('#imageStepsRecommended').onclick=()=>{
  imageSteps.value=recommendedImageSteps();
  updateImageStepCount();
};
updateImageStepCount();
updateImageStepsHint();
function readImageSettings(){
  return {model:imageModel.value,resolution:imageDefaultResolution.value,steps:imageSteps.valueAsNumber,
    allowQwenDownload:allowQwenDownload.checked,
    hiddenBuiltinModels:[...hiddenBuiltinImageModels],
    gpuMode:imageGpuMode.value,encoder:imageEncoder.value,encoderPath:imageEncoderPath.value.trim(),
    ...Object.fromEntries(imageControls.map(key=>{
      const value=imageSettings.elements[key].valueAsNumber;
      return [key,Number.isFinite(value)?value:null];
    })),
    models:[...imageModel.options].map(option=>option.value).filter(source=>!builtinImageModels.has(source))};
}
let imagePreferences=readImageSettings();
const composerImageModelMenu=$('#composerImageModelMenu');
const composerImageSummary=composerImageModelMenu.querySelector('summary');
function updateComposerImageModel(){
  const label=[...imageModel.options].find(option=>option.value===imagePreferences.model)?.textContent||'No image model selected';
  composerImageSummary.title='Image model · '+label;
  composerImageSummary.setAttribute('aria-label',composerImageSummary.title);
}
function renderComposerImageModels(){
  const container=$('#composerImageModelChoices');
  const options=[...imageModel.options].filter(option=>builtinImageModels.has(option.value)||imagePreferences.models.includes(option.value));
  container.replaceChildren(...options.map(option=>{
    const row=document.createElement('label'),radio=document.createElement('input'),name=document.createElement('strong');
    radio.type='radio';radio.name='composer-image-model';radio.checked=option.value===imagePreferences.model;
    name.textContent=option.textContent;row.title=option.value;row.append(radio,name);
    radio.onchange=()=>{
      const next={...imagePreferences,model:option.value};
      try{
        localStorage.setItem(imageSettingsKey,JSON.stringify(next));
        imagePreferences=next;imageModel.value=next.model;
        updateImageStepsHint();updateComposerImageModel();
      }catch(error){toast(error.message);}
      composerImageModelMenu.open=false;composerImageSummary.focus();
    };
    return row;
  }));
}
composerImageModelMenu.addEventListener('v6:refresh-composer-choices',renderComposerImageModels);
composerImageModelMenu.addEventListener('toggle',()=>{
  if(composerImageModelMenu.open)renderComposerImageModels();
});
document.addEventListener('pointerdown',event=>{
  if(!composerImageModelMenu.contains(event.target))composerImageModelMenu.open=false;
});
composerImageModelMenu.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&composerImageModelMenu.open){
    event.stopPropagation();composerImageModelMenu.open=false;composerImageSummary.focus();
  }
});
$('#allImageModelsButton').onclick=()=>{
  composerImageModelMenu.open=false;openSettings('images');
};
updateComposerImageModel();

function imageChoice(menu, options, choices, initial, description){
  const summary=menu.querySelector('summary');
  let selected=initial;
  function select(value){
    const choice=choices.find(([key])=>key===value);
    if(!choice)return;
    selected=value;
    summary.title=description+' · '+choice[1];
    summary.setAttribute('aria-label',summary.title);
    const valueLabel=summary.querySelector('.image-choice-value');
    if(valueLabel)valueLabel.textContent=menu.dataset.imageSetting==='resolution'?'Size · '+choice[1].split(' ')[0]:'Shape · '+choice[1];
    options.querySelectorAll('input').forEach(input=>{input.checked=input.value===value;});
  }
  for(const [value,title] of choices){
    const label=document.createElement('label');
    const radio=document.createElement('input');
    radio.type='radio';radio.name=menu.id;radio.value=value;
    const shapeLabels={'auto':'Automatic','1:1':'Square · 1:1','4:3':'Landscape · 4:3','3:4':'Portrait · 3:4',
      '16:9':'Widescreen · 16:9','9:16':'Vertical · 9:16','3:2':'Photo · 3:2','2:3':'Portrait photo · 2:3'};
    label.append(radio,menu.dataset.imageSetting==='aspect'?shapeLabels[value]||title:title);options.append(label);
  }
  options.addEventListener('change',event=>{
    select(event.target.value);
    composerImage[menu.dataset.imageSetting]=selected;
    saveComposerImage();
  });
  menu.addEventListener('keydown',event=>{
    if(event.key!=='Escape'||!menu.open)return;
    event.stopPropagation();menu.open=false;summary.focus();
  });
  document.addEventListener('pointerdown',event=>{if(!menu.contains(event.target))menu.open=false;});
  select(initial);
  return {select,close:()=>{menu.open=false;}};
}
const imageResolution=imageChoice($('#imageResolutionMenu'),$('#imageResolutionOptions'),resolutionOptions,
  imagePreferences.resolution,'Image resolution');
const imageAspect=imageChoice($('#imageAspectMenu'),$('#imageAspectOptions'),
  [['auto','Auto'],...['1:1','4:3','3:4','16:9','9:16','3:2','2:3'].map(ratio=>[ratio,ratio])],
  'auto','Image aspect ratio');
let composerImage={};
function composerImageKey(id=state.current){return 'v6-beta-image-composer:'+(id||'new');}
function saveComposerImage(){
  if(state.temporary)return;
  try{localStorage.setItem(composerImageKey(),JSON.stringify({...composerImage,mode:!!state.imageMode}));}catch{}
}
function restoreComposerImage(){
  composerImage={};
  if(!state.temporary){
    try{composerImage=JSON.parse(localStorage.getItem(composerImageKey()))||{};}catch{}
  }
  state.imageMode=composerImage.mode===true;
  composerImage.resolution=supportedImageResolution(composerImage.resolution);
  imageResolution.close();imageAspect.close();
  imageResolution.select(composerImage.resolution||imagePreferences.resolution);
  imageAspect.select(composerImage.aspect||'auto');
}
const imageOutput=$('#imageOutputFolder');
const imageSettingsStatus=$('#imageSettingsStatus');
function persistImageModels(){
  imagePreferences.models=readImageSettings().models;
  imagePreferences.hiddenBuiltinModels=[...hiddenBuiltinImageModels];
  localStorage.setItem(imageSettingsKey,JSON.stringify(imagePreferences));
  updateComposerImageModel();
}
$('#addImageModel').onclick=async()=>{
  const field=$('#newImageModel'),button=$('#addImageModel');
  if(!field.value.trim())return;
  button.disabled=true;
  try{
    const {source}=await json('/api/image-models/validate',{method:'POST',body:JSON.stringify({path:field.value.trim()})});
    hiddenBuiltinImageModels.delete(source);
    addImageModelOption(source);imageModel.value=source;field.value='';
    imageSteps.value=recommendedImageSteps();updateImageStepCount();updateImageStepsHint();persistImageModels();
    imageSettingsStatus.textContent='Model added. Save image settings to make it the default.';
  }catch(error){imageSettingsStatus.textContent=error.message;}
  finally{button.disabled=false;}
};
function saveImageModelFallback(model){
  const steps=recommendedImageSteps(model);
  imagePreferences={...imagePreferences,model,steps};
  imageModel.value=model;imageSteps.value=steps;
}
function removeImageModelOption(option){
  const source=option.value,selected=option.selected;
  if(builtinImageModels.has(source))hiddenBuiltinImageModels.add(source);
  option.remove();
  if(imagePreferences.model===source)saveImageModelFallback(imageModel.options[0]?.value||'');
  else if(selected){imageModel.value=imagePreferences.model;imageSteps.value=imagePreferences.steps;}
  persistImageModels();updateImageStepCount();updateImageStepsHint();
  imageSettingsStatus.textContent=option.textContent+' removed from the list.';
}
for(const [id,method] of [['browseImageGGUF','choose_gguf'],['browseImageModelFolder','choose_image_folder']]){
  const browse=$('#'+id),show=()=>{browse.hidden=!window.pywebview?.api?.[method];};
  window.addEventListener('pywebviewready',show);show();
  browse.onclick=async()=>{
    try{
      const path=await window.pywebview.api[method]();
      if(path){$('#newImageModel').value=path;$('#addImageModel').click();}
    }catch(error){imageSettingsStatus.textContent=error.message;}
  };
}
document.addEventListener('v6-settings-tab-changed',async event=>{
  if(event.detail!=='images')return;
  try{
    const {folder,default_folder}=await json('/api/image-output');
    imageOutput.value=folder===default_folder?'':folder;
    imageOutput.placeholder=default_folder;
  }catch(error){imageSettingsStatus.textContent=error.message;}
});
const browseImageOutput=$('#browseImageOutput');
function showImageFolderPicker(){browseImageOutput.hidden=!window.pywebview?.api?.choose_image_folder;}
window.addEventListener('pywebviewready',showImageFolderPicker);
showImageFolderPicker();
browseImageOutput.onclick=async()=>{
  try{
    const folder=await window.pywebview.api.choose_image_folder();
    if(folder)imageOutput.value=folder;
  }catch(error){imageSettingsStatus.textContent=error.message;}
};
$('#resetImageOutput').onclick=()=>{imageOutput.value='';imageOutput.focus();};
imageSettings.onsubmit=async event=>{
  event.preventDefault();
  const preferences=readImageSettings();
  const submit=imageSettings.querySelector('[type=submit]');
  submit.disabled=true;
  try{
    const {folder,default_folder}=await json('/api/image-output',{method:'PUT',body:JSON.stringify({folder:imageOutput.value})});
    imageOutput.value=folder===default_folder?'':folder;
    localStorage.setItem(imageSettingsKey,JSON.stringify(preferences));
    imagePreferences=preferences;
    updateComposerImageModel();
    if(!composerImage.resolution)imageResolution.select(preferences.resolution);
    imageSettingsStatus.textContent='Image settings saved.';
  }catch(error){imageSettingsStatus.textContent=error.message;}
  finally{submit.disabled=false;}
};

$('#imageGalleryButton').onclick=async()=>{
  const dialog=$('#imageGallery'),grid=$('#imageGalleryGrid'),status=$('#imageGalleryStatus'),search=$('#imageGallerySearch');
  search.value='';search.disabled=true;search.oninput=null;
  grid.replaceChildren();status.textContent='Loading images…';dialog.showModal();
  try{
    const images=await json('/api/generated-images');
    const cards=images.map(image=>{
      const card=$('#imageGalleryCard').content.cloneNode(true);
      const tile=card.querySelector('article');
      card.querySelector('.gallery-image').onclick=async()=>{
        try{await json('/api/generated-images/'+encodeURIComponent(image.id)+'/open',{method:'POST'});}
        catch(error){status.textContent=error.message;}
      };
      card.querySelector('img').src=image.url;
      const download=card.querySelector('.image-download');
      download.innerHTML=icon('arrowDown');
      setImageDownload(download,{url:image.url,name:'Generated image.png'});
      const chat=card.querySelector('.gallery-chat');
      chat.textContent=image.title;chat.title='Open chat · '+image.title;
      chat.onclick=async()=>{
        dialog.close();
        await openChat(image.chat_id);
        if(state.current===image.chat_id&&image.message_id){
          document.querySelector(`[data-id="${CSS.escape(image.message_id)}"]`)?.scrollIntoView({block:'center'});
        }
      };
      return {tile,title:image.title.toLocaleLowerCase()};
    });
    grid.replaceChildren(...cards.map(({tile})=>tile));
    status.textContent=images.length?'':'Images you create or edit in saved chats will appear here.';
    search.disabled=!images.length;
    search.oninput=()=>{
      const terms=search.value.toLocaleLowerCase().trim().split(/\s+/);
      let matches=0;
      for(const {tile,title} of cards){
        tile.hidden=!terms.every(term=>title.includes(term));
        if(!tile.hidden)matches++;
      }
      status.textContent=matches?'':'No images match that chat title.';
    };
  }catch(error){status.textContent=error.message;}
};
async function sendImagePrompt(inferredReference=null,pinned=false,edit=false,useReference=false){
  if(state.imageBusy||state.preparing||state.opening||state.uploading||state.live)return '';
  const prompt=$('#prompt').value.trim();
  if(!prompt)return '';
  if(prompt.length>1600){toast('Use up to 1,600 characters for the image prompt.');return '';}
  const attachments=pinned?[inferredReference]:[...state.attachments];
  if(attachments.some(item=>item.kind!=='image')){
    toast('Create image accepts image attachments. Remove other files first.');
    return '';
  }
  const paintedReference=composerImage.regionReference&&(composerImage.region||composerImage.mask)&&
    [inferredReference,...attachments].find(item=>item?.id===composerImage.regionReference);
  const reference=pinned||useReference?inferredReference.id:paintedReference?.id||null;
  const resolution=Number(composerImage.resolution||imagePreferences.resolution);
  const aspect_ratio=imagePromptRatio(prompt)||composerImage.aspect||'auto';
  const {steps,model,gpuMode}=imagePreferences;
  if(!model){toast('Add or restore an image model in Settings before creating an image.');openSettings('images');return '';}
  const seed=imagePreferences.seed;
  const guidance=builtinImageModels.has(model)?null:imagePreferences.guidance;
  const strength=builtinImageModels.has(model)?null:imagePreferences.strength;
  const encoder=model===builtinImageModel?imagePreferences.encoder:'stock';
  const encoder_path=encoder==='ponpoke-gguf'?imagePreferences.encoderPath:'';
  const navigation=state.navigation;
  const temporary=state.temporary;
  const explicitMode=state.imageMode;
  const imageAbort=temporary?new AbortController():null;
  if(imageAbort)state.temporaryImageAbort=imageAbort;
  state.imageBusy=true;state.imageChatId=state.current;updateControls();
  let previewTimer=null, statusTimer=null, pendingMessages=[], imageChatId=null, imageCreated=false;
  try{
    const chatId=await ensureChat();
    if(navigation!==state.navigation)return '';
    imageChatId=chatId;
    state.imageChatId=chatId;
    const previewId=crypto.randomUUID().replaceAll('-','');
    const now=Date.now()/1000;
    pendingMessages=[
      {id:crypto.randomUUID(),role:'user',text:prompt,attachments:[...attachments],status:'complete',created:now},
      {id:crypto.randomUUID(),role:'assistant',text:'',attachments:[],status:'streaming',created:now,
        imageGenerating:true,imagePhase:'loading',imagePercent:0,label:'Preparing image…'},
    ];
    state.messages.push(...pendingMessages);
    state.imageMessages=state.messages;
    state.attachments=state.attachments.filter(item=>!attachments.some(attachment=>attachment.id===item.id));
    if(state.imageMode||pinned){
      state.imageMode=false;
      delete composerImage.reference;
      saveComposerImage();
    }
    if($('#prompt').value.trim()===prompt){
      $('#prompt').value='';fitPrompt();
    }
    renderAttachments();renderMessages();scrollToBottom(true);
    const pendingImage=pendingMessages[1];
    const phases={loading:'Loading image model…',preparing:'Preparing image…',rendering:'Rendering image…',
      saving:'Finishing image…',complete:'Image ready'};
    let polling=false,lastStep=0;
    previewTimer=setInterval(async()=>{
      if(polling||state.current!==chatId)return;
      polling=true;
      try{
        const data=await json('/api/chats/'+chatId+'/image-preview/'+previewId);
        if(state.current!==chatId)return;
        if(data.phase)pendingImage.imagePhase=data.phase;
        pendingImage.imagePercent=data.steps>0?Math.min(100,Math.floor(data.step/data.steps*100)):0;
        pendingImage.label=phases[data.phase]||phases.preparing;
        if(data.downloaded_bytes>=0&&data.download_total>0){
          const gb=bytes=>(bytes/1e9).toFixed(1);
          pendingImage.loadingDetail=`Downloading Qwen files · ${gb(data.downloaded_bytes)} of ${gb(data.download_total)} GB`;
        }else pendingImage.loadingDetail='';
        if(data.step>lastStep&&data.image?.startsWith('data:image/jpeg;base64,')){
          lastStep=data.step;pendingImage.imagePreview=data.image;
        }
        const node=document.querySelector('[data-id="'+pendingImage.id+'"]');
        if(node)renderImageProgress(node,pendingImage);
      }catch{}finally{polling=false;}
    },350);
    const region=composerImage.regionReference===reference?composerImage.region:null;
    const mask=composerImage.regionReference===reference?composerImage.mask:null;
    const edge_blend=mask?composerImage.edgeBlend:undefined;
    statusTimer=setInterval(()=>{if(!state.imageChatModel)pollStatus();},800);
    const result=await json('/api/chats/'+chatId+'/create-image',{method:'POST',signal:imageAbort?.signal,body:JSON.stringify({prompt,reference,region,mask,edge_blend,preview_id:previewId,resolution,aspect_ratio,steps,model,encoder,encoder_path,seed,guidance,strength,share_gpu:gpuMode==='auto'?null:gpuMode==='shared',allow_qwen_download:imagePreferences.allowQwenDownload,context_reference:!reference,reference_required:!!edit,image_attachments:attachments.map(item=>item.id)})});
    imageCreated=true;
    if(!temporary&&!result.reference_used&&result.timing?.seconds>0){
      imageTimings[imageTimingKey(model,gpuMode,encoder)]=result.timing;
      try{localStorage.setItem(imageTimingsKey,JSON.stringify(imageTimings));}catch{}
      updateImageTimeEstimate();
    }
    const imageMessages=state.imageMessages;
    const index=imageMessages.indexOf(pendingMessages[0]);
    if(index>=0)imageMessages.splice(index,pendingMessages.length,...result.messages);
    if(state.current===chatId){
      if(!temporary)$('#chatTitle').textContent=result.title;
      renderMessages();scrollToBottom(true);
    }
    await loadChats();
  }catch(error){
    const index=state.imageMessages?.indexOf(pendingMessages[0])??-1;
    if(index>=0)state.imageMessages.splice(index,pendingMessages.length);
    if(state.current===imageChatId&&pendingMessages.length){
      if(!imageAbort?.signal.aborted&&!imageCreated&&!$('#prompt').value){
        $('#prompt').value=prompt;fitPrompt();
        if(!pinned)state.attachments=[...attachments,...state.attachments.filter(item=>!attachments.some(attachment=>attachment.id===item.id))].slice(0,8);
        if(pinned)composerImage.reference=reference;
        if(pinned||explicitMode){state.imageMode=true;saveComposerImage();}
        renderAttachments();
      }
      renderMessages();
    }
    if(!imageAbort?.signal.aborted&&error.message!=='Image generation stopped.')toast(error.message);
  }finally{
    clearInterval(previewTimer);clearInterval(statusTimer);
    if(imageChatId&&!imageCreated&&!temporary&&state.current!==imageChatId)discardEmptyChat(imageChatId);
    if(state.temporaryImageAbort===imageAbort)state.temporaryImageAbort=null;
    if(imageChatId)delete serverChatActivity[imageChatId];
    state.imageBusy=false;state.imageChatId=null;state.imageMessages=null;updateControls();pollStatus();
  }
  return '';
}
$('#liveButton').onclick=toggleLive;$('#suggestLive').onclick=toggleLive;$('#endLive').onclick=stopLive;$('#dictateButton').onclick=()=>{if(state.recorder?.state==='recording'){state.recorder.stop();}else capture(false);};
$('#speechSwitch').onclick=toggleSpeech;$('#connection').onclick=connect;$('#startEngine').onclick=connect;$('#settingsButton').onclick=openSettings;$('#allModelsButton').onclick=()=>{$('#composerModelMenu').open=false;openSettings('models');};
document.querySelectorAll('.close-dialog').forEach(button=>button.onclick=()=>button.closest('dialog').close());document.querySelectorAll('dialog').forEach(dialog=>dialog.addEventListener('click',event=>{if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();}}));
document.querySelectorAll('[data-prompt]').forEach(button=>button.onclick=()=>{$('#prompt').value=button.dataset.prompt;fitPrompt();$('#prompt').focus();});
const sidebarDivider=$('#sidebarResize'),sidebarApp=document.querySelector('.app');
const sidebarMinWidth=215;
const glassSidebar=document.documentElement.dataset.v6Skin==='glass';
const sidebarMaxPercent=parseFloat(getComputedStyle(sidebarApp).getPropertyValue('--sidebar-max-width'))||50;
const sidebarLimit=()=>sidebarApp.clientWidth*sidebarMaxPercent/100;
sidebarDivider.setAttribute('aria-valuemax',String(sidebarMaxPercent));
let sidebarWidth=glassSidebar?0:Number(localStorage.getItem('v6-beta-sidebar-width'))||0;
let sidebarPointer=null;
if(sidebarWidth>0){
  sidebarWidth=Math.max(sidebarMinWidth,sidebarWidth);
  sidebarApp.style.setProperty('--sidebar-user-width',sidebarWidth+'px');
}
function resizeSidebar(width){
  const limit=sidebarLimit();
  const collapsed=width<Math.min(sidebarMinWidth,limit);
  if(!collapsed){
    sidebarWidth=Math.min(width,limit);
    sidebarApp.style.setProperty('--sidebar-user-width',sidebarWidth+'px');
  }
  document.body.classList.toggle('sidebar-collapsed',collapsed);
  sidebarState();
}
function saveSidebarSize(){
  localStorage.setItem('v6-beta-sidebar',document.body.classList.contains('sidebar-collapsed'));
  if(!glassSidebar&&sidebarWidth)localStorage.setItem('v6-beta-sidebar-width',String(sidebarWidth));
}
function setDesktopSidebarCollapsed(collapsed){
  if(glassSidebar&&!collapsed&&document.body.classList.contains('sidebar-collapsed')){
    sidebarWidth=0;
    sidebarApp.style.removeProperty('--sidebar-user-width');
  }
  document.body.classList.toggle('sidebar-collapsed',collapsed);
  saveSidebarSize();
}
sidebarDivider.onpointerdown=event=>{
  if(event.button!==0)return;
  sidebarPointer=event.pointerId;
  sidebarDivider.setPointerCapture(sidebarPointer);
  document.body.classList.add('sidebar-resizing');
};
sidebarDivider.onpointermove=event=>{
  if(event.pointerId!==sidebarPointer)return;
  const bounds=sidebarApp.getBoundingClientRect();
  resizeSidebar((event.clientX-bounds.left)*sidebarApp.clientWidth/bounds.width);
};
sidebarDivider.onlostpointercapture=()=>{
  sidebarPointer=null;
  document.body.classList.remove('sidebar-resizing');
  saveSidebarSize();
};
sidebarDivider.onkeydown=event=>{
  if(event.key==='Enter'){event.preventDefault();$('#toggleSidebar').click();return;}
  const width=document.body.classList.contains('sidebar-collapsed')?0:$('#sidebar').offsetWidth;
  const target={Home:0,End:sidebarLimit(),ArrowLeft:width-24,
    ArrowRight:Math.max(sidebarMinWidth,width+24)}[event.key];
  if(target===undefined)return;
  event.preventDefault();resizeSidebar(target);saveSidebarSize();
};
$('#toggleSidebar').onclick=()=>{if(innerWidth<=780)document.body.classList.toggle('sidebar-open');else setDesktopSidebarCollapsed(!document.body.classList.contains('sidebar-collapsed'));sidebarState();};$('#closeSidebar').onclick=closeSidebar;$('#sidebarShade').onclick=closeSidebar;
$('#conversation').addEventListener('scroll',()=>{updateScrollState();saveChatPosition();},{passive:true});$('#jumpLatest').onclick=()=>scrollToBottom(true);
const chatLayoutObserver=new ResizeObserver(()=>scrollToBottom());
chatLayoutObserver.observe($('#conversation'),{box:'border-box'});
window.addEventListener('pagehide',saveChatPosition);
window.addEventListener('resize',()=>{if(innerWidth>780)document.body.classList.remove('sidebar-open');sidebarState();});
document.body.classList.toggle('sidebar-collapsed',localStorage.getItem('v6-beta-sidebar')==='true');sidebarState();

const thinkingMenu=$('#thinkingMode');
thinkingMenu.addEventListener('change',event=>{
  $('#thinkingChoice').textContent=event.target.dataset.label;
  updateComposerModel();
});
$('#cancelPromptEdit').onclick=()=>{clearPromptEdit();$('#prompt').focus();};
thinkingMenu.querySelectorAll('label').forEach(label=>label.addEventListener('click',()=>{
  setTimeout(()=>{thinkingMenu.open=false;thinkingMenu.querySelector('summary').focus();},0);
}));
thinkingMenu.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&thinkingMenu.open){
    event.stopPropagation();
    thinkingMenu.open=false;
    thinkingMenu.querySelector('summary').focus();
  }
});
document.addEventListener('pointerdown',event=>{if(!thinkingMenu.contains(event.target))thinkingMenu.open=false;});

function search(){const wrap=$('#searchWrap');wrap.hidden=!wrap.hidden;if(!wrap.hidden){if(innerWidth<=780)document.body.classList.add('sidebar-open');else setDesktopSidebarCollapsed(false);sidebarState();$('#chatSearch').focus();}else{$('#chatSearch').value='';renderChats();}}$('#searchToggle').onclick=search;$('#chatSearch').oninput=renderChats;
document.addEventListener('keydown',event=>{
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();search();}
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='n'){event.preventDefault();newChat();}
  if(event.key!=='Escape'||event.defaultPrevented||event.target.closest?.('.v6-dropdown, .v6-dropdown-trigger[aria-expanded="true"]')||document.querySelector('dialog[open]'))return;
  if(state.live)stopLive();
  if(!$('#searchWrap').hidden){$('#searchWrap').hidden=true;$('#chatSearch').value='';renderChats();}
  if(document.body.classList.contains('sidebar-open'))closeSidebar();
  $('#prompt').focus();
});
let dragDepth=0;document.addEventListener('dragenter',event=>{if(event.dataTransfer.types.includes('Files')){event.preventDefault();dragDepth++;$('#dropOverlay').hidden=false;}});document.addEventListener('dragleave',()=>{if(--dragDepth<=0){dragDepth=0;$('#dropOverlay').hidden=true;}});document.addEventListener('dragover',event=>{if(event.dataTransfer.types.includes('Files'))event.preventDefault();});document.addEventListener('drop',event=>{event.preventDefault();dragDepth=0;$('#dropOverlay').hidden=true;uploadFiles(event.dataTransfer.files).catch(error=>toast(error.message));});$('#prompt').addEventListener('paste',event=>{const images=Array.from(event.clipboardData.items).filter(i=>i.kind==='file').map(i=>i.getAsFile());if(images.length){event.preventDefault();uploadFiles(images).catch(error=>toast(error.message));}});
window.addEventListener('beforeunload',()=>{saveDraft();stopLive();leaveTemporaryChat();leaveStagingChat();state.abort?.abort();});
(async()=>{state.opening='startup';updateControls();try{await loadChats();const saved=localStorage.getItem('v6-beta-chat');if(saved&&state.chats.some(c=>c.id===saved))await openChat(saved);else renderMessages();}catch(error){toast(error.message);}state.opening=null;state.ready=true;restoreComposerImage();restoreDraft();pollStatus();setInterval(pollStatus,7000);$('#prompt').focus();})();
