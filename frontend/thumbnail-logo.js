// The channel's logo laid by hand on a thumbnail (user, 17 November 2026: «біля неї кнопку… логотип… вона зразу додає
// логотип на картинку, яку я можу пересовувати… видалити… зменшити, збільшити»). «Логотип» beside «Порівняти» puts the
// logo on the picture at once: drag it, resize it by a dot on its left corners, take it off with ×. The one «Зберегти» at the
// picture's bottom left (thumbnail-menu.js) makes a new version with it and the rest (backend/thumbnail_logo.edit).
// The size last used for the channel comes back next time, so only the place is left to choose; a click beside the
// logo hides its frame to see the picture as it will be (user, 18 November 2026).
// One «Плашка» in the «⋯» menu since 3 December 2026 (user: «плашка і логотип об'єднані… галерея вже наших
// логотипів… квадратик… плюсик… закинемо туди… свою плашку»): it opens the channel's gallery right in the menu, the
// channel's logo first, then the plates the author added (backend/thumbnail_plates.py, kept for all the channel's
// episodes), and a square with a plus that adds one from a file and lays it at once. A chosen plate is laid on the
// picture the same way; an added plate goes to the save as a data URL.
function bindThumbnailLogo(section,project,data,saved){
  const frame=section.querySelector('.thumb-view-frame'),cid=project.channel_id||'';let logo=null,plates=null;
  const button=document.createElement('button');button.type='button';button.className='thumb-plates-toggle';button.hidden=true;
  StudioUI.action(button,{label:'Плашка',icon:'plate'});button.setAttribute('aria-expanded','false');button.title='Галерея плашок каналу';
  const gallery=document.createElement('div');gallery.className='thumb-plates';gallery.hidden=true;
  let item=null,layer=null,place=null,outside=null;
  const sizeKey='thumbLogoWidth:'+cid;
  const file=Object.assign(document.createElement('input'),{type:'file',accept:'image/png,image/webp,image/jpeg',hidden:true});
  const dataUrl=blob=>new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result||''));reader.onerror=reject;reader.readAsDataURL(blob);});
  const lay=async plate=>{
    try{
      const url=plate.own?await dataUrl(await (await fetch(plate.url)).blob()):null;
      logo={url:plate.url,width:plate.width,height:plate.height,...(url?{data:url}:{})};open();
    }catch{status('Не вдалося відкрити плашку',true);}
  };
  const draw=()=>{
    const tile=(plate,label)=>`<button type="button" class="thumb-plate" data-id="${esc(plate.id||'')}" title="${esc(label)}"><img src="${esc(plate.url)}" alt="" draggable="false">${plate.own?'<span class="thumb-plate-remove" role="button" tabindex="0" title="Прибрати з галереї" aria-label="Прибрати з галереї">×</span>':''}</button>`;
    const channel=data.channel_logo?tile({...data.channel_logo,id:'channel'},'Плашка каналу'):'';
    gallery.innerHTML=channel+(plates||[]).map(p=>tile({...p,own:true},'Ваша плашка')).join('')+
      `<button type="button" class="thumb-plate thumb-plate-add" title="Додати свою плашку PNG" aria-label="Додати свою плашку"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6v12M6 12h12"/></svg></button>`;
  };
  const load=async()=>{
    if(plates)return;
    try{plates=(await api(`/api/channels/${encodeURIComponent(cid)}/thumbnail-plates`)).plates||[];}catch{plates=[];}
    if(!gallery.hidden)draw();
  };
  gallery.addEventListener('click',async event=>{
    const remove=event.target.closest('.thumb-plate-remove');
    if(remove){
      event.preventDefault();event.stopPropagation();const id=remove.closest('.thumb-plate').dataset.id;
      try{plates=(await api(`/api/channels/${encodeURIComponent(cid)}/thumbnail-plates/${id}`,'DELETE')).plates||[];draw();}catch(error){status(error.message,true);}
      return;
    }
    const tile=event.target.closest('.thumb-plate');if(!tile)return;
    if(tile.classList.contains('thumb-plate-add')){file.click();return;}
    if(tile.dataset.id==='channel'){logo=data.channel_logo;open();return;}
    const plate=(plates||[]).find(p=>p.id===tile.dataset.id);if(plate)lay({...plate,own:true});
  });
  file.addEventListener('change',async()=>{
    const chosen=file.files?.[0];file.value='';if(!chosen)return;
    if(chosen.size>12*1024*1024){status('Картинка завелика: до 12 МБ',true);return;}
    try{
      const result=await api(`/api/channels/${encodeURIComponent(cid)}/thumbnail-plates`,'POST',{data:await dataUrl(chosen)});
      plates=result.plates||[];draw();lay({...result.plate,own:true});
    }catch(error){status(error.message,true);}
  });
  const toggle=show=>{gallery.hidden=!show;button.setAttribute('aria-expanded',String(show));if(show){draw();load();}};
  button.addEventListener('click',()=>toggle(gallery.hidden));
  const lastWidth=()=>{try{const v=Number(localStorage.getItem(sizeKey));return v>=.03&&v<=.8?v:.14;}catch{return .14;}};
  const keepWidth=()=>{try{if(place)localStorage.setItem(sizeKey,String(place.width));}catch{}};
  const picture=()=>frame.querySelector(':scope>img');
  // where the picture is drawn inside its box (it keeps its shape in the middle of the frame)
  const box=()=>{
    const img=picture(),f=frame.getBoundingClientRect(),r=img.getBoundingClientRect();
    const ratio=(img.naturalWidth&&img.naturalHeight)?img.naturalWidth/img.naturalHeight:16/9;
    let w=r.width,h=r.height;if(w/h>ratio)w=h*ratio;else h=w/ratio;
    return {left:r.left-f.left+(r.width-w)/2,top:r.top-f.top+(r.height-h)/2,width:w,height:h};
  };
  const heightShare=b=>place.width*b.width*logo.height/logo.width/b.height;
  const clamp=()=>{
    const b=box();place.width=Math.min(.8,Math.max(.03,place.width));
    place.x=Math.min(Math.max(0,place.x),1-place.width);place.y=Math.min(Math.max(0,place.y),Math.max(0,1-heightShare(b)));
  };
  const paint=()=>{
    if(!layer)return;const b=box(),w=place.width*b.width;
    Object.assign(layer.style,{left:`${b.left+place.x*b.width}px`,top:`${b.top+place.y*b.height}px`,width:`${w}px`,height:`${w*logo.height/logo.width}px`});
  };
  const close=()=>{const had=!!layer;if(outside)document.removeEventListener('pointerdown',outside,true);outside=null;layer?.remove();layer=place=null;frame.classList.remove('is-placing-logo');if(had)changed();};
  // resize from a left corner: the right edge stays; from the top-left the bottom edge stays too
  const drag=(event,resize)=>{
    event.preventDefault();event.stopPropagation();
    const b=box(),pointer={x:event.clientX,y:event.clientY},start={...place},target=event.currentTarget,startH=heightShare(b);target.setPointerCapture?.(event.pointerId);
    const move=e=>{
      const dx=(e.clientX-pointer.x)/b.width,dy=(e.clientY-pointer.y)/b.height;
      if(resize==='right'){place.width=Math.min(.8,Math.max(.03,start.width+dx));}   // the bottom-right dot: left and top edges stay
      else if(resize){
        place.width=Math.min(.8,Math.max(.03,start.width-dx));place.x=start.x+start.width-place.width;
        if(resize==='top')place.y=start.y+startH-heightShare(b);
      }else{place.x=start.x+dx;place.y=start.y+dy;}
      clamp();paint();
    };
    const up=()=>{if(resize)keepWidth();target.removeEventListener('pointermove',move);target.removeEventListener('pointerup',up);target.removeEventListener('pointercancel',up);};
    target.addEventListener('pointermove',move);target.addEventListener('pointerup',up);target.addEventListener('pointercancel',up);
  };
  // no save of its own: the one «Зберегти» at the picture's bottom left (thumbnail-menu.js) saves it with the rest
  const changed=()=>frame.dispatchEvent(new CustomEvent('thumb-edit-change'));
  (frame.thumbEdits||(frame.thumbEdits=new Set())).add({
    layer:()=>layer&&place?{x:place.x,y:place.y,width:place.width,...(logo.data?{image:logo.data}:{})}:null,
    done:()=>{keepWidth();close();},
    discard:()=>close(),
  });
  const open=()=>{
    if(!logo||!item?.name||!picture())return;
    close();place={x:.03,y:.04,width:lastWidth()};
    layer=document.createElement('div');layer.className='thumb-logo-layer';layer.title='Перетягніть логотип; точка ліворуч змінює розмір';
    layer.innerHTML=`<img src="${logo.url}" alt="Плашка" draggable="false"><span class="thumb-logo-resize top" aria-hidden="true"></span><span class="thumb-logo-resize bottom" aria-hidden="true"></span><span class="thumb-logo-resize right" aria-hidden="true"></span><button type="button" class="thumb-logo-remove" title="Прибрати логотип" aria-label="Прибрати логотип">×</button>`;
    layer.addEventListener('pointerdown',event=>{layer.classList.remove('quiet');if(!event.target.closest('.thumb-logo-remove,.thumb-logo-resize'))drag(event,false);});
    layer.querySelector('.thumb-logo-resize.top').addEventListener('pointerdown',event=>drag(event,'top'));
    layer.querySelector('.thumb-logo-resize.bottom').addEventListener('pointerdown',event=>drag(event,'bottom'));
    layer.querySelector('.thumb-logo-resize.right').addEventListener('pointerdown',event=>drag(event,'right'));
    // a click anywhere beside the logo hides its frame, dots and ×; a click on the logo brings them back
    outside=event=>{if(layer&&!event.target.closest('.thumb-logo-layer,.thumb-edit-bar,.thumb-more'))layer.classList.add('quiet');};
    document.addEventListener('pointerdown',outside,true);
    layer.querySelector('.thumb-logo-remove').addEventListener('click',close);
    frame.append(layer);frame.classList.add('is-placing-logo');toggle(false);
    clamp();paint();changed();
  };
  if(typeof ResizeObserver==='function')new ResizeObserver(()=>{if(layer){clamp();paint();}}).observe(frame);
  return next=>{
    if(item?.key!==next.key)close();item=next;toggle(false);
    // only the episode's own versions: a translated thumbnail has its own versions in «Мови»
    const slot=frame.querySelector('.thumb-more-menu [data-slot="plate"]');
    if(slot&&button.parentNode!==slot)slot.replaceChildren(button,gallery,file);
    button.hidden=!(next.code==='original'&&next.name);
  };
}
