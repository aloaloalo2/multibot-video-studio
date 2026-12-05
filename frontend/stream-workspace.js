// Loop episodes have a visual idea and media, not a narration script.
async function addStreamVideo(file,pid,layerId){
  if(!file||state.project?.id!==pid)return;
  // a video dragged from the project's media library is already uploaded; a file from Finder is uploaded first
  const asset=file.libraryAsset||await uploadLocalMedia(file);
  if(!asset||state.project?.id!==pid)return;
  // a stream made with its music alone has no picture layer: the video gets its own under the music (user, 4 December
  // 2026: «закидаю відео і не закидається»; the file was uploaded and the button stood still)
  if(!layerId){
    const before=new Set(layers().map(item=>item.id));
    await action('add_layer',{name:'Відео',to_index:0},'Додаємо шар відео…');
    if(state.project?.id!==pid)return;
    layerId=layers().find(item=>!before.has(item.id))?.id;
  }
  const layer=layers().find(item=>item.id===layerId);
  if(!layer)throw new Error('Шар більше недоступний.');
  if((layer.clips||[]).length)throw new Error('Шар уже містить матеріал. Відео збережено в медіатеці.');
  const duration=Number(asset.duration);
  if(asset.kind!=='video'||!Number.isFinite(duration)||duration<=0)throw new Error('Не вдалося визначити тривалість відео.');
  await action('add_clip',{layer_id:layerId,kind:'video',asset_id:asset.id,start:0,duration,volume:1,title:asset.name||file.name},'Відео додано на таймлайн.');
}

// «＋ Додати відео» takes a video dropped from Finder or dragged from the project's media library (user, 2 December 2026)
function streamVideoDropTarget(element,onFile){
  const kinds=event=>Array.from(event.dataTransfer?.types||[]);
  element.addEventListener('dragover',event=>{const t=kinds(event);if(t.includes('Files')||t.includes('application/x-videostudio-asset')){event.preventDefault();event.stopPropagation();element.classList.add('drop-ready');}});
  element.addEventListener('dragleave',()=>element.classList.remove('drop-ready'));
  element.addEventListener('drop',event=>{
    const t=kinds(event);if(!t.includes('Files')&&!t.includes('application/x-videostudio-asset'))return;
    event.preventDefault();event.stopPropagation();element.classList.remove('drop-ready');
    if(event.dataTransfer.files?.length){onFile(event.dataTransfer.files[0]);return;}
    let dragged={};try{dragged=JSON.parse(event.dataTransfer.getData('application/x-videostudio-asset')||'{}');}catch{}
    const asset=typeof assetById==='function'&&assetById(dragged.id);
    if(!asset||asset.kind!=='video'){status('Перетягніть відео.',true);return;}
    onFile({libraryAsset:asset,name:asset.name});
  });
}

function streamWorkspaceMode(){return !!state.project && state.channel?.settings?.stream_24_7===true;}
async function watchStreamMedia(id){
  if(state.project?.id!==id)return;
  try{const data=await api(`/api/projects/${encodeURIComponent(id)}/stream-media`);if(state.project?.id!==id)return;
    if(['queued','running'].includes(data.job?.status)){setTimeout(()=>watchStreamMedia(id),3000);return;}
    if(data.job?.status==='done'){await refreshCurrentProject();status(data.job.kind==='fill_loop'?'Відео заповнило тривалість музики. Перевірте перехід у перегляді.':data.job.timeline_clip?'Луп додано на таймлайн. Перевірте перехід у перегляді.':'Оброблене відео додано до медіатеки.');}
    else if(data.job?.status==='failed')status('Не вдалося обробити відео: '+data.job.error,true);
  }catch(error){if(state.project?.id===id)status('Не вдалося перевірити обробку: '+error.message,true);}
}
function openStreamClaude(){
  const pid=state.project.id;let busy=true;
  modal('Попросити Claude змінити ролик','<div class="frame-repair-dialog"><label for="stream-claude-notes">Що змінити?</label><textarea id="stream-claude-notes" rows="5" maxlength="4000" placeholder="Наприклад, виправити луп музики або підготувати відео в 4K"></textarea><p id="stream-claude-state" role="status">Перевіряємо стан…</p><p id="stream-claude-result" style="white-space:pre-wrap"></p></div>',[{label:'Надіслати Claude',primary:true,enabled:()=>!busy,run:async()=>{
    const input=$('stream-claude-notes'),feedback=$('stream-claude-state'),button=$('modal-actions').querySelector('button');
    const notes=input.value.trim();if(!notes){feedback.textContent='Опишіть потрібні зміни.';input.focus();return;}
    button.disabled=true;try{await api(`/api/projects/${encodeURIComponent(pid)}/stream-claude`,'POST',{notes});busy=true;input.value='';await poll();}catch(error){busy=false;feedback.textContent=error.message;}
  }}]);
  const box=$('stream-claude-state');let timer=null,wasRunning=false;
  async function poll(){
    if(!box.isConnected||state.project?.id!==pid)return;
    try{const data=await api(`/api/projects/${encodeURIComponent(pid)}/stream-claude`);if(!box.isConnected)return;const job=data.job,running=['queued','running'].includes(job?.status);busy=running;const button=$('modal-actions').querySelector('button');button.disabled=running;
      box.textContent=running?'Claude працює над проєктом…':job?.status==='done'?'Завдання виконано':job?.status==='failed'?'Не вдалося завершити завдання':'Напишіть завдання для цього проєкту.';
      $('stream-claude-result').textContent=job?.status==='failed'?(job.error||''):job?.status==='done'?(job.result||''):'';
      if(!running&&job?.status==='done')await refreshCurrentProject();wasRunning=running;
      if(running)timer=setTimeout(poll,3000);
    }catch(error){if(box.isConnected)box.textContent='Не вдалося перевірити стан: '+error.message;}
  }
  poll();
}
function renderStreamWorkspace(panel){
  if(!streamWorkspaceMode())return false;
  const id=state.project.id;
  if(panel.dataset.streamProject===id && panel.querySelector('.stream-workspace')){panel.querySelector('.stream-workspace').refreshStreamVideo?.();return true;}
  panel.episodeDraftDispose?.();panel.replaceChildren();panel.dataset.streamProject=id;
  const box=document.createElement('section');box.className='stream-workspace';
  box.innerHTML='<div class="stream-workspace-cards"><section class="stream-workspace-card stream-preview-card"><h2>Прев’ю</h2><div class="stream-cover" aria-live="polite"><p>Завантажуємо…</p></div></section><section class="stream-workspace-card"><h2>Відео</h2><div class="stream-video-card"></div><div class="stream-upscale-footer"><p class="stream-upscale-progress" role="status"></p><button type="button" class="secondary stream-compare-button" hidden><span>Порівняти</span></button><button type="button" class="secondary stream-upscale-button" hidden><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg><span>Зробити в 4K</span></button></div></section></div>';
  panel.append(box);const cover=box.querySelector('.stream-cover'),upscale=box.querySelector('.stream-upscale-button'),progress=box.querySelector('.stream-upscale-progress');let timer=null,jobTimer=null,wasRunning=false;
  // while the video grows to 4K it says so on the video itself: a dimmed picture, «Збільшуємо до 4K», the stage, the
  // percent and a bar that only goes forward (user, 3 December 2026: «окремо це збільшення кадрів… щоб загрузка була…
  // щоб було понятно, що це відео»)
  const smoothKey='stream-upscale:'+id,overlay=document.createElement('div');overlay.className='stream-upscale-overlay';overlay.hidden=true;overlay.setAttribute('role','status');
  overlay.innerHTML=`<div class="stream-upscale-head">${typeof exportSpinner==='string'?exportSpinner:''}<b>Збільшуємо до 4K</b><em data-smooth-text="${smoothKey}">0%</em></div><span class="stream-upscale-stage"></span><span class="stream-upscale-bar" role="progressbar" aria-label="Збільшення до 4K" aria-valuemin="0" aria-valuemax="100"><span data-smooth="${smoothKey}"></span></span>`;
  const current=()=>box.isConnected&&state.project?.id===id;
  const compare=box.querySelector('.stream-compare-button');
  // the button shows on the 4K result only, and compares it with the file that was upscaled (user, 5 December 2026:
  // «закидаю файл, роблю з нього 4К… щоб побачити різницю»)
  const comparisonPair=()=>{
    const job=box.streamJob,clip=layers().flatMap(layer=>layer.clips||[]).find(item=>item.kind==='video');
    if(job?.status!=='done'||!job.result_asset||!job.asset_id||clip?.asset_id!==job.result_asset)return null;
    const before=assetById(job.asset_id),after=assetById(job.result_asset);
    if(!before||!after)return null;
    return {before,after};
  };
  compare.onclick=()=>{
    const pair=comparisonPair();if(!pair)return;
    const url=asset=>asset.preview_video_url||asset.media_url||asset.url;
    modal('Порівняння до і після 4K',`<div class="stream-compare"><div class="stream-compare-split" style="--split:50%"><video class="stream-compare-before" src="${esc(url(pair.before))}" muted playsinline preload="auto"></video><video class="stream-compare-after" src="${esc(url(pair.after))}" muted playsinline preload="auto"></video><span class="stream-compare-line"></span><span class="stream-compare-tag stream-compare-tag-before">Було</span><span class="stream-compare-tag stream-compare-tag-after">Стало · 4K</span></div><div class="stream-compare-controls"><button type="button" class="secondary">Відтворити разом</button></div></div>`,[]);
    document.getElementById('modal-backdrop').classList.add('stream-compare-open');
    const split=document.querySelector('#modal-body .stream-compare-split'),before=split.querySelector('.stream-compare-before'),after=split.querySelector('.stream-compare-after'),play=document.querySelector('#modal-body .stream-compare-controls button');
    const setSplit=percent=>split.style.setProperty('--split',Math.min(100,Math.max(0,percent))+'%');
    split.onpointerdown=event=>{
      const move=moveEvent=>{const box=split.getBoundingClientRect();setSplit((moveEvent.clientX-box.left)/box.width*100);};
      move(event);split.setPointerCapture(event.pointerId);
      split.onpointermove=move;split.onpointerup=split.onpointercancel=()=>{split.onpointermove=null;split.onpointerup=null;split.onpointercancel=null;};
    };
    play.onclick=()=>{if(before.paused){before.currentTime=after.currentTime=before.currentTime;before.play().catch(()=>{});after.play().catch(()=>{});play.textContent='Пауза';}else{before.pause();after.pause();play.textContent='Відтворити разом';}};
    before.onseeked=()=>{after.currentTime=before.currentTime;};
  };
  async function refresh(){
    if(!current())return;
    clearTimeout(timer);
    try{
      const data=await api(`/api/projects/${encodeURIComponent(id)}/thumbnail`);if(!current())return;
      const running=['running','queued'].includes(data.job?.status);
      cover.replaceChildren();
      if(data.preview){
        const button=document.createElement('button');button.type='button';button.className='stream-cover-image';button.setAttribute('aria-label','Відкрити прев’ю');
        const img=document.createElement('img');img.alt='Прев’ю випуску';img.src=`/api/projects/${encodeURIComponent(id)}/cover?v=${encodeURIComponent(data.job?.finished_at||state.project.branding_version||'1')}`;button.append(img);button.onclick=()=>setProjectView('thumb');cover.append(button);
      }else if(!running){
        const button=document.createElement('button');button.type='button';button.className='stream-media-placeholder stream-cover-create';button.textContent='Створити прев’ю';button.onclick=()=>openThumbnail(state.project);cover.append(button);
      }
      if(running){const progress=document.createElement('p');progress.className='stream-cover-status'+(data.preview?'':' stream-media-placeholder');progress.textContent=data.job.fallback_reason?'Створюємо прев’ю з Codex…':'Створюємо прев’ю…';cover.append(progress);timer=setTimeout(refresh,3000);}
      else if(data.job?.status==='failed'&&!data.preview){const error=document.createElement('p');error.className='stream-cover-status';error.textContent=data.job.error||'Не вдалося створити прев’ю.';cover.append(error);}
    }catch(error){if(current()){cover.textContent='Не вдалося завантажити прев’ю.';}}
  }
  box.refreshStreamVideo=()=>{
    const card=box.querySelector('.stream-video-card');if(!card)return;
    const clip=layers().flatMap(layer=>layer.clips||[]).find(item=>item.kind==='video');
    const asset=clip&&assetById(clip.asset_id),url=asset&&(asset.media_url||asset.url);
    // once the video is there, the preview's heading and picture leave the montage's left side (user, 3 December 2026:
    // «якщо вже є відео, то прев'ю прибери… в монтажі»); the «Прев’ю» tab keeps it
    const previewCard=box.querySelector('.stream-preview-card');if(previewCard)previewCard.hidden=!!url;
    const key=asset?.id||'';if(card.dataset.assetId===key)return;card.dataset.assetId=key;card.replaceChildren();upscale.hidden=true;compare.hidden=!comparisonPair();
    if(!url){
      const button=document.createElement('button');button.type='button';button.className='stream-media-placeholder';button.textContent='＋ Додати відео';
      const picker=document.createElement('input');picker.type='file';picker.accept='video/*';picker.hidden=true;
      const add=async file=>{
        if(!file||button.disabled||!current())return;
        const layer=layers().find(streamPictureLayer);
        button.disabled=true;button.textContent='Завантажуємо…';
        try{await addStreamVideo(file,id,layer?.id||null);}
        catch(error){status(error.message,true);}
        finally{button.disabled=false;button.textContent='＋ Додати відео';}
      };
      button.onclick=()=>picker.click();
      picker.onchange=()=>{const file=picker.files?.[0];picker.value='';add(file);};
      streamVideoDropTarget(button,add);
      card.append(button,picker);return;
    }
    const button=document.createElement('button');button.type='button';button.className='stream-cover-image';button.setAttribute('aria-label','Відкрити відео');
    const video=document.createElement('video');video.preload='metadata';video.muted=true;video.playsInline=true;video.src=url;
    const size=document.createElement('p');size.className='stream-video-size';size.textContent='Завантажуємо розмір…';
    video.addEventListener('loadedmetadata',()=>{if(video.videoWidth&&video.videoHeight){size.textContent=videoQualityLabel(video.videoWidth,video.videoHeight);upscale.hidden=Math.max(video.videoWidth,video.videoHeight)>=3840&&Math.min(video.videoWidth,video.videoHeight)>=2160;}},{once:true});
    video.addEventListener('error',()=>{size.textContent='Розмір недоступний';},{once:true});
    // «Зробити в 4K» sits on the video and shows when the pointer is over it (user, 2 December 2026)
    const frame=document.createElement('div');frame.className='stream-video-frame';
    button.append(video,size);button.onclick=()=>openAssetPreview(asset);frame.append(button,upscale,overlay);card.append(frame);
  };
  box.refreshStreamCover=refresh;box.refreshStreamVideo();
  const target=()=>{for(const layer of layers()){const clip=(layer.clips||[]).find(item=>item.kind==='video');if(clip)return {layer,clip};}return null;};
  async function refreshJob(){
    if(!current())return;
    try{
      const {job}=await api(`/api/projects/${encodeURIComponent(id)}/stream-media`);if(!current())return;
      box.streamJob=job;compare.hidden=!comparisonPair();
      const running=['queued','running'].includes(job?.status);upscale.disabled=running||!target();
      upscale.classList.toggle('is-busy',running);overlay.hidden=!running;overlay.parentNode?.classList.toggle('is-upscaling',running);
      if(running){
        wasRunning=true;progress.textContent='';
        const percent=job.total?100*(job.done||0)/job.total:0;progressTo(smoothKey,percent);paintSmoothProgress(overlay);
        overlay.querySelector('.stream-upscale-stage').textContent=job.stage||'Підготовка';
        jobTimer=setTimeout(refreshJob,2000);
      }
      else if(wasRunning){wasRunning=false;smoothProgress.delete(smoothKey);if(job?.status==='done'){progress.textContent='4K готове';await refreshCurrentProject();}else progress.textContent=job?.error||'Не вдалося завершити обробку.';}
    }catch(error){if(current())progress.textContent='Не вдалося перевірити обробку: '+error.message;}
  }
  box.refreshStreamJob=refreshJob;upscale.disabled=!target();upscale.onclick=async()=>{const selected=target();if(!selected)return;upscale.disabled=true;progress.textContent='';overlay.hidden=false;overlay.parentNode?.classList.add('is-upscaling');overlay.querySelector('.stream-upscale-stage').textContent='Підготовка';
    try{await api(`/api/projects/${encodeURIComponent(id)}/stream-media`,'POST',{operation:'upscale',asset_id:selected.clip.asset_id,layer_id:selected.layer.id});wasRunning=true;refreshJob();}
    catch(error){progress.textContent=error.message;upscale.disabled=false;overlay.hidden=true;overlay.parentNode?.classList.remove('is-upscaling');}};
  panel.episodeDraftDispose=()=>{clearTimeout(timer);clearTimeout(jobTimer);panel.episodeDraftDispose=null;};
  refresh();refreshJob();return true;
}
