'use strict';
(()=>{
  const el=id=>document.getElementById(id);let sessions=[],selected=null,busy=false,polling=false;
  const text=(id,value)=>{value=String(value??'');if(el(id).textContent!==value)el(id).textContent=value;};
  const trackKey=session=>session?JSON.stringify([session.app_id,session.id,session.title,session.artist,session.album]):'';
  const glassPlayer=document.documentElement.dataset.v6Skin==='glass';
  const player=el('nowPlaying');
  let compactCover,compactProgress;

  if(glassPlayer){
    const summary=player.querySelector(':scope > summary');
    const makeCover=()=>{
      const tile=document.createElement('span');
      tile.className='np-cover-tile';
      tile.setAttribute('aria-hidden','true');
      tile.innerHTML=icon('wave');
      return tile;
    };
    const compactTile=makeCover();
    compactCover=document.createElement('img');
    compactCover.alt='';
    compactCover.hidden=true;
    compactTile.append(compactCover);
    const metadata=document.createElement('span');
    metadata.className='np-compact-meta';
    const status=document.createElement('span');
    status.className='np-compact-status';
    status.append(summary.querySelector('.np-indicator'),el('npLabel'));
    metadata.append(el('npCompactTitle'),status);
    summary.prepend(compactTile,metadata);
    const chevron=summary.querySelector('.np-chevron');
    chevron.innerHTML=icon('chevron');
    chevron.setAttribute('aria-hidden','true');
    compactProgress=document.createElement('progress');
    compactProgress.className='np-compact-progress';
    compactProgress.setAttribute('aria-hidden','true');
    compactProgress.hidden=true;
    summary.append(compactProgress);

    const artworkTile=makeCover();
    artworkTile.removeAttribute('aria-hidden');
    const preview=el('npPreview');
    preview.before(artworkTile);
    artworkTile.append(preview);
    // Keep track controls first when a transcode is running alongside playback.
    player.querySelector('.np-expanded').append(el('npEncoding'));

    const playback={
      npPrevious:'<path d="M6 5v14m13-13L9 12l10 6Z"/>',
      npToggle:'<path data-np-play d="m9 5 11 7-11 7Z"/><path data-np-pause d="M9 6v12m6-12v12"/>',
      npNext:'<path d="M18 5v14M5 6l10 6-10 6Z"/>',
    };
    for(const [id,path] of Object.entries(playback)){
      el(id).innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true">${path}</svg>`;
    }
  }
  let artworkRequest=null,shownArtwork=null;
  function drawArtwork(){
    const preview=el('npPreview'),image=el('npArtwork'),music=selected?.kind==='music';
    const artwork=selected?.artwork;
    const valid=typeof artwork==='string'&&/^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(artwork);
    const key=trackKey(selected);
    preview.classList.toggle('is-music',music);
    image.alt=(music?'Cover art for ':'Media thumbnail for ')+(selected?.title||'current media');
    text('npPreviewCaption',music?'Album artwork':'Media thumbnail');
    if(artworkRequest?.key!==key)artworkRequest=null;
    if(shownArtwork?.key!==key){
      shownArtwork=null;preview.hidden=true;image.removeAttribute('src');
      if(compactCover){compactCover.hidden=true;compactCover.removeAttribute('src');}
    }
    if(!valid)return;
    if(shownArtwork?.uri===artwork){artworkRequest=null;return;}
    if(artworkRequest?.uri===artwork&&(!artworkRequest.retryAt||Date.now()<artworkRequest.retryAt))return;
    const request={key,uri:artwork};artworkRequest=request;
    const pending=new Image();pending.src=artwork;
    pending.decode().then(()=>{
      if(artworkRequest!==request)return;
      shownArtwork=request;artworkRequest=null;
      image.src=artwork;preview.hidden=false;
      if(compactCover){compactCover.src=artwork;compactCover.hidden=false;}
    }).catch(()=>{request.retryAt=Date.now()+2500;});
  }
  let sourceSignature='';
  let timeline=null;
  const timelinePosition=()=>timeline?Math.max(0,Math.min(timeline.duration||Infinity,timeline.position+(timeline.playing?(Date.now()-timeline.at)/1000*timeline.rate:0))):0;
  function syncTimeline(){
    const key=trackKey(selected),sample=selected?._observed||0;
    const moving=!!selected?.playing&&selected?.position_observed!==false;
    if(timeline?.key===key&&timeline.sample===sample&&timeline.playing===moving)return false;
    const rate=selected?.playback_rate||1;
    const target=(selected?.position||0)+(moving&&sample?(Date.now()-sample)/1000*rate:0),current=timelinePosition();
    const tolerance=selected?.kind==='music'&&el('nowPlaying').open?0.25:2;
    const correction=Math.abs(target-current);
    const position=timeline?.key===key&&timeline.playing===moving&&correction<tolerance?current:target;
    const jumped=timeline?.key!==key||correction>1;
    timeline={key,sample,position,at:Date.now(),playing:moving,duration:selected?.duration||0,rate};
    return jumped;
  }
  function drawTimeline(lyricScroll='auto'){
    if(scrubbing||busy)return;
    const position=timelinePosition();text('npPosition',selected?.position_observed===false?'—':format(position));text('npDuration',format(timeline?.duration));
    el('npReadProgress').max=timeline?.duration||1;el('npReadProgress').value=position;
    const range=el('npSeek'),duration=timeline?.duration||0;
    if(Number(range.max)!==duration)range.max=duration;
    if(Math.abs(Number(range.value)-position)>.005)range.value=position;
    if(compactProgress){
      const progress=duration ? Math.min(1,position/duration) : 0;
      const percent=`${(progress*100).toFixed(1)}%`;
      if(range.style.getPropertyValue('--np-position')!==percent)range.style.setProperty('--np-position',percent);
      compactProgress.hidden=!selected||!duration||selected.position_observed===false;
      if(Math.abs(compactProgress.value-progress)>.001)compactProgress.value=progress;
    }
    drawLyrics(position,lyricScroll);
  }
  const lyricsPanel=el('npLyrics'),lyricsList=el('npLyricsLines');
  const lyricsCache=new Map();
  let shownLyrics=null,activeLyric=-1,lyricsSeekable=false;
  function centerLyric(behavior='instant'){
    if(!lyricsList.clientHeight)return;
    const line=lyricsList.children[activeLyric];
    const top=line?line.offsetTop-(lyricsList.clientHeight-line.offsetHeight)/2:0;
    lyricsList.scrollTo({top,behavior});
  }
  const lyricKey=session=>JSON.stringify([trackKey(session),session?.id,session?.album]);
  const canSeekLyrics=()=>!el('npSeek').hidden&&!!selected?.controls?.seek&&Number(selected.duration)>0;
  function showLyrics(lines){
    const seekable=canSeekLyrics(),key=lyricKey(selected);
    if(shownLyrics===lines){
      if(lyricsSeekable!==seekable){
        for(const row of lyricsList.children)row.disabled=!seekable;
        lyricsSeekable=seekable;
      }
      return;
    }
    shownLyrics=lines;activeLyric=-1;lyricsSeekable=seekable;
    lyricsPanel.hidden=!lines?.length;
    lyricsList.replaceChildren(...(lines||[]).map(line=>{
      const row=document.createElement('button');
      const timestamp=line.start/1000;
      row.type='button';row.className='np-lyric-line';row.textContent=line.text||'♪';
      row.disabled=!seekable;row.title=format(timestamp);
      row.onclick=()=>{
        if(canSeekLyrics()&&lyricKey(selected)===key)control('seek',Math.min(timestamp,selected.duration));
      };
      return row;
    }));
    drawLyrics(timelinePosition(),'instant');
  }
  function drawLyrics(position,behavior='auto'){
    if(lyricsPanel.hidden||!shownLyrics?.length)return;
    const time=position*1000;
    let low=0,high=shownLyrics.length;
    while(low<high){
      const middle=(low+high)>>>1;
      if(shownLyrics[middle].start<=time)low=middle+1;
      else high=middle;
    }
    const index=low-1;
    if(index===activeLyric){
      if(behavior==='instant')centerLyric();
      return;
    }
    lyricsList.children[activeLyric]?.removeAttribute('aria-current');
    activeLyric=index;
    const line=lyricsList.children[index];
    line?.setAttribute('aria-current','true');
    centerLyric(behavior);
  }
  function lyricsFit(){
    const settings=document.documentElement?.dataset;
    if(settings?.mediaPlayer==='false'||settings?.mediaLyrics==='false')return false;
    const sidebar=el('sidebar');
    const sidebarLimit=sidebar.parentElement.clientWidth*Number(el('sidebarResize').getAttribute('aria-valuemax'))/100;
    const wideEnough=glassPlayer
      ? player.clientWidth>=340&&el('toggleSidebar').getAttribute('aria-expanded')==='true'&&
        sidebar.offsetWidth>=sidebarLimit*.75&&
        !matchMedia('(max-width: 780px)').matches
      : player.clientWidth>=420;
    return player.open&&wideEnough&&selected?.kind==='music'&&selected.position_observed!==false&&
      Number(selected.duration)>0&&!!selected.title&&!!selected.artist;
  }
  async function checkLyrics(){
    if(!lyricsFit()){showLyrics(null);return;}
    const key=lyricKey(selected),cached=lyricsCache.get(key);
    if(cached&&cached.until>Date.now()){showLyrics(cached.lines);return;}
    showLyrics(null);
    if(cached?.pending)return;
    const entry={pending:true,misses:cached?.misses||0};lyricsCache.set(key,entry);
    const query=new URLSearchParams({session_id:selected.id,expected_title:selected.title,expected_artist:selected.artist});
    try{
      const result=await json('/api/now-playing/lyrics?'+query,{cache:'no-store'});
      entry.lines=Array.isArray(result.lines)?result.lines:[];
    }catch{entry.lines=[];}
    finally{
      entry.pending=false;
      entry.misses=entry.lines.length?0:entry.misses+1;
      // Supersonic may populate the cache just after V6 first checks the track.
      entry.until=Date.now()+(entry.lines.length?600000:entry.misses===1?3000:30000);
      if(lyricsCache.size>32){
        for(const [oldKey,old] of lyricsCache){if(!old.pending&&oldKey!==key){lyricsCache.delete(oldKey);break;}}
      }
      if(lyricsFit()&&lyricKey(selected)===key)showLyrics(entry.lines);
    }
  }
  let actionNotice='',mirrorBusy=false,mirrorRunning=false,mirrorPolling=false,handoffBusy=false;let encodingJob=null,encodingPolling=false;
  async function pollMirror(){
    if(mirrorPolling||mirrorBusy)return;mirrorPolling=true;
    try{const result=await json('/api/media/phone-mirror');mirrorRunning=!!result.running;draw();}catch{}finally{mirrorPolling=false;}
  }
  let preferred=localStorage.getItem('v6-now-playing-source')||'';
  const format=value=>{const n=Math.max(0,Math.floor(Number(value)||0));return `${Math.floor(n/60)}:${String(n%60).padStart(2,'0')}`;};
  function musicReceipts(){
    if(!sessions.some(session=>session.source==='Supersonic'&&session.playing))return;
    for(const receipt of document.querySelectorAll('.media-receipt[data-playback-request]'))receipt.querySelector('summary').textContent='Now playing music';
  }
  const videos=new Map(),videoRequests=new Set();let startingDownload=false,checkingDownload=false;
  let phone=null,phonePolling=false,phoneChecked=0,phoneObserved=0,nasKey='',nasChecked=0,nasBusy=false,scrubbing=false,scrubSession=null;
  async function pollPhone(){
    if(phonePolling)return;phonePolling=true;
    try{phone=await json('/api/media/phone');phoneObserved=Date.now();}
    catch{phone=null;}
    finally{phoneChecked=Date.now();phonePolling=false;}
    draw();
  }
  async function checkNas(){
    const key=trackKey(selected),sessionId=selected?.id;
    const fromLibrary=selected?.source==='Supersonic'||selected?.app_id==='phone:symfonium';
    const unknownBrowser=['Chrome','Edge','Firefox'].includes(selected?.source);
    el('npLibrary').hidden=selected?.kind!=='music'||fromLibrary||unknownBrowser||selected?.provider==='youtube_video';
    if(el('npLibrary').hidden||!el('nowPlaying').open||nasBusy||(preferred==='phone:symfonium'&&!phoneChecked))return;
    if(nasKey===key&&Date.now()-nasChecked<15000)return;
    const changed=nasKey!==key;nasBusy=true;nasKey=key;nasChecked=Date.now();
    if(changed){text('npLibrary','…');el('npLibrary').title='Checking NAS library…';el('npLibrary').classList.remove('is-found');}
    try{const result=await json('/api/media/library?session_id='+encodeURIComponent(sessionId));
      if(trackKey(selected)===key){text('npLibrary',result.state==='found'?'✓':result.state==='checking'?'…':'?');el('npLibrary').title=result.label;el('npLibrary').setAttribute('aria-label',result.label);el('npLibrary').classList.toggle('is-found',result.state==='found');}
    }catch{if(trackKey(selected)===key){text('npLibrary','?');el('npLibrary').title='NAS status unavailable';el('npLibrary').classList.remove('is-found');}}finally{nasBusy=false;}
  }
  const downloading=job=>job&&['queued','downloading','processing','stopping'].includes(job.state);
  function drawDownload(){
    const settings=document.documentElement?.dataset;
    const browser=settings?.mediaPlayer!=='false'&&settings?.youtubeDownloads!=='false'&&selected&&['Chrome','Edge','Firefox','Spotify'].includes(selected.source);
    el('npDownloadRow').hidden=!browser;
    const entry=videos.get(selected?.id),result=entry?.result,job=entry?.job;
    const initialLookup=browser&&(!entry||entry.source!==selected?.source||result?.pending);
    el('npDownload').disabled=startingDownload||job?.state==='stopping'||(!downloading(job)&&(initialLookup||!result?.available||job?.state==='completed'));
    const resolving=!!browser&&(initialLookup||startingDownload);
    el('npDownload').classList.toggle('np-resolving',resolving);el('npDownload').setAttribute('aria-busy',String(resolving));
    text('npDownload',resolving?'':job?.state==='completed'?'✓':downloading(job)?'■':'↓');
    const audio=result?.video?.kind==='audio'||selected?.source==='Spotify';
    el('npDownload').setAttribute('aria-label',resolving?'Finding media download source':audio?'Download MP3 match':'Download current video');
    el('npDownload').title=result?.available?(audio?'Download matching YouTube audio as MP3, using Spotify metadata':'Save this video to your download folder'):result?.reason||'Finding the current media source…';
    if(downloading(job)) {
      const label=job.state==='stopping'?'Stopping download':'Stop download';
      el('npDownload').setAttribute('aria-label',label);el('npDownload').title=label;
    }
    const status=el('npDownloadStatus');status.title=job?.path||'';
    status.hidden=!browser;
    text('npDownloadStatus',startingDownload?'Verifying the address…':initialLookup?(result?.reason||(audio?'Finding a YouTube audio match…':'Verifying the YouTube address…')):job?.state==='completed'?'Saved to download folder':job?.state==='processing'?'Processing and verifying…':
      job?.state==='stopping'?'Stopping…':job?.state==='cancelled'?'Download stopped':
      downloading(job)?(job.percent==null?'Downloading…':job.percent+'%'):job?.error||(audio&&result?.available?'YouTube audio match · '+result.video.source_title:result?.reason||''));
    const interval=result?.pending?2000:selected?.source==='Spotify'?60000:10000;
    if(browser&&el('nowPlaying').open&&!videoRequests.has(selected.id)&&(!entry||entry.source!==selected.source||Date.now()-entry.checked>interval))checkVideo(selected.id);
  }
  async function checkVideo(id){
    const source=selected?.source;
    videoRequests.add(id);
    if(selected?.id===id)drawDownload();
    try{
      const result=await json('/api/now-playing/video?session_id='+encodeURIComponent(id));
      if(videos.size>30)videos.clear();
      videos.set(id,{result,job:result.job,source,checked:Date.now()});
    }catch(error){videos.set(id,{result:{available:false,pending:source!=='Spotify',reason:error.message},source,checked:Date.now()});}
    finally{videoRequests.delete(id);if(selected?.id===id)drawDownload();}
  }
  async function downloadVideo(){
    const settings=document.documentElement?.dataset;
    if(!selected||startingDownload||settings?.mediaPlayer==='false'||settings?.youtubeDownloads==='false')return;const id=selected.id,entry=videos.get(id);
    if(downloading(entry?.job)){
      if(entry.job.state==='stopping')return;
      const before=entry.job,pending={...before,state:'stopping'};entry.job=pending;drawDownload();
      try{entry.job=await json('/api/now-playing/download/'+encodeURIComponent(before.id)+'/cancel',{method:'POST'});}
      catch(error){if(entry.job===pending)entry.job=before;toast(error.message);}
      drawDownload();return;
    }
    if(!entry?.result?.available||!entry.result.video?.video_id)return;startingDownload=true;drawDownload();
    try{entry.job=await json('/api/now-playing/download',{method:'POST',body:JSON.stringify({session_id:id,expected_video_id:entry.result.video.video_id})});}
    catch(error){
      entry.job={state:'failed',error:error.message};
      if(error.message.includes('YouTube address changed')){
        entry.result={available:false,pending:true,reason:error.message};
      }
      entry.checked=0;
    }
    finally{startingDownload=false;drawDownload();}
  }
  async function pollDownload(){
    const entries=[...videos.values()].filter(entry=>downloading(entry.job));
    if(checkingDownload||!entries.length)return;checkingDownload=true;
    try{
      await Promise.allSettled(entries.map(async entry=>{
        entry.job=await json('/api/now-playing/download/'+entry.job.id);
        if(!downloading(entry.job))document.dispatchEvent(new Event('v6-download-updated'));
      }));
      drawDownload();
    }finally{checkingDownload=false;}
  }
  function draw(){
    const mobile={id:'phone:symfonium',app_id:'phone:symfonium',source:'Phone · Symfonium',kind:'music',playing:!!phone?.playing,title:phone?.title||'Symfonium on your phone',artist:phone?.artist||'',artwork:phone?.artwork,duration:phone?.duration||0,position:phone?.position||0,position_observed:phone?.position_observed,playback_rate:phone?.playback_rate||1,_observed:phoneObserved,controls:{play:phone?.connected,pause:phone?.connected,next:phone?.connected&&phone?.active,previous:phone?.connected&&phone?.active,seek:phone?.connected&&phone?.seekable}};
    const available=[...sessions,...(phone?.active?[mobile]:[])];
    const preferredSession=available.find(session=>session.app_id===preferred);
    selected=preferredSession||available.find(s=>s.playing)||available[0]||null;
    el('nowPlaying').dataset.mediaSource=selected?.app_id||'';el('nowPlaying').dataset.mediaSession=selected?.id||'';
    el('nowPlaying').dataset.mediaTitle=selected?.title||'';
    el('nowPlaying').dataset.mediaLabel=selected?.source||'';
    document.dispatchEvent(new Event('v6-player-target'));
    text('npLabel',selected?.app_id==='phone:symfonium'&&!phone?.connected?(phone?.metadata_only?'Music reported by NAS':'Phone unavailable'):selected?(selected.playing?(selected.kind==='music'?'Playing music':selected.kind==='video'?'Playing video':'Playing media'):'Paused'):'Nothing playing');
    text('npCompactTitle',selected?.title||'');text('npTitle',selected?.title||'No active media session');
    text('npArtist',selected?[selected.artist,selected.source].filter(Boolean).join(' · '):'Open music or a video in your usual player.');
    el('nowPlaying').classList.toggle('is-playing',!!selected?.playing);
    if(glassPlayer)player.classList.toggle('has-session',!!selected);
    drawArtwork();
    const sources=new Map();
    for(const session of available){
      if(session.app_id&&!sources.has(session.app_id))sources.set(session.app_id,session.source);
    }
    const signature=JSON.stringify([...sources]);
    const select=el('npSource');
    el('npSourceRow').hidden=sources.size<2;
    if(signature!==sourceSignature){
      sourceSignature=signature;
      select.replaceChildren(new Option('Automatic',''));
      for(const [id,label] of sources)select.add(new Option(label,id));
    }
    const selectedSource=preferredSession?preferred:'';
    if(select.value!==selectedSource)select.value=selectedSource;
    if(!glassPlayer)text('npToggle',selected?.playing?'Ⅱ':'▶');
    el('npToggle').setAttribute('aria-label',selected?.playing?'Pause':'Play');
    el('npToggle').disabled=busy||!selected||!(selected.controls?.[selected.playing?'pause':'play']);
    el('npNext').disabled=busy||!selected?.controls?.next;el('npPrevious').disabled=busy||!selected?.controls?.previous;
    const settings=document.documentElement?.dataset;
    const showPhoneControls=settings?.phoneControls!=='false';
    const readOnlyPhone=selected?.app_id==='phone:symfonium'&&(!phone?.connected||!showPhoneControls);
    el('npControls').hidden=readOnlyPhone;el('npSeek').hidden=readOnlyPhone;el('npReadProgress').hidden=!readOnlyPhone;
    el('npPlayOnPc').hidden=!showPhoneControls||settings?.phoneHandoff==='false'||selected?.app_id!=='phone:symfonium'||!phone?.active;
    el('npPlayOnPc').disabled=busy;
    text('npPlayOnPcLabel',handoffBusy?'Starting on PC…':'Play on this PC');
    el('npPlayOnPc').setAttribute('aria-label',handoffBusy?'Starting on PC…':'Play on this PC');
    el('npPlayOnPc').classList.toggle('is-pending',handoffBusy);
    el('npMirror').hidden=!showPhoneControls||((settings?.phoneMirror==='false'||!phone?.usb_connected)&&!mirrorRunning);
    el('npDeviceActions').hidden=el('npPlayOnPc').hidden&&el('npMirror').hidden;
    el('npMirror').disabled=mirrorBusy;
    const mirrorLabel=mirrorBusy?(mirrorRunning?'Stopping mirror…':'Opening mirror…'):mirrorRunning?'Stop mirroring':'Mirror phone';
    text('npMirrorLabel',mirrorLabel);el('npMirror').setAttribute('aria-label',mirrorLabel);
    el('npMirror').setAttribute('aria-pressed',String(mirrorRunning));el('npMirror').title=mirrorLabel;
    el('npMirror').classList.toggle('is-active',mirrorRunning);el('npMirror').classList.toggle('is-pending',mirrorBusy);
    const jumped=syncTimeline();
    drawTimeline(jumped?'instant':'auto');
    checkLyrics();
    el('npSeek').disabled=busy||!selected?.controls?.seek||!selected?.duration;
    drawDownload();
    checkNas();
    if(selected?.app_id==='phone:symfonium'){
      text('npNotice',actionNotice||(phone?.metadata_only?'Can only control when wired.':phone?.error||phone?.note||(!phone?.connected?'Connect your phone to use controls.':'')));
    }
    drawEncoding();
    musicReceipts();
  }
  async function poll(){if(polling)return;polling=true;try{const data=await json('/api/now-playing');sessions=(data.sessions||[]).map(s=>({...s,_observed:Date.now()}));draw();if(selected?.app_id!=='phone:symfonium')text('npNotice',data.error?'Windows media information is unavailable right now.':actionNotice);}catch{text('npNotice','Reconnecting to media status…');}finally{polling=false;}}
  async function control(action,position=0,target=null){if(!selected||busy)return;busy=true;const session=target||selected;draw();
    try{const mobile=session.app_id==='phone:symfonium';const data=await json(mobile?'/api/media/phone':'/api/now-playing/control',{method:'POST',body:JSON.stringify({action,session_id:session.id,position,...(mobile&&action==='seek'?{expected_title:session.title,expected_artist:session.artist}:{})})});
      const verified=data.verified||data.status==='success';
      if(action==='seek'&&verified&&timeline?.key===trackKey(session)){
        timeline.position=data.state?.position??position;timeline.at=Date.now();drawLyrics(timeline.position,'instant');
      }
      actionNotice=verified?'':data.error||data.note||'The change was not verified.';if(mobile)await pollPhone();el('npNotice').textContent=actionNotice;}
    catch(error){actionNotice=error.message;el('npNotice').textContent=actionNotice;}finally{busy=false;await poll();draw();}
  }
  el('npSource').onchange=event=>{actionNotice='';preferred=event.target.value;localStorage.setItem('v6-now-playing-source',preferred);draw();};
  document.addEventListener('v6-media-appearance',draw);
  el('npMirror').onclick=async()=>{
    if(el('npMirror').hidden||mirrorBusy||(!phone?.usb_connected&&!mirrorRunning))return;mirrorBusy=true;draw();
    try{const result=await json('/api/media/phone-mirror',{method:'POST',body:JSON.stringify({action:mirrorRunning?'stop':'start'})});if(result.verified){mirrorRunning=!!result.running;actionNotice=mirrorRunning?'Phone mirror opened.':'Phone mirror closed.';}else actionNotice=result.error||result.note||'Mirror change was not verified.';}
    catch(error){actionNotice=error.message;}
    finally{mirrorBusy=false;draw();text('npNotice',actionNotice);}
  };
  el('npPlayOnPc').onclick=async()=>{
    if(el('npPlayOnPc').hidden||busy||selected?.app_id!=='phone:symfonium'||!phone?.active)return;
    const song={expected_title:selected.title,expected_artist:selected.artist};busy=true;handoffBusy=true;actionNotice='Starting this song on your PC…';draw();
    try{
      const result=await json('/api/media/play-on-pc',{method:'POST',body:JSON.stringify(song)});
      actionNotice=result.error||result.note||'PC playback was not verified.';
      if((result.verified||result.playback_verified)&&result.app_id){
        preferred=result.app_id;localStorage.setItem('v6-now-playing-source',preferred);sourceSignature='';
      }
    }catch(error){actionNotice=error.message;}
    finally{busy=false;handoffBusy=false;await poll();draw();text('npNotice',actionNotice);}
  };
  el('npToggle').onclick=()=>control(selected?.playing?'pause':'play');el('npNext').onclick=()=>control('next');el('npPrevious').onclick=()=>control('previous');
  el('npSeek').onpointerdown=()=>{scrubbing=true;scrubSession=selected?{...selected}:null;};
  el('npSeek').oninput=event=>{
    const range=event.target;
    el('npPosition').textContent=format(range.value);
    if(glassPlayer)range.style.setProperty('--np-position',`${100*(Number(range.value)/Number(range.max)||0)}%`);
    drawLyrics(Number(range.value),'instant');
  };
  el('npSeek').onpointerup=()=>{scrubbing=false;};el('npSeek').onpointercancel=()=>{scrubbing=false;scrubSession=null;draw();};
  el('npSeek').onchange=event=>{scrubbing=false;const target=scrubSession;scrubSession=null;control('seek',Number(event.target.value),target);};
  el('npSeek').step='0.01';
  el('npSeek').onkeydown=event=>{if(['ArrowLeft','ArrowRight'].includes(event.key)&&!el('npSeek').disabled){event.preventDefault();control('seek',Math.max(0,Math.min(selected.duration,timelinePosition()+(event.key==='ArrowRight'?5:-5))));}};
  el('npDownload').onclick=downloadVideo;
  document.addEventListener('v6-media-receipt',musicReceipts);
  const encodingActive=job=>job&&['queued','running','verifying'].includes(job.state);
  function drawEncoding(){
    const job=encodingJob,active=encodingActive(job),recent=job&&Date.now()/1000-job.created<86400;
    el('npEncodingCompact').hidden=!active;el('npEncoding').hidden=!job||(!active&&!recent);
    el('nowPlaying').classList.toggle('has-encoding',!!active);
    el('nowPlaying').classList.toggle('encoding-only',!!active&&!selected);
    if(!job)return;
    const value=Math.max(0,Math.min(100,Number(job.percent)||0));
    el('npEncodingLabel').textContent=(job.state==='queued'?'Encoding queued':job.phase==='Verifying output'?'Verifying': 'Transcoding')+' · '+Math.floor(value)+'%';
    for(const id of ['npEncodingMini','npEncodingProgress']){
      if(job.state==='queued'||(job.item_percent==null&&job.completed===0))el(id).removeAttribute('value');else el(id).value=value;
    }
    el('npEncodingPhase').textContent=job.phase||job.state;
    el('npEncodingFile').textContent=job.current||'Preparing media';
    el('npEncodingFile').title=job.output||job.current||'';
    const eta=Number(job.eta_seconds)>0?' · '+format(job.eta_seconds)+' left in this file':'';
    const fps=Number(job.fps)>0?' · '+Math.round(job.fps)+' fps':'';
    el('npEncodingInfo').textContent=active?`${job.completed} of ${job.total} files done · ${Math.floor(value)}% overall${eta}${fps}`:job.state==='completed'?`${job.total} files verified`:job.state==='cancelled'?'Stopped. Completed files kept.':'Encoding stopped before completion.';
    el('npEncodingError').textContent=job.error?'Open a new request to retry. '+job.error.slice(0,220):'';
    el('npEncodingStop').hidden=!active;
    if(active&&!selected){el('npLabel').textContent='Transcoding media';el('npCompactTitle').textContent=job.current||'Waiting to start';}
  }
  async function pollEncoding(){
    if(encodingPolling)return;encodingPolling=true;
    try{const data=await json('/api/transcodes');encodingJob=data.jobs.find(encodingActive)||data.jobs[0]||null;
      draw();}
    catch{if(encodingActive(encodingJob)){el('npEncodingInfo').textContent='Reconnecting to encoding status…';el('npEncodingLabel').textContent='Encoding status unavailable';}}
    finally{encodingPolling=false;}
  }
  el('npEncodingStop').onclick=async()=>{
    if(!encodingActive(encodingJob))return;
    el('npEncodingStop').disabled=true;
    try{await json('/api/transcodes/'+encodeURIComponent(encodingJob.id)+'/cancel',{method:'POST',body:'{}'});el('npEncodingInfo').textContent='Stopping…';}
    catch(error){el('npEncodingError').textContent=error.message;}
    finally{el('npEncodingStop').disabled=false;}
  };
  pollEncoding();setInterval(pollEncoding,1500);
  const disclosure=el('nowPlaying'),summary=disclosure.querySelector(':scope > summary'),panel=disclosure.querySelector('.np-expanded');
  let expanded=disclosure.open,resizeAnimation=null,fadeAnimation=null,targetHeight=0,resizeDeadline=0;
  const timing={duration:280,easing:'cubic-bezier(.22,1,.36,1)'};
  function playerHeight(){
    // offsetHeight uses layout pixels, the same units used by the animation under UI zoom.
    const style=getComputedStyle(disclosure);
    return summary.offsetHeight+(expanded?panel.offsetHeight:0)+
      parseFloat(style.borderTopWidth)+parseFloat(style.borderBottomWidth);
  }
  function finishPlayerExpansion(){
    disclosure.open=expanded;disclosure.classList.remove('np-animating');
    resizeAnimation=null;
  }
  function animatePlayerHeight(start,end,duration=timing.duration){
    resizeAnimation?.cancel();targetHeight=end;
    if(Math.abs(start-end)<1||duration<=0){finishPlayerExpansion();return;}
    const animation=disclosure.animate([{height:start+'px'},{height:end+'px'}],{...timing,duration});
    resizeAnimation=animation;
    animation.finished.then(()=>{if(resizeAnimation===animation)finishPlayerExpansion();}).catch(()=>{});
  }
  function expandPlayer(open){
    if(open===expanded)return;
    const startHeight=disclosure.offsetHeight;
    const startOpacity=disclosure.open?getComputedStyle(panel).opacity:'0';
    resizeAnimation?.cancel();fadeAnimation?.cancel();expanded=open;
    disclosure.classList.toggle('is-expanded',open);panel.inert=!open;
    if(matchMedia('(prefers-reduced-motion: reduce)').matches||!disclosure.animate){finishPlayerExpansion();return;}
    // Keep the contents measurable until the closing animation finishes.
    disclosure.open=true;
    disclosure.classList.add('np-animating');
    resizeDeadline=performance.now()+timing.duration;
    fadeAnimation=panel.animate([{opacity:startOpacity},{opacity:open?1:0}],timing);
    animatePlayerHeight(startHeight,playerHeight());
  }
  const contentResize=new ResizeObserver(()=>{
    if(!resizeAnimation)return;
    const height=playerHeight();
    if(height===targetHeight)return;
    animatePlayerHeight(disclosure.offsetHeight,height,resizeDeadline-performance.now());
  });
  contentResize.observe(panel);contentResize.observe(summary);
  summary.addEventListener('click',event=>{event.preventDefault();expandPlayer(!expanded);});
  document.addEventListener('v6-now-playing-expand',()=>expandPlayer(true));
  el('nowPlaying').addEventListener('toggle',()=>{
    if(el('nowPlaying').open){
      const key=lyricKey(selected),cached=lyricsCache.get(key);
      if(cached&&!cached.pending&&!cached.lines?.length)lyricsCache.delete(key);
      poll();
    }
    checkLyrics();
  });
  new ResizeObserver(()=>checkLyrics()).observe(el('nowPlaying'));
  if(glassPlayer){
    new MutationObserver(()=>checkLyrics()).observe(el('toggleSidebar'),{attributeFilter:['aria-expanded']});
    window.addEventListener('resize',checkLyrics);
  }
  new ResizeObserver(()=>centerLyric()).observe(lyricsList);
  function animateTimeline(){if(!document.hidden&&el('nowPlaying').open)drawTimeline();requestAnimationFrame(animateTimeline);}
  requestAnimationFrame(animateTimeline);
  poll();pollPhone();pollMirror();setInterval(pollMirror,3000);setInterval(()=>{if(!phonePolling&&Date.now()-phoneChecked>=5000)pollPhone();},1000);setInterval(poll,2500);setInterval(pollDownload,2000);
})();
