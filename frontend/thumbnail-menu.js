// The tools of a thumbnail in one «⋯» button on the picture (user, 3 December 2026: «з'єднай їх в кнопку 3 точки…
// Логотип зміни текст на плашка… логотип і плюсик… контрастність… яскравість», «скачати теж туди»). The menu holds
// «Завантажити», «Порівняти» (thumbnail-compare.js), «Плашка» and «Логотип» (thumbnail-logo.js) in their slots, and
// «Контрастність» and «Яскравість», which show on the picture at once through CSS filters and save a new version
// that becomes the cover (POST /thumbnail/adjust, backend/thumbnail_logo.adjust); the picture they came from stays.
function thumbnailMenuMarkup(item){
  const href=`${item.url}&delivery=clean-png-v1&download=${encodeURIComponent(`Прев’ю ${item.label}.png`)}`;
  const icon=name=>`<svg viewBox="0 0 24 24" aria-hidden="true">${{
    more:'<circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none"/>',
    download:'<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',
    contrast:'<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18Z" fill="currentColor"/>',
    sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'}[name]}</svg>`;
  const original=item.code==='original'&&item.name;
  return `<div class="thumb-preview-tools"><div class="thumb-more"><button type="button" class="thumb-more-toggle" title="Інструменти прев’ю" aria-label="Інструменти прев’ю" aria-haspopup="menu" aria-expanded="false">${icon('more')}</button>`+
    `<div class="thumb-more-menu" role="menu" hidden><a role="menuitem" class="thumb-more-item" href="${href}" download="Прев’ю ${esc(item.label)}.png">${icon('download')}<span>Завантажити</span></a>`+
    `<span data-slot="compare"></span><span data-slot="plate"></span><span data-slot="own"></span>`+
    (original?`<button type="button" role="menuitem" class="thumb-more-item" data-adjust="contrast">${icon('contrast')}<span>Контрастність</span></button><button type="button" role="menuitem" class="thumb-more-item" data-adjust="brightness">${icon('sun')}<span>Яскравість</span></button>`:'')+
    `</div></div></div>`;
}
function bindThumbnailMenu(section,project,saved){
  const frame=section.querySelector('.thumb-view-frame');
  let item=null,panel=null,values=null,saving=false;
  const picture=()=>frame.querySelector(':scope>img');
  const menu=()=>frame.querySelector('.thumb-more-menu');
  const shut=()=>{const m=menu();if(m){m.hidden=true;frame.querySelector('.thumb-more-toggle')?.setAttribute('aria-expanded','false');}frame.classList.remove('is-menu-open');};
  const paint=()=>{const img=picture();if(img)img.style.filter=values&&(values.contrast||values.brightness)?`brightness(${1+values.brightness/100}) contrast(${1+values.contrast/100})`:'';};
  const close=()=>{panel?.remove();panel=null;values=null;paint();frame.classList.remove('is-adjusting');};
  const save=async()=>{
    if(!values||saving)return;
    if(!values.contrast&&!values.brightness){close();return;}
    saving=true;panel.querySelectorAll('button,input').forEach(b=>b.disabled=true);
    try{
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}/thumbnail/adjust`,'POST',{base:item.name,contrast:values.contrast,brightness:values.brightness});
      close();status('Збережено: нова версія прев’ю стала обкладинкою.');saved(result.name);
    }catch(error){status(error.message,true);panel?.querySelectorAll('button,input').forEach(b=>b.disabled=false);}
    finally{saving=false;}
  };
  const open=kind=>{
    if(!item?.name||!picture())return;
    if(!panel){
      values={contrast:0,brightness:0};
      panel=document.createElement('div');panel.className='thumb-adjust-bar';
      const row=(key,label)=>`<label class="thumb-adjust-row" data-row="${key}"><span>${label}</span><input type="range" min="-50" max="50" step="1" value="0" data-key="${key}"><output>0</output></label>`;
      panel.innerHTML=row('contrast','Контрастність')+row('brightness','Яскравість')+'<div class="thumb-adjust-actions"><button type="button" class="secondary thumb-adjust-cancel">Скасувати</button><button type="button" class="primary thumb-adjust-save">Зберегти</button></div>';
      panel.querySelectorAll('input').forEach(input=>{
        const out=input.nextElementSibling;
        input.addEventListener('input',()=>{values[input.dataset.key]=Number(input.value);out.textContent=(input.value>0?'+':'')+input.value;paint();});
        input.addEventListener('dblclick',()=>{input.value='0';input.dispatchEvent(new Event('input'));});   // back to the picture as it is
      });
      panel.querySelector('.thumb-adjust-cancel').addEventListener('click',close);
      panel.querySelector('.thumb-adjust-save').addEventListener('click',save);
      frame.append(panel);frame.classList.add('is-adjusting');
    }
    panel.querySelectorAll('.thumb-adjust-row').forEach(r=>r.classList.toggle('active',r.dataset.row===kind));
    panel.querySelector(`input[data-key="${kind}"]`)?.focus();
  };
  frame.addEventListener('click',event=>{
    const toggle=event.target.closest('.thumb-more-toggle');
    if(toggle){const m=menu();if(!m)return;const show=m.hidden;m.hidden=!show;toggle.setAttribute('aria-expanded',String(show));frame.classList.toggle('is-menu-open',show);return;}
    const adjust=event.target.closest('[data-adjust]');
    if(adjust){shut();open(adjust.dataset.adjust);return;}
    if(event.target.closest('.thumb-more-menu a,.thumb-more-menu button'))shut();   // a chosen item closes the menu
  });
  document.addEventListener('pointerdown',event=>{if(!event.target.closest?.('.thumb-more'))shut();},true);
  document.addEventListener('keydown',event=>{if(event.key==='Escape')shut();});
  return next=>{close();item=next;shut();};   // the frame is drawn anew for every picture
}
