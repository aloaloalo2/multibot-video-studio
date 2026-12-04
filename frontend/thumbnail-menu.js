// The tools of a thumbnail in one «⋯» button on the picture (user, 3 December 2026: «з'єднай їх в кнопку 3 точки…
// Логотип зміни текст на плашка… логотип і плюсик… контрастність… яскравість», «скачати теж туди»). The menu holds
// «Завантажити», «Порівняти» (thumbnail-compare.js), «Плашка» and «Логотип» (thumbnail-logo.js) in their slots, and
// «Корекція»: brightness, shadows, highlights, contrast and sharpness behind one switch in the menu that opens their sliders right in the
// list (user, 3 December 2026: «контраст, яскравість і різкість… в одну кнопку… якось універсально», «це навіть не
// кнопка, а галочка… відкриваються прямо в цьому списку»). They show on the picture at once (SVG filters drawn the way
// backend/thumbnail_logo.corrector computes them) and save a new version that becomes the cover (POST /thumbnail/adjust,
// backend/thumbnail_logo.adjust); the picture they came from stays.
function thumbnailMenuMarkup(item){
  const href=`${item.url}&delivery=clean-png-v1&download=${encodeURIComponent(`Прев’ю ${item.label}.png`)}`;
  const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true">${{
    more:'<circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none"/>',
    download:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',
    sliders:'<path d="M4 6h10m4 0h2M4 12h4m4 0h8M4 18h12m4 0h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'}[name]}</svg>`;
  const original=item.code==='original'&&item.name;
  return `<div class="thumb-preview-tools"><div class="thumb-more"><button type="button" class="thumb-more-toggle" title="Інструменти прев’ю" aria-label="Інструменти прев’ю" aria-haspopup="menu" aria-expanded="false">${icon('more')}</button>`+
    `<div class="thumb-more-menu" role="menu" hidden><a role="menuitem" class="thumb-more-item" href="${href}" download="Прев’ю ${esc(item.label)}.png">${icon('download')}<span>Завантажити</span></a>`+
    `<span data-slot="compare"></span><span data-slot="plate"></span>`+
    (original?`<button type="button" role="menuitemcheckbox" class="thumb-more-item thumb-adjust-toggle" aria-checked="false" aria-expanded="false">${icon('sliders')}<span>Корекція</span><i class="thumb-adjust-check" aria-hidden="true"></i></button><div class="thumb-adjust" hidden>`+
      [['brightness','Яскравість',-100,100],['shadows','Тіні',-100,100],['highlights','Світло',-100,100],['contrast','Контраст',-100,100],['saturation','Насиченість',-100,100],['sharpness','Різкість',0,100]].map(([key,label,min,max])=>`<label class="thumb-adjust-row"><span>${label}</span><input type="range" min="${min}" max="${max}" step="1" value="0" data-key="${key}" title="Подвійний клік повертає 0"><output>0</output></label>`).join('')+
      `<div class="thumb-adjust-actions"><button type="button" class="secondary thumb-adjust-cancel" disabled>Скасувати</button></div></div>`:'')+
    `</div></div></div>`;
}
const zeroTone=()=>({brightness:0,shadows:0,highlights:0,contrast:0,saturation:0,sharpness:0});
// the sliders are remembered for every picture and project, on the thumbnail and the timeline alike (user, 4 December
// 2026: «ползунки… мають запоминатися завжди, навіть якщо я новий проект відкрию»): switching «Корекція» on starts
// from the values set last; a saved version is drawn with them already, so its own sliders start from zero
const CORRECTION_MEMORY='correctionTone';
function rememberedTone(){try{const saved=JSON.parse(localStorage.getItem(CORRECTION_MEMORY)||'{}');const tone=zeroTone();
  for(const key of Object.keys(tone)){const v=Number(saved[key]);if(Number.isFinite(v))tone[key]=Math.max(key==='sharpness'?0:-100,Math.min(100,Math.round(v)));}return tone;}catch{return zeroTone();}}
function rememberTone(tone){try{localStorage.setItem(CORRECTION_MEMORY,JSON.stringify({...zeroTone(),...tone}));}catch{}}
function bindThumbnailMenu(section,project,saved){
  const frame=section.querySelector('.thumb-view-frame'),filterId='thumb-sharpen-'+project.id;
  let item=null,values=zeroTone(),saving=false;
  const picture=()=>frame.querySelector(':scope>img');
  const menu=()=>frame.querySelector('.thumb-more-menu');
  const panel=()=>frame.querySelector('.thumb-adjust');
  const changed=()=>Object.values(values).some(Boolean);
  // brightness is exposure in stops (±2 at ±100), shadows and highlights lift or press only their own end: one tone curve,
  // the same as backend/thumbnail_logo.tone_curve, drawn as an SVG table (user, 4 December 2026: «яркість… темніше
  // прям… професійніше»)
  const toneCurve=()=>{
    const gain=2**(values.brightness/50),sh=values.shadows/100,hi=values.highlights/100,clamp=v=>Math.min(1,Math.max(0,v));
    return Array.from({length:256},(_,i)=>{let y=Math.min(1,i/255*gain);y=clamp(y+sh*1.6*y*(1-y)**2);return clamp(y+hi*1.6*y*y*(1-y));});
  };
  const toneFilter=()=>{
    sharpen();const svg=document.getElementById(filterId);
    let tone=svg.querySelector(`#${CSS.escape(filterId)}-t`);
    if(!tone){tone=document.createElementNS('http://www.w3.org/2000/svg','filter');tone.id=filterId+'-t';tone.setAttribute('color-interpolation-filters','sRGB');
      tone.innerHTML='<feComponentTransfer><feFuncR type="table"/><feFuncG type="table"/><feFuncB type="table"/></feComponentTransfer>';svg.append(tone);}
    const table=toneCurve().map(v=>v.toFixed(5)).join(' ');tone.querySelectorAll('feFuncR,feFuncG,feFuncB').forEach(f=>f.setAttribute('tableValues',table));
    return `url(#${filterId}-t)`;
  };
  // sharpness is an unsharp mask, the same as backend/thumbnail_logo.corrector: the picture plus three times (at 100) its
  // difference from a blur of 2 pixels of the picture, scaled to the size it is shown at (user, 4 December 2026: «резкость… слабло»)
  const sharpen=()=>{
    let svg=document.getElementById(filterId);
    if(!svg){svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.id=filterId;svg.setAttribute('width','0');svg.setAttribute('height','0');svg.style.position='absolute';
      svg.innerHTML=`<filter id="${filterId}-f" color-interpolation-filters="sRGB" x="0" y="0" width="100%" height="100%"><feGaussianBlur in="SourceGraphic" stdDeviation="2" edgeMode="duplicate" result="blur"/><feComposite in="SourceGraphic" in2="blur" operator="arithmetic" k1="0" k2="1" k3="0" k4="0"/></filter><filter id="${filterId}-c" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="1 0 0 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 1 0"/></filter>`;document.body.append(svg);}
    const img=picture(),a=values.sharpness*3/100;
    const scale=img?.naturalWidth?Math.min(img.clientWidth/img.naturalWidth,img.clientHeight/img.naturalHeight):1;
    svg.querySelector('feGaussianBlur').setAttribute('stdDeviation',(2*scale).toFixed(4));
    const mix=svg.querySelector('feComposite');mix.setAttribute('k2',(1+a).toFixed(4));mix.setAttribute('k3',(-a).toFixed(4));
    return `url(#${filterId}-f)`;
  };
  // contrast on the lightness alone, so colours keep their saturation (user, 3 December 2026: «контраст… насиченості
  // додає»); the same matrix as backend/thumbnail_logo.corrector
  const contrastFilter=()=>{
    sharpen();
    const k=values.contrast/100,r=k*.299,g=k*.587,b=k*.114,o=-k*.5;
    document.getElementById(filterId).querySelector('feColorMatrix').setAttribute('values',
      [1+r,g,b,0,o, r,1+g,b,0,o, r,g,1+b,0,o, 0,0,0,1,0].map(v=>v.toFixed(5)).join(' '));
    return `url(#${filterId}-c)`;
  };
  // saturation: colour away from or towards its own grey (Y 0.299/0.587/0.114), the same matrix as the server's
  const saturationFilter=()=>{
    sharpen();const svg=document.getElementById(filterId);
    let node=svg.querySelector(`#${CSS.escape(filterId)}-s`);
    if(!node){node=document.createElementNS('http://www.w3.org/2000/svg','filter');node.id=filterId+'-s';node.setAttribute('color-interpolation-filters','sRGB');node.innerHTML='<feColorMatrix type="matrix"/>';svg.append(node);}
    const f=1+values.saturation/100,w=[.299,.587,.114],rows=[];for(let i=0;i<3;i++)rows.push(...w.map((weight,j)=>(1-f)*weight+(i===j?f:0)),0,0);rows.push(0,0,0,1,0);
    node.firstChild.setAttribute('values',rows.map(v=>v.toFixed(5)).join(' '));
    return `url(#${filterId}-s)`;
  };
  const paint=()=>{
    const img=picture();if(!img)return;
    img.style.filter=changed()?[values.brightness||values.shadows||values.highlights?toneFilter():'',values.contrast?contrastFilter():'',values.saturation?saturationFilter():'',values.sharpness?sharpen():''].filter(Boolean).join(' '):'';
    const box=panel();if(!box)return;
    box.querySelectorAll('input').forEach(input=>{input.value=values[input.dataset.key];input.nextElementSibling.textContent=(values[input.dataset.key]>0?'+':'')+values[input.dataset.key];});
    box.querySelectorAll('.thumb-adjust-actions button').forEach(b=>b.disabled=saving||!changed());
    frame.querySelector('.thumb-adjust-toggle')?.classList.toggle('is-changed',changed());
    showBar();
  };
  // the one «Зберегти» at the picture's bottom left saves everything done on it at once: the correction and each logo
  // or plate laid on it (user, 3 December 2026: «зберегти… універсальна… для логотипу і всього… з лівої сторони
  // знизу»); it shows only while there is something to save
  const bar=document.createElement('div');bar.className='thumb-edit-bar';bar.hidden=true;
  // «Скасувати» beside it drops everything not saved yet (user, 4 December 2026: «біля зберегти відмінити кнопку додай»)
  bar.innerHTML='<button type="button" class="primary thumb-edit-save">Зберегти</button><button type="button" class="secondary thumb-edit-cancel">Скасувати</button>';
  const layers=()=>[...(frame.thumbEdits||[])].map(tool=>tool.layer()).filter(Boolean);
  function showBar(){
    if(bar.parentNode!==frame)frame.append(bar);
    bar.hidden=!(item?.name&&(changed()||layers().length));bar.querySelectorAll('button').forEach(b=>b.disabled=saving);
  }
  frame.addEventListener('thumb-edit-change',showBar);
  const reset=()=>{values=zeroTone();paint();};
  const shut=()=>{const m=menu();if(m){m.hidden=true;frame.querySelector('.thumb-more-toggle')?.setAttribute('aria-expanded','false');}frame.classList.remove('is-menu-open');};
  const expand=open=>{const box=panel(),toggle=frame.querySelector('.thumb-adjust-toggle');if(!box)return;box.hidden=!open;toggle.setAttribute('aria-checked',String(open));toggle.setAttribute('aria-expanded',String(open));};
  const save=async()=>{
    const laid=layers();
    if((!changed()&&!laid.length)||saving||!item?.name)return;saving=true;paint();
    try{
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}/thumbnail/edit`,'POST',{base:item.name,adjust:changed()?values:null,layers:laid});
      for(const tool of frame.thumbEdits||[])if(tool.layer())tool.done();
      reset();shut();status('Збережено: нова версія прев’ю стала обкладинкою.');saved(result.name);
    }catch(error){status(error.message,true);}
    finally{saving=false;paint();}
  };
  frame.addEventListener('input',event=>{const input=event.target.closest('.thumb-adjust input');if(input){values[input.dataset.key]=Number(input.value);rememberTone(values);paint();}});
  frame.addEventListener('dblclick',event=>{const input=event.target.closest('.thumb-adjust input');if(input){values[input.dataset.key]=0;rememberTone(values);paint();}});
  frame.addEventListener('click',event=>{
    const toggle=event.target.closest('.thumb-more-toggle');
    if(toggle){const m=menu();if(!m)return;const show=m.hidden;m.hidden=!show;m.style.maxHeight=Math.max(160,frame.clientHeight-64)+'px';   // five sliders made it taller than a small picture: it scrolls inside the picture
      toggle.setAttribute('aria-expanded',String(show));frame.classList.toggle('is-menu-open',show);return;}
    // the switch opens the sliders in the list; taking it off takes the correction off the picture too (user,
    // 3 December 2026: «корекцію знімаю… а корекція не знімається»)
    if(event.target.closest('.thumb-adjust-toggle')){const open=!!panel()?.hidden;expand(open);if(open){values=rememberedTone();paint();}else reset();return;}
    if(event.target.closest('.thumb-adjust-cancel')){reset();return;}
    if(event.target.closest('.thumb-edit-save')){save();return;}
    if(event.target.closest('.thumb-edit-cancel')){
      for(const tool of frame.thumbEdits||[])tool.discard?.();
      reset();expand(false);shut();showBar();return;
    }
    if(event.target.closest('.thumb-adjust,.thumb-plates-toggle,.thumb-plate-remove,.thumb-plate-add'))return;   // the plates' gallery stays open
    if(event.target.closest('.thumb-more-menu a,.thumb-more-menu button'))shut();   // another chosen item closes the menu
  });
  // a click beside the menu closes it; the sliders keep their values on the picture until «Скинути» or another picture
  document.addEventListener('pointerdown',event=>{if(frame.isConnected&&!event.target.closest?.('.thumb-more'))shut();},true);
  document.addEventListener('keydown',event=>{if(event.key==='Escape'){shut();unzoom();}});
  // the menu closes when the pointer leaves the picture, so its buttons go with it (user, 4 December 2026: «хай
  // зникають кнопки коли прибрав мишку»); a slider still held keeps it open
  frame.addEventListener('pointerleave',event=>{if(!event.buttons)shut();});
  // a magnifier, as on the style picture (user, 4 December 2026: «як завжди лупа при натисканні на картинку»): a click
  // on the picture zooms it 2.5 times into that spot, a drag moves it under a hand, the next click goes back. It only
  // looks closer: the correction stays on it and nothing of it is saved
  const ZOOM=2.5;let pan=null;
  const centred=v=>Math.max(0,Math.min(100,(v/100-.5/ZOOM)/(1-1/ZOOM)*100));
  const zoomTo=(x,y)=>{const img=picture();if(!img)return;frame.classList.add('is-zoomed');frame.dataset.x=x;frame.dataset.y=y;
    img.style.transformOrigin=`${x.toFixed(2)}% ${y.toFixed(2)}%`;img.style.transform=`scale(${ZOOM})`;};
  function unzoom(){const img=picture();frame.classList.remove('is-zoomed','is-panning');delete frame.dataset.x;delete frame.dataset.y;
    if(img){img.style.transform='';img.style.transformOrigin='';}}
  const zoomable=event=>event.button===0&&event.target===picture()&&!frame.classList.contains('is-placing-logo')&&!frame.closest('.is-comparing');
  frame.addEventListener('pointerdown',event=>{
    if(!zoomable(event))return;
    pan={x:event.clientX,y:event.clientY,moved:false,fx:Number(frame.dataset.x||50),fy:Number(frame.dataset.y||50)};
    frame.setPointerCapture(event.pointerId);
  });
  frame.addEventListener('pointermove',event=>{
    if(!pan||!frame.classList.contains('is-zoomed'))return;
    const dx=event.clientX-pan.x,dy=event.clientY-pan.y;
    if(!pan.moved&&Math.hypot(dx,dy)<4)return;
    pan.moved=true;frame.classList.add('is-panning');
    const box=frame.getBoundingClientRect(),clamp=v=>Math.max(0,Math.min(100,v));
    zoomTo(clamp(pan.fx-dx/((ZOOM-1)*box.width)*100),clamp(pan.fy-dy/((ZOOM-1)*box.height)*100));
  });
  frame.addEventListener('pointerup',event=>{
    const was=pan;pan=null;frame.classList.remove('is-panning');
    if(!was||was.moved)return;
    if(frame.classList.contains('is-zoomed')){unzoom();return;}
    const box=frame.getBoundingClientRect();
    zoomTo(centred((event.clientX-box.left)/box.width*100),centred((event.clientY-box.top)/box.height*100));
  });
  frame.addEventListener('pointercancel',()=>{pan=null;frame.classList.remove('is-panning');});
  return next=>{if(item?.key!==next.key)values=zeroTone();item=next;shut();frame.classList.remove('is-zoomed','is-panning');delete frame.dataset.x;delete frame.dataset.y;expand(changed());paint();};   // the frame is drawn anew for every picture
}
