// The tools of a thumbnail in one «⋯» button on the picture (user, 3 December 2026: «з'єднай їх в кнопку 3 точки…
// Логотип зміни текст на плашка… логотип і плюсик… контрастність… яскравість», «скачати теж туди»). The menu holds
// «Завантажити», «Порівняти» (thumbnail-compare.js), «Плашка» and «Логотип» (thumbnail-logo.js) in their slots, and
// «Корекція»: contrast, brightness and sharpness behind one switch in the menu that opens their sliders right in the
// list (user, 3 December 2026: «контраст, яскравість і різкість… в одну кнопку… якось універсально», «це навіть не
// кнопка, а галочка… відкриваються прямо в цьому списку»). They show on the picture at once (CSS filters and an SVG kernel equal to
// Pillow's Sharpness) and save a new version that becomes the cover (POST /thumbnail/adjust,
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
      [['contrast','Контраст',-50,50],['brightness','Яскравість',-50,50],['sharpness','Різкість',0,100]].map(([key,label,min,max])=>`<label class="thumb-adjust-row"><span>${label}</span><input type="range" min="${min}" max="${max}" step="1" value="0" data-key="${key}" title="Подвійний клік повертає 0"><output>0</output></label>`).join('')+
      `<div class="thumb-adjust-actions"><button type="button" class="secondary thumb-adjust-cancel" disabled>Скасувати</button></div></div>`:'')+
    `</div></div></div>`;
}
function bindThumbnailMenu(section,project,saved){
  const frame=section.querySelector('.thumb-view-frame'),filterId='thumb-sharpen-'+project.id;
  let item=null,values={contrast:0,brightness:0,sharpness:0},saving=false;
  const picture=()=>frame.querySelector(':scope>img');
  const menu=()=>frame.querySelector('.thumb-more-menu');
  const panel=()=>frame.querySelector('.thumb-adjust');
  const changed=()=>!!(values.contrast||values.brightness||values.sharpness);
  // Pillow's Sharpness: (1 − f)·smooth + f·picture, smooth being the 3×3 kernel 1 1 1 / 1 5 1 / 1 1 1 over 13
  const sharpen=()=>{
    let svg=document.getElementById(filterId);
    if(!svg){svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.id=filterId;svg.setAttribute('width','0');svg.setAttribute('height','0');svg.style.position='absolute';
      svg.innerHTML=`<filter id="${filterId}-f" color-interpolation-filters="sRGB"><feConvolveMatrix order="3" preserveAlpha="true" edgeMode="duplicate" divisor="1" kernelMatrix="0 0 0 0 1 0 0 0 0"/></filter><filter id="${filterId}-c" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="1 0 0 0 0 0 1 0 0 0 0 0 1 0 0 0 0 0 1 0"/></filter>`;document.body.append(svg);}
    const f=1+values.sharpness/100,side=(1-f)/13,middle=(1-f)*5/13+f;
    svg.querySelector('feConvolveMatrix').setAttribute('kernelMatrix',[side,side,side,side,middle,side,side,side,side].map(v=>v.toFixed(5)).join(' '));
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
  const paint=()=>{
    const img=picture();if(!img)return;
    img.style.filter=changed()?`brightness(${1+values.brightness/100})${values.contrast?' '+contrastFilter():''}${values.sharpness?' '+sharpen():''}`:'';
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
  bar.innerHTML='<button type="button" class="primary thumb-edit-save">Зберегти</button>';
  const layers=()=>[...(frame.thumbEdits||[])].map(tool=>tool.layer()).filter(Boolean);
  function showBar(){
    if(bar.parentNode!==frame)frame.append(bar);
    bar.hidden=!(item?.name&&(changed()||layers().length));bar.querySelector('button').disabled=saving;
  }
  frame.addEventListener('thumb-edit-change',showBar);
  const reset=()=>{values={contrast:0,brightness:0,sharpness:0};paint();};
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
  frame.addEventListener('input',event=>{const input=event.target.closest('.thumb-adjust input');if(input){values[input.dataset.key]=Number(input.value);paint();}});
  frame.addEventListener('dblclick',event=>{const input=event.target.closest('.thumb-adjust input');if(input){values[input.dataset.key]=0;paint();}});
  frame.addEventListener('click',event=>{
    const toggle=event.target.closest('.thumb-more-toggle');
    if(toggle){const m=menu();if(!m)return;const show=m.hidden;m.hidden=!show;toggle.setAttribute('aria-expanded',String(show));frame.classList.toggle('is-menu-open',show);return;}
    // the switch opens the sliders in the list; taking it off takes the correction off the picture too (user,
    // 3 December 2026: «корекцію знімаю… а корекція не знімається»)
    if(event.target.closest('.thumb-adjust-toggle')){const open=!!panel()?.hidden;expand(open);if(!open)reset();return;}
    if(event.target.closest('.thumb-adjust-cancel')){reset();return;}
    if(event.target.closest('.thumb-edit-save')){save();return;}
    if(event.target.closest('.thumb-adjust,.thumb-plates-toggle,.thumb-plate-remove,.thumb-plate-add'))return;   // the plates' gallery stays open
    if(event.target.closest('.thumb-more-menu a,.thumb-more-menu button'))shut();   // another chosen item closes the menu
  });
  // a click beside the menu closes it; the sliders keep their values on the picture until «Скинути» or another picture
  document.addEventListener('pointerdown',event=>{if(frame.isConnected&&!event.target.closest?.('.thumb-more'))shut();},true);
  document.addEventListener('keydown',event=>{if(event.key==='Escape')shut();});
  return next=>{if(item?.key!==next.key)values={contrast:0,brightness:0,sharpness:0};item=next;shut();expand(changed());paint();};   // the frame is drawn anew for every picture
}
