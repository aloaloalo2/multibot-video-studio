/* Universal, freely stackable tracks for schema v2 projects. */

function isUniversal(){return Number(state.project?.schema_version)>=2;}
function layers(){return isUniversal()?(state.project.tracks || []).filter(track=>track.type==='universal'):[];}
// The timeline reads like any editor: the higher a row, the higher its layer in the picture, and the sound rows, which
// sit in no layer of the picture, go under all of them (user, 30 October 2026).
// a stream's picture layer: not its music, not a sound track («Звуки», «Звуки 2») and no sound on it (user, 4 December
// 2026: an empty new sound track took the video's «＋ Додати відео» over its own label)
function streamPictureLayer(item){return item.name!=='Музика'&&!/^Звук/.test(item.name||'')&&!(item.clips||[]).some(clip=>clip.kind==='audio');}
function soundOnlyLayer(layer){return ((layer.clips || []).length>0&&layer.clips.every(clip=>clip.kind==='audio'))||((layer.clips||[]).length===0&&(layer.name==='Музика'||/^Звук/.test(layer.name||''))&&typeof streamWorkspaceMode==='function'&&streamWorkspaceMode());}
function timelineRowOrder(list){const top=[...list].reverse();return [...top.filter(layer=>!soundOnlyLayer(layer)),...top.filter(soundOnlyLayer)];}
function universalClips(){return layers().flatMap(layer=>layer.clips || []);}
function universalSelection(){for(const layer of layers()){const clip=(layer.clips || []).find(item=>item.id===state.selected);if(clip)return {clip,layer};}return null;}
function activeLayer(){return layers().find(layer=>layer.id===state.activeLayer) || layers()[layers().length-1];}
function clipKindLabel(kind){return {video:'Відео',image:'Фото',audio:'Аудіо',text:'Текст',animation:'Анімація'}[kind] || 'Кліп';}
// Stored titles keep «Razgon · кадр N» (the bridge and the export find the frames by them); the author sees the
// tool's name «VideoKey Motion» (user, 5 December 2026).
function brandText(text){return String(text ?? '').replace(/^Razgon(?= ·)/,'VideoKey Motion');}
function clipLabel(clip){return brandText(clip.title) || clip.text || assetById(clip.asset_id)?.name || ({video:'Відео',image:'Фото',audio:'Звук',text:'Текст',animation:'Анімація'}[clip.kind] || 'Кліп');}
function clipIsMuted(clip){return memoForProject('mutedClips',()=>new Set((state.project?.tracks || []).filter(track=>track.type==='universal'&&track.muted===true).flatMap(track=>(track.clips || []).map(c=>c.id)))).has(clip.id);}
// The eye of a picture row: switched off, its pictures leave the preview and the export and stay on the timeline. A row
// of frame groups (each frame on layers of its own) switches all its layers at once, in one undo step.
function addLayerEyeControl(heading,target,name){
  const rows=(Array.isArray(target)?target:[target]).filter(layer=>layer?.clips?.some(c=>c.kind!=='audio'));
  if(!rows.length)return;
  const hidden=rows.every(layer=>layer.hidden===true),label=name || rows[0].name,button=document.createElement('button');
  button.type='button';button.className='layer-sound layer-eye'+(hidden?' is-muted':'');button.draggable=false;
  button.setAttribute('aria-label',(hidden?'Показати':'Сховати')+' доріжку '+label);button.setAttribute('aria-pressed',String(hidden));button.title=hidden?'Доріжку сховано: її немає в перегляді й експорті':'Доріжку видно';
  button.innerHTML='<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="2.8"/>'+(hidden?'<path d="M4 20 20 4"/>':'')+'</svg>';
  const message=hidden?'Доріжку знову видно.':'Доріжку сховано: її не буде в перегляді й експорті.';
  button.addEventListener('click',event=>{event.stopPropagation();
    const edits=rows.map(layer=>({type:'set_layer_hidden',payload:{layer_id:layer.id,hidden:!hidden}}));
    (edits.length===1?action(edits[0].type,edits[0].payload,message):action('batch',{actions:edits},message)).catch(()=>{});});
  heading.append(button);heading.closest('.track-row')?.classList.toggle('layer-hidden',hidden);
}
function addLayerSoundControl(heading,target,name,family){
  const targets=(Array.isArray(target)?target:[target]).filter(layer=>layer?.clips.some(c=>c.kind==='audio'||c.kind==='video'));
  if(!targets.length)return;
  const muted=targets.every(layer=>layer.muted===true),label=name||targets[0].name;
  const button=document.createElement('button');button.type='button';button.className='layer-sound'+(muted?' is-muted':'');button.draggable=false;button.setAttribute('aria-label',(muted?'Увімкнути':'Вимкнути')+' звук доріжки '+label);button.setAttribute('aria-pressed',String(muted));button.title=muted?'Доріжку вимкнено':'Звук доріжки ввімкнено';button.innerHTML='<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M11 4 6 8H3v8h3l5 4z"/>'+(muted?'<path d="m16 9 5 6m0-6-5 6"/>':'<path d="M15 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>')+'</svg>';
  button.addEventListener('click',event=>{event.stopPropagation();const edits=targets.map(layer=>({type:'set_layer_mute',payload:{layer_id:layer.id,muted:!muted}})),message=muted?'Звук доріжки ввімкнено.':'Звук доріжки вимкнено.';(edits.length===1?action(edits[0].type,edits[0].payload,message):action('batch',{actions:edits},message)).catch(()=>{});});heading.append(button);heading.closest('.track-row')?.classList.toggle('sound-muted',muted);
  addLayerVolumeControl(heading,targets,label,family);
}
// the loudness of a whole layer, or of the joined music row, in one slider (user, 15 November 2026: «дай можливість
// змінити гучність слою»): every audio clip of the layer gets the same volume, one undo step
function addLayerVolumeControl(heading,targets,label,family){
  const clips=targets.flatMap(layer=>layer.clips.filter(c=>c.kind==='audio'||(c.kind==='video'&&typeof streamWorkspaceMode==='function'&&streamWorkspaceMode())));
  if(!clips.length)return;
  const level=Math.round(Math.max(...clips.map(c=>Number(c.volume??1)))*100);
  const button=document.createElement('button');button.type='button';button.className='layer-volume';button.draggable=false;
  button.textContent=level+'%';button.title='Гучність доріжки';button.setAttribute('aria-label',`Гучність доріжки ${label}: ${level}%`);
  button.addEventListener('click',event=>{
    event.stopPropagation();
    document.querySelector('.layer-volume-pop')?.remove();
    const pop=document.createElement('div');pop.className='layer-volume-pop';pop.setAttribute('role','dialog');pop.setAttribute('aria-label','Гучність доріжки '+label);
    // precise at the low levels music and SFX live at (user, 26 November 2026: «там 5%, воно дуже маленьке… точність
    // дуже важко виставити»): − and + by one point, the number typed in, and a slider on a square-root scale, so 0-20%
    // takes almost half of it
    const MAX=120;   // 120% is enough (user, 26 November 2026: «до 120 вистачить»)
    const toPos=v=>Math.round(Math.sqrt(Math.max(0,Math.min(MAX,v))/MAX)*1000),toLevel=p=>Math.round(MAX*(p/1000)**2);
    pop.innerHTML=`<div class="layer-volume-head"><span>Гучність</span><div class="layer-volume-number"><button type="button" class="layer-volume-step" data-step="-1" aria-label="Тихіше на 1%">−</button><input type="number" min="0" max="120" step="1" value="${level}" aria-label="Гучність доріжки ${esc(label)}, відсотків"><span>%</span><button type="button" class="layer-volume-step" data-step="1" aria-label="Гучніше на 1%">+</button></div></div><input type="range" min="0" max="1000" step="1" value="${toPos(level)}" aria-label="Гучність доріжки ${esc(label)}"><div class="layer-volume-presets">${[2,5,10,20,50,100].map(v=>`<button type="button" data-level="${v}">${v}</button>`).join('')}</div>`;
    const range=pop.querySelector('input[type=range]'),number=pop.querySelector('input[type=number]');
    let current=level,timer=null;
    const save=()=>{clearTimeout(timer);timer=setTimeout(()=>{
      const volume=current/100,edits=clips.map(c=>({type:'set_clip_volume',payload:{clip_id:c.id,volume}}));
      (edits.length===1?action(edits[0].type,edits[0].payload,'Гучність змінено.'):action('batch',{actions:edits},'Гучність доріжки змінено.')).catch(()=>{});
      // the music and SFX rows remember their level for the channel's next films (user, 26 November 2026)
      const channel=state.project?.channel_id;
      if(channel&&(family==='music'||family==='sfx'))api(`/api/channels/${encodeURIComponent(channel)}/sound-level`,'POST',{family,volume}).catch(()=>{});
    },350);};
    const set=(value,{fromRange=false,commit=true}={})=>{
      current=Math.max(0,Math.min(MAX,Math.round(Number(value)||0)));
      number.value=String(current);if(!fromRange)range.value=String(toPos(current));
      pop.querySelectorAll('[data-level]').forEach(b=>b.classList.toggle('active',Number(b.dataset.level)===current));
      if(commit)save();
    };
    range.addEventListener('input',()=>set(toLevel(Number(range.value)),{fromRange:true,commit:false}));
    range.addEventListener('change',()=>set(toLevel(Number(range.value)),{fromRange:true}));
    number.addEventListener('change',()=>set(number.value));
    number.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();set(number.value);}});
    pop.querySelectorAll('[data-step]').forEach(b=>b.addEventListener('click',()=>set(current+Number(b.dataset.step))));
    pop.querySelectorAll('[data-level]').forEach(b=>b.addEventListener('click',()=>set(b.dataset.level)));
    set(level,{commit:false});
    document.body.append(pop);
    const rect=button.getBoundingClientRect();pop.style.left=Math.min(innerWidth-pop.offsetWidth-8,rect.left)+'px';pop.style.top=Math.max(8,rect.top-pop.offsetHeight-6)+'px';
    // nothing is selected or focused on opening (user, 26 November 2026: «автовиділення не нада»)
    const close=e=>{if(e.type==='keydown'&&e.key!=='Escape')return;if(e.type==='pointerdown'&&pop.contains(e.target))return;pop.remove();document.removeEventListener('pointerdown',close,true);document.removeEventListener('keydown',close,true);};
    setTimeout(()=>{document.addEventListener('pointerdown',close,true);document.addEventListener('keydown',close,true);});
  });
  heading.append(button);
}
function layerTime(event,lane){const rect=lane.getBoundingClientRect();return timelineOrigin()+Math.max(0,Math.round(((event.clientX-rect.left)/rect.width)*timelineSpan()*10)/10);}

function selectUniversalClip(id,seek=false){const chosen=universalClips().find(clip=>clip.id===id);if(!chosen)return;state.selectedTransition=null;state.selectedStack=null;state.selected=id;state.activeLayer=layers().find(layer=>(layer.clips || []).some(clip=>clip.id===id))?.id || state.activeLayer;state.replaceMode=false;if(seek)state.playhead=seconds(chosen.start);renderTimeline();renderInspector();renderPreview();status(`Вибрано кліп «${clipLabel(chosen)}».`);}

// a layer's «Корекція» as the export draws it (engine/visual_effects.tone_filters, user 4 December 2026: «таку саму на
// таймлайн… ідентично»): the tone curve as a table, contrast on the lightness alone, and an unsharp mask (the picture plus
// three times, at 100, its difference from a blur of one pixel of the frame, scaled to the size the frame is shown at)
function layerToneCurve(tone){
  const gain=2**((tone.brightness||0)/50),sh=(tone.shadows||0)/100,hi=(tone.highlights||0)/100,clamp=v=>Math.min(1,Math.max(0,v));
  return Array.from({length:256},(_,i)=>{let y=Math.min(1,i/255*gain);y=clamp(y+sh*1.6*y*(1-y)**2);return Math.floor(255*clamp(y+hi*1.6*y*y*(1-y))+.5)/255;});
}
function layerToneFilter(tone,scale){
  const b=Number(tone.brightness)||0,sh=Number(tone.shadows)||0,hi=Number(tone.highlights)||0,c=Number(tone.contrast)||0,sat=Number(tone.saturation)||0,sharp=Number(tone.sharpness)||0;
  const id='stream-layer-tone-'+[b,sh,hi,c,sat,sharp,Math.round(scale*1000)].join('_').replace(/-/g,'m');
  if(!document.getElementById(id)){
    const ns='http://www.w3.org/2000/svg';let svg=document.getElementById('stream-contrast-defs');
    if(!svg){svg=document.createElementNS(ns,'svg');svg.id='stream-contrast-defs';svg.setAttribute('width','0');svg.setAttribute('height','0');svg.style.position='absolute';document.body.append(svg);}
    const filter=document.createElementNS(ns,'filter');filter.id=id;filter.setAttribute('color-interpolation-filters','sRGB');filter.setAttribute('x','0');filter.setAttribute('y','0');filter.setAttribute('width','1');filter.setAttribute('height','1');
    let parts='';
    if(b||sh||hi){const table=layerToneCurve(tone).map(v=>v.toFixed(5)).join(' ');parts+=`<feComponentTransfer><feFuncR type="table" tableValues="${table}"/><feFuncG type="table" tableValues="${table}"/><feFuncB type="table" tableValues="${table}"/></feComponentTransfer>`;}
    if(c){const k=c/100,w=[.299,.587,.114],rows=[];for(let i=0;i<3;i++)rows.push(...w.map((weight,j)=>(i===j?1:0)+k*weight),0,-.5*k);rows.push(0,0,0,1,0);parts+=`<feColorMatrix type="matrix" values="${rows.map(v=>v.toFixed(5)).join(' ')}"/>`;}
    if(sat){const f=1+sat/100,w=[.299,.587,.114],rows=[];for(let i=0;i<3;i++)rows.push(...w.map((weight,j)=>(1-f)*weight+(i===j?f:0)),0,0);rows.push(0,0,0,1,0);parts+=`<feColorMatrix type="matrix" values="${rows.map(v=>v.toFixed(5)).join(' ')}"/>`;}
    if(sharp>0){const a=3*sharp/100;parts+=`<feComponentTransfer result="toned"/><feGaussianBlur in="toned" stdDeviation="${Math.max(.01,scale).toFixed(4)}" edgeMode="duplicate" result="blur"/><feComposite in="toned" in2="blur" operator="arithmetic" k1="0" k2="${(1+a).toFixed(4)}" k3="${(-a).toFixed(4)}" k4="0"/>`;}
    filter.innerHTML=parts||'<feComponentTransfer/>';svg.append(filter);
  }
  return `url(#${id})`;
}
function layerContrastFilter(amount){
  const value=Math.max(.5,Math.min(2,Number(amount)||1)),id='stream-layer-contrast-'+Math.round(value*100);
  if(!document.getElementById(id)){
    const ns='http://www.w3.org/2000/svg';let svg=document.getElementById('stream-contrast-defs');
    if(!svg){svg=document.createElementNS(ns,'svg');svg.id='stream-contrast-defs';svg.setAttribute('width','0');svg.setAttribute('height','0');svg.style.position='absolute';document.body.append(svg);}
    const filter=document.createElementNS(ns,'filter');filter.id=id;filter.setAttribute('color-interpolation-filters','sRGB');
    const matrix=document.createElementNS(ns,'feColorMatrix');matrix.setAttribute('type','matrix');const d=value-1,w=[.2126,.7152,.0722],rows=[];
    for(let i=0;i<3;i++)rows.push(...w.map((weight,j)=>(i===j?1:0)+d*weight),0,-.5*d);
    rows.push(0,0,0,1,0);matrix.setAttribute('values',rows.join(' '));filter.append(matrix);svg.append(filter);
  }
  return `url(#${id})`;
}
// the layer's sharpness as the export draws it (visual_effects.sharpness_filter): Pillow's Sharpness kernel
function layerSharpnessFilter(amount){
  const p=Math.max(0,Math.min(300,Math.round(Number(amount)*300))),id='stream-layer-sharpness-'+p;   // three times Pillow's 1 + value, as engine/visual_effects.SHARPNESS_STRENGTH
  if(!document.getElementById(id)){
    const ns='http://www.w3.org/2000/svg';let svg=document.getElementById('stream-contrast-defs');
    if(!svg){svg=document.createElementNS(ns,'svg');svg.id='stream-contrast-defs';svg.setAttribute('width','0');svg.setAttribute('height','0');svg.style.position='absolute';document.body.append(svg);}
    const filter=document.createElementNS(ns,'filter');filter.id=id;filter.setAttribute('color-interpolation-filters','sRGB');
    const kernel=document.createElementNS(ns,'feConvolveMatrix');kernel.setAttribute('order','3');kernel.setAttribute('preserveAlpha','true');kernel.setAttribute('edgeMode','duplicate');kernel.setAttribute('divisor','1');
    const side=-p/1300,middle=(1300+8*p)/1300;kernel.setAttribute('kernelMatrix',[side,side,side,side,middle,side,side,side,side].map(v=>v.toFixed(5)).join(' '));
    filter.append(kernel);svg.append(filter);
  }
  return `url(#${id})`;
}
function addStreamLayerMenu(heading,layer){
  const button=document.createElement('button');button.type='button';button.className='stack-menu-button';button.textContent='⋮';button.setAttribute('aria-label','Дії доріжки '+layer.name);
  button.onclick=event=>{event.stopPropagation();closeStackMenu();const menu=document.createElement('div');menu.className='stack-context-menu';menu.setAttribute('role','menu');
    if((layer.clips||[]).some(clip=>clip.kind==='video'||clip.kind==='image')){
      // «Корекція»: one switch that opens the thumbnail's five sliders right in the menu (user, 3 December 2026: «щоб це
      // переключатель був»; 4 December 2026: «яскраві тіні, світло, контраст, різкість… таку саму на таймлайн»)
      const older=!layer.tone&&(layer.contrast_enabled||layer.brightness_enabled||layer.sharpness_enabled);   // a layer set before: its values carried over
      const tone={...(layer.tone||(older?{brightness:Math.round(50*Math.log2(Number(layer.brightness_amount ?? 1))),contrast:Math.round((Number(layer.contrast_amount ?? 1)-1)*100),sharpness:Math.round(Number(layer.sharpness_amount ?? 0)*100)}:{}))};
      const on=!!(layer.tone_enabled||older);
      const row=document.createElement('button');row.type='button';row.className='stream-correction-toggle';row.setAttribute('role','menuitemcheckbox');row.setAttribute('aria-checked',String(on));
      row.innerHTML='<span>Корекція</span><i aria-hidden="true"></i>';menu.append(row);
      const controls=document.createElement('div');controls.className='stream-correction-controls';controls.hidden=!on;menu.append(controls);
      const save=enabled=>action('set_layer_tone',{layer_id:layer.id,enabled,tone:{brightness:0,shadows:0,highlights:0,contrast:0,saturation:0,sharpness:0,...tone}},enabled?'Корекцію змінено.':'Корекцію вимкнено.');
      const local=()=>{const current=layers().find(item=>item.id===layer.id);if(current){current.tone={...tone};current.tone_enabled=true;for(const key of ['contrast','brightness','sharpness'])delete current[key+'_enabled'];renderPreview();}};
      for(const [key,label,min] of [['brightness','Яскравість',-100],['shadows','Тіні',-100],['highlights','Світло',-100],['contrast','Контраст',-100],['saturation','Насиченість',-100],['sharpness','Різкість',0]]){
        const line=document.createElement('label');line.className='stream-correction-row';const value=Math.round(Number(tone[key])||0);
        const shown=v=>(v>0?'+':'')+v;
        line.innerHTML=`<span>${label}</span><input type="range" min="${min}" max="100" step="1" value="${value}" aria-label="${label}" title="Подвійний клік повертає 0"><output>${shown(value)}</output>`;
        controls.append(line);const range=line.querySelector('input'),out=line.querySelector('output');
        range.oninput=()=>{tone[key]=Number(range.value);out.textContent=shown(tone[key]);if(typeof rememberTone==='function')rememberTone(tone);local();};
        range.onchange=async()=>{try{await save(true);}catch(error){status(error.message,true);}};
        range.ondblclick=()=>{range.value='0';range.oninput();range.onchange();};   // back to the picture as it is
      }
      // five sliders make the menu tall: opened, it moves up to stay inside the window
      const fit=()=>requestAnimationFrame(()=>{if(menu.isConnected)menu.style.top=Math.max(8,Math.min(parseFloat(menu.style.top)||0,innerHeight-menu.offsetHeight-8))+'px';});
      row.onclick=async()=>{const enabled=row.getAttribute('aria-checked')!=='true';row.setAttribute('aria-checked',String(enabled));controls.hidden=!enabled;fit();
        // a layer switched on with nothing set yet takes the sliders set last (thumbnail-menu.js rememberedTone)
        if(enabled&&!Object.values(tone).some(Boolean)&&typeof rememberedTone==='function'){Object.assign(tone,rememberedTone());
          controls.querySelectorAll('input').forEach((range,index)=>{const key=['brightness','shadows','highlights','contrast','saturation','sharpness'][index];range.value=String(tone[key]);range.nextElementSibling.textContent=(tone[key]>0?'+':'')+tone[key];});local();}
        try{await save(enabled);}
        catch(error){row.setAttribute('aria-checked',String(!enabled));controls.hidden=enabled;status(error.message,true);}};
    }
    for(const [label,run] of [['Перейменувати',()=>renameUniversalLayer(layer)],['Прибрати доріжку',()=>removeUniversalLayer(layer)]]){const item=document.createElement('button');item.type='button';item.textContent=label;item.setAttribute('role','menuitem');item.disabled=label==='Прибрати доріжку'&&layers().length===1;item.onclick=()=>{closeStackMenu();run();};menu.append(item);}
    document.body.append(menu);const rect=heading.getBoundingClientRect();menu.style.left=Math.min(window.innerWidth-menu.offsetWidth-8,rect.right-20)+'px';menu.style.top=Math.min(window.innerHeight-menu.offsetHeight-8,rect.bottom)+'px';};heading.append(button);
}
function primeLoopVideo(video,clip){
  if(video._streamPrimed||video._streamPriming||!video.paused||video.seeking)return;
  video._streamPriming=true;video.muted=true;
  Promise.resolve(video.play()).then(()=>{
    video._streamPrimed=true;
    if(!state.playing||state.playhead<seconds(clip.start)||state.playhead>=seconds(clip.start)+seconds(clip.duration)){
      video.pause();
      const start=Math.min(seconds(clip.trim_start),video.duration);
      if(Number.isFinite(start)&&Math.abs(video.currentTime-start)>.02)video.currentTime=start;
    }
  }).catch(()=>{}).finally(()=>video._streamPriming=false);
}
function audioTrimBounds(clip,side,delta,sourceDuration){
  const start=seconds(clip.start),duration=seconds(clip.duration),trim=seconds(clip.trim_start),min=.1;
  if(side==='left'){
    const shift=Math.max(-Math.min(start,trim),Math.min(duration-min,delta));
    return {start:Math.round((start+shift)*1000)/1000,duration:Math.round((duration-shift)*1000)/1000,trim_start:Math.round((trim+shift)*1000)/1000};
  }
  const available=Number.isFinite(sourceDuration)&&sourceDuration>0?sourceDuration:trim+duration;
  return {start,duration:Math.round(Math.max(min,Math.min(available-trim,duration+delta))*1000)/1000,trim_start:trim};
}
function addAudioTrimHandles(button,clip,lane){
  if(clip.kind!=='audio'||typeof streamWorkspaceMode!=='function'||!streamWorkspaceMode())return;
  for(const side of ['left','right']){
    const grip=document.createElement('span');grip.className='audio-trim-handle '+side;grip.title=side==='left'?'Підрізати початок':'Підрізати кінець';grip.setAttribute('aria-label',grip.title);button.append(grip);
    grip.addEventListener('pointerdown',event=>{
      if(event.button!==0||state.busy)return;event.preventDefault();event.stopPropagation();const pid=state.project.id,origin=event.clientX,width=lane.getBoundingClientRect().width,span=timelineSpan(),sourceDuration=Number(assetById(clip.asset_id)?.duration),initialLeft=button.style.left,initialWidth=button.style.width;
      let changed=null,drawFrame=0;
      const move=e=>{if(e.pointerId!==event.pointerId)return;const delta=(e.clientX-origin)/width*span;changed=audioTrimBounds(clip,side,delta,sourceDuration);button.style.left=((changed.start-timelineOrigin())/span*100)+'%';button.style.width=(changed.duration/span*100)+'%';if(!drawFrame)drawFrame=requestAnimationFrame(()=>{drawFrame=0;if(changed&&button.isConnected)drawAudioWaveform(button,{...clip,...changed});});};
      const finish=async e=>{if(e.pointerId!==event.pointerId)return;cancelAnimationFrame(drawFrame);document.removeEventListener('pointermove',move,true);document.removeEventListener('pointerup',finish,true);document.removeEventListener('pointercancel',cancel,true);if(!changed||state.project?.id!==pid){button.style.left=initialLeft;button.style.width=initialWidth;return;}const actions=[];if(Math.abs(changed.start-seconds(clip.start))>.001)actions.push({type:'move_clip',payload:{clip_id:clip.id,start:changed.start}});if(Math.abs(changed.duration-seconds(clip.duration))>.001||Math.abs(changed.trim_start-seconds(clip.trim_start))>.001)actions.push({type:'trim_clip',payload:{clip_id:clip.id,duration:changed.duration,trim_start:changed.trim_start}});if(!actions.length){button.style.left=initialLeft;button.style.width=initialWidth;drawAudioWaveform(button,clip);return;}try{await action('batch',{actions},'Аудіо підрізано.');}catch(error){button.style.left=initialLeft;button.style.width=initialWidth;drawAudioWaveform(button,clip);}};
      const cancel=e=>{if(e.pointerId!==event.pointerId)return;cancelAnimationFrame(drawFrame);document.removeEventListener('pointermove',move,true);document.removeEventListener('pointerup',finish,true);document.removeEventListener('pointercancel',cancel,true);button.style.left=initialLeft;button.style.width=initialWidth;drawAudioWaveform(button,clip);};
      document.addEventListener('pointermove',move,true);document.addEventListener('pointerup',finish,true);document.addEventListener('pointercancel',cancel,true);
    });
    grip.addEventListener('click',event=>event.stopPropagation());
  }
}
function enableMusicMove(button,clip,lane){
  if(typeof streamWorkspaceMode!=='function'||!streamWorkspaceMode())return;
  button.classList.add('stream-movable-audio');
  let dragged=false;
  button.addEventListener('click',event=>{
    if(dragged){event.stopImmediatePropagation();dragged=false;}
  },true);
  button.addEventListener('pointerdown',event=>{
    dragged=false;
    if(event.button!==0||state.busy||event.target.closest('.audio-trim-handle')||event.metaKey||event.ctrlKey||event.shiftKey)return;
    const width=lane.getBoundingClientRect().width;
    if(!width)return;
    event.preventDefault();
    const pid=state.project.id,origin=timelineOrigin(),span=timelineSpan();
    const start=seconds(clip.start),left=button.style.left;
    const listeners=new AbortController();
    const options={capture:true,signal:listeners.signal};
    let next=start;
    document.addEventListener('pointermove',move=>{
      if(move.pointerId!==event.pointerId)return;
      const delta=move.clientX-event.clientX;
      if(!dragged&&Math.abs(delta)<4)return;
      if(!dragged)button.setPointerCapture(move.pointerId);
      dragged=true;
      lane.classList.add('moving-audio');
      next=Math.max(0,Math.round((start+delta/width*span)*1000)/1000);
      button.style.left=((next-origin)/span*100)+'%';
    },options);
    const finish=async end=>{
      if(end.pointerId!==event.pointerId)return;
      listeners.abort();
      if(end.type==='pointercancel'||!dragged||next===start||state.project?.id!==pid||!button.isConnected){
        lane.classList.remove('moving-audio');
        button.style.left=left;
        return;
      }
      const zoom=state.zoom;
      const endTime=next+seconds(clip.duration)-origin;
      if(!state.expandedGroup&&endTime>span)state.zoom=zoom*endTime/span;
      try{await action('move_clip',{clip_id:clip.id,start:next},'Музику переміщено.');}
      catch(error){if(state.project?.id===pid)state.zoom=zoom;button.style.left=left;status(error.message,true);}
      finally{lane.classList.remove('moving-audio');}
    };
    document.addEventListener('pointerup',finish,options);
    document.addEventListener('pointercancel',finish,options);
  });
}
function addAudioLoopButton(lane,clip,layer){
  if(clip.kind!=='audio'||clip.stream_looped||layer.clips.length!==1||typeof streamWorkspaceMode!=='function'||!streamWorkspaceMode())return;
  const loop=document.createElement('button');loop.type='button';loop.className='stream-clip-loop audio-loop-button';loop.textContent='Зациклити';loop.setAttribute('aria-label','Зациклити аудіо');loop.title='Зациклити вибраний фрагмент аудіо';
  lane.classList.add('audio-loop-lane');loop.style.left=`calc(${(seconds(clip.start)+seconds(clip.duration)-timelineOrigin())/timelineSpan()*100}% + 6px)`;
  loop.onclick=async event=>{event.stopPropagation();loop.disabled=true;const id=state.project.id;try{await api(`/api/projects/${encodeURIComponent(id)}/stream-media`,'POST',{operation:'audio_loop',asset_id:clip.asset_id,timeline_clip_id:clip.id,overlap:Math.min(1,seconds(clip.duration)/4)});status('Готуємо луп аудіо…');watchStreamMedia(id);}catch(error){loop.disabled=false;status(error.message,true);}};lane.append(loop);
}

function renderUniversalTimeline(){
  renderGroupingControls();
  if(projectAnimated())state.compactTimeline=true;   // only frames, never layers
  if(!state.expandedGroup && ((state.compactTimeline && sceneGroups().length) || plannedTimelineFrames().length)){renderGroupedTimeline();return;}
  const ruler=$('time-ruler'),tracks=$('timeline-tracks');ruler.replaceChildren();tracks.replaceChildren();
  const total=timelineSpan(),width=timelineWidth();ruler.className='time-ruler universal-ruler';
  const label=document.createElement('div');label.className='track-label';ruler.append(label);
  const marks=document.createElement('div');marks.className='time-ruler-marks';marks.style.width=width+'px';
  renderTimelineRulerMarks(marks,total,width);ruler.append(marks);
  const soundRows=state.expandedGroup?[]:compactSoundRows(layers().filter(layer=>layer.clips?.length===1)
    .map((layer,z)=>({layer,clip:layer.clips[0],z}))).filter(entry=>entry.soundItems);
  const compactLayers=new Set(soundRows.flatMap(entry=>entry.soundItems.map(item=>item.layer.id)));
  for(const layer of timelineRowOrder(layers())){
    if(compactLayers.has(layer.id))continue;
    if(state.expandedGroup && !sceneGroups().find(g=>g.id===state.expandedGroup)?.clip_ids.some(id=>(layer.clips || []).some(c=>c.id===id)))continue;
    const index=layers().findIndex(item=>item.id===layer.id);
    const row=document.createElement('div');row.className='track-row universal-row'+(state.activeLayer===layer.id?' active-layer':'');
    const heading=document.createElement('div');heading.className='layer-heading';
    enableLayerReorder(heading,layer);
    const name=document.createElement('button');name.type='button';name.className='layer-name';name.textContent=brandText(layer.name) || 'Шар';name.title='Вибрати шар';name.addEventListener('click',()=>{clearTransitionSelection();state.activeLayer=layer.id;state.selectedStack=null;state.selected=null;selectTimelineIds((layer.clips || []).map(clip=>clip.id));status(`Вибрано «${layer.name}».`);});
    const controls=document.createElement('div');controls.className='layer-controls';
    for(const [symbol,title,run] of [['✎','Перейменувати шар',()=>renameUniversalLayer(layer)],['×','Прибрати шар',()=>removeUniversalLayer(layer)]]){
      const button=document.createElement('button');button.type='button';if(symbol==='×')setTrashButton(button,`${title} ${layer.name}`,true);else button.textContent=symbol;button.title=title;button.setAttribute('aria-label',`${title} ${layer.name}`);button.disabled=(symbol==='↑'&&index===layers().length-1)||(symbol==='↓'&&index===0)||(symbol==='×'&&layers().length===1);button.addEventListener('click',run);controls.append(button);
    }
    const stream=typeof streamWorkspaceMode==='function'&&streamWorkspaceMode();
    heading.append(name);addLayerEyeControl(heading,layer);addLayerSoundControl(heading,layer);if(typeof addLayerDubControl==='function')addLayerDubControl(heading,layer);
    if(stream){row.classList.add('stream-layer-row');heading.classList.add('stream-layer-heading');name.classList.add('stack-title');addStreamLayerMenu(heading,layer);}else heading.append(controls);
    const lane=document.createElement('div');lane.className='track-lane universal-lane';lane.style.width=width+'px';lane.dataset.layerId=layer.id;
    if(typeof streamWorkspaceMode==='function'&&streamWorkspaceMode()&&index===layers().findIndex(streamPictureLayer)&&!(layer.clips||[]).length&&!state.expandedGroup){
      name.remove();controls.remove();const add=document.createElement('button');add.type='button';add.className='stream-layer-add';add.textContent='＋ Додати відео';
      const file=document.createElement('input');file.type='file';file.accept='video/*';file.hidden=true;
      const pid=state.project.id,layerId=layer.id;
      add.addEventListener('click',event=>{event.stopPropagation();file.click();});
      file.addEventListener('change',async()=>{const chosen=file.files?.[0];file.value='';if(!chosen||state.project?.id!==pid)return;add.disabled=true;
        try{await addStreamVideo(chosen,pid,layerId);}catch(error){status(error.message,true);}finally{add.disabled=false;}});
      const drop=chosen=>{if(!chosen||state.project?.id!==pid||add.disabled)return;add.disabled=true;
        addStreamVideo(chosen,pid,layerId).catch(error=>status(error.message,true)).finally(()=>{add.disabled=false;});};
      if(typeof streamVideoDropTarget==='function')streamVideoDropTarget(add,drop);
      heading.prepend(add,file);
    }
    if(stream&&/^Звук/.test(layer.name)&&!(layer.clips||[]).length&&!state.expandedGroup){
      name.remove();const add=document.createElement('button');add.type='button';add.className='stream-layer-add';add.textContent='＋ Звукова доріжка';
      const file=document.createElement('input');file.type='file';file.accept='audio/*,.mp3,.wav,.m4a,.flac';file.hidden=true;const pid=state.project.id,layerId=layer.id;
      add.onclick=event=>{event.stopPropagation();openStreamSoundMenu(add,pid,layerId,()=>file.click());};
      file.onchange=async()=>{const chosen=file.files?.[0];file.value='';if(!chosen||state.project?.id!==pid)return;add.disabled=true;try{const asset=await uploadLocalMedia(chosen);await placeStreamMusic(asset,pid,layerId,asset?.name||chosen.name);}catch(error){status(error.message,true);}finally{add.disabled=false;}};
      heading.prepend(add,file);
    }
    if(stream&&layer.name==='Музика'&&!(layer.clips||[]).length&&!state.expandedGroup){
      name.remove();const add=document.createElement('button');add.type='button';add.className='stream-layer-add';add.textContent='＋ Звукова доріжка';
      const file=document.createElement('input');file.type='file';file.accept='audio/*,.mp3,.wav,.m4a';file.hidden=true;const pid=state.project.id,layerId=layer.id;
      add.onclick=event=>{event.stopPropagation();openStreamSoundMenu(add,pid,layerId,()=>file.click());};   // the same menu as a new sound track: generated sounds, the music library, a file (user, 4 December 2026)
      file.onchange=async()=>{const chosen=file.files?.[0];file.value='';if(!chosen||state.project?.id!==pid)return;add.disabled=true;try{const asset=await uploadLocalMedia(chosen);await placeStreamMusic(asset,pid,layerId,asset?.name||chosen.name);}catch(error){status(error.message,true);}finally{add.disabled=false;}};
      heading.prepend(add,file);
    }
    const occupiedUntil=[];
    const slotHeight=33;
    for(const clip of [...(layer.clips || [])].sort((a,b)=>seconds(a.start)-seconds(b.start))){
      // Timeline times are stored to milliseconds; ignore floating point noise at a join.
      let slot=occupiedUntil.findIndex(end=>end<=seconds(clip.start)+0.00001);
      if(slot<0)slot=occupiedUntil.length;
      occupiedUntil[slot]=seconds(clip.start)+seconds(clip.duration);
      const button=document.createElement('button');button.type='button';button.draggable=false;button.className=`track-clip universal-clip kind-${clip.kind}${state.selected===clip.id?' selected':''}${typeof emptyFrameClip==='function'&&emptyFrameClip(clip)?' empty-frame':typeof draftFrameClip==='function'&&draftFrameClip(clip)?' draft-frame':''}`;button.dataset.clipId=clip.id;button.style.left=seconds(clip.start)/total*100+'%';button.style.width=seconds(clip.duration)/total*100+'%';button.setAttribute('aria-label',clipLabel(clip));const caption=document.createElement('span');caption.className='clip-title';caption.textContent=clipLabel(clip);button.append(caption);button.title=`${clipKindLabel(clip.kind)}: ${clipLabel(clip)} · ${clock(clip.start)} - ${clock(seconds(clip.start)+seconds(clip.duration))}`;
      if(clip.kind==='video')videoQuality(assetById(clip.asset_id),quality=>{const label=clipLabel(clip)+' · '+quality;caption.textContent=label;button.setAttribute('aria-label',label);button.title=`${clipKindLabel(clip.kind)}: ${label} · ${clock(clip.start)} - ${clock(seconds(clip.start)+seconds(clip.duration))}`;});
      button.style.top=(slot*slotHeight)+'px';button.style.left=((seconds(clip.start)-timelineOrigin())/total*100)+'%';
      button.addEventListener('click',event=>{event.stopPropagation();if(event.metaKey||event.ctrlKey||event.shiftKey){toggleClipSelection(clip.id);return;}state.multiSelection=[];state.selectedGroup=null;selectUniversalClip(clip.id);});
      if(state.multiSelection?.includes(clip.id))button.classList.add('multi-selected');
      button.addEventListener('dragstart',event=>{event.dataTransfer.setData('application/x-videostudio-clip',clip.id);event.dataTransfer.effectAllowed='move';});
      button.addEventListener('dragover',event=>{if(['application/x-videostudio-asset','application/x-videostudio-transition'].some(type=>event.dataTransfer.types.includes(type))){event.preventDefault();button.classList.add('drop-target');}});
      button.addEventListener('dragleave',()=>button.classList.remove('drop-target'));
      button.addEventListener('drop',event=>dropOnUniversalClip(event,clip.id));lane.append(button);
      // the voice's block carries no label, its waveform says enough (user, 25 November 2026)
      if(clip.kind==='audio'&&(clip.title==='Озвучка'||clip.audio_role==='voice')){button.textContent='';button.setAttribute('aria-label',clip.title||'Озвучка');}
      if(clip.kind==='audio'){enableMusicMove(button,clip,lane);drawAudioWaveform(button,clip);addAudioTrimHandles(button,clip,lane);addAudioLoopButton(lane,clip,layer);}
      if(typeof streamWorkspaceMode==='function'&&streamWorkspaceMode()&&clip.kind==='video'&&!clip.stream_looped&&(layer.clips||[]).length===1&&!state.expandedGroup){
        const loop=document.createElement('button');loop.type='button';loop.className='stream-clip-loop';loop.textContent='Зациклити';loop.title='Підготувати луп і додати повтор на цей шар';loop.setAttribute('aria-label','Зациклити відео');
        loop.style.left=`clamp(0px, ${((seconds(clip.start)+seconds(clip.duration)-timelineOrigin())/total*100)}%, calc(100% - 88px))`;
        loop.onclick=async event=>{event.stopPropagation();loop.disabled=true;try{await api(`/api/projects/${encodeURIComponent(state.project.id)}/stream-media`,'POST',{operation:'loop',asset_id:clip.asset_id,timeline_clip_id:clip.id,overlap:Math.min(1,seconds(clip.duration)/4)});status('Готуємо луп відео…');watchStreamMedia(state.project.id);}catch(error){loop.disabled=false;status(error.message,true);}};
        lane.append(loop);
      }
      if(clip.transition?.type && clip.transition.type!=='cut'){const marker=document.createElement('span');marker.className='transition-marker';marker.textContent='◊';marker.title=`Плавний перехід ${clip.transition.duration || .3} с`;marker.style.left=(seconds(clip.start)+seconds(clip.duration))/total*100+'%';marker.style.top=(1+slot*slotHeight)+'px';lane.append(marker);}
    }
    const visual=[...(layer.clips || [])].filter(c=>c.kind!=='audio').sort((a,b)=>Number(a.start)-Number(b.start));
    if(stream&&!state.expandedGroup&&visual.length>=2&&visual.length===(layer.clips||[]).length&&visual.every(c=>c.kind==='video'&&c.stream_looped&&c.asset_id===visual[0].asset_id)){
      const last=visual[visual.length-1],end=seconds(last.start)+seconds(last.duration),audioEnd=Math.max(0,...universalClips().filter(c=>c.kind==='audio').map(c=>seconds(c.start)+seconds(c.duration)));
      if(audioEnd-end>=.1 || (seconds(last.duration)<seconds(visual[0].duration)-.01 && Math.abs(audioEnd-end)<.1)){const fill=document.createElement('button');fill.type='button';fill.className='stream-clip-loop stream-fill';fill.textContent=audioEnd-end>=.1?'Заповнити':'Вирівняти';fill.title='Підігнати повтори до кінця музики';fill.style.left=`clamp(0px, calc(${(end-timelineOrigin())/total*100}% + 6px), calc(100% - 88px))`;fill.onclick=async event=>{event.stopPropagation();fill.disabled=true;try{await api(`/api/projects/${encodeURIComponent(state.project.id)}/stream-media`,'POST',{operation:'fill_loop',layer_id:layer.id});status('Підганяємо повтори до кінця музики…');watchStreamMedia(state.project.id);}catch(error){fill.disabled=false;status(error.message,true);}};lane.append(fill);}
    }
    for(let i=1;i<visual.length;i++)if(Math.abs(Number(visual[i-1].start)+Number(visual[i-1].duration)-Number(visual[i].start))<=1/Number(state.project.fps||25)+.001)transitionJoinMarker(lane,'clip:'+visual[i-1].id,'clip:'+visual[i].id,Number(visual[i].start));
    lane.style.height=(Math.max(1,occupiedUntil.length)*slotHeight)+'px';
    lane.addEventListener('click',event=>{if(event.target!==lane)return;clearTransitionSelection();state.activeLayer=layer.id;state.selected=null;state.playhead=layerTime(event,lane);selectTimelineIds((layer.clips || []).map(clip=>clip.id),event.metaKey||event.ctrlKey||event.shiftKey);renderPreview();});
    lane.addEventListener('dragover',event=>{if(['application/x-videostudio-asset','application/x-videostudio-clip'].some(type=>event.dataTransfer.types.includes(type))){event.preventDefault();lane.classList.add('drop-lane');}});
    lane.addEventListener('dragleave',event=>{if(!lane.contains(event.relatedTarget))lane.classList.remove('drop-lane');});
    lane.addEventListener('drop',event=>dropOnUniversalLane(event,lane));
    row.append(heading,lane);tracks.append(row);
  }
  // a stream with its music alone still offers its video row: «＋ Додати відео» makes the layer when the video comes
  // (user, 4 December 2026: «хай додає коли ролик додаю»)
  if(typeof streamWorkspaceMode==='function'&&streamWorkspaceMode()&&!state.expandedGroup&&!layers().some(streamPictureLayer)){
    const row=document.createElement('div');row.className='track-row universal-row stream-layer-row';
    const heading=document.createElement('div');heading.className='layer-heading stream-layer-heading';
    const add=document.createElement('button');add.type='button';add.className='stream-layer-add';add.textContent='＋ Додати відео';
    const file=document.createElement('input');file.type='file';file.accept='video/*';file.hidden=true;const pid=state.project.id;
    const take=chosen=>{if(!chosen||state.project?.id!==pid||add.disabled)return;add.disabled=true;
      addStreamVideo(chosen,pid,null).catch(error=>status(error.message,true)).finally(()=>{add.disabled=false;});};
    add.addEventListener('click',event=>{event.stopPropagation();file.click();});
    file.addEventListener('change',()=>{const chosen=file.files?.[0];file.value='';take(chosen);});
    if(typeof streamVideoDropTarget==='function'){streamVideoDropTarget(add,take);}
    const lane=document.createElement('div');lane.className='track-lane universal-lane';lane.style.width=width+'px';
    if(typeof streamVideoDropTarget==='function')streamVideoDropTarget(lane,take);
    heading.append(add,file);row.append(heading,lane);tracks.prepend(row);
  }
  for(const entry of soundRows.sort((a,b)=>(a.soundFamily==='sfx')-(b.soundFamily==='sfx')))tracks.append(soundLane(entry));
}

async function dropOnUniversalLane(event,lane){
  event.preventDefault();lane.classList.remove('drop-lane');
  try{const layerId=lane.dataset.layerId,start=layerTime(event,lane);const moved=event.dataTransfer.getData('application/x-videostudio-clip');if(moved){await action('move_clip',{clip_id:moved,to_layer_id:layerId,start},'Кліп перенесено на шар.');state.selected=moved;state.activeLayer=layerId;renderTimeline();renderInspector();return;}
    const raw=event.dataTransfer.getData('application/x-videostudio-asset');if(raw){const data=JSON.parse(raw),asset=state.assets.find(item=>item.id===data.id);if(asset)await useAsset(asset,undefined,{layerId,start,autoAdd:true});}
  }catch(error){status(error.message,true);}
}

async function dropOnUniversalClip(event,clipId){
  event.preventDefault();event.stopPropagation();event.currentTarget.classList.remove('drop-target');
  try{const transition=event.dataTransfer.getData('application/x-videostudio-transition');if(transition){status('\u041f\u0435\u0440\u0435\u0445\u0456\u0434 \u0441\u043b\u0456\u0434 \u043f\u0435\u0440\u0435\u0442\u044f\u0433\u043d\u0443\u0442\u0438 \u0441\u0430\u043c\u0435 \u043d\u0430 \u0441\u0442\u0438\u043a \u043a\u0430\u0434\u0440\u0456\u0432.',true);return;}
    const raw=event.dataTransfer.getData('application/x-videostudio-asset');if(raw){const data=JSON.parse(raw),asset=state.assets.find(item=>item.id===data.id);if(asset)await useAsset(asset,clipId,{replace:true});}
  }catch(error){status(error.message,true);}
}

function renameUniversalLayer(layer){modal('Назва шару',`<label>Назва<input id="layer-new-name" type="text" maxlength="80" value="${esc(layer.name)}"></label>`,[{label:'Зберегти',primary:true,run:async()=>{try{const name=$('layer-new-name').value.trim();if(!name)throw new Error('Введіть назву шару.');await action('update_layer',{layer_id:layer.id,name},'Назву шару збережено.');closeModal();}catch(error){status(error.message,true);}}}]);}
function removeUniversalLayer(layer){const count=(layer.clips || []).length;modal('Прибрати шар',`<p>Шар «${esc(layer.name)}» містить ${count} кліпів. Дію можна скасувати кнопкою «Скасувати дію» після видалення.</p>`,[{label:'Прибрати шар',primary:true,run:async()=>{try{await action('remove_layer',{layer_id:layer.id},'Шар прибрано.');state.activeLayer=activeLayer()?.id;state.selected=null;closeModal();renderProject();}catch(error){status(error.message,true);}}}]);}

async function useUniversalAsset(asset, clipId, options={}){
  const target=clipId && universalClips().find(clip=>clip.id===clipId);
  const kind=asset.kind==='photo'?'image':asset.kind;
  if(target && (options.replace || state.replaceMode || target.kind===kind)){
    if(target.kind!==kind){status('Для заміни виберіть матеріал того самого типу. Інший матеріал перетягніть на шар.',true);return;}
    await action('replace_clip_asset',{clip_id:target.id,asset_id:asset.id},`Матеріал кліпу «${clipLabel(target)}» замінено.`);
    state.replaceMode=false;state.selected=target.id;renderInspector();return;
  }
  const layerId=options.layerId || activeLayer()?.id;
  if(!layerId)throw new Error('Спершу створіть шар.');
  const start=Number.isFinite(options.start)?options.start:state.playhead;
  const mediaDuration=Number(asset.duration);
  const clipDuration=Number.isFinite(mediaDuration)&&mediaDuration>.1 ? Math.min(mediaDuration,kind==='audio'?36000:20) : 5;
  const before=new Set(universalClips().map(clip=>clip.id));
  await action('add_clip',{layer_id:layerId,kind,asset_id:asset.id,start,duration:clipDuration,...(kind==='video'&&typeof streamWorkspaceMode==='function'&&streamWorkspaceMode()?{volume:1}:{}),title:asset.name || 'Матеріал'},`Матеріал «${asset.name || 'Кліп'}» додано на універсальний шар.`);
  const added=universalClips().find(clip=>!before.has(clip.id));
  if(added){state.selected=added.id;state.activeLayer=layers().find(layer=>layer.clips.some(clip=>clip.id===added.id))?.id;renderTimeline();renderInspector();}
}

function easedProgress(value,mode){const p=Math.max(0,Math.min(1,value));return mode==='ease_in'?p*p*p:mode==='ease_out'?1-Math.pow(1-p,3):mode==='ease_in_out'?p*p*(3-2*p):p;}

let legacyNeighborToken='',legacyNeighbors=new Map();
function legacyAdjacent(clip){
  const token=state.project?.id+':'+state.project?.revision;
  if(token!==legacyNeighborToken){legacyNeighborToken=token;legacyNeighbors=new Map();const ordered=universalClips().filter(c=>c.kind!=='audio').sort((a,b)=>Number(a.start)-Number(b.start));for(let i=0;i<ordered.length;i++)legacyNeighbors.set(ordered[i].id,{previous:ordered[i-1],next:ordered[i+1]});}
  return legacyNeighbors.get(clip.id)||{};
}

// One property's keyframes as the export reads them (engine/render.py scalar_value): a first keyframe later than 0
// starts from the clip's own value at 0, a keyframe at 0 wins over that value (the preview used to show the clip's
// own value on the first frame), and the value holds after the last keyframe.
// The points are worked out once per clip object and property (a new project answer brings new clip objects); the caller
// only reads them. A clip without keyframes needs no lookup at all.
function keyframePoints(clip,key,base){
  if(!clip.keyframes?.length)return [];
  const cache=keyframePoints.cache||(keyframePoints.cache=new WeakMap());
  let own=cache.get(clip);if(!own||own.source!==clip.keyframes)cache.set(clip,own={source:clip.keyframes});
  const slot=key+':'+base;if(own[slot])return own[slot];
  const known=clip.keyframes.filter(point=>key in point&&Number.isFinite(Number(point[key]))).map(point=>({time:Number(point.time),value:Number(point[key])})).sort((a,b)=>a.time-b.time);
  if(known.length&&known[0].time>1e-9)known.unshift({time:0,value:base});
  return own[slot]=known;
}
// The picture a motion-code clip pins its elements to (info.pin, info.onPhoto in motion-code.js): the largest picture of
// its frame group, its blurred backing and accents left out; the same choice as motion_code.follow_of on the server.
function codeFollow(clip){
  const memo=codeFollow.memo||(codeFollow.memo=new WeakMap());
  const project=state.project;if(!project)return null;
  let own=memo.get(project);if(!own)memo.set(project,own=new Map());
  if(own.has(clip.id))return own.get(clip.id);
  const group=(project.scene_groups||[]).find(g=>(g.clip_ids||[]).includes(clip.id));
  const clips=new Map((project.tracks||[]).flatMap(t=>t.clips||[]).map(c=>[c.id,c]));
  let best=null,area=-1;
  for(const id of group?.clip_ids||[]){
    const c=clips.get(id),title=String(c?.title||'').toLowerCase();
    if(!c||id===clip.id||!['image','video'].includes(c.kind)||c.content_type||c.frame_background||title.includes('чорний фон')||title.includes(' фон')||title.includes('акцент'))continue;
    const size=Number(c.width??1)*Number(c.height??1);if(size>area+1e-9){area=size;best=c;}
  }
  own.set(clip.id,best);return best;
}
function keyframeValue(clip,key,base,local){
  const known=keyframePoints(clip,key,base);
  if(!known.length)return base;
  if(local<=known[0].time)return known[0].value;
  for(let i=1;i<known.length;i++)if(local<known[i].time){const a=known[i-1],b=known[i];return a.value+(b.value-a.value)*easedProgress((local-a.time)/(b.time-a.time),clip.easing);}
  return known.at(-1).value;
}
function animatedValues(clip,local,grouped=false){
  const base={x:Number(clip.x ?? .5),y:Number(clip.y ?? .5),scale:Number(clip.scale ?? 1),opacity:Number(clip.opacity ?? 1)};
  const values={...base};
  for(const key of ['x','y','scale','opacity'])values[key]=keyframeValue(clip,key,base[key],local);
  const preset=clip.preset || 'none';const d=Math.max(.1,Number(clip.preset_duration || .6));const length=seconds(clip.duration);
  const incoming=easedProgress(local/d,clip.easing),outgoing=easedProgress((length-local)/d,clip.easing);
  if(preset==='fade_in')values.opacity*=incoming;
  if(preset==='fade_out')values.opacity*=outgoing;
  if(preset==='slide_in')values.x+=1-incoming;
  if(preset==='slide_out')values.x-=1-outgoing;
  if(preset==='zoom_in'&&!clip.keyframes?.some(point=>'scale' in point)){values.scale*=.8+.2*incoming;values.opacity*=easedProgress(local/(d/2),clip.easing);}
  if(preset==='pop'&&!clip.keyframes?.some(point=>'scale' in point)){values.scale*=local<d/2?.7+.42*easedProgress(local/(d/2),clip.easing):1.12-.12*easedProgress((local-d/2)/(d/2),clip.easing);values.opacity*=easedProgress(local/(d/2),clip.easing);}
  const {previous,next}=legacyAdjacent(clip);
  if(previous && previous.transition?.type!=='cut'){
    const d=Math.max(.1,seconds(previous.transition?.duration)),overlap=seconds(previous.start)+seconds(previous.duration)-seconds(clip.start);
    if(overlap>=d-.05 || Math.abs(overlap)<=.05){
      if(previous.transition?.type==='crossfade')values.opacity*=easedProgress(local/d,clip.easing);
      if(previous.transition?.type==='swipe')values.x+=1-easedProgress(local/d,clip.easing);
    }
  }
  if(next && Math.abs(seconds(clip.start)+length-seconds(next.start))<=.05){
    const d=Math.max(.1,seconds(clip.transition?.duration));
    if(clip.transition?.type==='crossfade')values.opacity*=easedProgress((length-local)/d,clip.easing);
    if(clip.transition?.type==='swipe')values.x-=1-easedProgress((length-local)/d,clip.easing);
  }
  return transitionValues(clip,local,values,grouped);
}

// Stretches of the video where no scene frame is placed; the export shows an empty screen there.
// Scene groups define the montage when they exist, so a channel badge running the whole length does not hide a hole.
function visualGaps(){
  return memoForProject('visualGaps',()=>{
    if(!isUniversal())return [];
    const fps=Number(state.project.fps || 25),frame=time=>Math.floor(Number(time)*fps+.5+1e-8);
    const groups=sceneGroups().filter(group=>group.role!=='overlay');
    const sceneIds=groups.length?new Set(groups.flatMap(group=>group.clip_ids)):null;
    const spans=universalClips().filter(clip=>clip.kind!=='audio'&&(!sceneIds||sceneIds.has(clip.id))).map(clip=>[frame(clipRenderStart(clip)),frame(clipRenderEnd(clip))]).sort((a,b)=>a[0]-b[0]);
    // Export rounds the output length upward and holds the final composition
    // through a fractional audio sample (engine/render.py timeline_plan).
    const total=Math.ceil(Number(duration())*fps-1e-8),gaps=[];let covered=0;
    if(!spans.length)return [];
    for(const [start,end] of spans){if(start>covered)gaps.push({start:covered/fps,end:start/fps});covered=Math.max(covered,end);}
    if(total-covered>1)gaps.push({start:covered/fps,end:total/fps});
    return gaps;
  });
}
function renderTimelineGaps(){
  const marks=document.querySelector('.time-ruler-marks');if(!marks)return;
  const origin=timelineOrigin(),span=timelineSpan();
  for(const gap of visualGaps()){
    const start=Math.max(gap.start,origin),end=Math.min(gap.end,origin+span);if(end<=start)continue;
    const mark=document.createElement('div');mark.className='timeline-gap';
    mark.style.left=((start-origin)/span*100)+'%';mark.style.width=((end-start)/span*100)+'%';
    mark.title=`Немає кадру: ${clock(gap.start)}–${clock(gap.end)}`;marks.prepend(mark);
  }
}

// What a preview node is made from: a node made from other things is built again. Kept per clip object, so the long
// text_words and code of a clip are not turned into a string on every screen refresh.
function previewSourceSignature(clip,url){
  const cache=previewSourceSignature.cache||(previewSourceSignature.cache=new WeakMap());
  let own=cache.get(clip);
  if(!own)cache.set(clip,own=JSON.stringify([clip.kind,clip.content_type,clip.asset_id,clip.text,clip.text_words,clip.font_family,clip.font_weight,clip.font_size,clip.word_entrance?.type,clip.code,clip.code_assets]));
  return own+'|'+url;
}
// The channel's plate and logo (overlay groups): the preview and the transition layers keep them on top.
function previewBrandIds(){return memoForProject('previewBrandIds',()=>new Set(sceneGroups().filter(g=>g.role==='overlay').flatMap(g=>g.clip_ids)));}
function removePreviewNode(node){node.querySelectorAll('video').forEach(video=>{video.pause();video.removeAttribute('src');video.load();});node._trails?.forEach(trail=>trail.node.remove());node.remove();}
function renderUniversalPreview(){
  const composition=$('preview-composition'),placeholder=$('preview-placeholder');
  $('preview-video').pause();$('preview-video').hidden=true;$('preview-image').hidden=true;$('preview-overlay').style.display='none';
  // Kept per layers() function as well: the Razgon live view swaps it to draw only the overlay layers.
  const byLayers=memoForProject('visualSpans',()=>new WeakMap());
  if(!byLayers.has(layers))byLayers.set(layers,(()=>{
    const order=new Map(),spans=[];
    for(const layer of layers())for(const clip of layer.clips || []){
      if(clip.kind==='audio'||layer.hidden)continue;   // a row switched off with its eye is not drawn, as in the export
      order.set(clip.id,order.size);spans.push({clip,start:clipRenderStart(clip),end:clipRenderEnd(clip)});
    }
    return {order,spans};
  })());
  const visible=[],prepared=[],{order,spans}=byLayers.get(layers);
  // The pictures end on a frame boundary and the voice may run a few milliseconds longer; the export holds its last picture
  // through that tail, so the preview does too instead of an empty screen at the very end (user, 31 October 2026: «не надо,
  // чтобы такое было… не понимаю, так будет рендериться с этой черной штукой или нет»). A real gap stays visible.
  const frame=1/(Number(state.project?.fps) || 25),tail=spans.reduce((last,span)=>Math.max(last,span.end),0),end=timelineOrigin()+timelineSpan();
  const now=tail>0&&state.playhead>=tail&&end-tail<frame-1e-6?tail-frame/2:state.playhead;
  const startOfRepeat=timelineOrigin(),endOfRepeat=startOfRepeat+timelineSpan();
  for(const {clip,start,end} of spans){
    if(now>=start&&now<end)visible.push(clip);
    if((now>=start-1.5&&now<end) || (repeatTimeline && state.playing && now>=endOfRepeat-1.5 && start<=startOfRepeat && end>startOfRepeat))prepared.push(clip);
  }
  const needed=new Set(prepared.map(clip=>clip.id)),shown=new Set(visible.map(clip=>clip.id));
  const brandIds=previewBrandIds();
  const foregroundZ=Math.max(0,...prepared.filter(clip=>!brandIds.has(clip.id)).map(clip=>order.get(clip.id)*4))+2;
  for(const [id,node] of state.previewNodes)if(!needed.has(id)){removePreviewNode(node);state.previewNodes.delete(id);}
  for(const clip of prepared){
      const asset=assetById(clip.asset_id);
      let url=asset?.preview_url || asset?.media_url || asset?.url;
      if(streamBufferedVideo(clip)&&seconds(clip.duration)<=20&&url?.startsWith('/api/projects/')&&url.endsWith('/file'))url+='?loop_preview=1';
      const sourceSignature=previewSourceSignature(clip,url);
      let existing=state.previewNodes.get(clip.id);
      if(existing&&existing._sourceSignature!==sourceSignature){removePreviewNode(existing);state.previewNodes.delete(clip.id);existing=null;}
      if(!existing){
      const wrapper=document.createElement('div');wrapper.className='composition-clip';wrapper.dataset.clipId=clip.id;
      wrapper._sourceSignature=sourceSignature;
      let element;
      const mediaKind=clip.kind==='animation'?(clip.content_type==='image'?'image':clip.content_type==='text'?'text':clip.content_type==='gradient'?'gradient':clip.content_type==='capcut_effect'?'capcut':clip.content_type==='code'?'code':'shape'):clip.kind;
      if(mediaKind==='capcut')element=capcutEffectElement(clip);
      // motion design written as code draws on a canvas the size of the film (frontend/motion-code.js)
      else if(mediaKind==='code'){element=document.createElement('canvas');element.className='composition-code';element.width=Number(state.project?.width)||1920;element.height=Number(state.project?.height)||1080;window.MotionCode?.loadFonts(clip.code||'');}
      else if(mediaKind==='gradient'){element=document.createElement('canvas');element.className='composition-gradient';element.width=320;element.height=180;}
      else if(mediaKind==='image'){element=document.createElement('img');element.decoding='async';element.fetchPriority=shown.has(clip.id)?'high':'low';element.alt='';}
      else if(mediaKind==='video'){element=document.createElement('video');element.muted=true;element.playsInline=true;element.preload='auto';element.addEventListener('loadedmetadata',()=>{const isLoopStart=repeatTimeline && state.playing && state.playhead>=endOfRepeat-1.5 && clipRenderStart(clip)<=startOfRepeat && clipRenderEnd(clip)>startOfRepeat;const target=Number(clip.trim_start||0)+Math.max(0,(isLoopStart?startOfRepeat:state.playhead)-Number(clip.start));if(target>0)element.currentTime=Math.min(target,element.duration);},{once:true});}
      else if(mediaKind==='text'){element=document.createElement('div');element.className='composition-text';element.textContent=clip.text || clip.title || '';element.style.color=clip.color || '#ffffff';}
      else {element=document.createElement('div');element.className='composition-shape';element.style.background=clip.color || '#f0b429';}
      if(mediaKind==='text' && clip.text_words?.length){
        element.replaceChildren();element.style.display='block';element.style.padding='0';element.style.position='relative';element.style.textShadow='none';
        for(const word of timedTextUnits(clip)){const span=document.createElement('span');span.textContent=word.text;span.dataset.wordStart=word.start;Object.assign(span.style,{position:'absolute',left:(word.x*100)+'%',top:(word.y*100)+'%',width:(word.width*100)+'%',height:(word.height*100)+'%',transform:'translate(-50%,-50%)',display:'grid',placeItems:'center',whiteSpace:'pre',opacity:'0'});if(clip.word_entrance?.type.includes('blur')){span.replaceChildren();for(const name of ['sharp','blur']){const child=document.createElement('span');child.className='word-'+name;child.textContent=word.text;Object.assign(child.style,{position:'absolute',inset:'0',display:'grid',placeItems:'center'});span.append(child);}}element.append(span);}
      }
      // a picture or video whose file is gone (its episode folder was deleted) says so instead of a blank box
      // the channel's plate or logo lies over the whole film: a missing one simply goes, it must not cover the picture
      // (the live Razgon view under it among others)
      if(element.tagName==='IMG'||element.tagName==='VIDEO'){
        const missing=()=>{
        const overlay=/Логотип|Плашка/.test(clip.title || '')||sceneGroups().some(group=>group.role==='overlay'&&(group.clip_ids || []).includes(clip.id));
        if(overlay){wrapper.classList.add('media-gone');return;}
        wrapper.classList.add('media-missing');wrapper.dataset.missing='Файл видалено разом із папкою випуску';};
        element.addEventListener('error',missing,{once:true});
        if(url){element.src=url;if(element.tagName==='IMG')element.decode().catch(()=>{});}else missing();
      }
      // the parts the frame loop touches, found once instead of by a selector on every screen refresh
      wrapper._image=element.tagName==='IMG'?element:null;wrapper._video=element.tagName==='VIDEO'?element:null;
      wrapper._loop=element.querySelector?.('video.capcut-loop')||null;wrapper._text=mediaKind==='text'?element:null;
      wrapper._gradient=mediaKind==='gradient'?element:null;wrapper._code=mediaKind==='code'?element:null;
      wrapper.append(element);composition.append(wrapper);state.previewNodes.set(clip.id,wrapper);
      }
      const node=state.previewNodes.get(clip.id),incoming=transitionInfo(clip).incoming;
      const inSpan=incoming&&joinFrames(incoming),foreground=clip.kind==='text' && clip.text_role==='full_frame' && incoming && now>=inSpan.seam && now<inSpan.seam+inSpan.duration;
      node.style.zIndex=String(foreground?foregroundZ:order.get(clip.id)*4);node.hidden=!shown.has(clip.id);
      // an effect is there from its frame's first moment: its loop is laid out and running, unseen, before the frame
      // comes, instead of starting to load when the frame is already on screen (user, 25 November 2026: «ефект… появляється
      // десь через мікросекунди… має від початку до кінця бути»)
      if(clip.content_type==='capcut_effect'&&node.hidden){const loop=node._loop;node.hidden=false;node.style.visibility='hidden';
        if(loop){if(state.playing){if(loop.paused)loop.play().catch(()=>{});}else if(loop.readyState>=1&&loop.currentTime>.05)loop.currentTime=0;}}
      else if(clip.content_type==='capcut_effect')node.style.visibility='';
      if(node._image)node._image.fetchPriority=node.hidden?'low':'high';
      if(foreground)node.dataset.transitionForeground='true';else delete node.dataset.transitionForeground;
      if(node.hidden){node._trails?.forEach(trail=>trail.node.hidden=true);const video=node._video||node._loop;if(video&&!video.paused)video.pause();}
  }
  // a frame group in a fade is drawn inside one box with the group's opacity (transitionGroup), each layer at full
  // strength in it, so the layers under it do not show through the ones above
  const groupBoxes=state.previewGroups||(state.previewGroups=new Map()),usedGroups=new Map();
  for(const clip of prepared){
    const node=state.previewNodes.get(clip.id);if(!node)continue;
    const group=shown.has(clip.id)?transitionGroup(clip,now):null;
    if(group){
      let box=groupBoxes.get(group.key);
      if(!box||!box.isConnected||box.parentNode!==composition){box?.remove();box=document.createElement('div');box.className='composition-group';Object.assign(box.style,{position:'absolute',inset:'0',pointerEvents:'none'});composition.append(box);groupBoxes.set(group.key,box);}
      if(node.parentNode!==box)box.append(node);
      const used=usedGroups.get(group.key)||{box,alpha:group.alpha,z:0};used.z=Math.max(used.z,Number(node.style.zIndex)||0);usedGroups.set(group.key,used);
    }else if(node.parentNode!==composition)composition.append(node);
  }
  for(const [key,box] of groupBoxes){const used=usedGroups.get(key);if(!used){if(box.parentNode===composition)for(const child of [...box.children])composition.append(child);box.remove();groupBoxes.delete(key);continue;}box.style.zIndex=String(used.z);box.style.opacity=String(Math.max(0,Math.min(1,used.alpha)));}
  composition.hidden=!visible.length;placeholder.hidden=!!visible.length;
  if(!visible.length)placeholder.textContent=duration()?'На цій позиції немає візуального кліпу':'Додайте матеріал на шар';
  const frameWidth=composition.clientWidth,frameHeight=composition.clientHeight;   // read once: a read after the style writes below forces a layout per clip
  // An upcoming video starts playing, hidden and muted, half a second before it shows: started only when it came into a
  // transition, it stood on its first frame while the browser began playback (user, 26 November 2026: «на момент переходу
  // там зафразилось… в відео нема проблем»)
  for(const {clip,start} of spans){
    if(clip.kind!=='video'||shown.has(clip.id))continue;
    const video=state.previewNodes.get(clip.id)?._video;if(!video||!Number.isFinite(video.duration))continue;
    const loopStart=repeatTimeline&&state.playing&&now>=endOfRepeat-1.5&&start<=startOfRepeat&&clipRenderEnd(clip)>startOfRepeat;
    const soon=state.playing&&start-now<=.5&&start>now,target=seconds(clip.trim_start)+(now-seconds(clip.start));
    if(loopStart){const first=Math.max(0,seconds(clip.trim_start)+startOfRepeat-seconds(clip.start));if(!video.paused)video.pause();if(!video.seeking&&Math.abs(video.currentTime-first)>.025)video.currentTime=Math.min(first,video.duration);if(clip.stream_looped)primeLoopVideo(video,clip);}
    else if(soon&&clip.stream_looped){primeLoopVideo(video,clip);}
    else if(soon&&target>=0&&target<video.duration-.05){
      video.muted=true;
      if(!video.seeking&&Math.abs(video.currentTime-target)>.15)video.currentTime=target;
      if(video.paused)video.play().catch(()=>{});
    }else if(!video.paused&&!soon)video.pause();
  }
  for(const clip of visible){
    const wrapper=state.previewNodes.get(clip.id);if(!wrapper)continue;
    const local=now-seconds(clip.start),values=animatedValues(clip,local,true);
    // the box stands at the clip's own place and its motion goes into the transform on the compositor, in fractions of
    // a pixel: left/top moved by whole pixels, so a slow drift stood still and then jumped a pixel, a jerky zoom (user,
    // 25 November 2026: «рвана анімація приближення… немає такої якості, плавності»; Antropov's frame 38)
    const baseX=Number(clip.x ?? .5),baseY=Number(clip.y ?? .5),moving=(clip.keyframes||[]).length>0||values.x!==baseX||values.y!==baseY;
    // what does not move with time is written when the clip, the frame's size or the picture's own size changed, not on every
    // screen refresh (each write is a style recalculation of the node)
    const contrastLayer=layers().find(layer=>(layer.clips||[]).some(item=>item.id===clip.id)),tone=contrastLayer?.tone_enabled&&Object.values(contrastLayer.tone||{}).some(Boolean)?contrastLayer.tone:null,contrast=contrastLayer?.contrast_enabled?Number(contrastLayer.contrast_amount ?? 1.15):1,brightness=contrastLayer?.brightness_enabled?Number(contrastLayer.brightness_amount ?? 1):1,sharpness=contrastLayer?.sharpness_enabled?Number(contrastLayer.sharpness_amount ?? 0):0;
    const text=wrapper._text,image=wrapper._image,look=frameWidth+'|'+(image?image.naturalWidth+'x'+image.complete:'')+'|'+contrast+'|'+brightness+'|'+sharpness+'|'+JSON.stringify(tone);
    if(wrapper._styledClip!==clip||wrapper._styledLook!==look){
      wrapper._styledClip=clip;wrapper._styledLook=look;
      wrapper.style.left=(baseX*100)+'%';wrapper.style.top=(baseY*100)+'%';
      // a fill over the whole frame (a colour, a gradient, a CapCut effect) reaches 2 px past every edge: laid exactly on
      // the frame, its edge fell between screen pixels and the layer under it showed as a thin line at the frame's side
      // (user, 2 December 2026: «з лівої сторони лінія… і з правої сторони по кінцях»)
      const bleed=clip.kind==='animation'&&!['image','text','code'].includes(clip.content_type)&&Number(clip.width ?? 1)>=1&&Number(clip.height ?? 1)>=1;
      wrapper.style.width=bleed?`calc(${Number(clip.width ?? 1)*100}% + 4px)`:(Number(clip.width ?? 1)*100)+'%';wrapper.style.height=bleed?`calc(${Number(clip.height ?? 1)*100}% + 4px)`:(Number(clip.height ?? 1)*100)+'%';
      if(text && clip.font_size){text.style.fontSize=(Number(clip.font_size)*frameWidth/Number(state.project.width))+'px';text.style.textShadow='none';if(!clip.text_words?.length)text.style.whiteSpace='pre-wrap';}
      applyGraphicStyle(wrapper,clip,frameWidth);
      if(contrast!==1){const media=wrapper.querySelector('img,video,canvas');if(media)media.style.filter=(media.style.filter==='none'?'':media.style.filter+' ')+layerContrastFilter(contrast);}
      if(brightness!==1){const media=wrapper.querySelector('img,video,canvas');if(media)media.style.filter=(!media.style.filter||media.style.filter==='none'?'':media.style.filter+' ')+`brightness(${brightness})`;}
      if(sharpness>0){const media=wrapper.querySelector('img,video,canvas');if(media)media.style.filter=(!media.style.filter||media.style.filter==='none'?'':media.style.filter+' ')+layerSharpnessFilter(sharpness);}
      if(tone){const media=wrapper.querySelector('img,video,canvas');if(media)media.style.filter=(!media.style.filter||media.style.filter==='none'?'':media.style.filter+' ')+layerToneFilter(tone,frameWidth/Number(state.project.width||1920));}
    }
    // a moving text is one layer the compositor scales: drawn anew at every scale, its glyphs snapped to whole pixels and
    // the text shook (user, 2 December 2026, Karl frame 3: «текст… дрожить… округляються ці пікселі»)
    const layered=text&&moving?'transform':'';if(wrapper.style.willChange!==layered)wrapper.style.willChange=layered;
    wrapper.style.opacity=String(Math.max(0,Math.min(1,values.opacity)));
    wrapper.style.transform=moving?`translate(-50%, -50%) translate3d(${((values.x-baseX)*frameWidth).toFixed(3)}px, ${((values.y-baseY)*frameHeight).toFixed(3)}px, 0) scale(${Math.max(.05,values.scale)})`
      :`translate(-50%, -50%) scale(${Math.max(.05,values.scale)})`;
    if(text && clip.text_words?.length)for(const word of text.children)applyWordEntrance(word,Number(word.dataset.wordStart),clip,local,frameWidth);
    renderMotionTrails(wrapper,clip,local,frameWidth,frameHeight);
    const gradientCanvas=wrapper._gradient;if(gradientCanvas)drawGradient(gradientCanvas,clip.gradient,local);
    const codeCanvas=wrapper._code;
    if(codeCanvas&&window.MotionCode){const error=MotionCode.paint(codeCanvas,clip.code||'',Math.min(Math.max(0,local),Math.max(0,(Number(clip.duration)||0)-1/(Number(state.project?.fps)||25))),{duration:Number(clip.duration)||0,fps:Number(state.project?.fps)||25,words:clip.code_words||[],assets:codeAssetUrls(clip),follow:codeFollow(clip),self:clip});
      if(error!==codeCanvas._error){codeCanvas._error=error;wrapper.dataset.codeError=error||'';if(error)console.warn('Моушн-код «'+(clip.title||'')+'»: '+error);}}
    if(clip.content_type==='capcut_effect')syncCapcutEffect(wrapper,clip,local);
    const video=wrapper._video;
    // past the end of its file (a transition going out of the host's HeyGen clip) the video holds its last frame paused:
    // play() on an ended video starts it from the top, and the seek back made the host blink (user, 25 November 2026)
    if(video){
      const target=seconds(clip.trim_start)+local;
      const loop=streamBufferedVideo(clip),hasDuration=Number.isFinite(video.duration);
      if(hasDuration&&(loop?target>=video.duration:target>=video.duration-.05)){
        if(!video.paused)video.pause();
        if(!loop&&!video.seeking&&Math.abs(video.currentTime-(video.duration-.04))>.06)video.currentTime=Math.max(0,video.duration-.04);
        video.muted=true;
      }else{
        const drift=target-video.currentTime,running=state.playing&&!video.paused;
        const tolerance=state.playing&&loop ? .08 : .6/(Number(state.project?.fps)||25);
        if(running&&Math.abs(drift)<=.75){
          video.playbackRate=Math.abs(drift)<(loop ? .08 : .04)?1:Math.max(.8,Math.min(1.25,1+drift));
        }else{
          video.playbackRate=1;
          if(!video.seeking&&hasDuration&&Math.abs(drift)>(running ? .75 : tolerance))video.currentTime=Math.min(Math.max(0,target),video.duration);
        }
        video.muted=loop||state.monitorMuted||clipIsMuted(clip)||Number(clip.volume??0)===0;
        video.volume=Math.max(0,Math.min(1,Number(clip.volume??0)*state.monitorVolume));
        if(state.playing&&video.paused&&!video.seeking)video.play().catch(()=>{});
        if(!state.playing&&!video.paused)video.pause();
      }
    }
  }
  updatePreviewClock();
  renderGraphicTransitionOverlay(composition,now);
  if(typeof renderCapcutTransitionOverlay==='function')renderCapcutTransitionOverlay(composition,now);
  syncStudioAudio();
}

function renderUniversalInspector(){
  if(state.selectedTransition){
    const selected=(state.project?.join_transitions || []).find(join=>join.from_ref===state.selectedTransition.fromRef && join.to_ref===state.selectedTransition.toRef);
    if(selected){renderTransitionInspector(selected);return;}
    state.selectedTransition=null;
  }
  if(state.selectedStack==='scenes'){renderProjectTypography();return;}
  if(state.selectedGroup && !state.selected){renderGroupInspector();return;}
  const box=$('universal-inspector'),selection=universalSelection();
  $('inspector-fields').hidden=true;$('inspector-empty').hidden=true;box.hidden=false;
  if(!selection){box.innerHTML=`<div class="inspector-empty"><strong>${esc(activeLayer()?.name || 'Шар 1')}</strong><p>Універсальний шар для відео, фото, тексту, анімації, озвучки, музики та звукових ефектів. Перетягніть матеріал із медіатеки або виберіть кліп для редагування.</p></div>`;return;}
  const {clip,layer}=selection,visual=clip.kind!=='audio',sound=['audio','video'].includes(clip.kind);
  const transition=clip.transition || {type:'cut',duration:0};
  box.innerHTML=`<div class="universal-properties"><strong>${esc(clipLabel(clip))}</strong><small>${esc(brandText(layer.name))} · ${esc(clipKindLabel(clip.kind))}</small>
    <section><h3>Час</h3><div class="property-grid"><label>На таймлайні, с<input id="u-start" type="number" min="0" step="0.1" value="${seconds(clip.start)}"></label><label>Тривалість, с<input id="u-duration" type="number" min="0.1" step="0.1" value="${seconds(clip.duration)}"></label>${clip.asset_id?`<label>Початок у файлі, с<input id="u-trim" type="number" min="0" step="0.1" value="${seconds(clip.trim_start)}"></label>`:''}</div><button id="u-save-time" class="secondary full" type="button">Застосувати час</button></section>
    ${sound?`<section><h3>Звук</h3><label>Гучність <span id="u-volume-value">${Math.round(Number(clip.volume ?? 1)*100)}%</span><input id="u-volume" type="range" min="0" max="150" value="${Math.round(Number(clip.volume ?? 1)*100)}"></label>${state.project?.audio_gain?.[clip.asset_id]?'<p class="style-note">Голос вирівняно: 100% — стандартний рівень студії (−16 LUFS, піки не вище −1,5 дБ). Правіше голосніше, лівіше тихіше.</p>':''}<button id="u-save-volume" class="secondary full" type="button">Застосувати гучність</button></section>`:''}
    ${visual?`<section><h3>Вигляд і анімація</h3>${['text','animation'].includes(clip.kind)&&clip.kind!=='animation'||clip.content_type==='text'?`<label>Текст<input id="u-text" type="text" value="${esc(clip.text || '')}"></label>`:''}<div class="property-grid"><label>Центр X, %<input id="u-x" type="number" min="-200" max="200" step="1" value="${Math.round(Number(clip.x ?? .5)*100)}"></label><label>Центр Y, %<input id="u-y" type="number" min="-200" max="200" step="1" value="${Math.round(Number(clip.y ?? .5)*100)}"></label><label>Ширина, %<input id="u-width" type="number" min="1" max="400" step="1" value="${Math.round(Number(clip.width ?? 1)*100)}"></label><label>Висота, %<input id="u-height" type="number" min="1" max="400" step="1" value="${Math.round(Number(clip.height ?? 1)*100)}"></label><label>Масштаб, %<input id="u-scale" type="number" min="5" max="800" step="1" value="${Math.round(Number(clip.scale ?? 1)*100)}"></label><label>Прозорість, %<input id="u-opacity" type="number" min="0" max="100" step="1" value="${Math.round(Number(clip.opacity ?? 1)*100)}"></label></div><label>Готова анімація<select id="u-preset"><option value="none">Без анімації</option><option value="fade_in">Поява</option><option value="fade_out">Зникнення</option><option value="slide_in">В'їзд</option><option value="slide_out">Виїзд</option><option value="zoom_in">Наближення</option><option value="pop">Пружна поява</option></select></label><label>Тривалість анімації, с<input id="u-preset-duration" type="number" min="0.1" max="5" step="0.1" value="${Number(clip.preset_duration || .6)}"></label><button id="u-save-look" class="secondary full" type="button">Застосувати вигляд</button></section>
    <section><h3>Ключові кадри</h3><p>Задайте положення, масштаб і прозорість у потрібний момент кліпу.</p><div id="u-keyframes"></div><button id="u-add-keyframe" class="secondary full" type="button">＋ Ключ у поточній позиції</button><button id="u-save-keyframes" class="secondary full" type="button">Зберегти ключі</button></section>
    <section><h3>Перехід після кліпу</h3><div class="property-grid"><label>Тип<select id="u-transition"><option value="cut">Склейка</option><option value="crossfade">Плавний</option><option value="swipe">Зсув</option></select></label><label>Тривалість, с<input id="u-transition-duration" type="number" min="0" max="5" step="0.1" value="${seconds(transition.duration)}"></label></div><button id="u-save-transition" class="secondary full" type="button">Застосувати перехід</button></section>`:''}
    <div class="universal-actions"><button id="u-split" type="button">Розділити</button><button id="u-delete" class="danger trash-button" type="button">${trashIcon}<span>Прибрати кліп</span></button></div></div>`;
  $('u-save-time').addEventListener('click',async()=>{try{const start=Number($('u-start').value),duration=Number($('u-duration').value),trim=Number($('u-trim')?.value || 0);if(!Number.isFinite(start)||start<0||!Number.isFinite(duration)||duration<.1||!Number.isFinite(trim)||trim<0)throw new Error('Перевірте час кліпу.');if(start!==Number(clip.start))await action('move_clip',{clip_id:clip.id,start},'Позицію кліпу збережено.');if(duration!==Number(clip.duration)||trim!==Number(clip.trim_start || 0))await action('trim_clip',{clip_id:clip.id,duration,trim_start:trim},'Тривалість кліпу збережено.');}catch(error){status(error.message,true);}});
  if(sound){$('u-volume').addEventListener('input',event=>$('u-volume-value').textContent=event.target.value+'%');$('u-save-volume').addEventListener('click',()=>action('set_clip_volume',{clip_id:clip.id,volume:Number($('u-volume').value)/100},'Гучність збережено.').catch(()=>{}));}
  if(visual){
    $('u-preset').value=clip.preset || 'none';$('u-transition').value=transition.type || 'cut';
    $('u-save-look').addEventListener('click',()=>{const changes={x:Number($('u-x').value)/100,y:Number($('u-y').value)/100,width:Number($('u-width').value)/100,height:Number($('u-height').value)/100,scale:Number($('u-scale').value)/100,opacity:Number($('u-opacity').value)/100,preset:$('u-preset').value,preset_duration:Number($('u-preset-duration').value)};if($('u-text'))changes.text=$('u-text').value;action('update_clip',{clip_id:clip.id,changes},'Вигляд кліпу збережено.').catch(()=>{});});
    renderKeyframeRows(clip);
    $('u-add-keyframe').addEventListener('click',()=>{const t=Math.min(seconds(clip.duration),Math.max(0,state.playhead-seconds(clip.start)));const row=keyframeRow({time:t,x:Number($('u-x').value)/100,y:Number($('u-y').value)/100,scale:Number($('u-scale').value)/100,opacity:Number($('u-opacity').value)/100});$('u-keyframes').append(row);});
    $('u-save-keyframes').addEventListener('click',()=>{try{const points=[...$('u-keyframes').querySelectorAll('.keyframe-row')].map(row=>({time:Number(row.querySelector('[data-key="time"]').value),x:Number(row.querySelector('[data-key="x"]').value)/100,y:Number(row.querySelector('[data-key="y"]').value)/100,scale:Number(row.querySelector('[data-key="scale"]').value)/100,opacity:Number(row.querySelector('[data-key="opacity"]').value)/100}));action('update_clip',{clip_id:clip.id,changes:{keyframes:points}},'Ключові кадри збережено.').catch(()=>{});}catch(error){status(error.message,true);}});
    $('u-save-transition').addEventListener('click',()=>{const type=$('u-transition').value;action('set_transition',{clip_id:clip.id,type,duration:type==='cut'?0:Number($('u-transition-duration').value)},'Перехід збережено.').catch(()=>{});});
  }
  $('u-split').addEventListener('click',()=>{const start=seconds(clip.start),end=start+seconds(clip.duration),at=state.playhead>start+.05&&state.playhead<end-.05?state.playhead:start+seconds(clip.duration)/2;action('split_clip',{clip_id:clip.id,at},'Кліп розділено.').catch(()=>{});});
  $('u-delete').addEventListener('click',()=>action('delete_clip',{clip_id:clip.id},'Кліп прибрано.').then(()=>{state.selected=null;renderTimeline();renderInspector();}).catch(()=>{}));
  renderGraphicControls(clip,box);
  renderGradientControls(clip,box);
  if($('u-transition'))$('u-transition').closest('section').hidden=true;
}

function keyframeRow(point){
  const row=document.createElement('div');row.className='keyframe-row';
  for(const [key,label,scale] of [['time','с',1],['x','X%',100],['y','Y%',100],['scale','Масштаб%',100],['opacity','Видимість%',100]]){
    const field=document.createElement('label');field.textContent=label;const input=document.createElement('input');input.type='number';input.step=key==='time'?'0.1':'1';input.dataset.key=key;input.value=String(Math.round(Number(point[key] ?? (key==='opacity'||key==='scale'?1:0))*scale*10)/10);field.append(input);row.append(field);
  }
  const remove=document.createElement('button');remove.type='button';setTrashButton(remove,'Прибрати ключ',true);remove.addEventListener('click',()=>row.remove());row.append(remove);return row;
}
function renderKeyframeRows(clip){const box=$('u-keyframes');box.replaceChildren();for(const point of clip.keyframes || [])box.append(keyframeRow(point));}

function openUniversalText(){
  const layer=activeLayer();if(!layer){status('Створіть шар.',true);return;}
  modal('Текст на шарі',`<label>Текст<input id="u-new-text" type="text" placeholder="Напишіть фразу"></label><div class="settings-two-column"><label>Початок, с<input id="u-new-start" type="number" min="0" step="0.1" value="${state.playhead.toFixed(1)}"></label><label>Тривалість, с<input id="u-new-duration" type="number" min="0.1" step="0.1" value="4"></label></div><p>Текст з'явиться на «${esc(layer.name)}».</p>`,[{label:'Додати',primary:true,run:async()=>{try{const value=$('u-new-text').value.trim();if(!value)throw new Error('Введіть текст.');await action('add_clip',{layer_id:layer.id,kind:'text',text:value,title:value,start:Number($('u-new-start').value),duration:Number($('u-new-duration').value)},'Текст додано.');closeModal();}catch(error){status(error.message,true);}}}]);
}

function openUniversalAnimation(){
  const layer=activeLayer();if(!layer){status('Створіть шар.',true);return;}
  modal('Анімація на шарі',`<label>Що анімувати<select id="u-animation-kind"><option value="shape">Кольорова форма</option><option value="text">Текст</option></select></label><label>Назва або текст<input id="u-animation-title" type="text" placeholder="Наприклад: важливий факт"></label><label>Колір<input id="u-animation-color" type="color" value="#f0b429"></label><div class="settings-two-column"><label>Початок, с<input id="u-animation-start" type="number" min="0" step="0.1" value="${state.playhead.toFixed(1)}"></label><label>Тривалість, с<input id="u-animation-duration" type="number" min="0.1" step="0.1" value="4"></label></div><label>Рух<select id="u-animation-preset"><option value="fade_in">Поява</option><option value="slide_in">В'їзд</option><option value="zoom_in">Наближення</option><option value="pop">Пружна поява</option><option value="none">Без руху</option></select></label>`,[{label:'Додати',primary:true,run:async()=>{try{const content_type=$('u-animation-kind').value,title=$('u-animation-title').value.trim() || 'Анімація',text=content_type==='text'?title:'';await action('add_clip',{layer_id:layer.id,kind:'animation',content_type,title,text,color:$('u-animation-color').value,start:Number($('u-animation-start').value),duration:Number($('u-animation-duration').value),preset:$('u-animation-preset').value,width:content_type==='shape'?.3:.8,height:content_type==='shape'?.3:.25},'Анімацію додано.');closeModal();}catch(error){status(error.message,true);}}}]);
}

function openUniversalTransition(){selectLibraryTab('transitions');renderTimeline();status('Перетягніть перехід на стик двох сусідніх кадрів.');}

$('add-layer').addEventListener('click',()=>{if(!isUniversal())return;action('add_layer',{},'Шар додано.').then(()=>{state.activeLayer=layers().at(-1)?.id;renderTimeline();renderInspector();}).catch(()=>{});});
$('add-animation').addEventListener('click',()=>{if(isUniversal())openUniversalAnimation();});
// a motion-code clip's pictures: its names to the project's asset files
function codeAssetUrls(clip){
  const result={};
  for(const [name,id] of Object.entries(clip.code_assets||{})){const asset=assetById(id);const url=asset?.media_url||asset?.url||asset?.preview_url;if(url)result[name]=url;}
  return result;
}

// the sounds the studio makes itself, new and random on every press (backend/stream_ambience.py)
const NOISE_SHARE=0.2;   // backend/stream_ambience.NOISE_START
const STREAM_SOUNDS=[['fire','Камін','🔥'],['rain','Дощ','🌧'],['wind','Вітер','🌬'],['waves','Хвилі','🌊']];
function openStreamSoundMenu(anchor,pid,layerId,pickFile){
  closeStackMenu();const menu=document.createElement('div');menu.className='stack-context-menu stream-sound-menu';menu.setAttribute('role','menu');
  const note=document.createElement('p');note.className='stream-sound-note';note.textContent='Згенерувати (щоразу новий варіант)';menu.append(note);
  for(const [kind,label,icon] of STREAM_SOUNDS){const item=document.createElement('button');item.type='button';item.setAttribute('role','menuitem');item.textContent=`${icon} ${label}`;
    item.onclick=async()=>{closeStackMenu();anchor.disabled=true;const was=anchor.textContent;anchor.textContent='Генеруємо…';
      try{const made=await api(`/api/projects/${encodeURIComponent(pid)}/stream-ambience`,'POST',{kind,layer_id:layerId});if(state.project?.id===pid)await refreshCurrentProject();status(made.noise_layer_id?`Камін: тріск і шум окремими доріжками. Шум тихий (${Math.round(made.noise_volume_as_before*NOISE_SHARE*100)}%); як раніше він звучав на ${Math.round(made.noise_volume_as_before*100)}%.`:`${label}: звук додано на таймлайн.`);}
      catch(error){status(error.message,true);}finally{anchor.disabled=false;anchor.textContent=was;}};
    menu.append(item);}
  if(typeof openStreamMusicPicker==='function'){const lib=document.createElement('button');lib.type='button';lib.setAttribute('role','menuitem');lib.textContent='🎵 Музика з бібліотеки';lib.onclick=()=>{closeStackMenu();openStreamMusicPicker(anchor,pid,layerId,pickFile);};menu.append(lib);}
  const own=document.createElement('button');own.type='button';own.setAttribute('role','menuitem');own.textContent='З файлу…';own.onclick=()=>{closeStackMenu();pickFile();};menu.append(own);
  document.body.append(menu);const rect=anchor.getBoundingClientRect();menu.style.left=Math.min(window.innerWidth-menu.offsetWidth-8,rect.left)+'px';menu.style.top=Math.min(window.innerHeight-menu.offsetHeight-8,rect.bottom+4)+'px';
}

function openStreamRowMenu(anchor){
  closeStackMenu();const menu=document.createElement('div');menu.className='stack-context-menu stream-sound-menu';menu.setAttribute('role','menu');
  const sounds=layers().filter(item=>/^Звук/.test(item.name)).length,pictures=layers().filter(item=>!(item.clips||[]).some(c=>c.kind==='audio')&&item.name!=='Музика'&&!/^Звук/.test(item.name)).length;
  for(const [label,name,note] of [['🔊 Звукова доріжка',sounds?`Звуки ${sounds+1}`:'Звуки','Звукову доріжку додано: виберіть звук у ній.'],['🎞 Відеодоріжка',`Шар ${pictures+1}`,'Відеодоріжку додано.']]){
    const item=document.createElement('button');item.type='button';item.setAttribute('role','menuitem');item.textContent=label;
    // a sound track goes to the bottom of the timeline, under every picture (user, 4 December 2026: «додається зверху,
    // хоча має знизу»); a video track goes on top as before
    const sound=/^Звук/.test(name);
    item.onclick=()=>{closeStackMenu();action('add_layer',sound?{name,to_index:0}:{name},note).catch(()=>{});};menu.append(item);}
  document.body.append(menu);const rect=anchor.getBoundingClientRect();menu.style.left=Math.min(window.innerWidth-menu.offsetWidth-8,rect.left)+'px';menu.style.top=Math.min(window.innerHeight-menu.offsetHeight-8,rect.bottom+4)+'px';
}

// The clock, the seek bar and the timeline's line follow the playhead whoever draws the picture: the native preview drew
// its frames and returned before them, so the line stood still while the film played (user, 5 December 2026: «нажав
// пробіл і взагалі ця лінія не йде… йде лише тоді, коли я приближаю»).
function updatePreviewClock(){
  $('time-current').textContent=clockMs(Math.max(0,state.playhead-timelineOrigin()));$('time-total').textContent=clock(timelineSpan());$('seek').value=timelineSpan()?Math.round((state.playhead-timelineOrigin())/timelineSpan()*1000):0;
  updateTimelinePlayhead();
}
