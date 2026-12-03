// Keep cards and decoded covers mounted while background jobs update their status.
function reconcileProjectCards(container,projects){
  const previous=new Map([...container.children].filter(node=>node.classList.contains('project-card')).map(node=>[node.dataset.projectId,node]));
  for(const node of [...container.children])if(!node.classList.contains('project-card'))node.remove();
  let position=container.firstElementChild;
  for(const project of projects){
    const card=previous.get(project.id)||createProjectCard(project);previous.delete(project.id);
    updateProjectCard(card,project);
    if(card!==position)container.insertBefore(card,position);
    position=card.nextElementSibling;
  }
  for(const card of previous.values())card.remove();
}

function createProjectCard(project){
  const card=document.createElement('article');card.className='project-card';card.dataset.projectId=project.id;
  const current=()=>card._project;
  const open=document.createElement('button');open.type='button';open.className='project-open';
  open.innerHTML='<div class="project-title-spacer" aria-hidden="true"></div><div class="project-export-state" hidden></div><div class="project-meta"><span class="project-created-group"></span></div>';
  open.addEventListener('click',event=>{
    // the blue «Опублікувати» beside the export check opens the publication task, not the episode
    if(event.target.closest('.project-publish-cancel:not(.project-stream-pause)')){event.stopPropagation();cancelYoutubePublish(current());return;}
    if(event.target.closest('.project-stream-pause')){
      event.stopPropagation();
      api(`/api/projects/${encodeURIComponent(current().id)}/stream-publish/pause`,'POST',{})
        .then(()=>refreshProjects()).catch(error=>status(error.message,true));
      return;
    }
    if(event.target.closest('.project-stream-publish')){
      event.stopPropagation();
      const project=current();
      if(['running','pausing','complete'].includes(project.stream_upload?.status))return;
      api(`/api/projects/${encodeURIComponent(project.id)}/stream-publish`,'POST',{})
        .then(()=>{status('Завантажуємо у відеотеку Stream Studio.');return refreshProjects();})
        .catch(error=>status(error.message,true));
      return;
    }
    if(event.target.closest('.project-publish')){event.stopPropagation();openYoutubePublish(current());return;}
    if(event.target.closest('.project-export-go')){event.stopPropagation();startCardExport(current());return;}
    const latest=current(),count=latest.scene_count??latest.scenes?.length??0;
    // the card answers the click at once; the episode itself comes as soon as the server has read it
    // the running strip is an element of its own: as the card's ::after it took the place of the dark shade under the
    // title, which vanished on the click (user, 3 December 2026)
    card.classList.add('opening');const bar=document.createElement('span');bar.className='project-opening-bar';card.append(bar);
    selectProject(latest.id,{view:directMontage(latest)||count?'editor':'plan'}).catch(error=>status(error.message,true)).finally(()=>{card.classList.remove('opening');bar.remove();});
  });
  // the pointer on a card: its episode is read already, so the click that follows opens it without the wait
  let intent=null;
  const ask=()=>{if(typeof projectOpening==='function'&&current()?.id)projectOpening(current().id).catch(()=>{});};
  open.addEventListener('pointerenter',()=>{clearTimeout(intent);intent=setTimeout(ask,90);});
  open.addEventListener('pointerleave',()=>clearTimeout(intent));
  open.addEventListener('pointerdown',event=>{if(event.button===0&&!event.target.closest('.project-publish,.project-publish-cancel,.project-stream-publish,.project-export-go')){clearTimeout(intent);ask();}});
  // the outline is its own top layer: the card's border went thinner on the rounded corners, where the clipped cover
  // and header covered its inner half (user, 26 November 2026: «бордер на загругленнях тоньший»)
  const ring=document.createElement('span');ring.className='project-card-ring';ring.setAttribute('aria-hidden','true');
  card.append(open,projectCardHeading(project,current),ring);
  if(typeof attachProjectCosts==='function')attachProjectCosts(card,project);
  return card;
}

function updateProjectCard(card,project){
  card._project=project;
  card.setAttribute('aria-label',`Випуск «${project.name}»`);
  const open=card.querySelector('.project-open'),meta=open.querySelector('.project-meta');
  open.setAttribute('aria-label',`Відкрити випуск «${project.name}»`);
  const title=card.querySelector('.project-title-rename');
  if(title.textContent!==(project.name||'Без назви'))title.textContent=project.name||'Без назви';
  title.setAttribute('aria-label',`Перейменувати випуск «${project.name||'Без назви'}»`);
  const completion=meta.querySelector('.project-created-group'),markup=completionMark(project);
  if(completion._markup!==markup){completion.innerHTML=markup;completion._markup=markup;}
  const count=project.scene_count??project.scenes?.length??0,length=Number(project.voice_duration||(count>0?project.duration:0));
  let duration=meta.querySelector('.project-duration');
  if(Number.isFinite(length)&&length>0){
    if(!duration){duration=document.createElement('span');duration.className='project-duration';duration.title='Тривалість ролика';meta.append(duration);}
    const hours=Math.floor(length/3600),formatted=hours?`${hours}:${String(Math.floor(length/60)%60).padStart(2,'0')}:${String(Math.floor(length)%60).padStart(2,'0')}`:clock(length);
    if(duration.textContent!==formatted)duration.textContent=formatted;
  }else duration?.remove();
  updateProjectCardCover(card,project);
  const making=project.production_request,{total,done,working,stopped}=projectProductionCardState(making,project.last_export_at);
  card.classList.toggle('producing',working);card.classList.toggle('producing-kit',working&&making?.stage==='kit');card.classList.toggle('production-stopped',stopped);card.classList.toggle('episode-paused-card',!working&&!!project.episode_paused);
  let box=open.querySelector('.project-production-state');
  if(working||stopped){
    if(box?.classList.contains('episode-paused')){box.remove();box=null;}
    if(!box){box=document.createElement('div');box.className='project-making project-production-state';open.insertBefore(box,meta);}
    box.classList.toggle('stopped',stopped);
    box.title=stopped?(making.error||'Відкрийте випуск, щоб продовжити роботу'):'';
    const text=working?(making.stage==='heygen'?'Створюємо HeyGen відео':making.stage==='kit'?'Підготовка':`Створюємо кадри · ${done} з ${total}`):`${making.paused?(/ліміт Codex/.test(making.error||'')?'Пауза: ліміт Codex':making.stage==='kit'?'Підготовка на паузі':'Кадри на паузі'):/claude auth login|Failed to authenticate|вийшов з облікового запису/i.test(making.error||'')?'Пауза: увійдіть у Claude':making.limit?'Пауза: закінчився ліміт':'Зупинено'} · ${done} з ${total} ${planFrameWord(total)}`;
    if(box._working!==working){
      box.innerHTML=`<span class="project-export-label">${working?exportSpinner:''}<span class="project-production-label"></span></span>${working?'<span class="project-export-progress" role="progressbar" aria-label="Створення кадрів" aria-valuemin="0"><span></span></span>':''}`;
      box._working=working;
    }
    const label=box.querySelector('.project-production-label');if(label.textContent!==text)label.textContent=text;
    const progress=box.querySelector('[role="progressbar"]');
    if(progress){progress.setAttribute('aria-valuemax',total);progress.setAttribute('aria-valuenow',done);progress.firstElementChild.style.width=`${total?Math.round(done/total*100):0}%`;}
  }else if(project.episode_paused){
    // stopped before the frames (narration, director): the card still says it waits for «Продовжити»
    if(!box||!box.classList.contains('episode-paused')){box?.remove();box=document.createElement('div');box.className='project-making project-production-state stopped episode-paused';box.innerHTML='<span class="project-export-label"><span class="project-production-label"></span></span>';open.insertBefore(box,meta);}
    // the stopped work itself, as it read while it ran: «Озвучка · 117 з 171»
    // older servers wrote «Режисура», «Озвучка · N%»: the card reads the words the author asked for (16 November 2026)
    // the stopped work by name and «на паузі» (user, 17 November 2026: «статуси мають писати озвучка на паузі»); older servers' words map onto it
    const legacy={'Режисура':'План кадрів на паузі','План кадрів':'План кадрів на паузі','Підготовка':'Підготовка на паузі','Озвучуємо сценарій':'Озвучка на паузі','Переозвучуємо':'Переозвучка на паузі'},raw=project.episode_pause_label||'На паузі',text=legacy[raw]||raw.replace(/^(Озвучка|Озвучуємо сценарій) · /,'Озвучка на паузі · ').replace(/^Переозвучуємо · /,'Переозвучка на паузі · ').replace(/^(Озвучка перекладу|Озвучуємо переклад) · /,'Озвучка перекладу на паузі · ').replace(/^(Переклад|Перекладаємо) · /,'Переклад на паузі · '),label=box.querySelector('.project-production-label');if(label.textContent!==text)label.textContent=text;
  }else box?.remove();
  const actionsKey=JSON.stringify([!!project.episode_path,!!project.freeable]);
  if(card._actionsKey!==actionsKey){
    const actions=projectActions(project,()=>card._project),old=card.querySelector('.project-actions');
    if(old)old.replaceWith(actions);else card.append(actions);
    card._actionsKey=actionsKey;delete card._activityKey;
  }
  for(const button of card.querySelectorAll('.project-action'))button.setAttribute('aria-label',`${button.title} «${project.name}»`);
  // a paused episode keeps its round play button whatever was stopped (backend/episode_pause.py)
  // any stopped run gets play, as «Продовжити створення ролика» on the page does: both call production-resume (user,
  // 2 December 2026: «на карточці нема продовжити… Play нема» after a stop that was not a limit)
  const controlKey=working?'working':project.episode_paused||stopped?'paused':'';
  if(card._controlKey!==controlKey){
    card.querySelector('.project-production-control')?.remove();
    if(controlKey){const control=productionControl(project.id,working);control.classList.add('project-production-control');card.append(control);}
    card._controlKey=controlKey;
  }
}

// the pictures this page has already loaded: a card with one of them shows it at once, with no fade from black
// (user, 2 December 2026: «миттєво… гарненько»)
const loadedCovers=new Set();
// the address of a card's picture, the same for the card and for the page's read ahead of the other channels
function projectCoverUrl(project){
  return project.cover_asset_id||project.preview_mtime?`/api/projects/${encodeURIComponent(project.id)}/cover?v=${encodeURIComponent(project.preview_mtime||project.updated_at||project.revision||0)}`:'';
}

function updateProjectCardCover(card,project){
  const source=projectCoverUrl(project);
  if(card._coverSource===source&&(!card._coverRetryAt||Date.now()<card._coverRetryAt))return;
  card._coverSource=source;delete card._coverRetryAt;
  const previous=card.querySelector('.project-cover');
  if(!source){previous?.remove();card.querySelector('.project-cover-blur')?.remove();card.classList.remove('has-cover','cover-ready');card.classList.add('no-cover');return;}
  const cover=document.createElement('img');cover.className='project-cover';cover.alt='';cover.decoding='async';
  // Replacements load offscreen. The previous picture stays visible until the new one is decoded.
  const known=loadedCovers.has(source);
  cover.loading=previous||known?'eager':'lazy';
  card.classList[known&&!previous?'add':'remove']('cover-instant');
  cover.addEventListener('load',async()=>{
    try{await cover.decode();}catch{}
    loadedCovers.add(source);
    if(card._coverSource!==source){
      if(card.querySelector('.project-cover')===cover&&cover.naturalWidth)card.classList.add('cover-ready');
      return;
    }
    const old=card.querySelector('.project-cover');
    if(old!==cover){if(old)old.replaceWith(cover);else card.append(cover);}
    card.classList.remove('no-cover');card.classList.add('has-cover','cover-ready');
    // the band above the picture shows the same picture blurred, not an empty dark strip (user, 18 November 2026)
    let blur=card.querySelector('.project-cover-blur');
    if(!blur){blur=document.createElement('div');blur.className='project-cover-blur';blur.setAttribute('aria-hidden','true');}
    blur.style.backgroundImage=`url("${source}")`;cover.before(blur);
  },{once:true});
  cover.addEventListener('error',()=>{
    if(card._coverSource===source)card._coverRetryAt=Date.now()+30000;
    const visible=card.querySelector('.project-cover');
    if(visible===cover)cover.remove();
    else if(card._coverSource!==source||visible)return;
    card.classList.remove('has-cover','cover-ready');card.classList.add('no-cover');
  },{once:true});
  if(!previous){card.classList.remove('no-cover');card.classList.add('has-cover');card.append(cover);}
  cover.src=source;
}


// «Клонувати» copies the whole episode into a new one (user, 29 November 2026: «кнопку на картки клонувати, вона буде
// клонувати проект цілий»; backend/project_clone.py), and the new card appears beside the original
const cloneIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>';
function addCloneAction(actions,current){
  const button=document.createElement('button');button.type='button';button.className='project-action clone';button.innerHTML=cloneIcon;button.title='Клонувати випуск';
  button.addEventListener('click',async event=>{
    event.stopPropagation();const project=current();if(!project||button.disabled)return;button.disabled=true;
    try{
      if(typeof status==='function')status(`Клонуємо «${project.name}»…`);
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}/clone`,'POST',{});
      if(typeof refreshProjects==='function')await refreshProjects().catch(()=>{});
      if(typeof status==='function')status(`Створено «${result.project?.name||'копію'}».`);
    }catch(error){if(typeof status==='function')status(error.message,true);}
    finally{button.disabled=false;}
  });
  const remove=actions.querySelector('.project-action.delete');actions.insertBefore(button,remove||null);
}
