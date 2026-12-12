let viewerItem=null,viewerScale=1,viewerSelecting=false,viewerErasing=false,viewerDrag=null;
let viewerUndo=[],viewerLoad=0;
let viewerFitted=true;
const imageViewport=$('#imageViewport'),viewerImage=$('#expandedImage'),selectionBox=$('#imageSelection');
const imageDialog=$('#imageDialog');
const olderImage=$('#olderImage'),newerImage=$('#newerImage');
const edgeBlend=$('#imageEdgeBlend'),edgeBlendValue=$('#imageEdgeBlendValue');
const brushContext=selectionBox.getContext('2d',{willReadFrequently:true});
const brushCursor=$('#imageBrushCursor');
function adjacentImage(direction){
  const images=[...new Map([...state.messages.flatMap(message=>message.attachments||[]),...state.attachments]
    .filter(item=>item.kind==='image').map(item=>[item.id,item])).values()];
  const index=images.findIndex(item=>item.id===viewerItem?.id);
  return index<0?undefined:images[index+direction];
}
function updateImageArrows(){
  olderImage.hidden=viewerSelecting||!adjacentImage(-1);
  newerImage.hidden=viewerSelecting||!adjacentImage(1);
}
function browseImage(direction){
  const next=adjacentImage(direction);
  if(!next||viewerSelecting)return;
  const focus=document.activeElement;
  openImageViewer(next);
  if((focus===olderImage||focus===newerImage)&&focus.hidden){
    const other=focus===olderImage?newerImage:olderImage;
    (other.hidden?imageDialog.querySelector('.close-dialog'):other).focus();
  }
}
function updateBrushActions(){
  const pixels=brushContext.getImageData(0,0,selectionBox.width,selectionBox.height).data;
  let painted=false;
  for(let index=3;index<pixels.length;index+=4){
    if(pixels[index]>=128){painted=true;break;}
  }
  $('#imageUseArea').disabled=!painted||!$('#imageEditPrompt').value.trim();
  $('#imageBrushClear').disabled=!painted;
  $('#imageBrushUndo').disabled=!viewerUndo.length;
}
function setViewerPainting(enabled){
  viewerSelecting=enabled;
  $('#imageSelectArea').setAttribute('aria-pressed',String(enabled));
  $('#imageBrushTools').hidden=!enabled;
  if(enabled)$('#imageEditForm').hidden=false;
  imageViewport.classList.toggle('selecting',enabled);
  brushCursor.hidden=true;
  $('#imageViewerHint').textContent=enabled?'Paint a little past the edge you want changed. Edge blend softens the join inside the painted area.':'Scroll to zoom. Drag to move the image.';
  updateImageArrows();
}
function fitScale(){
  const style=getComputedStyle(imageViewport);
  const width=imageViewport.offsetWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
  const height=imageViewport.offsetHeight-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom);
  if(width<=0||height<=0||!viewerImage.naturalWidth||!viewerImage.naturalHeight)return 0;
  return Math.min(width/viewerImage.naturalWidth,height/viewerImage.naturalHeight);
}
function zoomViewer(scale,fitted=false){
  const fit=fitScale();
  if(!fit)return;
  viewerFitted=fitted;
  viewerScale=fitted?fit:Math.max(Math.min(.05,fit),Math.min(Math.max(8,fit),scale));
  viewerImage.style.width=viewerImage.naturalWidth*viewerScale+'px';
  $('#imageZoomFit').textContent=Math.round(viewerScale*100)+'% · Fit';
  brushCursor.hidden=true;
}
function fitViewer(){
  endBrushStroke();
  zoomViewer(0,true);
  imageViewport.scrollTo(0,0);
}
function openImageViewer(item,paint=false){
  const load=++viewerLoad;
  viewerItem=item;viewerDrag=null;viewerUndo=[];viewerErasing=false;
  brushContext.clearRect(0,0,selectionBox.width,selectionBox.height);
  $('#imageEditForm').hidden=!paint;
  edgeBlend.value=composerImage.regionReference===item.id?(composerImage.edgeBlend??55):55;
  edgeBlendValue.textContent=edgeBlend.value+'%';
  $('#imageEditPrompt').value=composerImage.reference===item.id?$('#prompt').value:'';
  $('#imageBrushErase').setAttribute('aria-pressed','false');
  $('#imageUseArea').disabled=true;$('#imageBrushUndo').disabled=true;$('#imageBrushClear').disabled=true;
  selectionBox.hidden=true;setViewerPainting(paint);
  $('#imageViewerName').textContent=item.name;
  setImageDownload($('#expandedImageDownload'),item);
  let initialized=false;
  const initialize=()=>{
    if(initialized||load!==viewerLoad||!viewerImage.naturalWidth)return;
    initialized=true;
    const scale=Math.min(1,1024/Math.max(viewerImage.naturalWidth,viewerImage.naturalHeight));
    selectionBox.width=Math.max(1,Math.round(viewerImage.naturalWidth*scale));
    selectionBox.height=Math.max(1,Math.round(viewerImage.naturalHeight*scale));
    brushContext.clearRect(0,0,selectionBox.width,selectionBox.height);
    selectionBox.hidden=false;fitViewer();
    if(composerImage.regionReference===item.id&&composerImage.mask){
      const saved=new Image();
      saved.onload=()=>{
        if(load!==viewerLoad)return;
        brushContext.drawImage(saved,0,0,selectionBox.width,selectionBox.height);updateBrushActions();
      };
      saved.src=composerImage.mask;
    }
  };
  viewerImage.onload=initialize;
  viewerImage.alt=item.name;viewerImage.src=item.url;
  if(!imageDialog.open)imageDialog.showModal();
  if(viewerImage.complete)initialize();
}
olderImage.onclick=()=>browseImage(-1);
newerImage.onclick=()=>browseImage(1);
imageDialog.addEventListener('keydown',event=>{
  if(viewerSelecting||event.target.closest('input,textarea,select,[contenteditable]'))return;
  if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
    event.preventDefault();browseImage(event.key==='ArrowLeft'?-1:1);
  }
});
$('#imageZoomOut').onclick=()=>zoomViewer(viewerScale/1.25);
$('#imageZoomIn').onclick=()=>zoomViewer(viewerScale*1.25);
$('#imageZoomFit').onclick=fitViewer;
$('#imageSelectArea').onclick=()=>setViewerPainting(!viewerSelecting);
$('#imageBrushSize').oninput=()=>{$('#imageBrushSizeValue').textContent=$('#imageBrushSize').value+' px';};
edgeBlend.oninput=()=>{edgeBlendValue.textContent=edgeBlend.value+'%';};
$('#imageBrushErase').onclick=()=>{
  viewerErasing=!viewerErasing;
  $('#imageBrushErase').setAttribute('aria-pressed',String(viewerErasing));
};
function rememberBrush(){
  viewerUndo.push(brushContext.getImageData(0,0,selectionBox.width,selectionBox.height));
  if(viewerUndo.length>12)viewerUndo.shift();
}
$('#imageBrushUndo').onclick=()=>{
  if(!viewerUndo.length)return;
  brushContext.putImageData(viewerUndo.pop(),0,0);updateBrushActions();
};
$('#imageBrushClear').onclick=()=>{
  rememberBrush();brushContext.clearRect(0,0,selectionBox.width,selectionBox.height);updateBrushActions();
};
function viewerPoint(event,bounds){
  return [(event.clientX-bounds.left)/bounds.width,(event.clientY-bounds.top)/bounds.height];
}
function paintViewer(from,to,bounds){
  const zoom=selectionBox.currentCSSZoom||bounds.width/selectionBox.clientWidth;
  const width=bounds.width/zoom,height=bounds.height/zoom;
  const diameter=Number($('#imageBrushSize').value);
  brushContext.save();
  brushContext.setTransform(selectionBox.width/width,0,0,selectionBox.height/height,0,0);
  brushContext.globalCompositeOperation=viewerErasing?'destination-out':'source-over';
  brushContext.lineWidth=diameter;brushContext.lineCap='round';brushContext.lineJoin='round';
  brushContext.strokeStyle='#3498ff';brushContext.fillStyle='#3498ff';
  brushContext.beginPath();brushContext.moveTo(from[0]*width,from[1]*height);brushContext.lineTo(to[0]*width,to[1]*height);brushContext.stroke();
  brushContext.beginPath();brushContext.arc(to[0]*width,to[1]*height,diameter/2,0,Math.PI*2);brushContext.fill();
  brushContext.restore();
}
imageViewport.onpointerdown=event=>{
  if(event.button!==0||!viewerImage.naturalWidth)return;
  if(viewerSelecting&&(event.target!==viewerImage||selectionBox.hidden))return;
  const bounds=selectionBox.getBoundingClientRect();
  event.preventDefault();
  viewerDrag={point:viewerSelecting?viewerPoint(event,bounds):null,x:event.clientX,y:event.clientY,
    left:imageViewport.scrollLeft,top:imageViewport.scrollTop,painting:viewerSelecting};
  imageViewport.setPointerCapture(event.pointerId);
  if(viewerSelecting){rememberBrush();paintViewer(viewerDrag.point,viewerDrag.point,bounds);}
};
imageViewport.onpointermove=event=>{
  const bounds=selectionBox.getBoundingClientRect();
  const point=bounds.width&&bounds.height?viewerPoint(event,bounds):null;
  const overImage=event.clientX>=bounds.left&&event.clientX<=bounds.right&&event.clientY>=bounds.top&&event.clientY<=bounds.bottom;
  brushCursor.hidden=!viewerSelecting||!point||!overImage;
  if(!brushCursor.hidden){
    const diameter=Number($('#imageBrushSize').value);
    Object.assign(brushCursor.style,{left:point[0]*100+'%',top:point[1]*100+'%',
      width:diameter+'px',height:diameter+'px'});
  }
  if(!viewerDrag)return;
  if(viewerDrag.painting){
    if(point){paintViewer(viewerDrag.point,point,bounds);viewerDrag.point=point;}
  }else{
    const zoom=imageViewport.currentCSSZoom||1;
    imageViewport.scrollLeft=viewerDrag.left-(event.clientX-viewerDrag.x)/zoom;
    imageViewport.scrollTop=viewerDrag.top-(event.clientY-viewerDrag.y)/zoom;
  }
};
function endBrushStroke(){
  if(viewerDrag?.painting)updateBrushActions();
  viewerDrag=null;
}
imageViewport.onpointerup=endBrushStroke;
imageViewport.onpointercancel=endBrushStroke;
imageViewport.onlostpointercapture=endBrushStroke;
imageViewport.onpointerleave=()=>{brushCursor.hidden=true;};
imageViewport.addEventListener('wheel',event=>{
  event.preventDefault();endBrushStroke();zoomViewer(viewerScale*(event.deltaY<0?1.12:1/1.12));
},{passive:false});
$('#imageEditPrompt').oninput=updateBrushActions;
$('#imageEditForm').onsubmit=event=>{
  event.preventDefault();
  if(!viewerItem||$('#imageUseArea').disabled)return;
  if(state.busy||state.imageBusy||state.editing||state.opening||state.preparing||state.savingTemporary||state.live||state.uploading){
    toast('Finish the current task before editing an image.');return;
  }
  const mask=selectionBox.toDataURL('image/png');
  pinImageEdit(viewerItem);
  if(composerImage.reference!==viewerItem.id)return;
  composerImage.mask=mask;composerImage.regionReference=viewerItem.id;
  composerImage.edgeBlend=Number(edgeBlend.value);
  $('#prompt').value=$('#imageEditPrompt').value.trim();fitPrompt();saveDraft();
  saveComposerImage();updateControls();$('#imageDialog').close();
  sendImagePrompt(viewerItem,true);
};
$('#composerPaintArea').onclick=()=>{
  const reference=imageChatRequest($('#prompt').value)?.reference||
    (state.attachments.length===1&&state.attachments[0].kind==='image'?state.attachments[0]:null);
  if(reference)openImageViewer(reference,true);
};
$('#composerWholeImage').onclick=()=>{
  delete composerImage.mask;delete composerImage.region;delete composerImage.regionReference;
  delete composerImage.edgeBlend;
  saveComposerImage();updateControls();$('#prompt').focus();
};
$('#imageDialog').addEventListener('close',()=>{endBrushStroke();brushCursor.hidden=true;});
new ResizeObserver(()=>{
  if(imageDialog.open&&viewerFitted&&!selectionBox.hidden)fitViewer();
}).observe(imageViewport);

