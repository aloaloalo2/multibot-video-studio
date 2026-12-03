const episodeIconPaths={
  episode:'<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M8 4v16m8-16v16M3 9h5m8 0h5M3 15h5m8 0h5m-10-5 4 2-4 2Z"/>',
  title:'<path d="M4 5h16M12 5v15m-4 0h8"/>',
  topics:'<path d="M9 18h6m-6 3h6M8 14a6 6 0 1 1 8 0c-1 .8-1 2-1 2H9s0-1.2-1-2Z"/>',
  link:'<path d="M10 13a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.07 0l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  magic:'<path d="m21.6 3.6-1.2-1.2a1.2 1.2 0 0 0-1.7 0L2.4 18.6a1.2 1.2 0 0 0 0 1.7l1.2 1.2a1.2 1.2 0 0 0 1.7 0L21.6 5.4a1.2 1.2 0 0 0 0-1.8M14 7l3 3M5 6v4M19 14v4M10 2v2M7 8H3M21 16h-4M11 3H9"/>',
  add:'<path d="M12 5v14M5 12h14"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>',
  refresh:'<path d="M3 12a9 9 0 1 0 9-9 9.8 9.8 0 0 0-6.7 2.7L3 8M3 3v5h5"/>',
  open:'<path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
  stop:'<rect x="6" y="6" width="12" height="12" rx="2"/>',
  count:'<path d="M9 3 7 21m10-18-2 18M4 9h17M3 15h17"/>'
};
function episodeIcon(name){return `<svg class="episode-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${episodeIconPaths[name]||episodeIconPaths.episode}</svg>`;}

function episodeDraftPending(data){
  // a step the episode's pause stopped stays in place with its play button (episode_pause, part «writing»)
  return !!data?.project_id&&!data.completed&&(!!data.writing_paused||!data.cancelled&&data.status!=='cancelled')&&['openings','script','metadata','editing'].includes(data.stage);
}

async function openNewEpisodeWizard({projectId=null,draft=null}={}){
  if(!state.channel){status('Спершу додайте канал.',true);return;}
  if(projectId){
    if(state.project?.id!==projectId)return selectProject(projectId);
    const navigation=state.navigation;
    const data=draft||await api(`/api/projects/${encodeURIComponent(projectId)}/episode-draft`);
    if(state.project?.id!==projectId||state.navigation!==navigation)return;
    state.episodeDraft=data;
    renderMontageMake();return;
  }
  const cid=state.channel.id;
  modal('Новий випуск',`<div class="episode-wizard"><div class="episode-name-field" id="episode-name-field">${episodeIcon('title')}<input id="new-project-name" aria-label="Ваша ідея випуску" maxlength="300" placeholder="Ваша ідея випуску"></div><div class="episode-own-titles" id="episode-own-titles" hidden></div><div class="episode-entry-tools" id="episode-entry-tools"><div class="episode-entry-options" id="episode-entry-options" role="group" aria-label="Спосіб створення"><button type="button" data-entry="title" aria-pressed="true">${episodeIcon('title')}<span>Власна ідея</span></button><button type="button" data-entry="topics" aria-pressed="false">${episodeIcon('topics')}<span>Ідеї</span></button><button type="button" data-entry="reference" aria-pressed="false">${episodeIcon('link')}<span>Клонувати ідею</span></button></div><button class="secondary" id="ideas-refresh" title="Оновити ідеї" aria-label="Оновити ідеї">${episodeIcon('refresh')}</button></div><div class="episode-reference" id="episode-reference" hidden><div class="episode-reference-input">${episodeIcon('link')}<input id="episode-reference-url" aria-label="Клонування ідеї" type="url" placeholder="Вставте посилання на YouTube" autocomplete="off"><button type="button" class="secondary" id="episode-reference-copy" disabled>${episodeIcon('magic')}<span>Клонувати</span></button></div><div id="episode-reference-status" role="status"></div></div><div id="episode-ideas"><p class="muted">Завантажуємо…</p></div></div>`,[
    // «Власна ідея» (user, 22 November 2026): «Створити» asks DeepSeek for five titles on the idea; the idea itself, word
    // for word, is the first choice, and a click on any title creates the episode with it
    {label:'Створити',enabled:()=>connected()&&!!input.value.trim()&&(()=>{try{return !(ownStage==='music'&&!(ownMusicIds.length||ownNoMusic));}catch{return true;}})(),run:()=>ownCreate()}
  ]);
  $('modal-backdrop').classList.add('episode-ideas-open');
  const root=$('episode-ideas'),input=$('new-project-name'),create=$('modal-actions').querySelector('button');
  $('modal-title').innerHTML=episodeIcon('episode')+`<span>Новий випуск</span>`;
  create.innerHTML=episodeIcon('add')+'<span>Створити</span>';
  create.classList.add('episode-action','secondary');
  $('episode-name-field')?.append(create);
  const channelEndpoint=`/api/channels/${cid}/episode-ideas`;
  const generation=state.modalGeneration,navigation=state.navigation;
  let sending=false,translating=false,titleTranslator=null,lastData=null,timer=null,referenceTimer=null,reference=null,referenceVersion=0,readVersion=0,entry='title',topicSelected=false,dailyRequested=false;
  const entryTitles={title:'',topics:'',reference:''};
  const entryChoices=$('episode-entry-options'),entryButtons=entryChoices?[...entryChoices.querySelectorAll('button')]:[];
  const entryTools=$('episode-entry-tools'),ideasRefresh=$('ideas-refresh');
  if(entryTools)$('modal-title').after(entryTools);
  if(ideasRefresh)ideasRefresh.onclick=()=>request({action:'ideas',refresh:true});
  $('modal-body').channelSettingsCleanup=()=>{ownMusicSilence();clearTimeout(timer);clearTimeout(referenceTimer);referenceVersion++;titleTranslator?.dispose();(entryTools||entryChoices)?.remove();$('modal-actions').hidden=false;};
  const connected=()=>root.isConnected&&!$('modal-backdrop').hidden&&state.channel?.id===cid&&state.modalGeneration===generation&&state.navigation===navigation;
  titleTranslator=bindTitleTranslation(input,{channelId:()=>cid,live:connected,available:()=>entry==='reference'&&!!reference,enabled:()=>!sending,context:()=>reference?.id||'',onBusy:value=>{translating=value;const start=root.querySelector('#reference-openings')||root.querySelector('#stream-reference-thumbnail');if(start)start.disabled=value||sending;}});
  const errorBox=message=>`<p class="episode-error" role="alert">${esc(message)}</p>`;
  function showCreate(visible){create.hidden=!visible;create.disabled=visible&&!input.value.trim();$('modal-actions').hidden=true;}
  function selectEntry(value){
    readVersion++;entryTitles[entry]=input.value;entry=value;input.value=entryTitles[entry]||'';clearTimeout(timer);clearTimeout(referenceTimer);
    topicSelected=false;
    entryButtons.forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.entry===entry)));
    $('episode-reference').hidden=entry!=='reference';
    if(ideasRefresh)ideasRefresh.hidden=entry!=='topics';
    root.hidden=entry==='title'||entry==='reference'&&!reference;showCreate(entry==='title');if(ownTitles){ownTitles.hidden=entry!=='title'||!ownTitles.innerHTML;ownRefresh.hidden=entry!=='title'||ownStage==='idea'||ownStage==='music';if(entry==='title'&&ownStage==='music')create.disabled=!(ownMusicIds.length||ownNoMusic);if(entry==='title'&&ownStage==='titles')create.hidden=true;}input.hidden=entry!=='title';titleTranslator.refresh();
    if(entry==='reference'){
      if(reference){input.value=entryTitles.reference||reference.title;input.hidden=false;drawReference();}
      $('episode-reference-url').focus();
    }else if(entry==='topics'){showLoading('Завантажуємо ідеї');return poll();}
    else if(entry==='title')input.focus();
  }
  entryButtons.forEach(button=>button.onclick=()=>selectEntry(button.dataset.entry));
  // «Власна ідея» (user, 22 November 2026): «Створити» asks DeepSeek for five titles on the idea (the idea itself, word for
  // word, first); a click on a title puts it into the field to edit, and «Створити випуск» then makes the episode; the
  // round ↻ beside it brings five other titles on the same idea, as in «Ідеї»
  const ownTitles=$('episode-own-titles');let ownVersion=0,ownShown=[],ownStage='idea',ownIdea='';
  const ownRefresh=document.createElement('button');ownRefresh.type='button';ownRefresh.className='secondary episode-action episode-own-refresh';
  ownRefresh.innerHTML=episodeIcon('refresh');ownRefresh.title='Інші заголовки на цю ідею';ownRefresh.setAttribute('aria-label','Інші заголовки на цю ідею');ownRefresh.hidden=true;
  ownRefresh.onclick=()=>ownIdeaTitles(ownIdea);
  create.before(ownRefresh);
  // a stream picks its music between the idea and the titles (user, 2 December 2026: «хочу камін… далі я маю вибрати
  // музику сам… і далі воно вже на основі цього робить прев'юшку і робить заголовок»): the titles and the thumbnail
  // speak of that music, and the episode starts with it on the «Музика» row (backend/stream_episode.py)
  const isStream=state.channel?.settings?.stream_24_7===true;let ownMusicIds=[],ownNoMusic=false,ownMusicAudio=null,ownMusicPlaying=null;
  function ownMode(stage){
    ownStage=stage;ownRefresh.hidden=stage==='idea'||stage==='music';
    create.hidden=stage==='titles';
    create.innerHTML=episodeIcon('add')+`<span>${stage==='picked'?'Створити випуск':stage==='music'?'Підібрати заголовки':isStream?'Далі':'Створити'}</span>`;
    create.disabled=!input.value.trim()||stage==='music'&&!(ownMusicIds.length||ownNoMusic);
  }
  function ownMusicSilence(){if(ownMusicAudio){ownMusicAudio.pause();ownMusicAudio.stopShow?.();ownMusicAudio.removeAttribute('src');ownMusicAudio.load();ownMusicAudio=null;}if(ownMusicPlaying){ownMusicPlaying.classList.remove('playing');ownMusicPlaying.innerHTML=OWN_PLAY;ownMusicPlaying=null;}}
  const OWN_PLAY='<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="m7 4 9 6-9 6Z"/></svg>',OWN_PAUSE='<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M6 4h3v12H6zM11 4h3v12h-3z"/></svg>';
  if(isStream)ownMode('idea');   // a stream's first step leads to its music: «Далі»
  async function ownMusic(idea){
    if(!idea||!connected())return;
    ownIdea=idea;ownVersion++;ownShown=[];ownTitles.hidden=false;ownMode('music');
    ownTitles.innerHTML=`<p class="muted episode-own-loading">${exportSpinner}<span>Відкриваємо бібліотеку музики…</span></p>`;
    let data;try{data=await channelSoundCatalog();}catch(error){if(connected())ownTitles.innerHTML=errorBox('Не вдалося відкрити бібліотеку музики.');return;}
    if(!connected()||ownStage!=='music')return;
    const rows=(data.music_library||[]).filter(row=>!row.vocals);
    if(!rows.length){ownTitles.innerHTML=errorBox('Бібліотека музики порожня. Додайте треки з Фонотеки YouTube кнопкою «→ VideoKey».');return;}
    const clock=s=>{s=Math.max(0,Math.round(Number(s)||0));return `${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`;};
    const box=document.createElement('div');box.className='stream-idea-music';
    const head=document.createElement('p');head.className='stream-idea-music-head';
    // «Без музики» beside the tracks (user, 3 December 2026: «можна було вибрати… без музики… просто відео»): the
    // titles, metadata and thumbnail then say there is no music; picking a track takes it off
    const silent=document.createElement('button');silent.type='button';silent.className='stream-idea-nomusic';
    silent.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18V6l10-2v9"/><circle cx="6" cy="18" r="3"/><path d="m3 3 18 18"/></svg><span>Без музики, лише звук відео</span>';
    const paintHead=()=>{head.textContent=ownNoMusic?'Без музики. Заголовки й прев’ю скажуть, що музики немає.':ownMusicIds.length?`Обрано треків: ${ownMusicIds.length}. Заголовки й прев’ю врахують цю музику.`:'Оберіть музику для трансляції: один трек або кілька підряд. Або без музики.';silent.setAttribute('aria-pressed',String(ownNoMusic));};
    silent.onclick=()=>{ownNoMusic=!ownNoMusic;if(ownNoMusic)ownMusicIds.length=0;list.querySelectorAll('.stream-idea-track').forEach(el=>el.repaint());paintHead();ownMode('music');};
    paintHead();box.append(head,silent);
    // the categories as chips above the list, «Додані» (the author's own tracks from the «Фонотека») among them (user,
    // 2 December 2026: «немає відгалуження, додані треки, ті, що я додав»)
    const categories=[...new Set(rows.map(row=>row.category))];
    const chips=document.createElement('div');chips.className='stream-idea-chips';chips.setAttribute('role','group');chips.setAttribute('aria-label','Категорії музики');
    let shown=categories.includes('додані')?'додані':'all';
    const chipLabel=value=>value==='all'?'Усі':value[0].toUpperCase()+value.slice(1);
    for(const value of ['all',...categories]){
      const chip=document.createElement('button');chip.type='button';chip.dataset.category=value;
      const count=value==='all'?rows.length:rows.filter(row=>row.category===value).length;
      chip.innerHTML=`<span>${esc(chipLabel(value))}</span><small>${count}</small>`;
      chip.onclick=()=>{shown=value;filter();};chips.append(chip);
    }
    box.append(chips);
    const list=document.createElement('div');list.className='stream-music-list';box.append(list);
    const filter=()=>{
      chips.querySelectorAll('button').forEach(chip=>chip.setAttribute('aria-pressed',String(chip.dataset.category===shown)));
      list.querySelectorAll('[data-category]').forEach(el=>{el.hidden=shown!=='all'&&el.dataset.category!==shown;});
    };
    let heading=null;
    for(const row of rows){
      if(row.category!==heading){heading=row.category;const h=document.createElement('div');h.className='stream-music-group';h.dataset.category=row.category;h.textContent=chipLabel(heading);list.append(h);}
      const item=document.createElement('div');item.className='stream-music-track stream-idea-track';item.dataset.category=row.category;item.setAttribute('role','checkbox');item.tabIndex=0;
      const play=document.createElement('button');play.type='button';play.className='sound-preview';play.innerHTML=OWN_PLAY;play.setAttribute('aria-label',`Прослухати: ${row.title}`);
      const name=document.createElement('span');name.className='stream-music-name';name.textContent=row.title;
      const artist=document.createElement('small');artist.textContent=row.artist;
      const time=document.createElement('small');time.className='stream-music-time';time.textContent=clock(row.seconds);
      const mark=document.createElement('span');mark.className='stream-idea-mark';
      const paint=()=>{const at=ownMusicIds.indexOf(row.id);item.classList.toggle('chosen',at>=0);item.setAttribute('aria-checked',String(at>=0));mark.textContent=at>=0?String(at+1):'';};
      const toggle=()=>{const at=ownMusicIds.indexOf(row.id);if(at>=0)ownMusicIds.splice(at,1);else{ownMusicIds.push(row.id);ownNoMusic=false;}list.querySelectorAll('.stream-idea-track').forEach(el=>el.repaint());paintHead();ownMode('music');};
      item.repaint=paint;
      item.addEventListener('click',event=>{if(event.target.closest('.sound-preview,.music-seek'))return;toggle();});
      item.addEventListener('keydown',event=>{if(event.target!==item)return;if(event.key===' '||event.key==='Enter'){event.preventDefault();toggle();}});
      // play and pause keep the place; a seek bar under the playing track (user, 2 December 2026: «немає перемотки»).
      // The click stays on the button: it never picks the track (user: «нажимаю плей, вони вибираються»)
      play.addEventListener('click',async event=>{
        event.stopPropagation();
        if(ownMusicPlaying===play&&ownMusicAudio){if(ownMusicAudio.paused){try{await ownMusicAudio.play();}catch{}}else ownMusicAudio.pause();return;}
        ownMusicSilence();
        const audio=new Audio(row.preview_url);audio.volume=.5;ownMusicAudio=audio;ownMusicPlaying=play;
        const seek=document.createElement('input');seek.type='range';seek.className='music-seek';seek.min='0';seek.max=String(row.seconds||0);seek.step='0.1';seek.value='0';seek.setAttribute('aria-label',`Перемотати: ${row.title}`);
        let seeking=false;
        const show=()=>{const playing=!audio.paused;play.innerHTML=playing?OWN_PAUSE:OWN_PLAY;play.classList.toggle('playing',playing);time.textContent=`${clock(audio.currentTime)} / ${clock(row.seconds)}`;if(!seeking)seek.value=String(audio.currentTime||0);};
        seek.addEventListener('click',event=>event.stopPropagation());
        seek.addEventListener('input',()=>{seeking=true;time.textContent=`${clock(seek.value)} / ${clock(row.seconds)}`;});
        seek.addEventListener('change',()=>{audio.currentTime=Number(seek.value);seeking=false;show();});
        audio.addEventListener('loadedmetadata',()=>{if(Number.isFinite(audio.duration))seek.max=String(audio.duration);});
        ['play','pause','timeupdate'].forEach(type=>audio.addEventListener(type,show));
        audio.addEventListener('ended',()=>{audio.currentTime=0;show();});
        item.classList.add('active');item.append(seek);
        audio.stopShow=()=>{seek.remove();item.classList.remove('active');time.textContent=clock(row.seconds);};
        try{await audio.play();}catch{ownMusicSilence();}
      });
      item.append(play,name,artist,time,mark);paint();list.append(item);
    }
    filter();
    ownTitles.innerHTML='';ownTitles.append(box);
  }
  let streamRequest=null;
  async function createEpisode(name){
    if(isStream&&(ownMusicIds.length||ownNoMusic)&&entry==='title'){
      streamRequest||=crypto.randomUUID();
      try{const result=await api(`/api/channels/${encodeURIComponent(cid)}/stream-episode`,'POST',{title:name,idea:ownIdea||name,music:ownNoMusic?[]:ownMusicIds,no_music:ownNoMusic,request_id:streamRequest});
        if(!connected())return;ownMusicSilence();closeModal();showProjectList();
        if(result.thumbnail_status==='failed')status('Випуск створено. Не вдалося запустити прев’ю: '+result.thumbnail_error,true);}
      catch(error){if(connected()){status(error.message,true);create.disabled=false;}}
      return;
    }
    try{const result=await api('/api/projects','POST',{channel_id:cid,name});
      if(!connected())return;closeModal();await selectProject(result.project.id,{view:'editor'});}
    catch(error){if(connected())status(error.message,true);}
  }
  function ownCreate(){
    if(ownStage==='picked'){const name=input.value.trim();if(name){create.disabled=true;createEpisode(name);}return;}
    if(isStream&&ownStage==='idea'){ownMusic(input.value.trim());return;}
    if(ownStage==='music'){ownMusicSilence();ownIdeaTitles(ownIdea=input.value.trim()||ownIdea);return;}
    ownIdeaTitles(input.value.trim());
  }
  async function ownIdeaTitles(idea){
    if(!idea||!connected())return;
    ownIdea=idea;const version=++ownVersion,exclude=ownShown.slice();create.disabled=ownRefresh.disabled=true;ownTitles.hidden=false;
    ownTitles.innerHTML=`<p class="muted episode-own-loading">${exportSpinner}<span>GPT-6 Luna і Claude Haiku придумують заголовки…</span></p>`;
    try{
      const data=await api(`/api/channels/${encodeURIComponent(cid)}/idea-titles`,'POST',{idea,exclude,...(isStream?{music:ownNoMusic?[]:ownMusicIds,no_music:ownNoMusic}:{})});
      if(!connected()||version!==ownVersion)return;
      const choices=[...(idea.length<=100?[{title:idea,uk:'',own:true}]:[]),...data.titles];
      ownTitles.innerHTML=(isStream&&(ownMusicIds.length||ownNoMusic)?`<button type="button" class="stream-idea-back">${ownNoMusic?'Без музики · змінити':`♪ Музика: ${ownMusicIds.length} ${ownMusicIds.length===1?'трек':ownMusicIds.length<5?'треки':'треків'} · змінити`}</button>`:'')+`<div class="episode-options episode-topic-options">${choices.map((row,i)=>`<button type="button" data-own-title="${i}" aria-pressed="false">${episodeIcon(row.own?'title':'episode')}<span><strong>${esc(row.title)}</strong>${!row.own&&row.uk?`<small>${esc(row.uk)}</small>`:''}</span>${row.own?'':ideaAuthorMark(row.model)}</button>`).join('')}</div>`;
      const back=ownTitles.querySelector('.stream-idea-back');if(back)back.onclick=()=>{ownVersion++;input.value=ownIdea;ownMusic(ownIdea);};
      ownTitles.querySelectorAll('[data-own-title]').forEach(button=>button.onclick=()=>{
        ownTitles.querySelectorAll('[data-own-title]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
        input.value=choices[Number(button.dataset.ownTitle)].title;ownMode('picked');input.focus();
      });
      ownShown.push(...data.titles.map(row=>row.title));
      if(ownStage!=='picked')ownMode('titles');
    }catch(error){if(connected()&&version===ownVersion)ownTitles.innerHTML=errorBox(error.message);}
    finally{if(connected()){ownRefresh.disabled=false;create.disabled=!input.value.trim();}}
  }
  input.oninput=()=>{
    // typing over the list starts a new idea; editing a picked title keeps it (an emptied field starts over)
    if(entry==='title'&&ownStage==='music'){if(!input.value.trim()){ownMusicSilence();ownVersion++;ownTitles.hidden=true;ownTitles.innerHTML='';ownMode('idea');}else create.disabled=!ownMusicIds.length;return;}
    if(entry==='title'&&ownStage!=='idea'&&(ownStage==='titles'||!input.value.trim())){ownVersion++;ownTitles.hidden=true;ownTitles.innerHTML='';ownShown=[];ownMode('idea');}
    if(entry==='topics'&&!topicSelected)selectEntry('title');
    if(entry==='title')create.disabled=!input.value.trim();
  };
  input.onkeydown=event=>{if(event.key==='Enter'&&entry==='title'&&!create.disabled){event.preventDefault();create.click();}};
  function showError(error,retry){
    if(!connected())return;
    if(lastData&&!topicSelected&&entry!=='reference')draw(lastData,true);
    if(ideasRefresh)ideasRefresh.disabled=sending;
    const note=document.createElement('div');note.innerHTML=errorBox(error.message)+`<button class="secondary episode-action">${episodeIcon('refresh')}<span>Спробувати ще раз</span></button>`;
    note.querySelector('button').onclick=retry;root.prepend(note);
  }
  async function request(body){
    if(sending||translating||!connected())return;body={...body,request_id:body.request_id||crypto.randomUUID()};sending=true;readVersion++;clearTimeout(timer);entryButtons.forEach(button=>button.disabled=true);titleTranslator.refresh();
    root.querySelectorAll('button').forEach(b=>b.disabled=true);create.disabled=true;
    if(body.action==='ideas'){dailyRequested=true;showLoading('GPT-6 Luna і Claude Haiku пропонують нові теми',0);}
    try{
      const data=await api(channelEndpoint,'POST',body);sending=false;
      if(!connected())return;
      if(data.cancelled){closeModal();showProjectList();openNewEpisodeWizard();return;}
      if(data.project_id){closeModal();refreshProjects().catch(()=>{});await selectProject(data.project_id);return;}
      draw(data);
    }catch(error){sending=false;showError(error,()=>request(body));}
    finally{sending=false;if(connected()){create.disabled=!input.value.trim();entryButtons.forEach(button=>button.disabled=false);root.querySelectorAll('button').forEach(button=>button.disabled=false);titleTranslator.refresh();}}
  }
  function chooseTopic(data,index){
    readVersion++;topicSelected=true;
    const topic=data.ideas[index];input.value=topic.title;input.readOnly=false;input.hidden=false;showCreate(false);
    if(state.channel?.settings?.stream_24_7===true){root.innerHTML=`${topic.uk?`<p class="muted">${esc(topic.uk)}</p>`:''}<div class="episode-topic-actions"><button class="primary" id="stream-create-idea">Створити випуск</button></div>`;root.querySelector('#stream-create-idea').onclick=()=>{const title=input.value.trim();if(title)createEpisode(title);};return;}
    root.innerHTML=`${topic.uk?`<p class="muted">${esc(topic.uk)}</p>`:''}<label class="episode-word-count">${episodeIcon('count')}Тривалість ${scriptLengthInput('id="idea-words"',data.target_words,data.words_per_minute)}</label><div class="episode-topic-actions"><button class="primary glow-action thumb-writer-button" id="ideas-create-openings">${projectCostIcons.claude_code}<span>Створити зачини · Opus</span></button></div>`;
    scriptLengthWatch(root.querySelector('#idea-words'));
    root.querySelector('#ideas-create-openings').onclick=()=>{
      const title=input.value.trim();if(!title){status('Введіть назву випуску.',true);return;}
      const words=scriptLengthWords(root.querySelector('#idea-words'));
      if(!scriptLengthValid(words)){status('Вкажіть тривалість '+scriptLengthLimits(data.words_per_minute)+'.',true);return;}
      return request({action:'openings',index,title,ideas_id:data.id,target_words:words,new_episode:true});
    };
  }
  function drawReference(){
    if(!reference||!connected())return;
    showCreate(false);input.readOnly=false;input.hidden=false;
    if(state.channel?.settings?.stream_24_7===true){
      root.innerHTML=`<div class="episode-reference-card"><img src="${esc(reference.thumbnail_url)}" alt="Прев’ю референсу"><span>${esc(reference.author)}</span></div><div class="episode-topic-actions"><button class="primary glow-action" id="stream-reference-thumbnail">Створити прев’ю</button></div><p id="stream-reference-error" role="status"></p>`;
      const button=root.querySelector('#stream-reference-thumbnail');button.disabled=sending||translating;
      button.onclick=async()=>{if(sending||translating)return;const title=input.value.trim();if(!title){input.focus();return;}sending=true;button.disabled=true;const requestId=reference.requestId||(reference.requestId=crypto.randomUUID());try{const result=await api(`/api/channels/${encodeURIComponent(cid)}/idea-reference/stream-thumbnail`,'POST',{reference_id:reference.id,title,request_id:requestId});if(!connected())return;closeModal();showProjectList();if(result.thumbnail_status==='failed')status('Випуск створено. Не вдалося запустити прев’ю: '+result.thumbnail_error,true);}catch(error){if(connected()){root.querySelector('#stream-reference-error').textContent=error.message;button.disabled=false;}}finally{sending=false;}};
      titleTranslator.refresh();return;
    }
    root.innerHTML=`<div class="episode-reference-card"><img src="${esc(reference.thumbnail_url)}" alt="Прев’ю референсу"><span>${esc(reference.author)}</span></div><label class="trend-idea-check" ${state.channel?.hero_reference?'':'title="Додайте головного героя в налаштуваннях каналу, розділ «Основне»"'}><input id="reference-use-hero" type="checkbox" ${state.channel?.hero_reference?'checked':'disabled'}><span>Використати ведучого каналу на прев’ю${state.channel?.hero_reference?'':' (додайте його в налаштуваннях каналу)'}</span></label><label class="episode-word-count">${episodeIcon('count')}Тривалість ${scriptLengthInput('id="idea-words"',lastData?.target_words||2000,lastData?.words_per_minute)}</label><div class="episode-topic-actions"><button class="primary glow-action thumb-writer-button" id="reference-openings">${projectCostIcons.claude_code}<span>Створити зачини · Opus</span></button></div>`;
    scriptLengthWatch(root.querySelector('#idea-words'));
    root.querySelector('#reference-openings').onclick=()=>request({action:'clone_openings',reference_id:reference.id,use_hero:root.querySelector('#reference-use-hero').checked,use_channel_wishes:!!root.querySelector('#reference-use-wishes')?.checked,title:input.value.trim(),target_words:scriptLengthWords(root.querySelector('#idea-words'))});
    root.querySelector('#reference-openings').disabled=sending||translating;titleTranslator.refresh();
  }
  async function importReference(){
    const field=$('episode-reference-url'),note=$('episode-reference-status');
    if(!field||!connected()||sending||entry!=='reference'||reference||$('episode-reference-copy').disabled)return;
    const url=field.value.trim(),version=++referenceVersion;
    if(!url){note.textContent='';return;}
    const copy=$('episode-reference-copy');copy.disabled=true;
    clearTimeout(timer);note.innerHTML='<span class="export-spinner"></span> Отримуємо ідею…';
    try{
      const data=await api(`/api/channels/${cid}/idea-reference`,'POST',{url});
      if(!connected()||version!==referenceVersion||field.value.trim()!==url||entry!=='reference')return;
      reference=data;entryTitles.reference=data.title;input.value=data.title;note.textContent='';root.hidden=false;drawReference();
    }catch(error){if(connected()&&version===referenceVersion)note.textContent=error.message;}
    finally{if(copy.isConnected&&version===referenceVersion)copy.disabled=!!reference||!field.value.trim();}
  }
  const referenceInput=$('episode-reference-url');
  if(referenceInput){
    referenceInput.oninput=()=>{clearTimeout(referenceTimer);referenceVersion++;reference=null;root.hidden=true;input.hidden=true;$('episode-reference-status').textContent='';$('episode-reference-copy').disabled=!referenceInput.value.trim();
      if(state.channel?.settings?.stream_24_7!==true)return;
      try{const url=new URL(referenceInput.value.trim()),host=url.hostname.toLowerCase();const id=host==='youtu.be'?url.pathname.match(/^\/([^/]+)\/?$/)?.[1]:['youtube.com','www.youtube.com','m.youtube.com','music.youtube.com'].includes(host)?url.pathname==='/watch'?url.searchParams.get('v'):url.pathname.match(/^\/(?:shorts|live|embed)\/([^/]+)\/?$/)?.[1]:null;if(['http:','https:'].includes(url.protocol)&&!url.username&&!url.password&&(!url.port||['80','443'].includes(url.port))&&/^[A-Za-z0-9_-]{11}$/.test(id||''))referenceTimer=setTimeout(importReference,500);}catch{}
    };
    $('episode-reference-copy').onclick=importReference;
    referenceInput.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();importReference();}};
  }
  async function poll(){
    if(!connected())return;
    const version=++readVersion;
    try{const data=await api(`${channelEndpoint}?view=topics`);if(connected()&&version===readVersion)draw(data);}
    catch(error){if(connected()&&version===readVersion)showError(error,poll);}
  }
  function showLoading(label,targetWords=lastData?.target_words){
    if(ideasRefresh)ideasRefresh.disabled=true;
    root.innerHTML=`<div class="episode-writing" role="status"><span class="export-spinner"></span><div><strong>${label}</strong><small>${targetWords?targetWords.toLocaleString('uk-UA')+' слів':'Готуємо список ідей'}</small></div></div>`;
  }
  function prepareIdeas(){
    if(dailyRequested){showError(new Error('Не вдалося оновити список ідей. Спробуйте ще раз.'),()=>request({action:'ideas',refresh:true}));return;}
    return request({action:'ideas',if_stale:true});
  }
  function draw(data,passive=false){
    if(!connected())return;lastData=data;clearTimeout(timer);
    if(entry==='reference'){if(reference)drawReference();return;}
    if(entry==='title')return;
    if(ideasRefresh){ideasRefresh.hidden=entry!=='topics';ideasRefresh.disabled=sending||data.status==='running';}
    topicSelected=false;
    input.value=data.selected?.title||'';input.readOnly=false;input.hidden=true;showCreate(false);
    if(data.stream_needs_refresh&&data.status!=='running'){root.innerHTML='<p class="muted">Ці ідеї створено для попереднього формату. Оновіть їх для трансляцій.</p><button class="secondary episode-action" id="stream-refresh-ideas">Оновити ідеї</button>';root.querySelector('#stream-refresh-ideas').onclick=()=>request({action:'ideas',refresh:true});return;}
    if(data.stale&&!passive){prepareIdeas();return;}
    if(data.status==='running'){
      const label={ideas:'GPT-6 Luna і Claude Haiku пропонують нові теми',openings:'Opus готує зачини',script:'Opus пише сценарій',metadata:'Opus готує метадані'}[data.stage];
      showLoading(label,data.stage==='ideas'?0:data.target_words);   // ideas have no script length (29 November 2026)
      timer=setTimeout(poll,2000);return;
    }
    const error=data.status==='failed'?errorBox(data.error||'Запит не завершено'):'';
    if(!data.ideas){
      if(passive){root.innerHTML=error;return;}
      if(data.status==='failed'){root.innerHTML=error+`<button class="secondary episode-action" id="ideas-retry">${episodeIcon('refresh')}<span>Спробувати ще раз</span></button>`;root.querySelector('#ideas-retry').onclick=()=>request({action:'ideas',refresh:true});}
      else prepareIdeas();
      return;
    }
    root.innerHTML=error+`<div class="episode-options episode-topic-options">${data.ideas.map((row,i)=>(data.used_idea_indexes||[]).includes(i)?'':`<button data-idea="${i}">${episodeIcon('episode')}<span><strong>${esc(row.title)}</strong>${row.uk?`<small>${esc(row.uk)}</small>`:''}</span>${ideaAuthorMark(row.model)}</button>`).join('')}</div>${(data.used_idea_indexes||[]).length>=data.ideas.length?'<p class="muted">Усі ці теми вже використані. Натисніть ↻, щоб отримати нові.</p>':''}`;
    root.querySelectorAll('[data-idea]').forEach(b=>b.onclick=()=>chooseTopic(data,Number(b.dataset.idea)));
  }
  selectEntry('title');
  if(draft)draw(draft);else await poll();
}


// who thought of an idea, a small mark on its right (user, 29 November 2026: «значок іконку біля кожної справа, щоб видно
// було, хто це придумав»); older ideas without a model show none
const IDEA_AUTHORS={
  'openai/gpt-6-luna':{name:'GPT-6 Luna',svg:'<svg viewBox="0 0 24 24" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="1.6"><ellipse cx="12" cy="12" rx="4.2" ry="8.6"/><ellipse cx="12" cy="12" rx="4.2" ry="8.6" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="4.2" ry="8.6" transform="rotate(120 12 12)"/></g></svg>'},
  'anthropic/claude-haiku-5.5':{name:'Claude Haiku 5.5',svg:typeof projectCostIcons==='object'&&projectCostIcons.claude_code?projectCostIcons.claude_code:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6 5.6 18.4" stroke="currentColor" stroke-width="1.8"/></svg>'}};
function ideaAuthorMark(model){
  const author=IDEA_AUTHORS[model];
  if(!author)return '';
  return `<i class="idea-author" title="Придумала ${esc(author.name)}" aria-label="Придумала ${esc(author.name)}">${author.svg}</i>`;
}
