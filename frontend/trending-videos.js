/* Shared competitor ideas; late reads stay scoped to the current page. */
const trendDays = new Intl.NumberFormat('uk-UA', {style:'unit', unit:'day', unitDisplay:'long'});
// how old a popular film is, in the largest whole unit: «5 років тому», «8 місяців тому» (the «Популярні» tab)
function trendAge(days){
  if(!Number.isFinite(days))return '';
  const format=new Intl.RelativeTimeFormat('uk',{numeric:'auto'});
  return days>=365?format.format(-Math.floor(days/365),'year'):days>=30?format.format(-Math.floor(days/30),'month'):days>=7?format.format(-Math.floor(days/7),'week'):format.format(-days,'day');
}
function trendingCard(video, icons={}, sort='x'){
  const number=value=>new Intl.NumberFormat('uk-UA',{notation:'compact',maximumFractionDigits:1}).format(value);
  if(!/^[A-Za-z0-9_-]{11}$/.test(video.id))return '';
  const days=Math.max(0,Math.floor((Date.now()-Date.parse(video.published_at))/86400000));
  const period=sort==='popular'?trendAge(days):days===0?'сьогодні':Number.isFinite(days)?`за ${trendDays.format(days)}`:'';
  const icon=icons?.[video.competitor_id];
  const code=typeof video.title_language==='string'?video.title_language.toLowerCase():'';
  const language=/^[a-z]{2,3}$/.test(code)&&!['uk','ru'].includes(code)?`<span class="trend-language" title="Мова заголовка: ${code.toUpperCase()}">${code.toUpperCase()}</span> `:'';

  const avatar=typeof icon==='string'&&(/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(icon)||/^\/api\/trending-videos\/icon\/[A-Za-z0-9_-]+\?v=[0-9a-f]{12}$/.test(icon))?`<img class="trend-channel-avatar" src="${icon}" alt="" width="20" height="20" loading="lazy">`:'';
  const subscribers=video.subscribers==null?'':`<span class="trend-subscribers" title="Підписники" aria-label="${esc(number(video.subscribers))} підписників"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/><circle cx="9" cy="7" r="4"/></svg><span>${number(video.subscribers)}</span></span>`;
  return `<article class="project-card has-cover cover-ready trend-card"><img class="project-cover" src="https://i.ytimg.com/vi/${video.id}/hqdefault.jpg" loading="lazy" alt=""><button type="button" class="project-open trend-open" data-use-idea="${video.id}" aria-label="Використати ідею ${esc(video.title)}"><div class="project-title-spacer" aria-hidden="true"></div><div class="project-meta"><strong class="trend-views" title="Перегляди"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg><span>${video.approximate?'≈':''}${number(video.views)}</span>${period?`<small class="trend-date">${period}</small>`:''}</strong>${sort==='popular'?'':sort==='hourly'||video.score==null?`<span class="trend-score" title="Перегляди за годину: ${esc(number(video.views))} поділити на години від публікації${video.score==null?'':` · ${esc(video.score)}× до медіани каналу`}">${esc(number(video.hourly??0))}/год</span>`:`<span class="trend-score" title="Перегляди на день відносно медіани інших недавніх відео цього каналу схожої тривалості · ${esc(number(video.hourly??0))} за годину">↑ ${esc(video.score)}×</span>`}<span class="project-duration">${Math.floor(video.duration/60)}:${String(video.duration%60).padStart(2,'0')}</span></div></button><div class="project-actions"><button type="button" class="project-action trend-dismiss" data-dismiss-video="${video.id}" title="Більше не пропонувати" aria-label="Більше не пропонувати «${esc(video.title)}»"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2m-9 0 1 14h8l1-14M10 10v6m4-6v6"/></svg></button></div><h2><a class="trend-youtube" href="https://www.youtube.com/watch?v=${video.id}" target="_blank" rel="noopener noreferrer" title="Відкрити відео на YouTube" aria-label="Відкрити «${esc(video.title)}» на YouTube"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M23 7.2a3 3 0 0 0-2.1-2.1C19 4.6 12 4.6 12 4.6s-7 0-8.9.5A3 3 0 0 0 1 7.2 31 31 0 0 0 .5 12 31 31 0 0 0 1 16.8a3 3 0 0 0 2.1 2.1c1.9.5 8.9.5 8.9.5s7 0 8.9-.5a3 3 0 0 0 2.1-2.1 31 31 0 0 0 .5-4.8 31 31 0 0 0-.5-4.8ZM9.7 15V9l5.8 3-5.8 3Z"/></svg></a><a class="project-title-rename trend-title-link" href="https://www.youtube.com/watch?v=${video.id}" target="_blank" rel="noopener noreferrer" title="Відкрити на YouTube: ${esc(video.title)}">${language}${esc(video.title)}</a></h2><div class="trend-details">${video.title_uk?`<p class="trend-title-uk" lang="uk" title="${esc(video.title_uk)}">${esc(video.title_uk)}</p>`:''}<div class="trend-channel-row"><a class="trend-channel" href="https://www.youtube.com/channel/${encodeURIComponent(video.competitor_id)}" target="_blank" rel="noopener noreferrer">${avatar}<span>${esc(video.competitor_name)}</span></a>${/^UC[A-Za-z0-9_-]{22}$/.test(video.competitor_id||'')?`<button type="button" class="trend-channel-remove" data-remove-competitor="${video.competitor_id}" title="Видалити канал зі списку конкурентів" aria-label="Видалити «${esc(video.competitor_name)}» зі списку конкурентів"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2m-9 0 1 14h8l1-14M10 10v6m4-6v6"/></svg></button>`:''}${subscribers}</div></div></article>`;   // no line with our own channels on the card (user, 19 November 2026)
}
function openTrendingVideos({updateUrl=true}={}){
  cancelLocationRestore();++state.navigation;stopPlayback();
  if(state.poll){clearTimeout(state.poll);state.poll=null;}
  if(state.exportWatch){clearInterval(state.exportWatch);state.exportWatch=null;}
  if(state.channel)state.trendingPreviousChannel=state.channel.id;
  state.channel=null;state.project=null;state.projects=[];state.assets=[];state.selected=null;state.selectedTransition=null;state.selectedTrack=null;state.view='trending';
  closeModal();renderChannels();renderProject();status('');if(updateUrl)syncRoute();
  const root=$('trending-page');
  root.innerHTML='<div class="overview-top trend-top"><div class="overview-heading trend-heading"><h1 id="trending-title">Тренди</h1><button type="button" class="history-button outline channel-settings-button trend-refresh" title="Оновити" aria-label="Оновити"><svg class="project-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 4v6h6M4 9a8 8 0 1 1-1 7"/></svg></button><button type="button" class="history-button outline channel-settings-button trend-competitors" title="Конкуренти" aria-label="Конкуренти"><svg class="project-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M2 21v-2a6 6 0 0 1 12 0v2m2-7a5 5 0 0 1 6 5v2"/></svg></button></div><div class="overview-actions"><div class="trend-sort" role="group" aria-label="Сортування"><button type="button" data-trend-sort="x" title="Свіжі тренди: відео, сильні і відносно свого каналу (X), і за переглядами на годину">Тренди за 15 днів</button><button type="button" data-trend-sort="popular" title="Найпопулярніші відео кожного конкурента за всю історію: по 10 з кожного каналу">Популярні</button></div></div></div><section class="trending-view"><p class="trend-feedback" role="status">Завантажуємо…</p><div class="overview-projects trend-grid"></div></section>';
  const navigation=state.navigation;
  const live=()=>root.isConnected&&state.navigation===navigation&&state.view==='trending'&&!root.hidden;
  const button=root.querySelector('.trend-refresh'),feedback=root.querySelector('.trend-feedback'),grid=root.querySelector('.trend-grid');
  const competitorsButton=root.querySelector('.trend-competitors');
  if(competitorsButton)competitorsButton.onclick=()=>openCompetitorsWindow();
  const sortBox=root.querySelector('.trend-sort');   // taken before the heading moves to the toolbar above
  $('trending-toolbar').replaceChildren(root.querySelector('.trend-top'));
  // «Популярні» has its own list and its own ↻ (user, 3 December 2026: «в кожного канала… топ-10… за всю історію»)
  let trends=null,popular=null,data=null,timer=null,readVersion=0,readFailures=0,refreshing=false,cardMarkup='';const used=new Set();
  // the sort the author picked last stays for the next visit (user, 16 November 2026: «перемикач… по іксу… за годину»)
  let sort='x';try{const saved=localStorage.getItem('trend-sort');if(saved==='popular')sort=saved;}catch{}
  const useList=()=>{data=sort==='popular'?popular:trends;};
  const paintSort=()=>sortBox?.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.trendSort===sort)));
  if(sortBox)sortBox.onclick=event=>{const pick=event.target.closest('[data-trend-sort]');if(!pick||pick.dataset.trendSort===sort)return;const wasPopular=sort==='popular';sort=pick.dataset.trendSort;try{localStorage.setItem('trend-sort',sort);}catch{}paintSort();useList();readyAt=0;if(wasPopular!==(sort==='popular')){cardMarkup='';grid.innerHTML='';if(data)render();load();}else render();};
  paintSort();
  // one feed for the trends (user, 4 December 2026: «обєднай тренд за 15 днів и за короткий час… общий фид»): each video's place
  // by X (the server's order) and its place by views an hour are averaged, so a film strong on both comes first
  const ordered=list=>{
    if(sort==='popular')return list;
    const byHour=new Map([...list].sort((a,b)=>(b.hourly??0)-(a.hourly??0)).map((video,i)=>[video,i]));
    return list.map((video,i)=>[video,i+byHour.get(video)]).sort((a,b)=>a[1]-b[1]||(b[0].hourly??0)-(a[0].hourly??0)).map(row=>row[0]);
  };
  const readAt=()=>{if(data?.retry_after>0)readyAt=Math.max(readyAt,Date.now()+data.retry_after*1000);};
  const schedule=(delay=2000)=>{clearTimeout(timer);if(live())timer=setTimeout(load,delay);};
  let readyAt=0,coolTimer=null;   // the button stays grey while a refresh runs, for the minute after one, and on the key's daily limit
  const clock=t=>new Date(t*1000).toLocaleString('uk-UA',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
  function setRunning(running){
    const now=Date.now()/1000,limited=!!data?.limit_until&&data.limit_until>now,cooling=readyAt>Date.now();
    button.disabled=running||limited||cooling;button.classList.toggle('is-loading',running);button.setAttribute('aria-busy',String(running));
    const last=data?.last_refresh?`Оновлено ${clock(data.last_refresh)}.`:'';
    const why=running?(sort==='popular'?'Збираємо популярні відео…':'Оновлюємо добірку…'):limited?`${data.limit_note||'Ліміт YouTube'}. Можна знову після ${clock(data.limit_until)}.`:cooling?`Можна оновити за ${Math.ceil((readyAt-Date.now())/1000)} с.`:'Оновити зараз.';
    button.title=[why,last].filter(Boolean).join(' ');button.setAttribute('aria-label',button.title);
    clearTimeout(coolTimer);
    if(!running&&live()&&(cooling||limited))coolTimer=setTimeout(()=>{if(live())setRunning(refreshing||!!data?.running);},Math.min(60000,Math.max(1000,cooling?readyAt-Date.now()+50:(data.limit_until-now)*1000)));
  }
  function render(){
    if(!live()||!data)return;
    // one list of competitors for the whole studio, so no filter by our channel (user, 29 November 2026)
    const filtered=data.videos.filter(v=>!used.has(v.id));
    const markup=ordered(filtered).map(video=>trendingCard(video,data.competitor_icons,sort)).join('');
    if(markup!==cardMarkup){cardMarkup=markup;grid.innerHTML=markup;}
    const running=refreshing||data.running;
    setRunning(running);
    const progress=data.progress?.total?` · ${data.progress.done} з ${data.progress.total} каналів`:'';
    feedback.textContent=sort==='popular'?(running&&!filtered.length?'Збираємо популярні відео'+progress:!data.competitors?'Додайте конкурентів у налаштуваннях каналу.':!data.checked&&data.errors?.length?'Не вдалося зібрати популярні відео. Спробуйте ще раз.':!data.checked?'Натисніть ↻, щоб зібрати найпопулярніші відео кожного конкурента.':running?'Збираємо популярні відео'+progress:''):running?'Оновлюємо добірку…':!data.competitors?'Додайте конкурентів у налаштуваннях каналу.':!data.checked&&data.errors?.length?'Не вдалося оновити добірку. Спробуйте ще раз.':!data.checked?'Натисніть ↻, щоб отримати добірку.':!filtered.length?'Нових відео за три тижні поки немає.':'';
    feedback.hidden=!feedback.textContent;
  }
  async function load(){
    if(!live())return;
    clearTimeout(timer);const version=++readVersion;
    try{
      const forPopular=sort==='popular';
      const result=await api(forPopular?'/api/trending-videos/popular':'/api/trending-videos');if(!live()||version!==readVersion||forPopular!==(sort==='popular'))return;
      if(forPopular)popular=result;else trends=result;useList();readFailures=0;readAt();
      render();if(data.running)schedule(sort==='popular'?4000:2000);
    }catch(error){if(live()&&version===readVersion){feedback.hidden=false;feedback.textContent=error.httpStatus===404?'Розділ підготовлено. Він стане доступним після безпечного перезапуску студії, коли поточні роботи завершаться.':error.message;if(error.httpStatus===404)button.disabled=true;else schedule(Math.min(15000,2000*2**readFailures++));}}
  }
  grid.onclick=event=>{
    // the trash beside a competitor's name takes the channel off the studio's list of competitors, with its films
    // (user, 3 December 2026: «смітник при наведенні… щоб удалити канал з списка»)
    const drop=event.target.closest('[data-remove-competitor]');
    if(drop&&live()){
      const id=drop.dataset.removeCompetitor,name=(data?.videos.find(v=>v.competitor_id===id)?.competitor_name)||'канал';
      modal(`Видалити «${name}» зі списку конкурентів?`,'<p>Його відео зникнуть з трендів і популярних. Повернути канал можна, додавши посилання на нього знову.</p>',[{label:'Видалити зі списку',icon:'trash',danger:true,run:async()=>{
        try{
          await api('/api/competitors/'+encodeURIComponent(id),'DELETE');closeModal();
          for(const list of [trends,popular])if(list)list.videos=list.videos.filter(v=>v.competitor_id!==id);
          if(live())render();
        }catch(error){status(error.message,true);}
      }}]);
      return;
    }
    const trash=event.target.closest('[data-dismiss-video]');
    if(trash&&live()){
      // the author does not want this one: it leaves the suggestions for good (POST /api/trending-videos/dismiss)
      const id=trash.dataset.dismissVideo,video=data?.videos.find(v=>v.id===id);trash.disabled=true;
      api('/api/trending-videos/dismiss','POST',{video_id:id,title:video?.title||''}).then(()=>{used.add(id);render();})
        .catch(error=>{trash.disabled=false;feedback.hidden=false;feedback.textContent=error.message;});
      return;
    }
    const button=event.target.closest('[data-use-idea]');if(!button||!live())return;
    const video=data?.videos.find(video=>video.id===button.dataset.useIdea);
    if(video)openTrendingIdea(video,state.trendingPreviousChannel||'',()=>{used.add(video.id);render();});
  };
  button.onclick=async()=>{
    if(refreshing||data?.running)return;
    refreshing=true;readVersion++;clearTimeout(timer);setRunning(true);feedback.hidden=false;feedback.textContent='Оновлюємо добірку…';let refreshNote='';
    try{const result=await api(sort==='popular'?'/api/trending-videos/popular/refresh':'/api/trending-videos/refresh','POST',{});if(!live())return;await load();if(result.running)schedule();else if(result.limit_until){data={...data,...result};}else if(result.retry_after){readyAt=Date.now()+result.retry_after*1000;}}
    catch(error){refreshNote=error.message;}
    finally{refreshing=false;if(live()){if(data)render();else setRunning(false);if(refreshNote){feedback.hidden=false;feedback.textContent=refreshNote;}}}
  };
  load();
}
document.getElementById('trending-videos').addEventListener('click',()=>openTrendingVideos());


function openTrendingIdea(video, preferredChannel='', onUsed=()=>{}){
  const channels=state.channels||[];
  // the channel comes first and alone; the rest of the form opens once it is chosen (user, 18 November 2026: «в першу
  // чергу мені потрібно вибрати канал… лише канал. Потім… вже далі йде основне»)
  // never preselected: the author always picks the channel (user, 3 December 2026)
  const selected=null;
  const isStream=()=>channels.find(c=>c.id===root?.querySelector('[name=channel]').value)?.settings?.stream_24_7===true;
  const navigation=state.navigation,requestId=crypto.randomUUID();
  let generation,root,submit,titleTranslator,ready=false,sending=false,translating=false,wordsEdited=false,channelRead=0;
  const live=()=>root?.isConnected&&state.modalGeneration===generation&&state.navigation===navigation&&!$('modal-backdrop').hidden;
  const valid=()=>ready&&!sending&&!translating&&!!root?.querySelector('[name="channel"]').value&&!!root?.querySelector('[name="title"]').value.trim();
  modal('Використати ідею',`<div class="trend-idea-form"><label>Канал<select name="channel" aria-label="Канал для ідеї">${selected?'':'<option value="" selected disabled>Оберіть канал</option>'}${channels.map(c=>`<option value="${esc(c.id)}" ${c.id===selected?.id?'selected':''}>${esc(c.name)}</option>`).join('')}</select></label><div class="trend-idea-rest" ${selected?'':'hidden'}><label>Заголовок<span class="trend-title-row"><span class="trend-title-flag trend-language" title="Мова заголовка"></span><input name="title" aria-label="Заголовок випуску" type="text" maxlength="100" value="${esc(video.title)}"></span></label><figure class="trend-idea-video"><img class="trend-idea-preview" src="https://i.ytimg.com/vi/${video.id}/hqdefault.jpg" alt="Прев’ю конкурента"><figcaption class="trend-title-original"></figcaption></figure><label class="trend-idea-check"><input name="use_thumbnail" type="checkbox" checked><span>Використовувати прев’ю конкурента</span></label><label class="trend-idea-check" data-hero-choice><input name="use_hero" type="checkbox" ${selected?.hero_reference?'checked':'disabled'}><span class="trend-hero-avatar"></span><span>Використати ведучого каналу на прев’ю</span></label><label class="trend-idea-check" data-wishes-choice hidden><input name="use_wishes" type="checkbox"><span>Адаптувати під мій стиль</span><span class="trend-style-strip"></span></label><label class="episode-word-count trend-idea-words">Тривалість ${scriptLengthInput('name="words" aria-label="Тривалість ролика"',2000)}</label></div><p class="trend-idea-feedback muted" role="status" hidden></p></div>`,[{
    label:'Створити відео',icon:'magic',primary:true,enabled:valid,run:async()=>{
      if(!live()||!valid())return;
      const cid=root.querySelector('[name="channel"]').value,title=root.querySelector('[name="title"]').value.trim();
      const count=scriptLengthWords(words);
      const note=root.querySelector('.trend-idea-feedback');
      if(!isStream()&&(!Number.isInteger(count)||!scriptLengthValid(count))){note.hidden=false;note.textContent='Вкажіть тривалість '+scriptLengthLimits(words.dataset.wpm);return;}
      if(title.length>100){note.hidden=false;note.textContent='Скоротіть заголовок до 100 символів';return;}
      const useThumbnail=root.querySelector('[name="use_thumbnail"]').checked;
      sending=true;note.hidden=true;root.querySelectorAll('input,select').forEach(field=>field.disabled=true);words.disabled=true;titleTranslator.refresh();
      try{
        await api('/api/trending-videos/use','POST',{channel_id:cid,video_id:video.id,title,target_words:count,use_thumbnail:useThumbnail,use_hero:useThumbnail&&root.querySelector('[name="use_hero"]').checked,use_channel_wishes:useThumbnail&&!root.querySelector('[data-wishes-choice]').hidden&&root.querySelector('[name="use_wishes"]').checked,request_id:requestId});
        onUsed();
        if(!live())return;
        closeModal();
        await selectChannel(cid);   // the channel's page, where the new card shows «Opus готує зачини» (user, 16 November 2026)
      }catch(error){if(live()){note.hidden=false;note.textContent=error.message;}}
      finally{sending=false;if(live()){root.querySelectorAll('input,select').forEach(field=>field.disabled=false);words.disabled=false;submit.disabled=!valid();titleTranslator.refresh();syncHero();}}
    }
  }]);
  generation=state.modalGeneration;root=$('modal-body').querySelector('.trend-idea-form');
  StudioUI.picker(root.querySelector('[name="channel"]'),{picture:id=>channelIdentityIcon(channels.find(c=>c.id===id))});   // channel logos in the list
  submit=$('modal-actions').querySelector('button');submit.disabled=true;
  // the word count sits beside the create button, on its left (user, 20 November 2026: «біля кнопки зліва… просто сценарій»)
  const words=root.querySelector('[name="words"]'),wordsLabel=words.closest('label');$('modal-actions').prepend(wordsLabel);wordsLabel.hidden=root.querySelector('.trend-idea-rest').hidden;
  root.querySelector('[name="title"]').oninput=()=>{submit.disabled=!valid();};
  // the title follows the chosen channel's language at once, with flags: ours beside the field, the competitor's
  // original under it (user, 18 November 2026: «заголовок… одразу має перевестись на мову… каналу… знизу… на
  // оригінальній мові… флажок»)
  // the language as the trend cards mark it: its letters in a small box, not a flag (user, 18 November 2026:
  // «прапори ці заміни на значки… прямокутничок і писала мова»)
  const codeOf=code=>String(code||'').toUpperCase();
  const original=root.querySelector('.trend-title-original'),flag=root.querySelector('.trend-title-flag');
  let titleLanguage=video.title_language||'';
  const showFlags=()=>{
    flag.textContent=codeOf(titleLanguage);flag.hidden=!titleLanguage;
    // the competitor's own title stands under its preview as the video's caption (user, 18 November 2026: «це має
    // бути підпис ролика»)
    const clip=document.createElement('span');clip.className='trend-clip';
    if(video.title_language){const chip=document.createElement('span');chip.className='trend-language';chip.textContent=codeOf(video.title_language);clip.append(chip,' ');}
    clip.append(video.title);original.replaceChildren(clip);
    // the ready Ukrainian translation under the original, smaller and without a chip, to know what the video is about
    // (user, 20 November 2026: «під ним має бути ще й українська… меншим шрифтом»)
    if(video.title_uk&&video.title_language!=='uk'&&video.title_uk.trim()!==video.title.trim()){const uk=document.createElement('span');uk.className='trend-clip-uk';uk.lang='uk';uk.textContent=video.title_uk;original.append(uk);}
  };
  root.querySelector('[name="title"]').addEventListener('input',showFlags);
  async function toChannelLanguage(){
    const cid=root.querySelector('[name="channel"]').value;if(!cid)return;
    try{
      const options=await titleTranslationOptions(),code=options.channels?.[cid];
      if(!live()||root.querySelector('[name="channel"]').value!==cid||!code)return;
      const field=root.querySelector('[name="title"]');
      if(code===video.title_language){field.value=video.title;titleLanguage=code;showFlags();submit.disabled=!valid();return;}
      await titleTranslator.translate(code);
      if(live()&&root.querySelector('[name="channel"]').value===cid&&field.value.trim()!==video.title.trim()){titleLanguage=code;showFlags();}
    }catch(error){/* the original title stays editable when the translation cannot run */}
  }
  titleTranslator=bindTitleTranslation(root.querySelector('[name="title"]'),{channelId:()=>root.querySelector('[name="channel"]').value,live,enabled:()=>!sending,onBusy:value=>{translating=value;if(live())submit.disabled=!valid();}});
  $('modal-body').channelSettingsCleanup=()=>titleTranslator.dispose();
  words.oninput=()=>{wordsEdited=true;};scriptLengthWatch(words);
  const syncHero=()=>{
    const field=root.querySelector('[name="use_hero"]'),hasHero=!!channels.find(channel=>channel.id===root.querySelector('[name="channel"]').value)?.hero_reference;
    const heroUrl=channels.find(channel=>channel.id===root.querySelector('[name="channel"]').value)?.hero_reference?.url;
    root.querySelector('.trend-hero-avatar').innerHTML=heroAvatar(heroUrl);
    // no style thumbnails to read: «Адаптувати під мій стиль» is gone
    field.disabled=sending||!hasHero||!root.querySelector('[name="use_thumbnail"]').checked;
    field.closest('label').hidden=!hasHero;   // a channel without a host shows no host choice at all
    if(!hasHero)field.checked=false;
    field.closest('label').title=hasHero?'':'Додайте ведучого в налаштуваннях каналу';
    // «Адаптувати під мій стиль»: the competitor's idea drawn in our channel's look (our recent thumbnails and wishes)
    const wishes=root.querySelector('[name="use_wishes"]');
    wishes.closest('label').hidden=true;wishes.checked=false;   // «Адаптувати під мій стиль» is gone (user, 26 November 2026: «крок до шаблонізації»)
    wishes.closest('label').title='Ідея з прев’ю конкурента, а стиль з наших прев’ю й побажань каналу';
    wishes.disabled=sending;
  };
  let styleFor=null;
  // the channel's four thumbnails «Адаптувати під мій стиль» copies, read once a channel
  function styleThumbs(cid){
    if(!cid||cid===styleFor)return;styleFor=cid;const strip=root.querySelector('.trend-style-strip');strip.innerHTML='';
    api(`/api/channels/${encodeURIComponent(cid)}/style-thumbnails`).then(data=>{if(live()&&styleFor===cid)strip.outerHTML=styleStrip(data.thumbnails).replace('thumb-style-strip','thumb-style-strip trend-style-strip')||'<span class="trend-style-strip"></span>';}).catch(()=>{});
  }
  function syncWorkflow(){
    wordsLabel.hidden=root.querySelector('.trend-idea-rest').hidden||isStream();
    const label=submit.querySelector('span:last-child');
    if(label)label.textContent=isStream()?'Створити прев’ю':'Створити відео';
  }
  root.querySelector('[name="use_thumbnail"]').onchange=syncHero;
  syncHero();
  syncWorkflow();
  async function recommendation(){
    const version=++channelRead,cid=root.querySelector('[name="channel"]').value;
    if(!cid)return;
    try{
      const data=await api(`/api/channels/${encodeURIComponent(cid)}/episode-ideas?view=topics`);
      if(live()&&version===channelRead&&!sending)scriptLengthSet(words,!wordsEdited&&Number.isInteger(data.target_words)?data.target_words:null,data.words_per_minute);
    }catch(error){/* The editable default remains available when a recommendation cannot be read. */}
  }
  root.querySelector('[name="channel"]').onchange=()=>{root.querySelector('.trend-idea-rest').hidden=!root.querySelector('[name="channel"]').value;syncWorkflow();submit.disabled=!valid();titleTranslator.refresh();toChannelLanguage();const field=root.querySelector('[name="use_hero"]');field.checked=!!channels.find(channel=>channel.id===root.querySelector('[name="channel"]').value)?.hero_reference;syncHero();recommendation();};
  api('/api/health').then(health=>{
    if(!live())return;ready=health.trending_use_idea===true;submit.disabled=!valid();
    if(!ready){const note=root.querySelector('.trend-idea-feedback');note.hidden=false;note.textContent='Оновлення стане доступним після безпечного перезапуску студії';}
  }).catch(error=>{if(live()){const note=root.querySelector('.trend-idea-feedback');note.hidden=false;note.textContent=error.message;}});
  recommendation();
  showFlags();
  if(selected)toChannelLanguage();
}
