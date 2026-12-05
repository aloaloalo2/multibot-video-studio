const monitorStorageKey='multibot-studio-monitor';
function loadMonitorSettings(){
  // a first visit hears the voice: a silent ▶ read as a broken voice; the author's own choice is remembered below
  const defaults={monitorMuted:false,monitorVolume:1,monitorPreviousVolume:1};
  if(new URLSearchParams(location.search).get('muted')==='1')return {monitorMuted:true,monitorVolume:0,monitorPreviousVolume:1};
  try{
    const saved=JSON.parse(localStorage.getItem(monitorStorageKey));
    if(!saved || typeof saved.volume!=='number' || !Number.isFinite(saved.volume))return defaults;
    const volume=Math.max(0,Math.min(1,saved.volume));
    const previous=typeof saved.previousVolume==='number' && Number.isFinite(saved.previousVolume) && saved.previousVolume>0?Math.min(1,saved.previousVolume):(volume || 1);
    const muted=saved.muted===true || volume===0;
    return {monitorMuted:muted,monitorVolume:muted?0:volume,monitorPreviousVolume:previous};
  }catch{return defaults;}
}

const state = {
  channels: [], channel: null, projects: [], project: null, assets: [], assetsLoading:false, projectExports:new Map(),
  selected: null, selectedTrack: null, libraryTab: 'all',
  playhead: 0, playing: false, ...loadMonitorSettings(), scrubbing:false, audioNodes: [], zoom: 1, busy: false, job: null, poll: null, exportWatch: null,
  activeLayer: null, replaceMode: false, previewNodes: new Map(), previewSignature: '', navigation: 0, restoringProject:false,
  previewZoom:1,previewPanX:0,previewPanY:0,
  view:'editor',plan:null,planError:'',planSettingsMatch:null,
  selectedGroup:null,selectedTransition:null,expandedGroup:null,compactTimeline:true,multiSelection:[]
};

const $ = id => document.getElementById(id);
let studioFontCatalog=[];
const studioFontsReady=fetch('/fonts/catalog.json').then(async response=>{
  if(!response.ok)throw new Error('Каталог шрифтів недоступний');
  const entries=await response.json();
  // A family the page defines already (Inter, the interface's own) is not defined again: a second rule for it, not yet
  // loaded, took over and the whole interface showed the system font for a moment, then Inter again (user, 26 November
  // 2026: «коли оновлюю сторінку шрифт змінюється від іншого до іншого»). The others wait for their file (block): with
  // swap a frame's text showed a stand-in font first and changed when its own came in.
  const defined=new Set([...document.fonts].map(face=>face.family.replace(/^["']|["']$/g,'')));
  const style=document.createElement('style');style.id='studio-font-faces';
  style.textContent=entries.filter(entry=>!defined.has(entry.family)).flatMap(entry=>[
    `@font-face{font-family:${JSON.stringify(entry.family)};src:url('/fonts/${entry.regular}') format('truetype');font-weight:400;font-display:block;}`,
    `@font-face{font-family:${JSON.stringify(entry.family)};src:url('/fonts/${entry.bold}') format('truetype');font-weight:700;font-display:block;}`
  ]).join('\n');document.head.append(style);studioFontCatalog=entries;
  return Promise.all([document.fonts.load('500 32px Golos'),document.fonts.load('500 32px Literata')]);
}).catch(error=>{console.error('Шрифти студії:',error);return [];});
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const trashIcon='<svg class="trash-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 4h4m-8 3 1 13h10l1-13M10 11v5m4-5v5"/></svg>';
const exportSpinner='<span class="export-spinner" aria-hidden="true"></span>';
const exportButtonLabel=$('export-open').innerHTML;
function setTrashButton(button,label,iconOnly=false){button.innerHTML=trashIcon+(iconOnly?'':`<span>${esc(label)}</span>`);button.classList.add('trash-button');button.setAttribute('aria-label',label);}
setTrashButton($('delete-selected'),'Прибрати фрагмент');
const channelIcon = '<svg class="channel-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="14" rx="3"/><path d="M8 21h8M10 8l5 3-5 3z"/></svg>';
const seconds = value => Number.isFinite(Number(value)) ? Math.max(0, Number(value)) : 0;
// hours once a film passes one (user, 29 November 2026: an 11:53 fireplace read «713:24», «таймлайн не показує години»)
const clockHM = n => n >= 3600 ? `${Math.floor(n / 3600)}:${String(Math.floor(n / 60) % 60).padStart(2,'0')}:${String(n % 60).padStart(2,'0')}` : `${String(Math.floor(n / 60)).padStart(2,'0')}:${String(n % 60).padStart(2,'0')}`;
const clock = value => clockHM(Math.floor(seconds(value)));
// the playhead's own time with hundredths of a second (user, 25 November 2026: «тут мілісек додай», «лише 2 цифри»)
const clockMs = value => { const cs = Math.max(0, Math.floor(seconds(value) * 100 + 1e-6)), n = Math.floor(cs / 100); return `${clockHM(n)}.${String(cs % 100).padStart(2,'0')}`; };
const projectIcon='<svg class="project-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 3v18M17 3v18M3 8h4m-4 8h4m10-8h4m-4 8h4m-11-5 4 3-4 3z"/></svg>';

function locationRoute(){if(/^\/trending\/?$/.test(location.pathname))return {view:'trending'};const match=location.pathname.match(/^\/channels\/([0-9a-f]{16})(?:\/projects\/([0-9a-f]{24})(\/(?:plan|agent|preview|languages))?)?\/?$/);return match?{channelId:match[1],projectId:match[2],view:match[3]==='/plan'?'plan':match[3]==='/agent'?'agent':match[3]==='/preview'?'thumb':match[3]==='/languages'?'langs':'editor'}:null;}
let restoreGeneration=0,restoreTimer=null;
function cancelLocationRestore(){restoreGeneration++;if(restoreTimer!==null){clearTimeout(restoreTimer);restoreTimer=null;}state.restoringProject=false;$('project-loading').hidden=true;}
async function restoreCurrentLocation(){
  cancelLocationRestore();
  ++state.navigation;
  state.restoringProject=!!locationRoute()?.projectId;
  $('project-loading').hidden=!state.restoringProject || !!state.project;
  if(state.restoringProject && !state.project)$('channel-overview').hidden=true;
  globalThis.document?.documentElement?.classList.remove('restoring-project');   // the hidden attribute takes over from the page's first mark
  const generation=restoreGeneration,path=location.pathname;
  try{await loadChannels(undefined,{restoreLocation:true});}
  catch(error){
    if(generation!==restoreGeneration || location.pathname!==path)return;
    status(`Не вдалося відкрити сторінку: ${error.message}. Спробуємо ще раз.`,true);
    restoreTimer=setTimeout(()=>{if(generation===restoreGeneration && location.pathname===path)restoreCurrentLocation();},4000);
  }
}
function syncRoute(replace=false){
  const path=state.view==='trending'?'/trending':state.channel?`/channels/${state.channel.id}${state.project?'/projects/'+state.project.id+(state.view==='plan'?'/plan':state.view==='agent'?'/agent':state.view==='thumb'?thumbRoute:state.view==='langs'?'/languages':''):''}`:'/';
  if(location.pathname!==path || location.search || location.hash)history[replace?'replaceState':'pushState'](null,'',path);
}

async function api(path, method='GET', body) {
  if(method==='GET'&&typeof sharedStudioRead==='function')return sharedStudioRead(path,()=>apiTransport(path,method,body));
  if(method!=='GET'&&typeof invalidateStudioReads==='function')invalidateStudioReads(path);
  try{return await apiTransport(path,method,body);}
  finally{if(method!=='GET'){if(typeof invalidateStudioReads==='function')invalidateStudioReads(path);soonChannelActivity();}}
}
// a started or stopped job shows on the channel and the card at once, not at the next 5-second read
let soonActivityTimer=null;
function soonChannelActivity(){clearTimeout(soonActivityTimer);soonActivityTimer=setTimeout(()=>{if(activityReading())soonChannelActivity();else pollChannelActivity();},400);}
// Reads a project does not need for its first picture wait while it opens: the browser keeps six connections to the
// studio, and costs, exports, CapCut, frame counts and waveforms used to take them while the frame's own picture waited
// behind (user, 3 December 2026: «карточки проєктів дуже довго відкриваються… це ж може бути миттєво»).
const BACKGROUND_READ=/^\/api\/projects\/[0-9a-f]{24}\/(?:costs|capcut-ready|exports|frames-drawn|production-edits|disk)(?:\?|$)/;
let backgroundGate=Promise.resolve();
function holdBackgroundReads(opening){
  const gate=Promise.race([opening.catch(()=>{}).then(()=>new Promise(r=>setTimeout(r,700))),new Promise(r=>setTimeout(r,2500))]);
  backgroundGate=gate;return gate;
}
async function apiTransport(path, method='GET', body) {
  if(method==='GET'&&BACKGROUND_READ.test(path))await backgroundGate;
  const options = {method, headers: {'Accept':'application/json'}};
  if (body !== undefined) {options.headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(body);}
  const startupRead=method==='GET' && (path==='/api/health' || path==='/api/channels' || path==='/api/studio/status' || path.startsWith('/api/projects?') || /^\/api\/projects\/[0-9a-f]{24}(?:\/(?:assets|plan|analysis|export\/active))?$/.test(path.split('?')[0]) || typeof pooledStudioPath==='function'&&pooledStudioPath(path));
  for(let attempt=0;;attempt++){
    const controller=startupRead||/^\/api\/projects\/[0-9a-f]{24}\/script-draft(?:\/|$)/.test(path)?new AbortController():null;
    const timeout=controller?setTimeout(()=>controller.abort(),15000):null;
    if(controller)options.signal=controller.signal;
    try {
      const response=await fetch(path,options);
      let data;
      try{data=await response.json();}catch(error){if(error.name==='AbortError')throw error;const invalid=new Error(`Сервер повернув помилку ${response.status}.`);invalid.httpStatus=response.status;throw invalid;}
      if(!response.ok){const error=new Error(data.error || data.message || `Помилка ${response.status}`);error.httpStatus=response.status;throw error;}
      return data;
    } catch(error) {
      const transient=!error.httpStatus || error.httpStatus>=500;
      if(startupRead && transient && attempt<2){await new Promise(resolve=>setTimeout(resolve,250*(attempt+1)));continue;}
      if(error.name==='AbortError')throw new Error('Студія занадто довго не відповідає');
      throw error;
    } finally {if(timeout!==null)clearTimeout(timeout);}
  }
}

function status(message, error=false) {
  $('status-line').textContent = message;
  const banner = $('banner');
  if (error) {banner.textContent=message; banner.hidden=false;}
  else {banner.hidden=true;}
}

const modalActionPaths={
  save:'<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z"/><path d="M7 3v6h10M7 21v-8h10v8"/>',
  add:'<path d="M12 5v14M5 12h14"/>',
  refresh:'<path d="M3 4v6h6M4 9a8 8 0 1 1-1 7"/>',
  check:'<path d="m5 12 4 4L19 6"/>',
  magic:'<path d="m21.6 3.6-1.2-1.2a1.2 1.2 0 0 0-1.7 0L2.4 18.6a1.2 1.2 0 0 0 0 1.7l1.2 1.2a1.2 1.2 0 0 0 1.7 0L21.6 5.4a1.2 1.2 0 0 0 0-1.8M14 7l3 3M5 6v4M19 14v4M10 2v2M7 8H3M21 16h-4M11 3H9"/>'
};
function modalActionIcon(action){
  const key=action.icon||({'Зберегти':'save','Додати':'add','Додати канал':'add','Оновити':'refresh','Спробувати ще раз':'refresh','Застосувати':'check'}[action.label]);
  return modalActionPaths[key]?`<svg class="action-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${modalActionPaths[key]}</svg>`:'';
}
function modalSubmitTarget(event,body,actions){
  if(event.defaultPrevented||event.repeat||event.isComposing||event.key!=='Enter'||!(event.target instanceof HTMLInputElement)||!['text','search','number',''].includes(event.target.type))return null;
  const fields=[...body.querySelectorAll('input,select,textarea')].filter(field=>!field.disabled&&field.type!=='hidden'&&field.getClientRects().length);
  if(fields.length!==1||fields[0]!==event.target)return null;
  return actions.querySelector('.primary:not(:disabled)');
}
function disposeModalEditors(){
  const body=$('modal-body'),cleanup=body.channelSettingsCleanup;
  delete body.channelSettingsCleanup;
  cleanup?.();
}
function modal(title, body, actions=[]) {
  state.modalGeneration=(state.modalGeneration||0)+1;
  disposeModalEditors();
  stopModalMedia();
  $('modal-backdrop').classList.remove('rename-modal-open','settings-modal-open','thumb-modal-open','channel-settings-open','episode-ideas-open','stream-compare-open');
  delete $('modal-backdrop').dataset.planMode;
  $('modal-back')?.remove();
  $('modal-title').textContent = title;
  $('modal-body').innerHTML = body;
  const box = $('modal-actions'); box.replaceChildren();
  for (const action of actions) {
    const button = document.createElement('button');
    button.type='button';
    if(action.icon==='trash' || /^(Прибрати|Видалити)(?:\s|$)/u.test(action.label))setTrashButton(button,action.label);
    else if(action.icon==='export'){button.classList.add('icon-label-button');button.append($('export-open').querySelector('.export-icon').cloneNode(true));const label=document.createElement('span');label.textContent=action.label;button.append(label);}
    else {const icon=modalActionIcon(action);if(icon){button.innerHTML=icon;const label=document.createElement('span');label.textContent=action.label;button.append(label);}else button.textContent=action.label;}
    if (action.primary) button.classList.add('primary');
    if (action.danger) button.classList.add('danger');
    if(!action.primary&&!action.danger)button.classList.add('secondary');
    let running=false;
    button.addEventListener('click',async event=>{
      if(running||button.disabled)return;running=true;button.disabled=true;button.setAttribute('aria-busy','true');
      try{await action.run(event);}catch(error){status(error.message||'Не вдалося виконати дію.',true);}finally{running=false;button.removeAttribute('aria-busy');if(button.isConnected)button.disabled=action.enabled?!action.enabled():false;}
    });
    box.append(button);
  }
  box.hidden=!box.children.length;
  if(typeof StudioUI!=='undefined'){StudioUI.enhance($('modal-body'));StudioUI.enhance(box);}
  $('modal-backdrop').hidden=false;
  // the name field of a small dialog is ready to type into; a long form keeps the page's focus where it is
  const field=$('modal-body').querySelector('input[type=text]:not([disabled]),input:not([type]):not([disabled])');
  if(field&&$('modal-body').querySelectorAll('input,select,textarea').length<=3)setTimeout(()=>field.focus(),0);
  else if(document.activeElement instanceof HTMLElement)document.activeElement.blur();
}
function stopModalMedia() {$('modal-body').querySelectorAll('audio,video').forEach(media=>media.pause());}
function closeModal() {if(studioAutosave.timer&&$('studio-folder')?.isConnected)saveStudioSettingsNow();state.modalGeneration=(state.modalGeneration||0)+1;disposeModalEditors();stopModalMedia();$('modal-backdrop').hidden=true;$('modal-backdrop').classList.remove('rename-modal-open','settings-modal-open','thumb-modal-open','channel-settings-open','episode-ideas-open','stream-compare-open');}
$('modal-close').addEventListener('click',closeModal);
$('modal-backdrop').addEventListener('click', event => {if (event.target === $('modal-backdrop')) closeModal();});
document.addEventListener('keydown', event => {if (event.key==='Escape' && !$('modal-backdrop').hidden) closeModal();});
// Enter in a one-line field does what the dialog's main button does
$('modal-body').addEventListener('keydown',event=>{
  const primary=modalSubmitTarget(event,$('modal-body'),$('modal-actions'));if(!primary)return;
  event.preventDefault();primary.click();
});

async function loadChannels(preferred,{restoreLocation=false}={}) {
  const route=restoreLocation?locationRoute():null;
  const generation=restoreGeneration,path=location.pathname;
  const [health,data] = await Promise.all([api('/api/health'),api('/api/channels')]);
  if(restoreLocation&&(generation!==restoreGeneration||path!==location.pathname))return false;
  if(health.api_version!==2 || health.layer_mode!=='item' || health.plan_workflow!=='audio_required')throw new Error('Запущена стара копія студії. Потрібен перезапуск студії та оновлення сторінки.');
  state.channels = data.channels || [];
  renderChannels();
  if(route?.view==='trending'){openTrendingVideos({updateUrl:false});return true;}
  if (!state.channels.length) {
    if(route)throw new Error('Канал тимчасово недоступний');
    ++state.navigation;stopPlayback();state.assets=[];state.selected=null;state.selectedTransition=null;
    state.channel=null; state.projects=[]; state.project=null;
    renderProject();syncRoute(true); status('Додайте папку каналу, щоб почати.'); return;
  }
  if(route && !state.channels.some(item=>item.id===route.channelId))throw new Error('Канал тимчасово недоступний');
  const channel = state.channels.find(item=>item.id===(preferred || route?.channelId)) || state.channels.find(item=>item.id===state.channel?.id) || state.channels[0];
  const restoreProject=!!route?.projectId && channel.id===route.channelId;
  if(!await selectChannel(channel.id,{updateUrl:!restoreLocation,loadProjects:!restoreProject}))return;
  if(restoreLocation){
    if(restoreProject){
      if(!await selectProject(route.projectId,{updateUrl:false,view:route.view}))return;
      // the list for the way back, read once the episode's own reads are done: it no longer competes with them
      const navigation=state.navigation;
      setTimeout(()=>{if(state.navigation===navigation)refreshProjects().catch(error=>console.warn('Не вдалося оновити список випусків',error));},3000);
    }
    syncRoute(true);
  }
}

function channelIdentityIcon(channel){
  return channel?.icon_url?`<img class="channel-icon channel-avatar" src="${esc(channel.icon_url)}" alt="" draggable="false">`:channelIcon;
}
const channelActivity=new Set(),channelExporting=new Set(),channelPublishing=new Set(),projectActivities=new Map();
const channelNoticeStorage='videokey-channel-notices';
let channelNoticeData={};
try{channelNoticeData=JSON.parse(localStorage.getItem(channelNoticeStorage))||{};}catch{}
function saveChannelNotices(){try{localStorage.setItem(channelNoticeStorage,JSON.stringify(channelNoticeData));}catch{}}
function acknowledgeChannelNotice(id){
  const notice=channelNoticeData[id];
  if(notice){notice.seen=notice.id;saveChannelNotices();}
  renderChannelNotices();
}
function renderChannelNotices(){
  let acknowledged=false;
  for(const button of document.querySelectorAll('.channel-select[data-channel-id]')){
    const badge=button.querySelector('.channel-busy');if(!badge)continue;
    const id=button.dataset.channelId,notice=channelNoticeData[id];
    if(notice&&state.view==='editor'&&state.channel?.id===id&&notice.seen!==notice.id){notice.seen=notice.id;acknowledged=true;}
    // the author's own pause or stop needs no mark; work that stopped by itself shows a pause sign (user, 15 November 2026)
    const busy=channelActivity.has(id),unread=notice&&notice.id!==notice.seen&&notice.status!=='paused';
    const stopped=notice?.status==='stopped';
    badge.hidden=!busy&&!unread;
    badge.className='channel-busy'+(!busy&&unread?(stopped?' is-stopped':notice.publish?' is-complete is-published':' is-complete'):'')+(busy&&channelExporting.has(id)?' is-exporting':busy&&channelPublishing.has(id)&&!channelWork[id]?.length?' is-publishing':'');
    badge.innerHTML=!busy&&unread?StudioUI.icon(stopped?'pause':'check'):'';
    const label=busy&&channelExporting.has(id)?'У каналі йде експорт':busy&&channelPublishing.has(id)&&!channelWork[id]?.length?'У каналі йде публікація на YouTube':busy&&channelWork[id]?.length?`У каналі йде: ${channelWork[id].join(' · ')}`:busy?'У каналі триває робота':stopped?'Робота зупинилась сама':'Роботу завершено';
    badge.setAttribute('aria-label',label);badge.title=label;
    // 👌 N днів: videos scheduled that far ahead, shown only when no spinner or mark stands there (user, 3 December 2026)
    let runway=button.querySelector('.channel-runway');const days=Number(channelRunway[id])||0;
    if(!runway){runway=document.createElement('span');runway.className='channel-runway';button.append(runway);}
    runway.hidden=!days||!badge.hidden;
    if(days){const word=days%10===1&&days%100!==11?'день':[2,3,4].includes(days%10)&&![12,13,14].includes(days%100)?'дні':'днів';runway.textContent=`👌 ${days} ${word}`;runway.title=`Ролики заплановані ще на ${days} ${word}`;}
    const count=button.querySelector('.channel-count'),projects=busy?Number(channelProjectCounts[id])||0:0;
    if(count){count.hidden=!projects;count.textContent=projects?String(projects):'';count.title=projects?`Випусків у роботі: ${projects}`:'';}
  }
  if(acknowledged)saveChannelNotices();
}
let channelActivityPending=false,channelProjectCounts={},channelWork={},channelRunway={};
// a read of the studio's state that hangs on a busy server no longer stops the next ones: it held the flag, every later
// read returned at once, and the tab's count stood still until the page was reloaded (user, 3 December 2026: «треба аж
// оновити сторінку, щоб… змінилася ця циферка»). After ACTIVITY_STUCK ms a new read starts and the old one's answer is dropped.
const ACTIVITY_STUCK=30000;
function activityReading(){return !!channelActivityPending&&Date.now()-channelActivityPending<ACTIVITY_STUCK;}
// the channel's own work (a voice sample in its settings) spins the channel with no episode card to spin: the page
// names it beside «Випуски» and opens the settings (user, 17 November 2026: «там крутиться, тут нічого не крутиться»)
function renderChannelWork(){
  const heading=document.querySelector('.overview-heading');if(!heading)return;
  let chip=document.getElementById('overview-channel-work');
  const labels=state.channel?channelWork[state.channel.id]||[]:[];
  if(!labels.length){chip?.remove();return;}
  if(!chip){
    chip=document.createElement('button');chip.id='overview-channel-work';chip.type='button';chip.className='overview-channel-work';
    chip.onclick=()=>{if(state.channel)openChannelSettings(state.channel);};heading.append(chip);
  }
  const text=labels.join(' · ');
  if(chip.dataset.text!==text){chip.dataset.text=text;chip.innerHTML=`${exportSpinner}<span>${esc(text)}</span>`;}
  chip.title=`У каналі йде: ${text}. Відкрити налаштування каналу`;chip.setAttribute('aria-label',chip.title);
}
const languageWork=new Set();   // projects whose languages work now, from /api/studio/status
function renderProjectActivities(){
  for(const card of document.querySelectorAll('.project-card')){
    const activity=projectActivities.get(card.dataset.projectId),kind=typeof activity==='object'?activity?.kind:activity,open=card.querySelector('.project-open');
    const percent=typeof activity==='object'&&Number.isFinite(activity.progress)?` · ${activity.progress}%`:'';
    // a paused episode reads «На паузі» at once, while the phrase being made still finishes in the background
    // a language job the author started after the pause comes through the server's filter and shows (app.studio_work_status)
    const working=!!open&&['створення зачинів','створення сценарію','створення метаданих','редактура сценарію','озвучення сценарію','розпізнавання озвучки','режисура','мови','музика й ефекти','агент студії','збільшення до 4K'].includes(kind);   // every kind that spins the channel spins its card too
    card.classList.toggle('stage-working',working);
    card.setAttribute('aria-busy',String(!!kind||card.classList.contains('producing')||card.classList.contains('exporting')||card.classList.contains('thumb-running')));
    updateProjectDeleteButton(card,kind);
    const key=JSON.stringify([activity??null,!!card._project?.episode_paused]);
    if(card._activityKey===key)continue;
    card._activityKey=key;
    for(const previous of card.querySelectorAll('.project-stage-job,.project-stage-stop,.project-stage-control'))previous.remove();
    if(!working)continue;
    const box=document.createElement('div');box.className='project-making project-stage-job';box.setAttribute('role','status');
    box.innerHTML=`<span class="project-export-label">${exportSpinner}<span>${kind==='збільшення до 4K'?`${activity?.paused?'4K на паузі':'Збільшення до 4K'}${activity?.total?percent:activity?.stage?' · '+esc(activity.stage):''}`:kind==='створення зачинів'?'Opus готує зачини':kind==='створення сценарію'?'Opus пише сценарій':kind==='редактура сценарію'?'Opus редагує сценарій':kind==='створення метаданих'?'Opus готує метадані':kind==='озвучення сценарію'?(activity.queued?'HeyGen · у черзі'+(activity.queue_position?' · '+activity.queue_position:''):activity.revision?'Переозвучуємо'+percent:activity.with_kit?'Озвучка і підготовка'+percent:activity.with_plan?'Озвучка і план'+percent:'Озвучуємо сценарій'+percent):kind==='розпізнавання озвучки'?'Розпізнаємо озвучку':kind==='музика й ефекти'?'Музика й ефекти':kind==='агент студії'?'Агент працює':kind==='мови'?languageActivityLabel(activity.jobs):activity?.stage==='kit'?'Підготовка':activity?.stage==='retime'?'План переходить на озвучку':'Режисер складає план'}</span></span>`;
    if(kind==='збільшення до 4K'){
      const progress=Number.isFinite(activity?.progress)?Math.max(0,Math.min(100,activity.progress)):0;
      const bar=document.createElement('span');bar.className='project-export-progress';bar.setAttribute('role','progressbar');bar.setAttribute('aria-label','Збільшення до 4K');bar.setAttribute('aria-valuemin','0');bar.setAttribute('aria-valuemax','100');
      if(Number.isFinite(activity?.progress))bar.setAttribute('aria-valuenow',String(progress));
      const fill=document.createElement('span');fill.dataset.smooth='upscale:'+card.dataset.projectId;progressTo(fill.dataset.smooth,progress);bar.append(fill);box.append(bar);paintSmoothProgress(box);
    }
    // the narration and the director pause with the same round button as the frames (user, 16 November 2026)
    const narrating=kind==='озвучення сценарію';
    const pausableLanguage=kind==='мови'&&(activity?.jobs||[]).some(job=>['translate','voice'].includes(job.kind));
    // Opus writing pauses with the same button too, and play starts that step again (user, 19 November 2026)
    const writing=['створення зачинів','створення сценарію','створення метаданих','редактура сценарію'].includes(kind);
    if(kind==='збільшення до 4K'&&activity?.canPause){
      const control=document.createElement('button');control.type='button';control.className='production-control project-stage-control';
      const paused=!!activity.paused,label=paused?'Продовжити 4K':'Призупинити 4K';control.title=label;control.setAttribute('aria-label',label);
      control.innerHTML=paused?'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 10 7-10 7z" fill="currentColor"/></svg>':'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14M16 5v14" stroke="currentColor" stroke-width="4"/></svg>';
      control.onclick=async event=>{event.stopPropagation();control.disabled=true;try{await api(`/api/projects/${encodeURIComponent(card.dataset.projectId)}/stream-media-control`,'POST',{action:paused?'resume':'pause'});await pollChannelActivity();}catch(error){control.disabled=false;status(error.message,true);}};
      card.append(control);
    }
    if(narrating||writing||kind==='режисура'||pausableLanguage){
      const control=productionControl(card.dataset.projectId,true);control.classList.add('project-stage-control');
      if(narrating&&activity?.cancelling)control.disabled=true;
      card.append(control);
    }
    open.insertBefore(box,open.querySelector('.project-meta'));
  }
}

// «Перекладаємо · DE, FR», «Озвучуємо переклад · PL»: the card says which language work runs (user, 15 November 2026)
function languageActivityLabel(jobs){
  let list=Array.isArray(jobs)?jobs:[];
  // a HeyGen voicing waiting its turn (user, 16 November 2026: «хай пише озвучка в черзі… в перекладах теж»)
  if(list.length&&list.every(job=>job.queued)){const first=list[0];return 'HeyGen · у черзі'+(first.code?' · '+String(first.code).toUpperCase():'')+(first.queue_position?' · '+first.queue_position:'');}
  list=list.filter(job=>!job.queued);
  const codes=kinds=>[...new Set(list.filter(job=>kinds.includes(job.kind)).map(job=>String(job.code||'').toUpperCase()).filter(Boolean))].join(', ');
  for(const [kinds,label] of [[['translate'],'Перекладаємо'],[['voice','sample','save-audio','refit'],'Озвучуємо переклад'],[['thumbnail'],'Прев’ю перекладу']]){
    const found=codes(kinds);if(found||list.some(job=>kinds.includes(job.kind)))return label+(found?' · '+found:'');
  }
  return 'Працюємо з мовами';
}
function paintLanguageTabBusy(){
  const tab=document.getElementById('view-langs');if(!tab)return;
  const task=state.project?projectActivities.get(state.project.id):null;
  const open=!!state.project&&document.getElementById('project-langs')?.dataset.project===state.project.id;
  const busy=(open&&typeof langBusy==='function'&&langBusy())||(typeof task==='object'&&task?.kind==='мови')||languageWork.has(state.project?.id);
  // work started elsewhere (the automation, the card's play, another tab) while «Мови» stands open and idle: read it
  // again, so its cards show the job and lock their buttons
  // (once a stretch of work: the page is not redrawn every few seconds under the author's typing)
  if(!languageWork.has(state.project?.id))paintLanguageTabBusy.readFor=null;
  if(open&&languageWork.has(state.project.id)&&typeof langBusy==='function'&&!langBusy()&&typeof loadLangs==='function'&&paintLanguageTabBusy.readFor!==state.project.id){
    paintLanguageTabBusy.readFor=state.project.id;loadLangs(state.project.id);
  }
  tab.classList.toggle('tab-busy',!!busy);
  let spinner=tab.querySelector('.tab-spinner');
  if(busy&&!spinner){spinner=document.createElement('span');spinner.className='export-spinner tab-spinner';spinner.setAttribute('aria-hidden','true');tab.append(spinner);}
  if(!busy&&spinner)spinner.remove();
  tab.title=busy?'Іде робота з мовами':'';
}
function updateProjectDeleteButton(card,kind){
  const button=card.querySelector('.project-action.delete');if(!button)return;
  const task=typeof projectActivities!=='undefined'?projectActivities.get(card.dataset.projectId):null;
  const reason=kind||(typeof task==='object'?task?.kind:task)||(card.classList.contains('exporting')?'експорт':card.classList.contains('producing')?'створення кадрів':card.classList.contains('thumb-running')?'створення прев’ю':null);
  button.disabled=!!reason;
  button.title=reason?`Триває ${reason}. Видалення доступне після зупинки або завершення роботи.`:'Видалити випуск';
}

// the tab's title counts the episodes at work, «(⏳ 3) VideoKey Studio» (user, 3 December 2026): a hidden tab still
// reads the status, only every 20 s, so the count stays true while the author is in another tab
let hiddenActivityPoll=0;
let tabWorkCount=0;
function paintTabTitle(count=tabWorkCount){tabWorkCount=count;document.title=(count?`⏳${count} · `:'')+'VideoKey Studio';}
function youtubeSeconds(hours){return Math.min(42610,hours*3600);}
function youtubeHoursLabel(hours){return hours>=12?'11:50 год':`${hours} год`;}
async function pollChannelActivity(){
  if(activityReading())return;
  if(document.hidden){if(Date.now()-hiddenActivityPoll<20000)return;hiddenActivityPoll=Date.now();}
  const run=channelActivityPending=Date.now(),stale=()=>channelActivityPending!==run;
  try{
    const previousStages=[...projectActivities].filter(([,task])=>['створення зачинів','створення сценарію','створення метаданих','редактура сценарію','режисура','розпізнавання озвучки','озвучення сценарію'].includes(typeof task==='object'?task?.kind:task)).map(([id])=>id);
    const activity=await api('/api/studio/status');if(stale())return;channelActivity.clear();channelExporting.clear();channelPublishing.clear();projectActivities.clear();
    if(typeof discoverThumbnailActivity==='function')for(const task of activity.activities||[])if(task.kind==="прев'ю")discoverThumbnailActivity(task.project_id);
    // every kind of work per episode: the narration and the director can run side by side (backend/script_timing.py)
    const kinds=new Map(),seen=(id,kind)=>{if(!kinds.has(id))kinds.set(id,new Set());kinds.get(id).add(kind);},kitting=new Set();
    for(const task of activity.activities||[])if(task.kind==='режисура'&&task.stage==='kit')kitting.add(task.project_id);
    // one label a card: a kind the card shows is never replaced by one it does not (a thumbnail hid «Музика й ефекти»);
    // the languages' own spinner reads its own set, whatever else runs (16 November 2026 stability pass)
    const cardKinds=['створення зачинів','створення сценарію','створення метаданих','редактура сценарію','озвучення сценарію','розпізнавання озвучки','режисура','мови','музика й ефекти','агент студії','збільшення до 4K'];
    languageWork.clear();
    for(const task of activity.activities||[])if(task.project_id){
      seen(task.project_id,task.kind);
      if(task.kind==='мови')languageWork.add(task.project_id);
      const current=projectActivities.get(task.project_id),currentKind=typeof current==='object'?current?.kind:current;
      if(current&&cardKinds.includes(currentKind)&&!cardKinds.includes(task.kind))continue;
      if(task.kind==='мови'){if(!current||!cardKinds.includes(currentKind))projectActivities.set(task.project_id,{kind:'мови',jobs:task.jobs||[]});}
      else if(task.kind==='збільшення до 4K')projectActivities.set(task.project_id,{kind:task.kind,progress:task.progress,done:task.done,total:task.total});   // 29 November 2026
      else projectActivities.set(task.project_id,task.kind);
    }
    for(const line of activity.busy||[]){const match=line.match(/^(розпізнавання озвучки|режисура|озвучення сценарію):.*\(([0-9a-f]{24})\)$/);if(match){seen(match[2],match[1]);projectActivities.set(match[2],match[1]);}}
    // exports count too, each episode once (user, 3 December 2026: «всі процеси… і експорт теж має рахуватись»)
    for(const job of activity.exports||[])if(job.project_id)seen(job.project_id,'експорт');
    // a publication counts too (3 December 2026); a server without publishing_projects yet names only the channels
    if(activity.publishing_projects)for(const id of activity.publishing_projects)seen(id,'публікація');
    else for(const id of activity.publishing_channels||[])seen('channel:'+id,'публікація');
    paintTabTitle(kinds.size);
    for(const task of activity.activities||[])if(task.kind==='режисура'&&['kit','retime'].includes(task.stage)&&projectActivities.get(task.project_id)==='режисура')projectActivities.set(task.project_id,{kind:'режисура',stage:task.stage});
    // Only active narration needs a separate phrase-progress read.
    const narrationIds=[...kinds].filter(([,set])=>set.has('озвучення сценарію')).map(([id])=>id);
    await Promise.all(narrationIds.map(async id=>{try{const data=await api(`/api/projects/${id}/narration`);if(['queued','running','cancelling'].includes(data.job?.status)){const progress=data.job.total>0?Math.min(99,Math.max(0,Math.floor((data.job.completed||0)/data.job.total*100))):0;projectActivities.set(id,{kind:'озвучення сценарію',progress,revision:!!data.revision?.id&&data.revision.id===data.job.id,queued:data.job.status==='queued',queue_position:data.job.queue_position,cancelling:data.job.status==='cancelling',with_plan:!!kinds.get(id)?.has('режисура'),with_kit:kitting.has(id)});}else if(projectActivities.get(id)==='озвучення сценарію')projectActivities.delete(id);}catch{}}));
    await Promise.all((activity.activities||[]).filter(task=>task.kind==='обробка відео'&&task.project_id).map(async task=>{try{
      const data=await api(`/api/projects/${encodeURIComponent(task.project_id)}/stream-media`),job=data.job;
      if(job?.kind==='upscale'&&['queued','running'].includes(job.status)){
        const total=Number(job.total)||0,done=Number(job.done)||0;
        projectActivities.set(task.project_id,{kind:'збільшення до 4K',stage:job.stage,done,total,progress:total?Math.min(100,Math.floor(done/total*100)):undefined,paused:!!job.paused,canPause:(data.controls||[]).includes('pause')});
      }
    }catch{}}));
    if(stale())return;
    renderProjectActivities();paintLanguageTabBusy();
    const newProduction=(activity.activities||[]).some(task=>task.kind==='створення кадрів'&&(state.projects||[]).some(project=>project.id===task.project_id&&!['requested','in_progress'].includes(project.production_request?.status)));
    if(!state.project&&(previousStages.some(id=>!projectActivities.has(id))||newProduction))await refreshProjects();
    channelProjectCounts=activity.channel_projects||{};channelWork=activity.channel_work||{};channelRunway=activity.channel_runway||{};
    for(const id of activity.active_channels||[])channelActivity.add(id);
    for(const id of activity.exporting_channels||[]){channelActivity.add(id);channelExporting.add(id);}
    // a channel publishing on YouTube turns in the card's light blue (user, 19 November 2026)
    for(const id of activity.publishing_channels||[]){channelActivity.add(id);channelPublishing.add(id);}
    for(const [id,notice] of Object.entries(activity.channel_notices||{})){
      channelNoticeData[id]={...notice,seen:channelNoticeData[id]?.seen};
    }
    saveChannelNotices();renderChannelNotices();renderChannelWork();
  }catch(error){console.warn('Стан каналів тимчасово недоступний',error);}
  finally{if(channelActivityPending===run)channelActivityPending=false;}
}
(function channelActivityLoop(delay=5000){setTimeout(async()=>{await pollChannelActivity();channelActivityLoop();},delay);})(0);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)pollChannelActivity();});
window.addEventListener('focus',()=>pollChannelActivity());

function renderChannels() {
  const list=$('channel-list'); list.replaceChildren();
  for (const channel of state.channels) {
    const row=document.createElement('div'); row.className='channel-item'+(state.channel?.id===channel.id?' active':''); row.setAttribute('role','listitem');
    const choose=document.createElement('button'); choose.className='channel-select'; choose.type='button';choose.innerHTML=`${channelIdentityIcon(channel)}<span class="channel-name">${esc(channel.name)}</span>`; choose.title=channel.name;choose.dataset.channelId=channel.id;const count=document.createElement('span');count.className='channel-count';count.hidden=true;choose.append(count);const spinner=document.createElement('span');spinner.className='channel-busy';spinner.hidden=!channelActivity.has(channel.id);spinner.setAttribute('role','status');spinner.setAttribute('aria-label','У каналі триває робота');choose.append(spinner);
    choose.addEventListener('click',()=>{acknowledgeChannelNotice(channel.id);selectChannel(channel.id).catch(error=>status(error.message,true));});
    // the row lights up under the pointer to its very edge, so a click on that edge, outside the button, opens the channel
    // too (user, 3 December 2026: «на краєчок… виділення приймає, але клік не працює»)
    row.addEventListener('click',event=>{if(!choose.contains(event.target)&&!event.target.closest('button,a,input'))choose.click();});
    row.dataset.channelId=channel.id;row.append(choose); list.append(row);
  }
  wireChannelOrder(list);
  renderChannelNotices();
  pollChannelActivity();
}

async function selectChannel(id,{updateUrl=true,loadProjects=true}={}) {
  if(updateUrl)cancelLocationRestore();
  const navigation=++state.navigation;
  stopPlayback();
  const channel=state.channels.find(item=>item.id===id) || null;
  if (!channel) return false;
  // the list of a busy studio can take a second or two: the clicked channel lights up at once, so the click is seen
  // (user, 15 November 2026: «інколи нажимаю на канал, а воно мені не відкриває»)
  for(const row of document.querySelectorAll('#channel-list .channel-item'))row.classList.toggle('active',row.dataset.channelId===id);
  // a channel read before opens at once from the page's memory, and the fresh list replaces it when the server answers
  // (user, 2 December 2026: «миттєво, щоб все підгружалося»): a busy studio took up to two seconds to answer the click
  const remembered=loadProjects?channelLists().get(id):null;
  $('channel-list').classList.toggle('channel-opening',loadProjects&&!remembered);
  let data;
  try{data=remembered?{projects:remembered}:loadProjects?await api(`/api/projects?channel=${encodeURIComponent(id)}`):{projects:[]};}
  catch(error){if(navigation===state.navigation){$('channel-list').classList.remove('channel-opening');renderChannels();}throw error;}
  if(navigation!==state.navigation)return false;
  if(loadProjects&&!remembered)channelLists().set(id,data.projects||[]);
  $('channel-list').classList.remove('channel-opening');
  state.channel=channel;state.view='editor';
  state.project=null; state.selected=null;state.selectedTransition=null; state.assets=[];state.projects=data.projects || [];
  renderChannels();
  if(updateUrl)syncRoute();
  renderProject();
  status('');
  if(remembered)refreshProjects().catch(error=>console.warn('Не вдалося оновити список випусків',error));
  rememberEveryChannel();
  return true;
}

// Every channel's list as the page last read it. The lists of the channels not opened yet are read once, in one request,
// when the page is idle after its first channel, so the first click on each of them is instant too.
function channelLists(){return state.channelLists||(state.channelLists=new Map());}
let everyChannelAsked=false;
function rememberEveryChannel(){
  if(everyChannelAsked)return;everyChannelAsked=true;
  const read=async()=>{
    try{
      const result=await api('/api/projects');
      const lists=new Map(state.channels.map(channel=>[channel.id,[]]));
      for(const project of result.projects||[])lists.get(project.channel_id)?.push(project);
      for(const [id,projects] of lists)if(!channelLists().has(id))channelLists().set(id,projects);
      // their covers too, so the cards of the next channel stand with pictures at once
      for(const project of result.projects||[]){
        if(project.channel_id===state.channel?.id)continue;
        const url=typeof projectCoverUrl==='function'?projectCoverUrl(project):null;if(url&&!loadedCovers.has(url)){const image=new Image();image.decoding='async';image.onload=()=>loadedCovers.add(url);image.src=url;}
      }
    }catch(error){everyChannelAsked=false;}
  };
  (globalThis.requestIdleCallback||(run=>setTimeout(run,1500)))(()=>read(),{timeout:4000});
}

function projectActions(project,current=()=>project){
  const actions=document.createElement('div');actions.className='project-actions';
  const canCreateThumbnail=!!project.episode_path;
  const icons={delete:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 4h4m-8 3 1 13h10l1-13M10 11v5m4-5v5"/></svg>'};
  if(canCreateThumbnail)icons.thumbnail=thumbnailIcon;
  icons.space=spaceIcon;
  // always the «Нове прев’ю» window; the gallery is a round button inside it once the episode has a thumbnail (user,
  // 23 November 2026: «не потрібно, щоб вона кидала в галерею… завжди відкривала вікно… нове прев'ю»)
  const thumbnailAction=['thumbnail','Створити прев’ю',()=>openThumbnail(current())];
  for(const [type,title,run] of [...(canCreateThumbnail?[thumbnailAction]:[]),...(project.freeable?[['space','Звільнити місце',()=>openSpace(current())]]:[]),['delete','Видалити випуск',()=>deleteProject(current())]]){
    const button=document.createElement('button');button.type='button';button.className=`project-action ${type}`;button.innerHTML=icons[type];button.title=title;button.setAttribute('aria-label',`${title} «${project.name}»`);button.addEventListener('click',run);actions.append(button);
  }
  return actions;
}

// «Опублікувати» (user, 19 November 2026: «я нажав і воно почало працювати», «створюється нова сесія і все»): the
// episode goes into the studio's queue. A publishing session that already waits (tools/youtube_publish.py wait) takes it
// in a few seconds; with none on this Mac the button opens a new Claude Code session with the task filled in
// (claude://code/new?prompt=…), and the author only presses Enter. The card reads «У черзі на публікацію»,
// «Публікація», then the blue check.
async function openYoutubePublish(project){
  try{
    const result=await api(`/api/projects/${encodeURIComponent(project.id)}/youtube-publish`,'POST',{});
    await refreshProjects().catch(()=>{});
    if(!result.open_session){status(result.listener?'Випуск у черзі. Сесія публікації візьме його, щойно закінчить попередній.':'Випуск у черзі. Сесія публікації, яку щойно відкрито, візьме й його.');return;}
    // the studio has opened a new Claude Code session on this Mac itself (backend/published.open_claude): no browser dialog
    status('Відкрито нову сесію Claude із завданням. Натисніть у ній Enter.');
  }catch(error){status(error.message,true);}
}

// «Скасувати» beside «У черзі на публікацію» or «Публікація» (user, 20 November 2026: «нажав випадково… щоб я міг
// відмінити в студії»): the episode leaves the queue, a session at work stops at its next step
async function cancelYoutubePublish(project){
  try{
    const result=await api(`/api/projects/${encodeURIComponent(project.id)}/youtube-publish/cancel`,'POST',{});
    await refreshProjects().catch(()=>{});
    status(result.was_publishing?'Публікацію скасовано. Сесія зупиниться на наступному кроці, завантажене відео лишиться чернеткою.':'Публікацію скасовано.');
  }catch(error){status(error.message,true);}
}

const overviewProjectRequests=new Map();
async function refreshProjects(){
  const channelId=state.channel?.id;if(!channelId)return;
  const navigation=state.navigation,key=`${navigation}:${channelId}`;
  if(overviewProjectRequests.has(key))return overviewProjectRequests.get(key);
  const request=(async()=>{
    const result=await api(`/api/projects?channel=${encodeURIComponent(channelId)}`);
    (state.channelLists||(state.channelLists=new Map())).set(channelId,result.projects||[]);
    if(state.channel?.id!==channelId||state.navigation!==navigation)return;
    state.projects=result.projects || [];renderOverview();
  })().finally(()=>overviewProjectRequests.delete(key));
  overviewProjectRequests.set(key,request);return request;
}

function renameProject(project){
  modal('Перейменувати випуск',`<label>Назва випуску<textarea id="rename-project-name" class="rename-name" rows="1" maxlength="100" spellcheck="false">${esc(project.name)}</textarea></label><p class="rename-translation" hidden></p>`,[{label:'Зберегти',primary:true,run:async()=>{
    const button=$('modal-actions').querySelector('.primary');button.disabled=true;
    try{
      const name=$('rename-project-name').value.replace(/\s*\n\s*/g,' ').trim();if(!name)throw new Error('Введіть назву випуску.');
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}`,'PATCH',{name,expected_revision:project.revision});
      if(state.project?.id===project.id){state.project=result.project;renderProject();}
      await refreshProjects();if(button.isConnected)closeModal();status(result.folder?.note||`Випуск перейменовано на «${result.project.name}»${result.folder?.moved?', папку теж':''}.`);
    }catch(error){button.disabled=false;status(error.message,true);}
  }}]);
  $('modal-backdrop').classList.add('rename-modal-open');   // a wider window, the whole name on one or two lines
  renameIdea(project);
  renameField(project);
}

// The whole name stands in the field over as many lines as it needs, and a name in another language has its Ukrainian
// translation under it (user, 3 December 2026: «поле більше, щоб видно було… знизу нехай буде переклад… щоб я міг
// прочитати»). Enter saves, as in the one-line field before.
function renameField(project){
  const field=$('rename-project-name'),note=document.querySelector('.rename-translation');if(!field||!note)return;
  const grow=()=>{field.style.height='auto';field.style.height=field.scrollHeight+2+'px';};
  let timer=null,asked='';
  const ukrainian=text=>!/[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0590-\u06FF\u0E00-\u0E7F\u3040-\u30FF\u3400-\u9FFF\uAC00-\uD7AF]/.test(text);
  const translate=async()=>{
    const text=field.value.trim();if(text===asked)return;asked=text;
    if(!text||ukrainian(text)){note.hidden=true;note.textContent='';return;}
    note.hidden=false;note.classList.add('is-loading');note.textContent='Перекладаємо…';
    try{
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}/title-translation`,'POST',{text});
      if(!note.isConnected||field.value.trim()!==text)return;
      note.classList.remove('is-loading');note.hidden=!result.translation;note.textContent=result.translation||'';
    }catch(error){if(note.isConnected){note.classList.remove('is-loading');note.hidden=true;asked='';}}
  };
  field.addEventListener('input',()=>{grow();clearTimeout(timer);timer=setTimeout(translate,1200);});
  field.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();$('modal-actions').querySelector('.primary')?.click();}});
  field.renameRefresh=()=>{grow();translate();};
  requestAnimationFrame(grow);translate();
}

// Claude's mark at the rename window's bottom left: the author writes what to change in Ukrainian, and Claude writes
// the name in the video's own language into the field (user, 3 December 2026: «логотипчик Клода… написати свою ідею…
// щоб він написав це на тій мові, якій треба»); nothing is saved until «Зберегти».
function renameIdea(project){
  const actions=$('modal-actions'),body=$('modal-body'),field=$('rename-project-name');
  const toggle=document.createElement('button');toggle.type='button';toggle.className='rename-idea-toggle';
  toggle.title='Змінити назву з Claude';toggle.setAttribute('aria-label','Змінити назву з Claude');toggle.setAttribute('aria-expanded','false');
  const mark=typeof projectCostIcons==='object'?projectCostIcons.claude_code:StudioUI.icon('claude');   // the timeline's own Claude mark
  toggle.innerHTML=mark;actions.prepend(toggle);
  const box=document.createElement('div');box.className='rename-idea';box.hidden=true;
  box.innerHTML='<textarea rows="2" maxlength="600" placeholder="Що змінити в назві? Пишіть українською, Claude напише мовою ролика"></textarea>';
  body.append(box);
  // while the idea field is open, the window's main button sends the idea instead of saving (user, 3 December 2026:
  // «кнопку написати… заміни на зберегти… текст… відправити»)
  const text=box.querySelector('textarea'),main=actions.querySelector('.primary'),saveLook=main.innerHTML;
  const sendLook='<svg class="action-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12 20 4l-6 16-3-7-7-1z"/><path d="m11 13 9-9"/></svg><span>Відправити</span>';
  let busy=false;
  const look=()=>{
    if(busy){main.innerHTML=mark+'<span>Claude пише…</span>';main.classList.add('is-claude-busy');return;}
    main.classList.remove('is-claude-busy');main.innerHTML=box.hidden?saveLook:sendLook;
  };
  const show=open=>{box.hidden=!open;toggle.setAttribute('aria-expanded',String(open));toggle.classList.toggle('is-open',open);look();if(open)text.focus();};
  toggle.addEventListener('click',()=>show(box.hidden));
  const write=async()=>{
    const idea=text.value.trim();if(!idea){text.focus();return;}
    if(busy)return;busy=true;main.disabled=true;look();
    try{
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}/title-idea`,'POST',{idea});
      if(!field.isConnected)return;
      field.value=result.name;field.renameRefresh?.();text.value='';busy=false;show(false);field.focus();field.setSelectionRange(0,0);
      status('Claude написав нову назву. Перевірте й натисніть «Зберегти».');
    }catch(error){status(error.message,true);}
    finally{busy=false;if(main.isConnected){main.disabled=false;look();}}
  };
  // caught before the window's own save handler on the button
  actions.addEventListener('click',event=>{if(event.target.closest('.primary')&&(!box.hidden||busy)){event.preventDefault();event.stopPropagation();write();}},true);
  text.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();event.stopPropagation();write();}});
}

function deleteProject(project){
  // the bin deletes the project from the studio's disk; the episode folder in the channel stays (user, 31 October 2026)
  modal('Видалити випуск?',`<p>Випуск «${esc(project.name)}» буде видалено з диска студії разом із монтажем, матеріалами, рендерами та прев’ю. Повернути його не вийде. Папка випуску в каналі залишиться з вашими файлами, з неї зникне лише тека «VideoKey» з картинками й відео, які принесла студія. Проєкт анімації VideoKey Motion із кодом сцен теж залишиться.</p><p class="space-note" id="delete-size">Рахуємо, скільки місця звільниться…</p>`,[{label:'Видалити випуск',icon:'trash',danger:true,run:async()=>{
    const button=$('modal-actions').querySelector('.danger');button.disabled=true;
    try{
      const result=await api(`/api/projects/${encodeURIComponent(project.id)}`,'DELETE');
      if(state.project?.id===project.id)showProjectList();
      if(button.isConnected)closeModal();await refreshProjects();status(`Випуск «${project.name}» видалено, звільнено ${spaceSize(result.freed || 0)}.`);
    }catch(error){button.disabled=false;status(error.message,true);}
  }}]);
  const sizeNote=$('delete-size');
  api(`/api/projects/${encodeURIComponent(project.id)}/disk`).then(data=>{if(sizeNote?.isConnected)sizeNote.textContent=`Звільниться ${spaceSize(data.bytes)}.`;})
    .catch(()=>sizeNote?.remove());
}

// One request for a project's recognition at a time: the page and the plan ask for it together when a project opens.
const analysisLoads=new Map();
function loadAnalysis(id,details=false){
  const key=id+(details?':details':'');
  if(!analysisLoads.has(key))analysisLoads.set(key,api(`/api/projects/${encodeURIComponent(id)}/analysis${details?'':'?compact=1'}`).finally(()=>setTimeout(()=>analysisLoads.delete(key),0)));
  return analysisLoads.get(key);
}

// The four reads an episode opens with. A card under the pointer is the likely next click, so they start then and the
// click finds the answers here or on their way (user, 2 December 2026: «нажимаю на карточку… відкривається дуже довго»).
// An answer is used once and only while fresh: an edit made meanwhile must not open an old revision.
const projectOpenings=new Map();
function projectOpening(id,{take=false}={}){
  const known=projectOpenings.get(id),fresh=known&&performance.now()-known.at<4000;
  if(take)projectOpenings.delete(id);
  if(fresh)return known.reads;
  const path=`/api/projects/${encodeURIComponent(id)}`;
  const reads=Promise.all([api(path),api(`${path}/plan`),api(`${path}/export/active`),api(`${path}/episode-draft`)]);
  if(!take){
    projectOpenings.set(id,{at:performance.now(),reads});
    while(projectOpenings.size>4)projectOpenings.delete(projectOpenings.keys().next().value);
    reads.catch(()=>{if(projectOpenings.get(id)?.reads===reads)projectOpenings.delete(id);});
  }
  return reads;
}

async function selectProject(id,{updateUrl=true,view='editor'}={}) {
  if(updateUrl)cancelLocationRestore();
  const navigation=++state.navigation;
  if (state.poll) {clearTimeout(state.poll);state.poll=null;}
  if (state.exportWatch) {clearInterval(state.exportWatch);state.exportWatch=null;}
  stopPlayback();
  const projectPath=`/api/projects/${encodeURIComponent(id)}`;
  const opening=projectOpening(id,{take:true});holdBackgroundReads(opening);
  const [data,plan,exportState,draft]=await opening;
  if(navigation!==state.navigation)return false;
  if(data.project?.channel_id!==state.channel?.id)throw new Error('Випуск належить іншому каналу.');
  state.project=data.project;state.episodeDraft=draft;
  // a stream repeats by itself; any other project takes the author's own saved choice (a stream's repeat stayed on in the
  // next film opened)
  // the repeat button belongs to streams only: an ordinary film plays once (user, 3 December 2026: «в звичайних
  // проектах… її не потрібно взагалі»)
  const stream=streamPlayback();$('timeline-repeat').hidden=!stream;
  repeatTimeline=stream&&(state.channel?.settings?.stream_24_7===true||savedTimelineRepeat());updateTimelineRepeat();
  markProjectSeen(id);
  setPreviewZoom(1);
  state.restoringProject=false;
  state.selected=null;state.selectedTransition=null;state.selectedStack=null;state.selectedTrack=null;state.activeLayer=isUniversal()?(state.channel?.settings?.stream_24_7===true?state.project.tracks?.find(track=>track.name!=='Музика')?.id:state.project.tracks?.[0]?.id):null;state.replaceMode=false;state.playhead=0;state.zoom=1;
  // a link with ?t=83.4 opens the montage at that moment (tools/studio.py still prints one beside the export's still)
  // the timeline opens where the author left it: the zoom, the stretch in view and the playhead (user, 25 November 2026:
  // «щоб проект запоминав, як я зблизив таймлайн, на якому місці… обновляю сторінку і таймлайн збивається»)
  const remembered=readTimelineView(id);
  if(remembered){state.zoom=remembered.zoom;state.playhead=remembered.playhead;}
  const requested=Number(new URLSearchParams(location.search).get('t'));if(!updateUrl&&requested>0&&Number.isFinite(requested))state.playhead=requested;state.previewNodes.clear();state.previewSignature='';
  state.assets=state.project.assets || [];state.assetsLoading=true;state.analysis=null;state.job=exportState.job;
  state.plan=sourceForProject(plan);state.planError=plan.error || '';state.planSettingsMatch=plan.settings_match ?? null;state.view=view==='plan'?'editor':view;
  if(updateUrl)syncRoute();
  buildAudioNodes();
  timelineViewRestoring=id;
  renderProject(); status('');if(state.job)pollJob();
  if(remembered)showTimelineFrom(remembered.left);
  timelineViewRestoring=null;
  const current=()=>navigation===state.navigation && state.project?.id===id;
  (async()=>{
    for(let attempt=0;attempt<3 && current();attempt++){
      const revision=state.project.revision;
      const library=await api(`${projectPath}/assets`);
      if(!current())return;
      if(state.project.revision!==revision)continue;
      state.assets=library.assets || [];state.assetsLoading=false;
      buildAudioNodes();renderAssets();renderPreview();renderTimeline();return;   // the timeline colours frames by what is really there
    }
    if(current()){state.assetsLoading=false;renderAssets();}
  })().catch(error=>{if(current()){state.assetsLoading=false;renderAssets();status(`Не вдалося завантажити медіатеку: ${error.message}`,true);}});
  loadAnalysis(id).then(analysis=>{
    if(!current() || state.analysis!==null)return;
    state.analysis=analysis;
    if(state.view==='editor'){delete $('editor-production').dataset.planKey;renderMontageMake();}
  }).catch(error=>console.warn('Не вдалося завантажити аналіз озвучки',error));
  // one read at a time: on a slow server the reads piled up (17 November 2026 audit). A hidden tab reads nothing and
  // catches up when it shows again; the logo is asked every third tick, since the server loads the whole project for it
  // (25 November 2026 audit: 0.3-0.4 s of the server's time every 10 s on Andromeda)
  let exportWatchBusy=false,exportWatchTicks=0;
  const exportWatchTick=async(branding=++exportWatchTicks%3===0)=>{
    if(document.hidden || !state.project || state.project.id!==id || exportIsActive() || exportWatchBusy)return;
    exportWatchBusy=true;
    try{
      const result=await api(`/api/projects/${encodeURIComponent(id)}/export/active`);
      if(state.project?.id!==id)return;
      if(result.job){state.job=result.job;updateExportLock();pollJob();return;}
      if(!branding)return;
      const revision=state.project.revision;
      const fresh=await api(`/api/projects/${encodeURIComponent(id)}/branding?version=${encodeURIComponent(state.project.branding_version||'')}`);
      if(!fresh.project || state.project?.id!==id || state.project.revision!==revision || exportIsActive())return;
      // A logo refresh preserves playback position and the current selection.
      state.project=fresh.project;
      const refreshed=new Map(state.project.assets.map(asset=>[asset.id,asset]));
      state.assets=state.assets.map(asset=>refreshed.get(asset.id)||asset);
      for(const asset of refreshed.values())if(!state.assets.some(item=>item.id===asset.id))state.assets.push(asset);
      renderPreview();renderTimeline();
    }catch(error){console.warn('Не вдалося оновити стан проєкту',error);}
    finally{exportWatchBusy=false;}
  };
  state.exportWatch=setInterval(exportWatchTick,10000);state.exportWatchTick=exportWatchTick;
  return true;
}

function showProjectList() {
  if(state.view==='trending'){const id=state.trendingPreviousChannel || state.channels[0]?.id;if(id){selectChannel(id).catch(error=>status(error.message,true));return;}}
  cancelLocationRestore();
  ++state.navigation;
  if(state.exportWatch){clearInterval(state.exportWatch);state.exportWatch=null;}
  if(state.poll){clearTimeout(state.poll);state.poll=null;}
  stopPlayback();if(state.view==='trending')state.view='editor';state.project=null;state.selected=null;state.selectedTransition=null;state.selectedTrack=null;
  state.audioNodes=[];state.previewNodes.clear();state.previewSignature='';$('preview-audio-container').replaceChildren();$('preview-composition').replaceChildren();renderProject();
  syncRoute();
  if(state.channel){
    status('');
    refreshProjects().catch(error=>status(error.message,true));
  }
}

function projectCreationDate(timestamp,now=new Date()){
  const raw=Number(timestamp);
  if(!Number.isFinite(raw) || raw<=0)return null;
  const date=new Date(raw<1e11?raw*1000:raw);
  if(!Number.isFinite(date.getTime()))return null;
  const formatter=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Kyiv',day:'2-digit',month:'2-digit',year:'numeric'});
  const calendarDay=value=>{
    const parts=Object.fromEntries(formatter.formatToParts(value).map(part=>[part.type,part.value]));
    return Date.UTC(Number(parts.year),Number(parts.month)-1,Number(parts.day));
  };
  const days=Math.max(0,Math.round((calendarDay(now)-calendarDay(date))/86400000));
  const word={one:'день',few:'дні',many:'днів',other:'дня'}[new Intl.PluralRules('uk-UA').select(days)];
  const fullDate=new Intl.DateTimeFormat('uk-UA',{timeZone:'Europe/Kyiv',day:'numeric',month:'long',year:'numeric'}).format(date);
  return {text:days?`${days.toLocaleString('uk-UA')} ${word} тому`:'Сьогодні',datetime:date.toISOString(),fullDate};
}

function completionMark(project){
  const request=project.production_request || {},exported=project.last_export_at>0||project.completion_notice?.kind==='export';
  const framesReady=request.status==='done'&&request.frames>0;   // done means every frame is drawn; a look still waiting stays in the record (21 November 2026)
  const stage=exported?'export':framesReady?'frames':project.ready_stage||(project.voice_duration>0?'voice':'draft');
  const label={openings:'Зачини',script:'Сценарій',voice:'Озвучка',plan:'План кадрів',frames:'Кадри',export:'Експорт'}[stage];
  // the second, bright check: the episode is on YouTube (its folder got Finder's blue tag; the studio keeps the mark
  // even when the folder is gone) (user, 16 November 2026)
  // the check says when the video goes out (user, 19 November 2026: «не опубліковано на YouTube, а… заплановано на і дату»)
  const publishedLabel=(()=>{
    const when=String(project.published?.scheduled||'').match(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)/);
    if(!when)return 'Опубліковано на YouTube';
    const date=new Date(+when[1],+when[2]-1,+when[3],+when[4],+when[5]);
    const text=`${date.toLocaleDateString('uk-UA',{day:'numeric',month:'long'})} о ${when[4]}:${when[5]}`;
    return date.getTime()>Date.now()?`Заплановано на YouTube на ${text}`:`Опубліковано на YouTube ${text}`;
  })();
  const published=project.published?.at?`<svg class="published-check" viewBox="0 0 20 20" role="img" aria-label="${esc(publishedLabel)}"><title>${esc(publishedLabel)}</title><path d="m4 10 4 4 8-8"/></svg>`:'';
  // after the export: a blue «Опублікувати» (user, 19 November 2026: «синю кнопку після неї… опублікувати на YouTube…
  // після натискання йде публікація»); «Публікація» while tools/youtube_publish.py works, the blue check once it is done
  const canYoutube=!project.stream_project||project.publication_targets?.includes('youtube');
  const upload=project.stream_upload || {};
  const uploadBusy=['running','pausing'].includes(upload.status),uploadComplete=upload.status==='complete';
  const uploadLabel=uploadBusy?`Завантаження ${upload.progress || 0}%`:['failed','paused'].includes(upload.status)?`Продовжити ${upload.progress || 0}%`:'Опублікувати';
  // «Автозавантаження у відеотеку» about to start: the upload shows as coming, not a button to press (4 December 2026)
  const streamComing=project.auto_due==='stream'&&!upload.status;
  const streamPublish=project.publication_targets?.includes('stream')
    ? streamComing?`<span class="project-auto-next">${exportSpinner}<span>Завантаження у відеотеку</span></span>`:uploadComplete
      ? '<span class="project-publish project-stream-publish is-in-library"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="m4 10 4 4 8-8"/></svg><span>У відеотеці</span></span>'
      : `<span class="project-publish project-stream-publish" role="button" tabindex="0" title="Завантажити у відеотеку Stream Studio">${uploadBusy?'<span class="project-stream-pause project-stream-pause-in" role="button" tabindex="0" title="Поставити завантаження на паузу" aria-label="Поставити завантаження на паузу"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7 5v10M13 5v10"/></svg></span>':'<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" d="M8 8a6 6 0 0 0 0 8m8-8a6 6 0 0 1 0 8M5 5a10 10 0 0 0 0 14M19 5a10 10 0 0 1 0 14"/><circle cx="12" cy="12" r="2" fill="currentColor"/></svg>'}<span>${uploadLabel}</span></span>`:'';

  const publish=stage==='export'&&!published&&canYoutube?(project.publishing==='stopped'
    ?`<span class="project-publish-stopped" title="${esc(project.publishing_note||'Сесія публікації зупинилась')}">Публікація зупинилась</span><span class="project-publish" role="button" tabindex="0" title="Продовжити публікацію на YouTube"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="3.5"/><path d="m10.5 9.5 4 2.5-4 2.5z"/></svg><span>Продовжити</span></span>`
    :project.publishing
    ?`<span class="project-pub-pair"><span class="project-publishing">${exportSpinner}<span>${project.publishing==='queued'?'У черзі на публікацію':'Публікація'}</span></span><span class="project-publish-cancel" role="button" tabindex="0" title="Скасувати публікацію" aria-label="Скасувати публікацію"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="m6 6 8 8M14 6l-8 8"/></svg></span></span>`
    :'<span class="project-publish" role="button" tabindex="0" title="Опублікувати на YouTube"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="3.5"/><path d="m10.5 9.5 4 2.5-4 2.5z"/></svg><span>Опублікувати</span></span>'):'';
  // a step the channel's automation takes now shows as coming, never as a button to press meanwhile (user, 21 November
  // 2026: «висить кнопка опублікувати… а потім… автоматично… запускається… вводить в оману»)
  const autoPublish=canYoutube&&stage==='export'&&!published&&!project.publishing&&project.auto_due==='publish';
  const coming=(text)=>`<span class="project-auto-next">${exportSpinner}<span>${text}</span></span>`;
  // «Кадри ✓» with a green «Експортувати» beside it, like «Опублікувати» after the export (user, 21 November 2026)
  const exportGo=stage==='frames'?(project.auto_due==='export'?coming('Експорт починається')
    :'<span class="project-export-go" role="button" tabindex="0" title="Експортувати MP4 з якістю каналу"><svg viewBox="0 0 24 24" aria-hidden="true"><g class="export-arrow"><path d="M13.5 4H20v6.5"/><path d="M20 4l-9 9"/></g><path d="M18.5 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7.5a2 2 0 0 1 2-2h4"/></svg><span>Експортувати</span></span>'):'';
  if(!label)return streamPublish||(published?`<span class="project-completion is-published">${published}</span>`:'<span class="project-created">Новий випуск</span>');
  const when=stage==='export'?projectCreationDate(Number(project.last_export_at||project.completion_notice?.at||0)*1000):null;
  // on YouTube: the card says the day the video goes out, «24 листопада», not when it was exported (user, 19 November 2026)
  const out=String(project.published?.scheduled||'').match(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)/);
  const outDate=out?new Date(+out[1],+out[2]-1,+out[3],+out[4],+out[5]):null;
  // published with no known release date (an old Finder mark): no date at all rather than the export's «Сьогодні»
  const age=outDate?`<time class="project-stage-date" datetime="${out[1]}-${out[2]}-${out[3]}" title="${esc(publishedLabel)}">${esc(outDate.toLocaleDateString('uk-UA',{day:'numeric',month:'long'}))}</time>`
    :project.published?.at?''
    :when?`<time class="project-stage-date" datetime="${when.datetime}" title="${esc(when.fullDate)}">${esc(when.text)}</time>`:'';
  // an export that stopped says so on the card, where the author looks, in the editor chip's colour, and the click
  // starts it again (user, 28 November 2026: «експорт зупинився на 40%, продовжити… на карточці… щоб видно було»)
  const stoppedExport=project.export_stopped;
  if(stoppedExport&&!project.published?.at){
    const resume=`<span class="project-export-go project-export-stopped" role="button" tabindex="0" title="${esc(stoppedExport.error||'Експорт не завершився')}"><span aria-hidden="true">⚠</span><span>Експорт зупинився на ${Math.round(Number(stoppedExport.progress)||0)}% · Продовжити</span></span>`;
    return resume+streamPublish;   // the chip alone: «Кадри ✓» beside it pushed it over the film's length on a narrow card
  }
  if(uploadComplete&&streamPublish){
    // the blue check sits in its own small chip: bare, it had no size and lay across the cover (2 December 2026)
    // the YouTube date first, then «У відеотеці» (user, 3 December 2026: «на першому місці… галочка 6 грудня»)
    return `${published?`<span class="project-completion is-published">${published}${outDate?age:''}</span>`:''}${streamPublish}${autoPublish?coming('Публікація починається'):publish}`;
  }
  // the release date stands after the blue «published» check (user, 19 November 2026)
  return `<span class="project-completion${stage==='export'?' is-exported':''}" aria-label="${label}: готово">${outDate?'':age}${stage==='export'?'':`<span>${label}</span>`}${published?'':'<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m4 10 4 4 8-8"/></svg>'}${published}${outDate?age:''}</span>${streamPublish}${autoPublish?coming('Публікація починається'):publish}${exportGo}`;   // the blue check replaces the export's (user, 19 November 2026)
}
async function markProjectSeen(id){
  const project=state.projects.find(item=>item.id===id),notice=project?.completion_notice;
  if(!notice)return;
  try{
    await api(`/api/projects/${encodeURIComponent(id)}/completion/seen`,'POST',{through:notice.at});
    if(project.completion_notice?.at<=notice.at)project.completion_notice=null;
  }catch(error){console.warn('Не вдалося прибрати позначку завершення',error);}
}

function projectCardHeading(project,current=()=>project){
  const heading=document.createElement('h2');heading.innerHTML=projectIcon;
  const button=document.createElement('button');button.type='button';button.className='project-title-rename';
  button.textContent=project.name || 'Без назви';
  button.setAttribute('aria-label',`Перейменувати випуск «${project.name || 'Без назви'}»`);
  button.addEventListener('click',event=>{event.stopPropagation();renameProject(current());});
  heading.append(button);return heading;
}

function projectProductionCardState(request,lastExportAt=0){
  const total=Math.max(0,Number(request?.frames)||0),done=Math.max(0,Math.min(total,Number(request?.made)||0));
  return {total,done,working:['requested','in_progress'].includes(request?.status),
    stopped:request?.status==='failed'&&!(lastExportAt>Number(request.finished_at||0))&&(done<total||request?.quality?.passed===false)};
}

// Episodes not on YouTube yet come first, in the studio's order; the published ones follow by their release date, the
// latest to come out first (user, 19 November 2026: «найпізніше які вийдуть» on the first place)
function projectsInOrder(projects){
  const release=project=>{const m=String(project.published?.scheduled||'').match(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)/);return m?new Date(+m[1],+m[2]-1,+m[3],+m[4],+m[5]).getTime():0;};
  const waiting=projects.filter(project=>!project.published?.at);
  const out=projects.filter(project=>project.published?.at).map((project,index)=>[project,release(project),index]);
  out.sort((a,b)=>(b[1]-a[1])||(a[2]-b[2]));   // undated marks keep their order after the dated ones
  return [...waiting,...out.map(row=>row[0])];
}
function renderOverview() {
  $('overview-title').textContent=state.channel?'Випуски':'Оберіть канал';renderChannelWork();
  $('overview-create').disabled=!state.channel;
  $('overview-channel-settings').disabled=!state.channel;
  const container=$('overview-projects');
  if(!state.channel||!state.projects.length){
    const empty=state.channel?'<strong>Поки немає випусків</strong>Створіть перший випуск цього каналу.':'<strong>Каналів ще немає</strong>Додайте папку каналу на лівій панелі.';
    if(container._empty!==empty||!container.querySelector('.overview-empty'))container.innerHTML=`<div class="overview-empty">${empty}</div>`;
    container._empty=empty;return;
  }
  delete container._empty;reconcileProjectCards(container,projectsInOrder(state.projects));
  renderProjectActivities();updateOverviewExports();pollOverviewExports(true);
  if(typeof watchThumbnails==='function')watchThumbnails(state.projects);
}

// `part` («narration», «director») pauses only that work: the plan page has a button for each (18 November 2026);
// without it, as on the project card, the whole episode
function productionControl(id,working,part){
  const button=document.createElement('button');button.type='button';button.className='production-control';
  // one round play-pause for the whole episode: narration, director, «Підготовка» and frames (backend/episode_pause.py)
  const label=part==='narration'?(working?'Призупинити озвучку':'Продовжити озвучку'):part==='director'?(working?'Призупинити режисера':'Продовжити режисуру'):working?'Призупинити роботу над випуском':'Продовжити роботу над випуском';button.title=label;button.setAttribute('aria-label',label);
  button.innerHTML=working?'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14M16 5v14" stroke="currentColor" stroke-width="4"/></svg>':'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 10 7-10 7z" fill="currentColor"/></svg>';
  button.addEventListener('click',async event=>{
    event.stopPropagation();button.disabled=true;button.setAttribute('aria-busy','true');
    try{
      const result=await api(`/api/projects/${encodeURIComponent(id)}/production-${working?'pause':'resume'}`,'POST',part?{part}:{});
      if(state.project?.id===id){
        if(state.view==='editor'){state.project={...state.project,production_request:result.project.production_request,production:result.project.production,episode_paused:result.project.episode_paused,episode_pause_label:result.project.episode_pause_label};renderMontageMake();}
        else{state.project=result.project;if(state.view==='plan')renderPlan();}
      }
      // the director's cached state follows the click, so a resumed director never reads «на паузі» again
      if(typeof loadDirector==='function'&&state.project?.id===id){await loadDirector(id);if(typeof refreshEpisode==='function')refreshEpisode();}
      // a poll already on its way carries the state from before the click: wait for it, then ask again
      // (user, 16 November 2026: «треба оновити сторінку чомусь щоб побачити»)
      for(const request of [...overviewProjectRequests.values()])await request.catch(()=>{});
      await refreshProjects().catch(()=>{});
      for(let i=0;i<40&&activityReading();i++)await new Promise(resolve=>setTimeout(resolve,100));
      if(typeof pollChannelActivity==='function')await pollChannelActivity();
      if(button.isConnected){button.disabled=false;button.removeAttribute('aria-busy');}
      if(result.errors?.length)status(result.errors.join(' · '),true);   // a step of the pause that could not go on
    }catch(error){status(error.message,true);button.disabled=false;button.removeAttribute('aria-busy');}
  });
  return button;
}

// the same round button as the pause, with a square: an export can only be cancelled (user, 16 November 2026: «експорт
// йде, відсоток є, але кнопки немає»)
function exportStopControl(jobId,onDone){
  const button=document.createElement('button');button.type='button';button.className='production-control export-stop-control';
  button.title='Скасувати експорт';button.setAttribute('aria-label','Скасувати експорт');
  button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="1.5" fill="currentColor"/></svg>';
  button.addEventListener('click',async event=>{
    event.stopPropagation();event.preventDefault();
    // no browser confirmation: the button stops the export at once (user, 25 November 2026: «убери всі сповіщення такі»)
    button.disabled=true;
    try{const result=await api(`/api/jobs/${encodeURIComponent(jobId)}/cancel`,'POST',{});onDone?.(result.job);}
    catch(error){status(error.message,true);button.disabled=false;}
  });
  return button;
}
// the card's «Експортувати»: the export with the channel's quality, its progress on the card as any export's
// The card turns to «Готуємо експорт» on the click itself, before the server answers (user, 28 November 2026: «кнопку
// експорт коли нажимаю нехай одразу викликається на клик»); a refusal puts the button back with its reason.
async function startCardExport(project){
  if(!project)return;
  const id=project.id;
  if(state.projectExports.has(id))return;   // a second click while it starts
  const placeholder={id:'pending-'+id,project_id:id,status:'queued',stage:'preparing',progress:0,pending:true};
  state.projectExports.set(id,placeholder);updateOverviewExports();
  try{const result=await api(`/api/projects/${encodeURIComponent(id)}/export`,'POST',{confirm_export:true,channel_quality:true});
    if(result.job)state.projectExports.set(id,result.job);else state.projectExports.delete(id);
    updateOverviewExports();pollOverviewExports(true);}
  catch(error){if(state.projectExports.get(id)===placeholder)state.projectExports.delete(id);updateOverviewExports();status(error.message,true);}
}
// a job whose motion-code clips are rendered before it joins the queue (app._prepare_then_export)
function exportQueueLabel(job){if(job?.stage==='preparing'&&Number(job.prep_position)>0)return `Підготовка в черзі · №${Number(job.prep_position)}`;if(job?.stage==='preparing'&&!job.queue_position)return 'Готуємо експорт';return `Експорт у черзі${Number(job?.queue_position)>0?` · №${Number(job.queue_position)}`:''}`;}
function updateOverviewExports(){
  for(const card of $('overview-projects').querySelectorAll('[data-project-id]')){
    const job=state.projectExports.get(card.dataset.projectId),active=!!job&&['queued','running','cancelling'].includes(job.status);
    card.classList.toggle('exporting',active);card.setAttribute('aria-busy',String(active||card.classList.contains('producing')||card.classList.contains('stage-working')||card.classList.contains('thumb-running')));
    const making=card.querySelector('.project-making');if(making)making.hidden=active;
    const control=card.querySelector('.project-production-control');if(control)control.hidden=active;
    for(const button of card.querySelectorAll('.project-action, .project-title-rename'))button.disabled=active&&!button.classList.contains('thumbnail');
    if(typeof updateProjectDeleteButton==='function')updateProjectDeleteButton(card);
    const box=card.querySelector('.project-export-state');box.hidden=!active;
    let stop=card.querySelector('.project-export-stop');
    if(!active||job.status==='cancelling'||job.pending){stop?.remove();}
    else if(!stop||stop.dataset.job!==job.id){stop?.remove();stop=exportStopControl(job.id,updated=>{if(updated)state.projectExports.set(updated.project_id,updated);updateOverviewExports();pollOverviewExports(true);});stop.classList.add('project-export-stop');stop.dataset.job=job.id;card.append(stop);}
    if(!active){if(box._exportMarkup){box.replaceChildren();delete box._exportMarkup;delete box._exportPaintMarkup;}continue;}
    progressTo(job.id,job.progress);
    const label=job.status==='cancelling'?'Зупиняємо експорт':job.status==='queued'?exportQueueLabel(job):'Експорт';
    const markup=`<span class="project-export-label">${exportSpinner}<span>${label}</span><strong data-smooth-text="${job.id}"></strong></span><span class="project-export-progress" role="progressbar" aria-label="Експорт" aria-valuemin="0" aria-valuemax="100"><span data-smooth="${job.id}"></span></span>`;
    if(box._exportMarkup!==markup){paintExportProgress(box,markup,job.id);box._exportMarkup=markup;}
  }
}
function paintExportProgress(box,markup,jobId){
  if(box._exportPaintJob!==jobId||box._exportPaintMarkup!==markup){
    box.innerHTML=markup;box._exportPaintJob=jobId;box._exportPaintMarkup=markup;
  }
  paintSmoothProgress(box);
}
// An export's bar and percent move on their own, smoothly and never back (user, 3 December 2026: «вона спочатку назад
// іде, а потім вперед… має плавно йти… і відсотки… від 0 до 100 плавненько»). The server's figure is a target: the shown
// value runs towards it at the speed that reaches it as the next figure comes, so the bar never stops and jumps; a lower
// figure (a rounding of another read, a stage counted differently) never pulls it back. Bars and figures name their
// target with data-smooth / data-smooth-text, so a repaint of the markup keeps the value it had.
const smoothProgress=new Map();
let progressFrame=0,progressLast=0;
function progressTo(key,value){
  value=Math.max(0,Math.min(100,Number(value)||0));
  const now=globalThis.performance?.now?.()??Date.now();let p=smoothProgress.get(key);
  if(!p){p={shown:value,target:value,speed:0,at:now};smoothProgress.set(key,p);return p.shown;}
  if(value>p.target){
    const interval=Math.max(.7,Math.min(5,(now-p.at)/1000));
    p.target=value;p.at=now;
    p.speed=value>=100?Math.max((value-p.shown)/.6,p.speed):Math.max((value-p.shown)/interval,.3);
    if(typeof requestAnimationFrame!=='function')p.shown=value;   // no frames to animate on (a test, a hidden frame)
    else if(!progressFrame){progressLast=now;progressFrame=requestAnimationFrame(stepSmoothProgress);}
  }
  return p.shown;
}
function stepSmoothProgress(now){
  const dt=Math.min(.25,Math.max(0,(now-progressLast)/1000));progressLast=now;let moving=false;
  for(const p of smoothProgress.values())if(p.shown<p.target){p.shown=Math.min(p.target,p.shown+p.speed*dt);moving=p.shown<p.target||moving;}
  paintSmoothProgress(document);
  progressFrame=moving?requestAnimationFrame(stepSmoothProgress):0;
}
function paintSmoothProgress(root){
  for(const bar of root.querySelectorAll?.('[data-smooth]')||[]){
    const p=smoothProgress.get(bar.dataset.smooth);if(!p)continue;
    bar.style.width=p.shown.toFixed(2)+'%';
    const holder=bar.closest('[role="progressbar"]');if(holder)holder.setAttribute('aria-valuenow',String(Math.floor(p.shown)));
  }
  for(const text of root.querySelectorAll?.('[data-smooth-text]')||[]){
    const p=smoothProgress.get(text.dataset.smoothText);if(!p)continue;
    const value=Math.floor(p.shown)+'%';if(text.textContent!==value)text.textContent=value;
  }
}
let overviewExportRequest=false,overviewBatchExports=true;
async function pollOverviewExports(force=false){
  if(overviewExportRequest || state.project || !state.channel || (!force && document.hidden))return;
  overviewExportRequest=true;const channelId=state.channel.id,ids=state.projects.map(project=>project.id);
  try{
    let jobs;
    if(overviewBatchExports){
      try{jobs=(await api('/api/exports/active')).jobs || [];}catch(error){if(error.httpStatus!==404)throw error;overviewBatchExports=false;}
    }
    if(!jobs){
      jobs=[];
      for(let offset=0;offset<ids.length;offset+=4){
        const found=await Promise.all(ids.slice(offset,offset+4).map(id=>api(`/api/projects/${encodeURIComponent(id)}/export/active`)));
        jobs.push(...found.map(result=>result.job).filter(Boolean));
      }
    }
    if(state.channel?.id!==channelId)return;
    // a click's own placeholder stays until its request answers (startCardExport)
    const finished=ids.some(id=>state.projectExports.has(id)&&!state.projectExports.get(id).pending&&!jobs.some(job=>job.project_id===id));
    const shortReady=jobs.some(job=>ids.includes(job.project_id)&&job.stream_output_path!==undefined&&job.stream_output_path&&job.stream_output_path!==state.projectExports.get(job.project_id)?.stream_output_path);
    for(const id of ids)if(!state.projectExports.get(id)?.pending)state.projectExports.delete(id);
    for(const job of jobs)state.projectExports.set(job.project_id,job);
    updateOverviewExports();
    if(finished||shortReady)await refreshProjects();
  }catch(error){console.warn('Не вдалося оновити стан експорту',error);}
  finally{overviewExportRequest=false;}
}
// every second while an episode of the channel exports, otherwise every 15 s (an export started by an agent shows up too)
(function overviewExportLoop(){setTimeout(async()=>{await pollOverviewExports();overviewExportLoop();},state.projectExports?.size?1000:15000);})();
// While the agent makes frames of an episode of this channel, or one waits for or goes through its publication on YouTube,
// its card is read again now and then.
setInterval(()=>{
  if(state.project || !state.channel || document.hidden)return;
  // also while the studio says this channel publishes: a publication queued or started elsewhere (the automatic one, another
  // window, the publishing session) moves its card from «У черзі» to «Публікація» and the check without a page reload
  // (user, 19 November 2026: «між ними треба обновити сторінку»)
  if(channelPublishing.has(state.channel.id)||state.projects.some(project=>['requested','in_progress'].includes(project.production_request?.status)||['queued','publishing'].includes(project.publishing)||['running','pausing'].includes(project.stream_upload?.status)))refreshProjects().catch(()=>{});
},8000);
// a step the automation is about to take: the card is read every 2 s until the export or the publication shows up
setInterval(()=>{
  if(state.project || !state.channel || document.hidden || !state.projects.some(project=>project.auto_due))return;
  refreshProjects().catch(()=>{});   // renderOverview reads the exports too
},2000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){pollOverviewExports();if(!state.project&&state.channel)refreshProjects().catch(()=>{});if(state.project&&state.exportWatch)state.exportWatchTick?.(true);if(state.poll)scheduleJobPoll(0);}});

function scenes() {return Array.isArray(state.project?.scenes) ? [...state.project.scenes].sort((a,b)=>seconds(a.start)-seconds(b.start)) : [];}
function allTracks() {return Array.isArray(state.project?.tracks) ? state.project.tracks : [];}
let indexedAssets=null,indexedAssetCount=0,assetLookup=new Map();
function assetById(id) {
  if(indexedAssets!==state.assets||indexedAssetCount!==state.assets.length){indexedAssets=state.assets;indexedAssetCount=state.assets.length;assetLookup=new Map(state.assets.map(asset=>[asset.id,asset]));}
  return assetLookup.get(id);
}
function streamBufferedVideo(clip){return clip.kind==='video'&&clip.stream_looped===true&&seconds(clip.duration)<=120;}
function buildAudioNodes() {
  const container=$('preview-audio-container'),previous=new Map(state.audioNodes.map(item=>[item.clip.id,item]));state.audioNodes=[];
  if(isUniversal()){
    for(const layer of layers())for(const clip of layer.clips || [])if(clip.kind==='audio'||streamBufferedVideo(clip)){
      const asset=assetById(clip.asset_id),dub=typeof dubbedVoiceUrl==='function'?dubbedVoiceUrl(clip):null,url=dub || voiceFileUrl(clip,asset?.preview_url || asset?.media_url || asset?.url);
      if(!url)continue;
      const old=previous.get(clip.id),element=old?.element.getAttribute('src')===url?old.element:document.createElement('audio');if(element!==old?.element){element.src=url;element.preload=seconds(clip.duration)>30&&!(audioRuns().get(clip.id)&&audioRuns().get(clip.id).owner!==clip.id)?'auto':'none';keepAudioAlive(element);}element.muted=state.monitorMuted || layer.muted===true;if(element.parentElement!==container)container.append(element);state.audioNodes.push({clip,element,loop:element===old?.element?old.loop:null});
    }
    for(const old of previous.values())if(!state.audioNodes.some(item=>item.element===old.element)){old.element.pause();old.element.remove();}
    for(const old of previous.values())if(old.loop&&!state.audioNodes.some(item=>item.loop===old.loop))stopLoop(old);
    return;
  }
  for(const old of previous.values())old.element.pause();container.replaceChildren();
  for(const track of allTracks()){
    const type=(track.type || '').toLowerCase();
    if(!['voice','audio','music','sfx','sound'].some(item=>type.includes(item)))continue;
    for(const clip of track.clips || []){
      const asset=assetById(clip.asset_id),url=asset?.preview_url || asset?.media_url || asset?.url;
      if(!url)continue;
      const element=document.createElement('audio');element.src=url;element.preload='metadata';element.muted=state.monitorMuted;container.append(element);
      state.audioNodes.push({clip,element});
    }
  }
}

// The voice's address names the very file it plays (project.voice_files, backend audio_level.voice_state): the same
// address used to serve the recording and later its leveled copy, and a seek then read bytes of the other file and the
// voice went silent (user, 25 November 2026: «коли перемотую… нажимаю плей, звука нема»).
function voiceFileUrl(clip,url){
  const token=state.project?.voice_files?.[clip.asset_id];
  return url&&token?url+(url.includes('?')?'&':'?')+'lv='+encodeURIComponent(token):url;
}
// A sound that fails to load (a file rebuilt or briefly missing) loads again where it was, at most every 3 s.
function keepAudioAlive(element){
  element.addEventListener('error',()=>{
    const now=Date.now();if(now-(element._studioRetryAt||0)<3000||!element.isConnected)return;
    element._studioRetryAt=now;element._studioSeekTarget=element.currentTime||element._studioSeekTarget||0;
    setTimeout(()=>{if(element.isConnected){element.load();if(state.playing)syncStudioAudio();}},400);
  });
}
function requestMediaPlayback(element){
  if(!element.paused || element._studioPlayPending)return;
  const promise=element.play();element._studioPlayPending=true;
  Promise.resolve(promise).catch(error=>{if(error.name==='NotAllowedError')status('Браузер очікує натискання Play для запуску звуку.',true);}).finally(()=>{element._studioPlayPending=false;if(!state.playing)element.pause();});
}
// The voice at 100% plays at the Studio's standard level (backend/audio_level.py): its clip carries the gain the export
// uses. A gain above 1 (a quiet voice brought up) needs Web Audio, which an <audio> element's volume cannot give.
const studioAudio={context:null};
function setClipLevel(element,clip){
  // a translated voice from «Мови» is already at the studio's level (−16 LUFS): it takes no gain of the original's
  const level=Math.max(0,Number(clip.volume ?? 1)*(typeof dubbedVoiceUrl==='function'&&dubbedVoiceUrl(clip)?1:Number(state.project?.audio_gain?.[clip.asset_id] ?? 1))*state.monitorVolume);
  if(level<=1&&!element._studioGain){element.volume=level;return;}
  try{
    if(!element._studioGain){studioAudio.context=studioAudio.context || new AudioContext();const source=studioAudio.context.createMediaElementSource(element),gain=studioAudio.context.createGain();
      source.connect(gain).connect(studioAudio.context.destination);element._studioGain=gain;element.volume=1;}
    if(studioAudio.context.state==='suspended')studioAudio.context.resume().catch(()=>{});
    element._studioGain.gain.value=level;
  }catch{element.volume=Math.min(1,level);}
}
// The voice and the music load at once; a short sound loads only when the playhead comes within 10 s of it: an episode
// with fifty effects queued them all beside the voice and opened with no sound for seconds (user, 25 November 2026:
// «нажимаю play, і… звука нема… воно аж потім появляється»).
function warmAudioAhead(){
  const runs=audioRuns();
  for(const {clip,element} of state.audioNodes){
    if(element.preload==='auto'||runs.get(clip.id)?.owner&&runs.get(clip.id).owner!==clip.id)continue;   // a repeat is played by its run's loop
    const start=seconds(clip.start),end=start+seconds(clip.duration);
    if(state.playhead<end&&start-state.playhead<10){element.preload='auto';if(element.readyState===0)element.load();}
  }
}
let warmedAt=0;
// Gapless repeat (user, 29 November 2026, a 24/7 fireplace stream: «коли таймлайн закінчиться… чути на мілісекунду
// паузу», then «чую всеодно заікання»): with repeat on, a sound clip that spans the whole timeline plays as a Web Audio
// buffer looping on its own, sample exact; two <audio> elements cannot hand over without a stutter.
const loopBuffers=new Map();
// The loop is for a 24/7 stream only (user, 2 December 2026: «Часто я проект відкриваю, музики нема, озвучки нема… нічого
// не чую»): with repeat on, an ordinary film's voice and music span the whole timeline too, went this way and were heard
// as silence (a 12-minute buffer decoded, its source started again and again). A film plays through its <audio>
// elements; repeat only takes the playhead back to the start.
function streamPlayback(){return memoForProject('streamPlayback',()=>state.channel?.settings?.stream_24_7===true||(isUniversal()?universalClips():[]).some(c=>c.stream_looped===true));}
function loopsWholeTimeline(clip){return repeatTimeline&&streamPlayback()&&Math.abs(seconds(clip.start)-timelineOrigin())<.001&&Math.abs(seconds(clip.duration)-timelineSpan())<.05;}
function loopBuffer(url){
  if(!url)return null;
  if(!loopBuffers.has(url)){studioAudio.context=studioAudio.context||new AudioContext();
    loopBuffers.set(url,fetch(url).then(r=>r.arrayBuffer()).then(data=>studioAudio.context.decodeAudioData(data)).then(buffer=>{loopBuffers.set(url,buffer);return buffer;}).catch(()=>{loopBuffers.delete(url);return null;}));}
  const value=loopBuffers.get(url);return value instanceof AudioBuffer?value:null;
}
function clipLevel(clip){return Math.max(0,Number(clip.volume ?? 1)*(typeof dubbedVoiceUrl==='function'&&dubbedVoiceUrl(clip)?1:Number(state.project?.audio_gain?.[clip.asset_id] ?? 1))*state.monitorVolume);}
function stopLoop(item){if(!item.loop)return;try{item.loop.source.stop();}catch{}item.loop.gain.disconnect();item.loop=null;}
// a run of the same sound clip repeated back to back (a 24/7 loop of 348 × 123 s, user 29 November 2026: «між аудіо йде
// стик відчутний») plays as one Web Audio loop too; the run's first clip owns it, the others stay silent
function audioRuns(){return memoForProject('audioRuns',()=>{
  if(!streamPlayback())return new Map();
  const runs=new Map(),clips=(isUniversal()?universalClips():[]).filter(c=>c.kind==='audio'||streamBufferedVideo(c)).sort((a,b)=>seconds(a.start)-seconds(b.start));
  const byKey=new Map();
  for(const clip of clips){const key=`${clip.asset_id}|${seconds(clip.trim_start)}|${seconds(clip.duration).toFixed(3)}`;if(!byKey.has(key))byKey.set(key,[]);byKey.get(key).push(clip);}
  for(const list of byKey.values()){
    let run=null;
    for(const clip of list){
      const start=seconds(clip.start),period=seconds(clip.duration);
      if(run&&Math.abs(start-run.end)<.01){run.end=start+period;run.ids.push(clip.id);}
      else{run={owner:clip.id,start,end:start+period,period,ids:[clip.id]};}
      runs.set(clip.id,run);
    }
  }
  for(const [id,run] of [...runs])if(run.ids.length<2)runs.delete(id);
  return runs;
});}
function syncLoop(item){
  const {clip,element}=item,run=audioRuns().get(clip.id);
  if(!state.playing||!(run||loopsWholeTimeline(clip))){stopLoop(item);return false;}
  if(run&&run.owner!==clip.id){stopLoop(item);if(!element.paused)element.pause();return true;}
  const start=run?run.start:seconds(clip.start),end=run?run.end:start+timelineSpan(),period=run?run.period:timelineSpan();
  if(run&&!(state.playhead>=start&&state.playhead<end)&&!(repeatTimeline&&Math.abs(start-timelineOrigin())<.001&&Math.abs(end-timelineOrigin()-timelineSpan())<.05)){stopLoop(item);if(!element.paused)element.pause();return true;}
  const buffer=loopBuffer(element.currentSrc||element.src);if(!buffer)return false;   // the element plays until it is decoded
  const context=studioAudio.context,first=seconds(clip.trim_start),offset=((state.playhead-start)%period+period)%period;
  if(item.loop){const ran=(item.loop.offset+context.currentTime-item.loop.at)%period;let drift=Math.abs(ran-offset);drift=Math.min(drift,period-drift);if(drift>.3)stopLoop(item);}
  if(!item.loop){
    const source=context.createBufferSource(),gain=context.createGain();source.buffer=buffer;source.loop=true;
    source.loopStart=first;source.loopEnd=Math.min(buffer.duration,first+period);source.connect(gain).connect(context.destination);
    if(context.state==='suspended')context.resume();source.start(0,first+offset);item.loop={source,gain,at:context.currentTime,offset};
  }
  item.loop.gain.gain.value=state.monitorMuted||(isUniversal()&&clipIsMuted(clip))?0:clipLevel(clip);
  if(!element.paused)element.pause();
  return true;
}
function syncStudioAudio(){
  warmAudioAhead();
  for(const item of state.audioNodes){
    const {clip,element}=item;
    if(syncLoop(item))continue;
    const start=seconds(clip.start),end=start+seconds(clip.duration),active=state.playhead>=start&&state.playhead<end;
    setClipLevel(element,clip);element.muted=state.monitorMuted || (isUniversal()&&clipIsMuted(clip));
    if(!active){if(!element.paused)element.pause();continue;}
    const target=seconds(clip.trim_start)+state.playhead-start,threshold=state.playing ? .45 : .025;
    if(element.readyState===0){element._studioSeekTarget=target;if(!element._studioMetadataBound){element._studioMetadataBound=true;element.addEventListener('loadedmetadata',()=>{if(element._studioSeekTarget!=null)element.currentTime=Math.min(element._studioSeekTarget,element.duration);});}}
    if(element.readyState>=1 && !element.seeking && Math.abs(element.currentTime-target)>threshold){element._studioSeekTarget=target;element.currentTime=Math.min(Math.max(0,target),element.duration);}
    if(state.playing)requestMediaPlayback(element);else if(!element.paused)element.pause();
  }
}
// Each edit replaces state.project, so values derived from the whole project are kept per project object.
const projectMemo=new WeakMap();
function memoForProject(key,compute){if(!state.project)return compute();let memo=projectMemo.get(state.project);if(!memo)projectMemo.set(state.project,memo=new Map());if(!memo.has(key))memo.set(key,compute());return memo.get(key);}
function duration() {return memoForProject('duration',measureDuration);}
function measureDuration() {return isUniversal()?Math.max(seconds(state.project?.duration),...universalClips().map(c=>seconds(c.start)+seconds(c.duration)),0):Math.max(seconds(state.project?.duration), ...scenes().map(s=>seconds(s.start)+seconds(s.duration)), 0);}
function selectedScene() {return scenes().find(s=>s.id===state.selected);}
function stopPlayback(){state.audioNodes.forEach(stopLoop);if(state.playing)saveTimelineView();state.playing=false;$('preview-video').pause();state.previewNodes.forEach(node=>node.querySelectorAll('video').forEach(video=>video.pause()));state.audioNodes.forEach(item=>item.element.pause());$('play-pause').textContent='▶';$('play-pause').setAttribute('aria-label','Відтворити');}

function updateMonitorControls(){
  const muted=state.monitorMuted || state.monitorVolume===0,button=$('monitor-audio');
  button.innerHTML=`<svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4 6 8H3v8h3l5 4z"/>${muted?'<path d="m16 9 5 6m0-6-5 6"/>':'<path d="M15 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>'}</svg>`;
  button.classList.toggle('sound-on',!muted);button.setAttribute('aria-pressed',String(!muted));button.setAttribute('aria-label',muted?'Увімкнути звук':'Вимкнути звук');button.removeAttribute('title');
  $('monitor-volume').value=Math.round(state.monitorVolume*100);$('monitor-volume-value').textContent=Math.round(state.monitorVolume*100)+'%';
}

function saveMonitorSettings(){
  try{localStorage.setItem(monitorStorageKey,JSON.stringify({muted:state.monitorMuted,volume:state.monitorVolume,previousVolume:state.monitorPreviousVolume}));}catch{}
}

function renderProject() {
  if(state.project&&state.view==='plan'){state.view='editor';syncRoute();}
  updateMonitorControls();
  if(typeof updatePerformanceButton==='function')updatePerformanceButton();
  $('preview-surface').style.setProperty('--preview-ratio',`${state.project?.width || 1920}/${state.project?.height || 1080}`);
  previewPanel?.style.setProperty('--preview-ratio-number',String((state.project?.width || 1920)/(state.project?.height || 1080)));
  if(isUniversal() && !layers().some(layer=>layer.id===state.activeLayer))state.activeLayer=layers()[0]?.id || null;
  document.querySelector('.app-shell').classList.toggle('editor-open',!!state.project);
  // The Studio agent tab is put away for now on every channel (user, 31 October 2026: «поки прибери вкладку «Агент»,
  // поки нам це не потрібно»); an animated film has its own agents on the plan (director, frames) anyway.
  const agentTab=false;
  if(!agentTab && state.view==='agent')state.view='editor';
  document.querySelector('.app-shell').classList.toggle('agent-open',!!state.project && state.view==='agent');
  $('channel-sidebar').hidden=!!state.project;
  $('editor-brand').hidden=!state.project;
  $('overview-channel-settings').hidden=!!state.project || !state.channel;
  const title=$('project-title');title.replaceChildren();
  const channelName=document.createElement('strong');channelName.title=state.channel?.name || '';channelName.innerHTML=state.channel?`${channelIdentityIcon(state.channel)}<span>${esc(state.channel.name)}</span>`:'Оберіть канал';title.append(channelName);
  if(state.project){
    const name=document.createElement('span');name.setAttribute('role','button');name.tabIndex=0;name.className='project-name';name.title=`Перейменувати випуск «${state.project.name}»`;name.setAttribute('aria-label',`Перейменувати випуск «${state.project.name}»`);name.innerHTML=`${projectIcon}<span>${esc(state.project.name)}</span>`;name.addEventListener('click',()=>{if(String(getSelection()||'').length)return;if(exportIsActive()){status('Іде експорт: назву зараз не змінити, але її можна виділити й скопіювати.');return;}renameProject(state.project);});name.addEventListener('keydown',event=>{if(event.key==='Enter'&&!exportIsActive())renameProject(state.project);});title.append(name);
  }
  paintTabTitle();   // the tab keeps only the studio's name and the count of episodes at work (19 November, 3 December 2026)   // the tab says only the studio, never the channel or episode (user, 19 November 2026)
  $('save-state').textContent='';
  const trending=state.view==='trending'&&!state.project;
  document.querySelector('.app-shell').classList.toggle('trending-open',trending);
  $('trending-toolbar').hidden=!trending;
  $('trending-page').hidden=!trending;
  $('trending-videos').classList.toggle('active',trending);
  $('trending-videos').setAttribute('aria-current',trending?'page':'false');
  if(trending){channelName.textContent='Тренди';}
  $('channel-overview').hidden=trending || !!state.project || state.restoringProject;
  $('project-loading').hidden=!state.restoringProject || !!state.project;
  $('editor-workspace').hidden=!state.project || state.view!=='editor';
  $('editor-workspace').classList.toggle('animation-workspace',!!state.project&&projectAnimated());
  // the creation layout comes with the workspace itself: set later (renderMontageMake), the preview stood a frame at the
  // top and then jumped down (user, 26 November 2026: «на долю секунду все починає перепригувати на прев'ю»)
  $('editor-workspace').classList.toggle('creation-workspace',!!state.project&&state.view==='editor');
  $('editor-production').hidden=!state.project||state.view!=='editor';
  $('editor-timeline').hidden=!state.project || state.view!=='editor';
  $('project-plan').hidden=!state.project || state.view!=='plan';
  $('project-agent').hidden=!state.project || state.view!=='agent';
  $('project-views').hidden=!state.project;
  $('view-agent').hidden=!agentTab;
  $('view-plan').hidden=true;
  $('view-editor-label').textContent='Монтаж';
  document.querySelectorAll('.editor-only').forEach(element=>element.hidden=!state.project || state.view!=='editor');
  // Export appears once the video exists: a picture on the timeline. An animated film's frames are code blocks until
  // they are drawn, and a voice alone is not a video either.
  const clips=(state.project?.tracks || []).flatMap(track=>track.clips || []),animated=projectAnimated();
  // «Експорт MP4» belongs to «Монтаж» only (user, 31 October 2026)
  // the header's next step is the export button itself when it says «Експорт MP4»: one button, not two (25 November 2026)
  const nextIsExport=!$('project-next-step')?.hidden&&/Експорт/.test($('project-next-action')?.textContent||'');
  $('export-open').hidden=nextIsExport || !state.project || state.restoringProject || state.view!=='editor' || !clips.some(clip=>['video','image'].includes(clip.kind) || (!animated && clip.kind!=='audio'));
  {const stop=document.getElementById('export-stop');if(stop)stop.hidden=$('export-open').hidden;}
  renderPlan();
  if(typeof renderThumbView==='function')renderThumbView();
  if(typeof renderLangView==='function')renderLangView();
  if(state.project && state.view==='agent' && typeof renderAgent==='function')renderAgent();
  if(!state.project)renderOverview();   // the overview is hidden under an open episode: drawn again on the way back
  $('view-editor').disabled=!!state.project && !editorUnlocked();
  $('view-editor').title=$('view-editor').disabled?editorLockedHint:'';
  $('export-open').disabled=!state.project;$('export-open').title=state.project?.production?.reason || ''; $('undo').disabled=!state.project?.can_undo; $('redo').disabled=!state.project?.can_redo;
  $('add-transition').disabled=!state.project || (isUniversal()?!universalClips().length:!scenes().length);$('add-text').disabled=!state.project || (!isUniversal()&&!scenes().length);
  $('play-pause').disabled=!state.project; $('seek').disabled=!state.project;
  $('time-total').textContent=clock(duration());
  $('add-scene').hidden=isUniversal();$('add-scene').disabled=!state.project;
  $('add-layer').hidden=!isUniversal();$('add-layer').disabled=!state.project;
  $('add-animation').hidden=!isUniversal();$('add-animation').disabled=!state.project;
  renderAssets(); renderTimeline(); renderInspector(); renderPreview();
  renderMontageMake();
  updateExportLock();
  requestAnimationFrame(layoutPreview);
  updatePreviewViewport();
}

// The preview's corner button opens it on the whole screen; its former settings (zoom buttons, «Наживо», quality) are
// gone (user, 25 November 2026: «замінив на… значок на весь екран… настройки оці прибрав»): a click on the picture
// zooms it in where it was clicked, a drag moves it, a second click zooms it back out.
const previewPanel=document.querySelector('.preview-panel');
function previewFullscreenOn(){return document.fullscreenElement===previewPanel||previewPanel?.classList.contains('preview-expanded');}
function setPreviewExpanded(on){previewPanel.classList.toggle('preview-expanded',on);updateFullscreenButton();requestAnimationFrame(()=>{layoutPreview();updatePreviewViewport();});}
function updateFullscreenButton(){
  const on=previewFullscreenOn(),button=$('preview-fullscreen');if(!button)return;
  button.setAttribute('aria-label',on?'Вийти з повного екрана':'На весь екран');button.removeAttribute('title');
  button.querySelector('path').setAttribute('d',on?'M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5':'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5');
}
// the browser's own full screen; where a browser refuses it (the app's built-in browser says nothing and stays), the
// preview fills the window instead
$('preview-fullscreen')?.addEventListener('click',async event=>{
  event.stopPropagation();
  if(previewPanel.classList.contains('preview-expanded')){setPreviewExpanded(false);return;}
  if(document.fullscreenElement){try{await document.exitFullscreen();}catch{}return;}
  const fallback=setTimeout(()=>{if(!document.fullscreenElement)setPreviewExpanded(true);},350);
  try{await previewPanel.requestFullscreen();}catch{clearTimeout(fallback);setPreviewExpanded(true);}
});
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&previewPanel?.classList.contains('preview-expanded'))setPreviewExpanded(false);});
document.addEventListener('fullscreenchange',()=>{updateFullscreenButton();requestAnimationFrame(()=>{layoutPreview();updatePreviewViewport();});});

const previewZoomLevels=[1,1.25,1.5,1.75,2,2.5,3,4];
let previewPanGesture=null;
function updatePreviewViewport(){
  const surface=$('preview-surface'),zoom=state.previewZoom;
  const limitX=surface.clientWidth*(zoom-1)/2,limitY=surface.clientHeight*(zoom-1)/2;
  state.previewPanX=Math.max(-limitX,Math.min(limitX,state.previewPanX));
  state.previewPanY=Math.max(-limitY,Math.min(limitY,state.previewPanY));
  $('preview-content').style.transform=`translate(${state.previewPanX}px,${state.previewPanY}px) scale(${zoom})`;
  surface.classList.toggle('is-zoomed',zoom>1);
  surface.removeAttribute('title');   // no hint over the picture, zoomed or not (user, 26 November 2026: «удали підказку»)
  $('preview-zoom-out').disabled=!state.project || zoom<=previewZoomLevels[0];
  $('preview-zoom-in').disabled=!state.project || zoom>=previewZoomLevels.at(-1);
  $('preview-zoom-reset').disabled=!state.project || zoom===1;
  $('preview-zoom-reset').textContent=Math.round(zoom*100)+'%';
}
function setPreviewZoom(value){
  state.previewZoom=Math.max(1,Math.min(4,value));
  if(state.previewZoom===1){state.previewPanX=0;state.previewPanY=0;}
  updatePreviewViewport();
}
$('preview-zoom-in').addEventListener('click',()=>setPreviewZoom(previewZoomLevels.find(value=>value>state.previewZoom) || previewZoomLevels.at(-1)));
$('preview-zoom-out').addEventListener('click',()=>setPreviewZoom([...previewZoomLevels].reverse().find(value=>value<state.previewZoom) || 1));
$('preview-zoom-reset').addEventListener('click',()=>setPreviewZoom(1));
const PREVIEW_CLICK_ZOOM=2;
let previewClickFrom=null;
$('preview-surface').addEventListener('dragstart',event=>{if(state.previewZoom>1)event.preventDefault();});
$('preview-surface').addEventListener('pointerdown',event=>{
  if(event.button!==0||!state.project)return;
  previewClickFrom={x:event.clientX,y:event.clientY};
  if(state.previewZoom<=1)return;
  event.preventDefault();
  previewPanGesture={id:event.pointerId,x:event.clientX,y:event.clientY,panX:state.previewPanX,panY:state.previewPanY};
  event.currentTarget.setPointerCapture(event.pointerId);event.currentTarget.classList.add('is-panning');
});
// a click (not a drag): in at the clicked point, or back out
$('preview-surface').addEventListener('click',event=>{
  if(!state.project||event.button!==0||!previewClickFrom)return;
  const moved=Math.hypot(event.clientX-previewClickFrom.x,event.clientY-previewClickFrom.y);previewClickFrom=null;
  if(moved>4)return;
  if(state.previewZoom>1){setPreviewZoom(1);return;}
  const surface=$('preview-surface').getBoundingClientRect(),dx=event.clientX-(surface.left+surface.width/2),dy=event.clientY-(surface.top+surface.height/2);
  state.previewZoom=PREVIEW_CLICK_ZOOM;state.previewPanX=-dx*(PREVIEW_CLICK_ZOOM-1);state.previewPanY=-dy*(PREVIEW_CLICK_ZOOM-1);
  updatePreviewViewport();
});
$('preview-surface').addEventListener('pointermove',event=>{
  if(previewPanGesture?.id!==event.pointerId)return;
  state.previewPanX=previewPanGesture.panX+event.clientX-previewPanGesture.x;
  state.previewPanY=previewPanGesture.panY+event.clientY-previewPanGesture.y;updatePreviewViewport();
});
function stopPreviewPan(event){
  if(previewPanGesture?.id!==event.pointerId)return;
  previewPanGesture=null;event.currentTarget.classList.remove('is-panning');
  if(event.currentTarget.hasPointerCapture(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
}
for(const event of ['pointerup','pointercancel','lostpointercapture'])$('preview-surface').addEventListener(event,stopPreviewPan);
new ResizeObserver(updatePreviewViewport).observe($('preview-surface'));

function layoutPreview(){
  const workspace=$('editor-workspace');
  if(!state.project || workspace.hidden)return;
  const width=workspace.clientWidth,height=workspace.clientHeight;
  if(width<800){workspace.classList.remove('fitted-preview');return;}
  const panel=document.querySelector('.preview-panel');
  const ratio=Number(state.project.width || 1920)/Number(state.project.height || 1080);
  panel.style.setProperty('--preview-ratio',String(ratio));
  const inset=element=>{const s=getComputedStyle(element);return parseFloat(s.paddingTop)+parseFloat(s.paddingBottom)+parseFloat(s.borderTopWidth)+parseFloat(s.borderBottomWidth);};
  const surfaceStyle=getComputedStyle($('preview-surface'));
  const frameHeight=Math.max(80,height-inset(workspace)-inset(panel)-parseFloat(surfaceStyle.marginTop)-parseFloat(surfaceStyle.marginBottom));
  if(workspace.classList.contains('creation-workspace')){
    workspace.classList.add('fitted-preview');workspace.style.setProperty('--preview-frame-width',Math.round(frameHeight*ratio)+'px');return;
  }
  const panelWidth=Math.max(260,Math.min(width-410,frameHeight*ratio+2));
  workspace.classList.add('fitted-preview');workspace.style.setProperty('--preview-panel-width',Math.round(panelWidth)+'px');
}
new ResizeObserver(layoutPreview).observe($('editor-workspace'));
let previewLastWidth=0,previewLastHeight=0;
new ResizeObserver(()=>{const box=$('preview-composition');if(!state.project || !isUniversal() || box.clientWidth===previewLastWidth && box.clientHeight===previewLastHeight)return;previewLastWidth=box.clientWidth;previewLastHeight=box.clientHeight;if(!state.playing)renderUniversalPreview();}).observe($('preview-composition'));
studioFontsReady.then(()=>{if(state.project && isUniversal() && !state.playing)renderUniversalPreview();});

function visibleAssets() {
  const list=state.assets;
  const used=new Set((state.project?.tracks || []).flatMap(track=>(track.clips || []).map(clip=>clip.asset_id)));
  return list.filter(asset=>!(asset.source==='episode'&&!used.has(asset.id)&&/\/Studio\/(QA|sheets|Review|Stock|GeneratedPhotos)\//.test(asset.path || '')));
}

// Read dimensions from the original video, lazily and with bounded concurrency. A preview proxy may have a smaller size.
const videoQualityCache=new Map(),videoQualityQueue=[];let videoQualityActive=0;
const videoOrigins=fetch('/api/video-origins',{cache:'no-store'}).then(r=>r.ok?r.json():{}).catch(()=>({}));
function videoQualityLabel(w,h){const short=Math.min(w,h),long=Math.max(w,h);const name=long>=3840&&short>=2160?'4K':long>=2560&&short>=1440?'1440p':long>=1920&&short>=1080?'Full HD':long>=1280&&short>=720?'720p':short+'p';return `${name} (${w}×${h})`;}
function videoQuality(asset,callback){
  if(!asset || asset.kind!=='video')return;
  const url=asset.media_url || asset.url;if(!url)return;
  let item=videoQualityCache.get(url);
  const show=label=>{videoOrigins.then(origins=>{const original=origins[asset.id]||(asset.original_width&&asset.original_height?{width:asset.original_width,height:asset.original_height}:null);callback(original?'оригінал '+videoQualityLabel(original.width,original.height):asset.source==='upload'?'оригінал '+label:'файл '+label+' · оригінал невідомий');});};
  if(item){if(item.done){if(item.label)show(item.label);}else item.callbacks.push(show);return;}
  item={url,callbacks:[show],done:false,label:''};videoQualityCache.set(url,item);videoQualityQueue.push(item);pumpVideoQuality();
}
function pumpVideoQuality(){
  while(videoQualityActive<2&&videoQualityQueue.length){const item=videoQualityQueue.shift(),video=document.createElement('video');videoQualityActive++;let finished=false;
    const finish=()=>{if(finished)return;finished=true;clearTimeout(timer);item.done=true;if(video.videoWidth&&video.videoHeight)item.label=videoQualityLabel(video.videoWidth,video.videoHeight);video.removeAttribute('src');video.load();videoQualityActive--;if(item.label)for(const callback of item.callbacks)callback(item.label);item.callbacks=[];pumpVideoQuality();};
    const timer=setTimeout(finish,10000);video.preload='metadata';video.muted=true;video.addEventListener('loadedmetadata',finish,{once:true});video.addEventListener('error',finish,{once:true});video.src=item.url;
  }
}
function assetSourceLabel(asset){
  const labels={episode:'Файл випуску',project:'Медіатека',local:'Локальний файл','speech-analysis':'Озвучка з відео',audio:'Аудіо',video:'Відео',image:'Фото'};
  return labels[asset.source] || asset.source || labels[asset.kind] || 'Локальний файл';
}

function openAssetPreview(asset){
  stopPlayback();
  const kind=(asset.kind || '').toLowerCase();
  const url=asset.preview_video_url || asset.preview_url || asset.media_url || asset.url;
  const name=asset.name || 'Матеріал';
  const pid=state.project?.id,streamVideo=kind==='video'&&state.channel?.settings?.stream_24_7===true;
  const process=operation=>async()=>{try{const target=operation==='upscale'?layers().find(layer=>(layer.clips||[]).some(clip=>clip.kind==='video'&&clip.asset_id===asset.id)):null;await api(`/api/projects/${encodeURIComponent(pid)}/stream-media`,'POST',{operation,asset_id:asset.id,overlap:1,...(target?{layer_id:target.id}:{})});closeModal();document.querySelector('.stream-workspace')?.refreshStreamJob?.();status(operation==='loop'?'Зациклюємо відео. Результат з’явиться в медіатеці.':target?'Збільшуємо відео до 4K. Повтори на доріжці оновляться після обробки.':'Збільшуємо відео до 4K. Результат з’явиться в медіатеці.');watchStreamMedia(pid);}catch(error){status(error.message,true);}};
  modal('Перегляд медіа',`<div class="asset-preview"><strong>${esc(name)}</strong><div id="asset-preview-media"></div><p>${esc(assetSourceLabel(asset))}${asset.duration?' · '+clock(asset.duration):''}</p></div>`,streamVideo?[{label:'Зробити луп',run:process('loop')},{label:'Збільшити до 4K',run:process('upscale')}]:[]);
  const container=$('asset-preview-media');
  if(!url){container.textContent='Перегляд цього матеріалу недоступний.';return;}
  if(kind==='image' || kind==='photo'){
    const image=document.createElement('img');image.src=url;image.alt=name;container.append(image);
  }else if(kind==='audio' || kind==='video'){
    const media=document.createElement(kind);media.src=url;media.controls=true;media.muted=true;media.preload='metadata';
    if(kind==='video')media.playsInline=true;
    media.setAttribute('aria-label',name);container.append(media);
  }else container.textContent='Перегляд цього формату недоступний.';
}

function renderAssets() {
  const transitions=state.libraryTab==='transitions';
  const effects=state.libraryTab==='effects';$('effect-library').hidden=!effects;
  $('transition-library').hidden=!transitions;$('asset-list').hidden=transitions;
  if(transitions)return;
  if(effects){$('asset-list').hidden=true;return;}
  const list=$('asset-list');
  // Most edits only move clips; rebuilding hundreds of cards then costs time and reloads thumbnails.
  const used=[...new Set((state.project?.tracks || []).flatMap(track=>(track.clips || []).map(clip=>clip.asset_id)))].sort().join();
  const key=[state.project?.id,state.libraryTab,state.assetsLoading,used];
  if(list._assets===state.assets&&list._key?.every((value,index)=>value===key[index]))return;
  list._assets=state.assets;list._key=key;
  list.replaceChildren();
  const assets=visibleAssets();
  if (!assets.length) {const empty=document.createElement('div');empty.className='empty-state';empty.textContent=state.project?(state.assetsLoading?'Завантаження медіатеки...':state.libraryTab==='all'?'Додайте медіафайл через кнопку «+».':'Матеріалів цього типу ще немає.'):'Оберіть випуск.';list.append(empty);return;}
  for (const asset of assets) {
    const button=document.createElement('button');button.className='asset';button.type='button';button.draggable=true;button.title=asset.name || 'Матеріал';
    const kind=(asset.kind || '').toLowerCase();
    const thumb=asset.thumbnail_url || ((kind==='image'||kind==='photo') ? (asset.preview_url || asset.url) : null);
    const visual=thumb ? `<img src="${esc(thumb)}" alt="" loading="lazy" decoding="async" fetchpriority="low">` : `<span class="asset-thumb">${kind==='video'?'▶':kind==='audio'?'♫':'▣'}</span>`;
    button.innerHTML=`${visual}<span class="asset-info"><strong>${esc(asset.name || 'Матеріал')}</strong><small>${esc(assetSourceLabel(asset))}${asset.duration ? ' · '+clock(asset.duration) : ''}</small></span>`;
    videoQuality(asset,quality=>{const label=(asset.name || 'Матеріал')+' · '+quality;button.querySelector('.asset-info strong').textContent=label;button.title=label;});
    button.addEventListener('click',()=>openAssetPreview(asset));
    button.addEventListener('dragstart', event=>event.dataTransfer.setData('application/x-videostudio-asset',JSON.stringify({id:asset.id,kind:asset.kind,source:state.libraryTab})));
    list.append(button);
  }
}

async function refreshCurrentProject(snapshot=null) {
  if (!state.project) return;
  const id=state.project.id,navigation=state.navigation,revision=state.project.revision;
  const [result,library]=await Promise.all([snapshot?{project:snapshot}:api(`/api/projects/${encodeURIComponent(id)}`),api(`/api/projects/${encodeURIComponent(id)}/assets`)]);
  if(state.project?.id!==id||state.navigation!==navigation||state.project.revision!==revision||snapshot&&state.busy)return false;
  state.project=result.project;
  state.assets=library.assets || [];
  buildAudioNodes();renderProject();
  return true;
}

async function useAsset(asset, sceneId=selectedScene()?.id, options={}) {
  if (!state.project) throw new Error('Спершу оберіть випуск.');
  const chosen=asset;
  if(isUniversal()){await useUniversalAsset(chosen,sceneId,options);return;}
  if(chosen.kind==='audio'){openAddAudio(chosen);return;}
  if(!sceneId){await action('add_scene',{asset_id:chosen.id,duration:5,title:chosen.name},`Додано кадр «${chosen.name}».`);return;}
  await action('replace_scene_asset',{scene_id:sceneId,asset_id:chosen.id},`Матеріал кадру замінено на «${chosen.name}».`);
}

function openAddAudio(asset, preferredTrack) {
  const tracks=allTracks().filter(track=>['voice','audio','music','sfx','sound'].some(type=>(track.type || '').includes(type)));
  if(!tracks.length){status('У випуску немає звукової доріжки.',true);return;}
  const options=tracks.map(track=>`<option value="${esc(track.id)}" ${track.id===preferredTrack?'selected':''}>${esc(track.name || track.type)}</option>`).join('');
  modal(`Додати звук: ${asset.name}`,`<label>Доріжка<select id="audio-track">${options}</select></label><label>Початок, с<input id="audio-start" type="number" min="0" step="0.1" value="${state.playhead.toFixed(1)}"></label><label>Тривалість, с<input id="audio-duration" type="number" min="0.1" step="0.1" value="${Math.max(1,Number(asset.duration)||10)}"></label>`,[{label:'Додати',primary:true,run:async()=>{try{const track_id=$('audio-track').value,start=Number($('audio-start').value),duration=Number($('audio-duration').value);if(!Number.isFinite(start)||!Number.isFinite(duration)||start<0||duration<=0)throw new Error('Перевірте час фрагмента.');await action('add_track_clip',{track_id,asset_id:asset.id,start,duration,volume:1},'Звуковий фрагмент додано.');closeModal();}catch(error){status(error.message,true);}}}]);
}

function renderPreview() {
  if(isUniversal()){renderUniversalPreview();return;}
  const scene=scenes().find(s=>state.playhead>=seconds(s.start) && state.playhead<seconds(s.start)+seconds(s.duration)) || selectedScene();
  const asset=scene && assetById(scene.asset_id);
  const video=$('preview-video'),image=$('preview-image'),placeholder=$('preview-placeholder');
  const url=asset?.preview_url || asset?.media_url || asset?.url;
  const kind=(asset?.kind || scene?.type || '').toLowerCase();
  if (url && kind.includes('video')) {
    image.hidden=true;video.hidden=false;placeholder.hidden=true;
    if (video.dataset.url!==url) {video.src=url;video.dataset.url=url;video.muted=true;}
    const target=seconds(scene.trim_start)+(state.playhead-seconds(scene.start));
    if(Number.isFinite(video.duration) && Math.abs(video.currentTime-target)>.35)video.currentTime=Math.min(Math.max(0,target),video.duration);
    if(state.playing && video.paused)video.play().catch(()=>{});
  } else if (url && (kind.includes('image')||kind.includes('photo'))) {
    video.pause();video.hidden=true;image.hidden=false;placeholder.hidden=true;
    if (image.getAttribute('src')!==url) image.src=url;
  } else {video.pause();video.hidden=true;image.hidden=true;placeholder.hidden=false;placeholder.textContent=scene ? (scene.type==='color'?'Фоновий кадр без матеріалу':`Матеріал для кадру «${scene.title || 'Кадр'}» ще не вибрано`) : 'Оберіть кадр на таймлайні';}
  const textTrack=allTracks().find(track=>track.type==='text');
  const activeText=textTrack?.clips?.filter(clip=>state.playhead>=seconds(clip.start)&&state.playhead<seconds(clip.start)+seconds(clip.duration)).map(clip=>clip.text).filter(Boolean).join(' · ');
  $('preview-overlay').textContent=activeText || '';
  $('preview-overlay').style.display=activeText?'block':'none';
  $('time-current').textContent=clockMs(state.playhead);
  $('seek').value=duration()?Math.round(state.playhead/duration()*1000):0;
  updateTimelinePlayhead();
  for(const item of state.audioNodes){
    const clip=item.clip,element=item.element,start=seconds(clip.start),end=start+seconds(clip.duration);
    if(state.playhead>=start && state.playhead<end){
      const target=seconds(clip.trim_start)+(state.playhead-start);
      if(Number.isFinite(element.duration) && Math.abs(element.currentTime-target)>.35)element.currentTime=Math.min(Math.max(0,target),element.duration);
      setClipLevel(element,clip);
      element.muted=state.monitorMuted;
      if(state.playing && element.paused)element.play().catch(()=>{});
      if(!state.playing && !element.paused)element.pause();
    }else if(!element.paused)element.pause();
  }
}

const timelineZoomLevels=[.25,.4,.5,.67,.8,1,1.25,1.5,2,2.5,3,4,5,6,8,10,12.5,16,20,25,32,40,50,64];
function updateTimelineZoomControls(){
  const slider=$('timeline-zoom-slider');
  slider.value=Math.log2(state.zoom);
  slider.setAttribute('aria-valuetext',Math.round(state.zoom*100)+'%');
  $('zoom-in').disabled=state.zoom>=timelineZoomLevels.at(-1);
  $('zoom-out').disabled=state.zoom<=timelineZoomLevels[0];
}
let timelineRenderCache=null;
function timelineOrigin(){if(timelineRenderCache)return timelineRenderCache.origin;const group=sceneGroups().find(g=>g.id===state.expandedGroup);return group?groupBounds(group).start:0;}
function timelineSpan(){if(timelineRenderCache)return timelineRenderCache.span;const group=sceneGroups().find(g=>g.id===state.expandedGroup);return group?Math.max(.1,groupBounds(group).end-groupBounds(group).start):(duration() || 60);}
function timelineLayout(){
  if(timelineRenderCache)return timelineRenderCache.layout;
  const scroller=document.querySelector('.timeline-scroll'),style=getComputedStyle(scroller);
  const label=Number.parseFloat(style.getPropertyValue('--timeline-label-width')) || 142;
  const rawGap=Number.parseFloat(style.getPropertyValue('--timeline-label-gap')),gap=Number.isFinite(rawGap)?rawGap:6;
  const padding=Number.parseFloat(style.paddingLeft)+Number.parseFloat(style.paddingRight);
  const gutter=typeof streamWorkspaceMode==='function'&&streamWorkspaceMode()&&!state.expandedGroup&&layers().some(layer=>layer.clips?.length===1&&layer.clips[0].kind==='audio'&&!layer.clips[0].stream_looped)?96:0,fit=Math.max(1,scroller.clientWidth-padding-label-gap-gutter);
  return {label,gap,gutter,fit};
}
function timelineWidth(){return timelineLayout().fit*state.zoom*.98;}
function timelineTicks(total,width){
  if(width<70)return [total];
  const intervals=[1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,14400,21600,43200];
  const step=intervals.find(value=>value/total*width>=70) || intervals.at(-1);
  const ticks=[0];
  for(let time=step;time<total;time+=step)if(time/total*width>=55 && (total-time)/total*width>=55)ticks.push(time);
  ticks.push(total);return ticks;
}
function renderTimelineRulerMarks(marks,total,width){
  const labels=timelineTicks(total,width),intervals=[1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,14400,21600,43200];
  const step=intervals.find(value=>value/total*width>=16) || intervals.at(-1);
  $('timeline-content').style.setProperty('--timeline-tick-step-px',(step/total*width)+'px');
  $('timeline-content').style.setProperty('--timeline-minute-step-px',(Math.max(60,step)/total*width)+'px');
  // the small and the minute ticks are the ruler's own background (timeline.css, by --timeline-tick-step-px and
  // --timeline-minute-step-px), so a pinch stretches them with the ruler; only the labelled ones are elements: at a
  // high zoom the ticks alone were 3000 elements made again for every redraw (25 November 2026)
  for(const time of labels){
    if(time>=total)continue;
    const tick=document.createElement('i');tick.className='ruler-tick labelled'+(time>0 && time%60===0?' minute':'');
    tick.style.left=time/total*100+'%';tick.setAttribute('aria-hidden','true');marks.append(tick);
  }
  for(const time of labels){
    const label=document.createElement('span');label.style.left=time/total*100+'%';label.textContent=clock(time);
    if(time===total)label.className='ruler-end';marks.append(label);
  }
}

document.addEventListener('keydown',event=>{
  if(event.code!=='Space' && event.key!==' ')return;
  const target=event.target;
  // a seek slider or a checkbox keeps the space for play and pause (user, 25 November 2026: after a click on the slider
  // «нажимаю на пробіл, і відео не відтворюється»); only fields that take text keep it for typing
  const typing=target.closest('textarea,select,[contenteditable="true"],[role="textbox"]')||
    (target.closest('input')&&!['range','checkbox','radio','button','submit','reset','color','file'].includes(target.closest('input').type));
  if(!state.project || !$('modal-backdrop').hidden || typing)return;
  event.preventDefault();if(event.repeat)return;
  $('play-pause').click();
});
// Timeline history uses physical keys so macOS shortcuts work in Cyrillic layouts too.
async function timelineHistoryShortcut(event){
  if(!(event.metaKey||event.ctrlKey)||event.altKey||event.isComposing||!state.project||state.view!=='editor')return;
  const key=event.code || event.key.toLowerCase(),undo=key==='KeyZ'||key==='z',redo=key==='KeyY'||key==='y';
  if(!undo&&!redo)return;
  if(!$('modal-backdrop').hidden||document.querySelector('dialog[open]')||event.target?.closest?.('input,textarea,select,[contenteditable="true"],[role="textbox"]'))return;
  event.preventDefault();if(event.repeat)return;
  const id=state.project.id,button=redo||event.shiftKey?'redo':'undo',deadline=Date.now()+10000;
  while(state.busy&&state.project?.id===id&&Date.now()<deadline)await new Promise(resolve=>setTimeout(resolve,25));
  if(state.project?.id===id&&!state.busy&&!$(button).disabled)$(button).click();
}
document.addEventListener('keydown',timelineHistoryShortcut);

document.addEventListener('click',event=>{const button=event.target.closest('button');if(button)button.blur();});
document.addEventListener('dragend',event=>{event.target.closest('button')?.blur();});

// The ruler width is set from the zoom, so the previous value is remembered instead of measured:
// measuring here would force a layout of everything the edit has just changed.
let timelineMarksWidth=null;
function renderTimeline() {
  const scroller=document.querySelector('.timeline-scroll'),oldWidth=document.querySelector('.time-ruler-marks')?timelineMarksWidth:null;
  const oldScroll=scroller.scrollLeft,oldTop=scroller.scrollTop,layout=timelineLayout(),canvasWidth=layout.fit*state.zoom,width=canvasWidth*.98;
  const previousCache=timelineRenderCache;
  timelineRenderCache={layout,span:timelineSpan(),origin:timelineOrigin()};
  try{
  $('timeline-content').style.setProperty('--timeline-media-width',canvasWidth+'px');
  $('timeline-content').style.width=(layout.label+layout.gap+canvasWidth+layout.gutter)+'px';
  const handle=$('playhead-handle');if(handle)$('timeline-playhead').append(handle);
  $('time-ruler').replaceChildren();$('timeline-tracks').replaceChildren();
  if(state.project)renderUniversalTimeline();
  const marks=document.querySelector('.time-ruler-marks');if(handle&&marks)marks.append(handle);
  timelineMarksWidth=marks?Number.parseFloat(marks.style.width)||null:null;
  if(state.project&&typeof refreshCapcutReady==='function'&&(capcutReadyFor!==state.project.id||!capcutReadyTimer))refreshCapcutReady();
  if(state.project)renderTimelineGaps();
  scroller.scrollLeft=state.zoom<=1?0:oldWidth?oldScroll/oldWidth*width:0;
  updateTimelineZoomControls();
  invalidatePlayheadGeometry();updateTimelinePlayhead();
  scroller.scrollTop=oldTop;
  }finally{timelineRenderCache=previousCache;}
}

const TIMELINE_VIEW_KEY='timelineView:';
let timelineViewRestoring=null,timelineViewSave=0;
function readTimelineView(id){
  try{
    const saved=JSON.parse(localStorage.getItem(TIMELINE_VIEW_KEY+id)||'null');
    if(!saved||!Number.isFinite(saved.zoom))return null;
    return {zoom:Math.max(timelineZoomLevels[0],Math.min(timelineZoomLevels.at(-1),saved.zoom)),
            left:Number.isFinite(saved.left)?Math.max(0,saved.left):0,playhead:Number.isFinite(saved.playhead)?Math.max(0,saved.playhead):0};
  }catch{return null;}
}
// the time at the left edge of the lanes in view
function timelineLeftTime(){
  const scroller=document.querySelector('.timeline-scroll'),marks=document.querySelector('.time-ruler-marks');if(!scroller||!marks)return 0;
  const rect=marks.getBoundingClientRect(),layout=timelineLayout(),panel=scroller.getBoundingClientRect();
  const left=panel.left+Number.parseFloat(getComputedStyle(scroller).paddingLeft)+layout.label+layout.gap;
  return Math.max(0,Math.min(timelineSpan(),(left-rect.left)/rect.width*timelineSpan()))+timelineOrigin();
}
function showTimelineFrom(time){
  const scroller=document.querySelector('.timeline-scroll'),marks=document.querySelector('.time-ruler-marks');if(!scroller||!marks||state.zoom<=1)return;
  const rect=marks.getBoundingClientRect(),layout=timelineLayout(),panel=scroller.getBoundingClientRect();
  const left=panel.left+Number.parseFloat(getComputedStyle(scroller).paddingLeft)+layout.label+layout.gap;
  scroller.scrollLeft+=rect.left+(time-timelineOrigin())/timelineSpan()*rect.width-left;
  invalidatePlayheadGeometry();updateTimelinePlayhead();
}
// saved a moment after the zoom, the scroll or the playhead change, per episode in this browser
function writeTimelineView(){
  if(!state.project||timelineViewRestoring||state.expandedGroup||!document.querySelector('.time-ruler-marks'))return;
  try{localStorage.setItem(TIMELINE_VIEW_KEY+state.project.id,JSON.stringify({zoom:+state.zoom.toFixed(4),left:+timelineLeftTime().toFixed(3),playhead:+state.playhead.toFixed(3),at:Date.now()}));}catch{}
}
function saveTimelineView(){
  if(!state.project||timelineViewRestoring||state.expandedGroup)return;
  clearTimeout(timelineViewSave);
  const id=state.project.id;
  timelineViewSave=setTimeout(()=>{if(state.project?.id===id)writeTimelineView();},400);
}
// a reload right after a pinch still keeps it
window.addEventListener('pagehide',()=>{clearTimeout(timelineViewSave);writeTimelineView();});

// During a pinch only the widths change: clips, frame blocks and ticks stand in percents of their lane, so the lanes and
// the ruler take the new width and the browser moves everything at once; the timeline is drawn again (ticks, labels,
// waveforms) once the fingers rest. Drawing all of it for every step of a pinch (1350 elements, up to 3000 at 64×) made
// the zoom stutter and hang (user, 25 November 2026: «я зближую, зменшую, і воно… глючить, підвисає»).
function stretchTimeline(){
  const layout=timelineLayout(),canvasWidth=layout.fit*state.zoom,width=canvasWidth*.98,content=$('timeline-content');
  const marks=document.querySelector('.time-ruler-marks'),old=marks?Number.parseFloat(marks.style.width):NaN;
  if(!marks||!Number.isFinite(old)||old<=0)return false;
  const ratio=width/old;
  content.style.setProperty('--timeline-media-width',canvasWidth+'px');
  content.style.width=(layout.label+layout.gap+canvasWidth+layout.gutter)+'px';
  for(const name of ['--timeline-tick-step-px','--timeline-minute-step-px']){const value=Number.parseFloat(content.style.getPropertyValue(name));if(Number.isFinite(value))content.style.setProperty(name,value*ratio+'px');}
  for(const lane of content.querySelectorAll('.track-lane,.time-ruler-marks'))if(lane.style.width)lane.style.width=width+'px';
  timelineMarksWidth=width;
  updateTimelineZoomControls();
  invalidatePlayheadGeometry();updateTimelinePlayhead();
  return true;
}
let zoomSettle=0;
function setTimelineZoom(zoom,pointerX,live=false){
  const scroller=document.querySelector('.timeline-scroll'),marks=document.querySelector('.time-ruler-marks');
  const rect=marks?.getBoundingClientRect(),layout=timelineLayout(),panel=scroller.getBoundingClientRect();
  const left=panel.left+Number.parseFloat(getComputedStyle(scroller).paddingLeft)+layout.label+layout.gap;
  const local=Math.max(0,Math.min(timelineSpan(),state.playhead-timelineOrigin())),playhead=rect?rect.left+local/timelineSpan()*rect.width:left;
  const pointer=Number.isFinite(pointerX),anchor=pointer?Math.max(left,Math.min(panel.right-10,pointerX)):(playhead>=left&&playhead<=panel.right-10?playhead:left+layout.fit/2),oldTop=scroller.scrollTop;
  const time=pointer&&rect?Math.max(0,Math.min(timelineSpan(),(anchor-rect.left)/rect.width*timelineSpan())):local;
  state.zoom=Math.max(timelineZoomLevels[0],Math.min(timelineZoomLevels.at(-1),zoom));
  clearTimeout(zoomSettle);
  if(live&&stretchTimeline()){
    if(state.zoom<=1)scroller.scrollLeft=0;
    zoomSettle=setTimeout(()=>{if(state.project){const keep=scroller.scrollLeft;renderTimeline();scroller.scrollLeft=state.zoom<=1?0:keep;scroller.scrollTop=oldTop;}},180);
  }else renderTimeline();
  if(state.zoom>1){const updated=document.querySelector('.time-ruler-marks')?.getBoundingClientRect();if(updated)scroller.scrollLeft+=updated.left+time/timelineSpan()*updated.width-anchor;}
  scroller.scrollTop=oldTop;
  saveTimelineView();
}
function timelinePinch(event){
  if(!(event.ctrlKey||event.metaKey||event.altKey)||!state.project)return;
  // a pinch sends a wheel event per screen refresh and more: they add up and the timeline is drawn once a frame
  // the zoom is kept unrounded through the gesture: rounded to a hundredth each frame, a slow pinch (a small change a
  // frame) came back to the same value and the timeline would not zoom (user, 25 November 2026: «не можу нормально
  // зближити і зменшити»)
  event.preventDefault();
  const delta=event.deltaMode===1?event.deltaY*16:event.deltaY;   // lines on a mouse wheel, pixels on a trackpad
  if(!wheelZoom.frame)wheelZoom.target=state.zoom;
  // a pinch zooms about two and a half times faster than before (user, 25 November 2026: «щоб чутливість була сильніша,
  // щоб швидше зближувалось»)
  wheelZoom.target=Math.max(timelineZoomLevels[0],Math.min(timelineZoomLevels.at(-1),wheelZoom.target*Math.exp(-delta*PINCH_SPEED)));
  wheelZoom.x=event.clientX;
  if(!wheelZoom.frame)wheelZoom.frame=requestAnimationFrame(()=>{
    wheelZoom.frame=0;
    if(state.project&&Math.abs(wheelZoom.target-state.zoom)>1e-4)setTimelineZoom(wheelZoom.target,wheelZoom.x,true);
  });
}
// A pinch never zooms the studio page itself, only the timeline (user, 25 November 2026: «зближається вся студія,
// коли я зближаю… має тільки таймлайн»): over the timeline panel it zooms the timeline, anywhere else on the page it does
// nothing, unless that place zooms by itself (the frame strip of the plan, which stops the event first).
document.addEventListener('wheel',event=>{
  if(!(event.ctrlKey||event.metaKey))return;
  if(event.defaultPrevented)return;
  if(event.target.closest?.('#editor-timeline')&&!$('editor-timeline').hidden){timelinePinch(event);return;}
  event.preventDefault();
},{passive:false});
// Safari's own pinch events zoom the page too
for(const name of ['gesturestart','gesturechange','gestureend'])document.addEventListener(name,event=>{if(!event.defaultPrevented)event.preventDefault();},{passive:false});
const wheelZoom={target:1,x:0,frame:0};
const PINCH_SPEED=.01;   // per pixel of the pinch's wheel delta; it was .004

new ResizeObserver(()=>{
  if(!state.project || $('editor-timeline').hidden)return;
  const width=document.querySelector('.time-ruler-marks')?.getBoundingClientRect().width;
  if(!width || Math.abs(width-timelineWidth())>.5)renderTimeline();
}).observe(document.querySelector('.timeline-scroll'));

// Reading element boxes after the preview has changed styles forces a full layout, so playback
// reuses the timeline geometry until the timeline is redrawn, scrolled or resized.
let playheadGeometry=null;
function invalidatePlayheadGeometry(){playheadGeometry=null;}
function updateTimelinePlayhead(){
  const marks=document.querySelector('.time-ruler-marks'),line=$('timeline-playhead');
  line.hidden=!state.project || !marks;
  if(!marks){playheadGeometry=null;return;}
  if(!playheadGeometry || playheadGeometry.marks!==marks){
    const container=$('timeline-content').getBoundingClientRect(),rect=marks.getBoundingClientRect(),scroller=document.querySelector('.timeline-scroll'),viewport=scroller.getBoundingClientRect();
    playheadGeometry={marks,left:rect.left-container.left,width:rect.width,visibleFrom:viewport.left+timelineLayout().label-.5-container.left,visibleTo:viewport.left+scroller.clientWidth+.5-container.left};
  }
  const geometry=playheadGeometry,span=timelineSpan(),local=Math.max(0,Math.min(span,state.playhead-timelineOrigin()));
  const x=geometry.left+local/span*geometry.width,visible=x>=geometry.visibleFrom&&x<=geometry.visibleTo,handle=$('playhead-handle');
  line.hidden=!visible;line.style.left=x+'px';
  if(!state.playing)saveTimelineView();
  if(!handle)return;   // a ruler drawn again without it: the next full timeline render puts it back
  handle.hidden=!visible;handle.style.left=(local/span*100)+'%';
  handle.setAttribute('aria-valuemax',span);handle.setAttribute('aria-valuenow',local.toFixed(2));handle.setAttribute('aria-valuetext',clock(local));
}
document.querySelector('.timeline-scroll').addEventListener('scroll',()=>{invalidatePlayheadGeometry();updateTimelinePlayhead();saveTimelineView();},{passive:true});
new ResizeObserver(invalidatePlayheadGeometry).observe(document.querySelector('.timeline-scroll'));

function scrubTimeline(event){
  const marks=document.querySelector('.time-ruler-marks');if(!marks)return;
  const rect=marks.getBoundingClientRect();state.playhead=timelineOrigin()+Math.max(0,Math.min(timelineSpan(),(event.clientX-rect.left)/rect.width*timelineSpan()));renderPreview();updateTimelinePlayhead();
}
$('timeline-content').addEventListener('pointerdown',event=>{if(event.button!==0 || !event.target.closest('#playhead-handle,.time-ruler-marks'))return;event.preventDefault();stopPlayback();state.scrubbing=true;scrubTimeline(event);});
// the preview is drawn once a frame while scrubbing, from the latest pointer position
let scrubFrame=0,scrubEvent=null;
document.addEventListener('pointermove',event=>{if(!state.scrubbing)return;scrubEvent=event;if(!scrubFrame)scrubFrame=requestAnimationFrame(()=>{scrubFrame=0;if(state.scrubbing&&scrubEvent)scrubTimeline(scrubEvent);});});
document.addEventListener('pointerup',()=>{state.scrubbing=false;});
$('playhead-handle').addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();stopPlayback();const first=timelineOrigin(),last=first+timelineSpan();state.playhead=event.key==='Home'?first:event.key==='End'?last:Math.max(first,Math.min(last,state.playhead+(event.key==='ArrowRight'?1:-1)*(event.shiftKey?1:.1)));renderPreview();updateTimelinePlayhead();});


function renderInspector() {
  if(isUniversal()){renderUniversalInspector();return;}
  const scene=selectedScene();const track=allTracks().find(item=>item.id===state.selectedTrack);const clip=scene || track?.clips?.find(item=>item.id===state.selected);
  $('inspector-empty').hidden=!!clip;$('inspector-fields').hidden=!clip;
  if(!clip)return;
  $('selected-name').textContent=(typeof brandText==='function'?brandText(clip.title):clip.title) || clip.text || clip.name || assetById(clip.asset_id)?.name || 'Фрагмент';
  $('selected-kind').textContent=scene?'Основний кадр':(track?.name || 'Доріжка');
  $('scene-start').value=seconds(clip.trim_start).toFixed(1);$('scene-duration').value=seconds(clip.duration).toFixed(1);
  $('scene-start').disabled=!scene;$('scene-duration').disabled=!scene;$('apply-trim').disabled=!scene;
  $('transition-type').disabled=!scene;$('transition-duration').disabled=!scene;$('apply-transition').disabled=!scene;
  $('transition-type').value=['cut','crossfade'].includes(scene?.transition?.type) ? scene.transition.type : 'cut';$('transition-duration').value=seconds(scene?.transition?.duration ?? .3).toFixed(1);$('transition-duration').disabled=!scene || $('transition-type').value==='cut';
  $('clip-volume').value=Math.round((clip.volume ?? 1)*100);$('clip-volume-value').textContent=$('clip-volume').value+'%';
  $('clip-volume').disabled=track?.type==='text';$('apply-volume').disabled=track?.type==='text';
  $('move-left').disabled=!scene;$('move-right').disabled=!scene;$('split-scene').disabled=!scene;
}

async function action(type,payload,message,options={}) {
  if(!state.project)throw new Error('Оберіть випуск.');
  if(exportIsActive())throw new Error('Іде експорт: зміни в ролику зараз недоступні. Перегляд і таймлайн працюють.');
  if(state.busy)throw new Error('Попередня дія ще виконується.');
  if(type==='add_clip' && state.expandedGroup)payload={...payload,group_id:state.expandedGroup};
  const projectId=state.project.id,navigation=state.navigation,current=()=>state.project?.id===projectId&&state.navigation===navigation;state.busy=true;$('save-state').textContent='● Зберігається…';$('save-state').classList.remove('unsaved');
  try {
    const result=await api(`/api/projects/${encodeURIComponent(state.project.id)}/actions`,'POST',{type,payload,expected_revision:state.project.revision});
    if(!result.project)throw new Error('Сервер не підтвердив збереження випуску.');
    // the author went to another episode or the list while this was saving: the answer must not bring the old one back
    if(!current())return result.project;
    state.project=result.project;
    if(options.preserveInspector){
      $('save-state').textContent='';$('undo').disabled=!state.project.can_undo;$('redo').disabled=!state.project.can_redo;
      renderTimeline();renderPreview();
    }else{buildAudioNodes();renderProject();}
    status(message || 'Зміну збережено.');
  } catch(error){if(current()){$('save-state').textContent='● Не збережено';$('save-state').classList.add('unsaved');status(error.message,true);}throw error;}
  finally{state.busy=false;}
}

function openChannelSettings(channel) {
  let original=channel.settings || {};const weights=original.weights || {};
  const allKeys=['generated_video','generated_photo','animation','razgon_2d','host','text'];
  const names={'stock_video':'Стокове відео','generated_video':'Створене відео','stock_photo':'Стокове фото','generated_photo':'Створені зображення','animation':'Кодова анімація','razgon_2d':'2D-анімація VideoKey Motion','host':'HeyGen відео','text':'Текстові тези'};
  const allColors=['#00c8f8','#ff77b7','#9bdf24','#ff4fd8','#ff8845','#56e3c2'];
  const shown=allKeys.map((key,index)=>index);
  const keys=shown.map(index=>allKeys[index]),colors=shown.map(index=>allColors[index]);
  let values=Object.fromEntries(keys.map(key=>[key,Number(weights[key] ?? 0)]));
  values.generated_video+=Number(weights.stock_video||0);
  values.generated_photo+=Number(weights.stock_photo||0);
  // a format the studio cannot make yet stays at 0% and grey; a share it had goes to the created pictures
  for(const key of UNAVAILABLE_FORMATS){values.generated_photo+=values[key]||0;values[key]=0;}
  values=capCodeAnimation(values,keys,new Set(Array.isArray(original.weights_auto)?original.weights_auto:[]));
  const autoFormats=new Set(Array.isArray(original.weights_auto)?original.weights_auto.filter(key=>keys.includes(key)&&!UNAVAILABLE_FORMATS.has(key)):[]);
  const projectDefaults=`<div class="settings-workflow"><label for="settings-plan-mode"><h4>План кадрів</h4></label><select id="settings-plan-mode"><option value="director" ${original.plan_mode!=='direct'?'selected':''}>З планом кадрів</option><option value="direct" ${original.plan_mode==='direct'?'selected':''}>Без плану</option></select><p id="settings-plan-mode-note"></p></div>`;
  const body=`${brandingSections(channel,projectDefaults)}<p id="settings-purpose" class="settings-purpose regular-only">Режисер ділить озвучку на кадри за цими частками форматів, а агент кадрів і студія беруть з цих налаштувань формат відео, акценти й початок ролика.</p>

    <section class="settings-section regular-only settings-visual-formats"><div class="visual-formats-heading"><h3>Візуальні формати</h3></div><p id="settings-weights-purpose">Яку частку ролику займає кожен формат. Режисер тримається близько до неї (у межах 5%). Зміна одного поля не змінює інші.</p><div id="settings-weights" class="weights-grid"></div><label class="generated-image-preferences">Створені зображення · побажання<textarea id="settings-generated-image-style" rows="3" maxlength="4000" placeholder="Наприклад: наукові ілюстрації, рентген, інфографіка; великі об’єкти та мінімум деталей">${esc(original.generated_image_style || '')}</textarea></label><div class="weights-summary"><strong id="settings-total">Разом 100%</strong><div id="settings-bar" class="weights-bar" aria-hidden="true"></div><div id="settings-legend" class="weights-legend" aria-label="Пропорції форматів"></div><p id="settings-feedback" role="status"></p></div><button id="normalize-weights" class="secondary" type="button">Привести до 100%</button></section>
    <section class="settings-section regular-only planned-only settings-opening"><h3>Початок ролика</h3><div class="settings-three-column">${openingSequence(original).map((value,index)=>`<label>Кадр ${index+1}<select id="settings-open-${index+1}" data-opening-frame="${index+1}"><option value="auto" ${value==='auto'?'selected':''}>Авто</option>${keys.map(key=>`<option value="${key}" ${value===key?'selected':''} ${UNAVAILABLE_FORMATS.has(key)?'disabled':''}>${names[key]}</option>`).join('')}</select></label>`).join('')}</div></section>
    <section class="settings-section regular-only planned-only settings-closing"><h3>Кінець ролика</h3><div class="settings-three-column">${closingSequence(original).map((value,index)=>`<label>${['Третій з кінця','Передостанній','Останній кадр'][index]}<select id="settings-close-${index+1}" data-closing-frame="${index+1}"><option value="auto" ${value==='auto'?'selected':''}>Авто</option>${keys.map(key=>`<option value="${key}" ${value===key?'selected':''} ${UNAVAILABLE_FORMATS.has(key)?'disabled':''}>${names[key]}</option>`).join('')}</select></label>`).join('')}</div></section>
    <section class="settings-section settings-output"><h3>Формат відео</h3><div class="settings-three-column"><label>Роздільність<select id="settings-video-size">${[['1280x720','HD · 1280×720'],['1920x1080','Full HD · 1920×1080'],['2560x1440','2K · 2560×1440'],['3840x2160','4K · 3840×2160']].map(([value,label])=>`<option value="${value}" ${value===(original.video_size||'1920x1080')?'selected':''}>${label}</option>`).join('')}</select></label><label>Кадрів за секунду<select id="settings-video-fps">${[24,25,30,50,60].map(value=>`<option value="${value}" ${value===Number(original.video_fps||25)?'selected':''}>${value}</option>`).join('')}</select></label><label>Якість (бітрейт)<select id="settings-video-quality">${[['high','Висока'],['max','Найвища']].map(([value,label])=>`<option value="${value}" ${value===(original.video_quality==='max'?'max':'high')?'selected':''}>${label}</option>`).join('')}</select></label></div><p id="settings-video-note">Для нових проєктів. Якість можна змінити під час експорту.</p></section>
    <section class="settings-section settings-script-wishes"><h3>Побажання сценаристу</h3><textarea id="settings-script-wishes" rows="6" maxlength="30000" placeholder="Подача, мова, звернення до глядача, початок і завершення сценарію">${esc(original.script_wishes || '')}</textarea></section>
    <section class="settings-section settings-thumbnail-wishes"><h3>Побажання до прев’ю</h3><textarea id="settings-thumbnail-wishes" rows="3" maxlength="4000" placeholder="Стиль, композиція, текст та інші побажання для прев’ю каналу">${esc(original.thumbnail_wishes || '')}</textarea></section><section class="settings-section regular-only settings-accents"><h3>Моушн-дизайн на кадрах</h3><label class="check"><input id="settings-accents" type="checkbox" ${original.accents?'checked':''}>Моушн-дизайн на фото</label><label class="check"><input id="settings-host-graphics" type="checkbox" ${original.host_graphics?'checked':''}>Моушн-дизайн над ведучим HeyGen</label></section>
    ${channelSoundMarkup()}<section class="settings-section" id="channel-voices"><h3>Голоси для перекладу</h3><p>Завантажуємо…</p></section>
    <section class="settings-section settings-agent-memory"><h3>Побажання до плану кадрів і монтажу</h3><p>Спільна пам’ять каналу. Її отримують режисер, коли складає план кадрів, агент, який створює кадри, і правки через кнопку Claude. Тому побажання до плану теж пишіть сюди: як ділити ролик на кадри, які формати де ставити, якої довжини кадри. Розділи із заголовком (# …) лише про сценарій, зачини чи тайтли сюди не передаються, їх пишіть у «Сценаристу». Агент кадрів не отримує розділи суто про складання плану, бо план на той час уже готовий.</p><textarea id="channel-agent-memory" aria-label="Побажання до плану кадрів і монтажу" rows="12" maxlength="30000" placeholder="# План кадрів&#10;Перший кадр повторює обкладинку.&#10;Ведучий ніколи не стоїть два кадри підряд.&#10;&#10;# Стиль кадрів&#10;Побутові фото зі звичайним освітленням, схожі на знімки зі смартфона.&#10;&#10;# Люди й персонажі&#10;Люди віком від 60 років, з природними віковими рисами.&#10;&#10;# Рух&#10;Кожне фото плавно рухається, напрямок за композицією.&#10;&#10;# Текст і підписи&#10;Текст на кадрі лише для ключової фрази, разом із голосом." disabled></textarea><p id="channel-agent-memory-feedback" role="status">Завантажуємо...</p></section>`;
  // The agent memory is saved by the main Save button too, only when it was loaded and then changed.
  let brandingValues=()=>({}),savedMemory=null;
  // No Save button: every change saves itself a moment after it is made (user, 26 November 2026: «кнопка зберегти…
  // не потрібно… все і так зберігатися має»). The settings are read at once (a closing dialog still saves its last
  // change), sent in the background, and a change made meanwhile is saved by the next round.
  let saving=null;const savedVoices={voice:null,translation:null};
  const saveChannelSettings=()=>{
    if(saving||!validWeights())return saving;
    const mark=settingsLayout.snapshot();
    const settings={...original,typography:{...(original.typography||{}),font_family:$('style-title-font').value,accent_font_family:$('style-title-font').value,second_font_family:$('style-second-font')?.value||'',extra_font_family:$('style-extra-font')?.value||'',unified:true},sound:channelSoundValues(),...(typeof channelTransitionValues==='function'&&channelTransitionValues()?{transitions:channelTransitionValues()}:{}),generated_image_style:$('settings-generated-image-style').value.trim(),thumbnail_wishes:$('settings-thumbnail-wishes').value.trim(),script_wishes:$('settings-script-wishes').value.trim(),auto_narration:$('settings-auto-narration').checked,auto_montage:$('settings-auto-montage').checked,auto_opening:$('settings-auto-opening').checked,auto_translation:!!$('settings-auto-translation')?.checked,auto_translation_voice:!!$('settings-auto-translation-voice')?.checked,auto_export:!!$('settings-auto-export')?.checked,auto_publish:!!$('settings-auto-publish')?.checked,auto_stream_upload:!!$('settings-auto-stream-upload')?.checked,publish_interval_days:Math.min(10,Math.max(1,Math.round(Number($('settings-publish-interval')?.value)||1))),director_model:$('settings-director-model').value,claude_effort:$('settings-claude-effort').value,plan_mode:document.querySelector('input[name="channel-kind"]:checked')?.value==='stream_24_7'?'direct':$('settings-plan-mode').value,stream_24_7:document.querySelector('input[name="channel-kind"]:checked')?.value==='stream_24_7',weights:Object.fromEntries(keys.filter(key=>values[key]>0).map(key=>[key,values[key]])),first_clip_seconds:0,first_clip_format:'auto',opening_sequence:[1,2,3].map(n=>$(`settings-open-${n}`).value),closing_sequence:[1,2,3].map(n=>$(`settings-close-${n}`).value),first_clip_count:1,accents:$('settings-accents').checked,host_graphics:$('settings-host-graphics').checked,video_size:$('settings-video-size').value,video_fps:Number($('settings-video-fps').value),video_quality:$('settings-video-quality').value,...brandingValues()};
      settings.heygen_avatar=settingsLayout.heygenAvatar();
      settings.weights_auto=keys.filter(key=>autoFormats.has(key));
      const form=$('channel-name'),memory=$('channel-agent-memory').value,voiceLab=document.querySelector('.channel-voice-lab'),voiceSettings=voiceLab?.voiceSettingsSnapshot?.();
      const translationVoices=$('channel-voices'),translationSettings=translationVoices?.voiceSettingsSnapshot?.();
    saving=(async()=>{
      const result=await api(`/api/channels/${encodeURIComponent(channel.id)}`,'PATCH',{settings});
      if(savedMemory!==null&&memory!==savedMemory){await api(`/api/channels/${encodeURIComponent(channel.id)}/agent-memory`,'POST',{memory});savedMemory=memory;}
      // the voices are posted only when they changed since the last round
      const voiceKey=JSON.stringify(voiceSettings??null),translationKey=JSON.stringify(translationSettings??null);
      if(voiceLab?.saveVoiceSettings&&voiceKey!==savedVoices.voice){await voiceLab.saveVoiceSettings(voiceSettings);savedVoices.voice=voiceKey;}
      if(translationVoices?.saveVoiceSettings&&translationKey!==savedVoices.translation){await translationVoices.saveVoiceSettings(translationSettings);savedVoices.translation=translationKey;}
      const before=original.plan_mode || 'director';original=settings;settingsLayout.saved(mark);
      const next=result.channel || {...channel,settings};state.channels=state.channels.map(item=>item.id===channel.id?next:item);if(state.channel?.id===channel.id)state.channel=next;renderChannels();
      if(state.project?.channel_id===channel.id){
        if(before!==settings.plan_mode)await selectProject(state.project.id,{view:state.view});
        else{renderProject();if(state.view==='langs')await loadLangs(state.project.id);}
      }
    })().finally(()=>{saving=null;});
    return saving;
  };
  modal('Налаштування каналу',body,[{label:'Видалити канал зі списку',icon:'trash',danger:true,run:()=>confirmDisableChannel(channel)}]);
  $('modal-backdrop').classList.add('settings-modal-open');
  const settingsLayout=organizeChannelSettings(channel);
  bindChannelTransfer(channel);
  bindChannelSound(original.sound);
  const showPlanMode=()=>{
    const mode=$('settings-plan-mode').value,direct=mode==='direct';
    $('modal-backdrop').dataset.planMode=direct?'direct':'director';
    $('settings-plan-mode-note').textContent='Монтаж без плану кадрів.';
    if(!direct)$('settings-plan-mode-note').textContent='Режисер планує кадри за озвучкою.';
    $('settings-purpose').textContent=direct?'Пропорції та оформлення каналу залишаються орієнтирами для монтажу. Кадри розставляються без обов’язкового плану.':'Режисер ділить озвучку на кадри за цими частками форматів, а агент кадрів і студія беруть з цих налаштувань формат відео, акценти й початок ролика.';
    $('settings-weights-purpose').textContent=direct?'Бажане співвідношення форматів для монтажу. Ви можете вільно розставляти фото й відео на таймлайні.':'Яку частку ролику займає кожен формат. Режисер тримається близько до неї (у межах 5%). Зміна одного поля не змінює інші.';
  };
  // an animated channel's film is made only from a frame plan: the director splits the voice, the frame agent draws
  // the frames as code; «Без плану» would leave an empty montage (user, 17 November 2026)
  const syncPlanToKind=()=>{
    const selected=document.querySelector('input[name="channel-kind"]:checked')?.value,animated=selected==='animated',stream=selected==='stream_24_7',select=$('settings-plan-mode');
    $('modal-backdrop').dataset.projectType=stream?'stream_24_7':animated?'animated':'regular';
    settingsLayout.setStreamMode(stream);
    const musicLibrary=document.querySelector('.channel-sound-music-library');   // a stream's sound tab is only the music library, always open
    if(musicLibrary){if(stream)musicLibrary.open=true;musicLibrary.querySelector('summary span').textContent=stream?'Бібліотека музики':'Музика';}
    const legacy=document.querySelector('.channel-kind-legacy');if(legacy)legacy.hidden=!animated;
    select.querySelector('option[value="direct"]').disabled=animated;
    if(animated&&select.value==='direct')select.value='director';
    if(stream)select.value='direct';
    showPlanMode();
    if(animated)$('settings-plan-mode-note').textContent='Анімаційний ролик студія робить тільки з планом кадрів: режисер ділить озвучку на кадри, а агент малює їх кодом.';
  };
  $('settings-plan-mode').addEventListener('change',syncPlanToKind);
  for(const radio of document.querySelectorAll('input[name="channel-kind"]'))radio.addEventListener('change',syncPlanToKind);
  syncPlanToKind();
  brandingValues=bindBranding(channel);
  if(typeof bindChannelVoiceLab==='function')bindChannelVoiceLab(channel);
  if(typeof bindChannelVoices==='function')bindChannelVoices(channel);
  const memoryField=$('channel-agent-memory'),memoryFeedback=$('channel-agent-memory-feedback');
  api(`/api/channels/${encodeURIComponent(channel.id)}/agent-memory`).then(data=>{if($('channel-agent-memory')!==memoryField)return;savedMemory=data.memory || '';memoryField.value=savedMemory;memoryField.disabled=false;memoryFeedback.textContent='';}).catch(error=>{if($('channel-agent-memory')===memoryField)memoryFeedback.textContent=error.message;});
  // 2K, 4K, 50 or 60 frames a second leave the Mac's fast GPU export (up to Full HD and 30 frames): say it before saving
  const videoNote=()=>{const big=$('settings-video-size').value!=='1920x1080'&&$('settings-video-size').value!=='1280x720',fast=Number($('settings-video-fps').value)<=30;
    $('settings-video-note').textContent='Для нових проєктів. Якість можна змінити під час експорту.';};
  for(const id of ['settings-video-size','settings-video-fps'])$(id).addEventListener('change',videoNote);videoNote();
  const box=$('settings-weights');
  keys.forEach((key,index)=>{
    const row=document.createElement('div');row.className='weight-row';
    const unavailable=UNAVAILABLE_FORMATS.has(key);if(unavailable){row.classList.add('weight-unavailable');row.title='Поки недоступно';}
    row.innerHTML=`<span class="weight-format-icon" style="color:${colors[index]}" aria-hidden="true">${channelFormatIcon(key)}</span><span class="weight-name">${names[key]}${key==='generated_photo'?'<small>Codex · будь-який стиль</small>':key==='animation'?`<small>Код · схеми, фігури · до ${CODE_ANIMATION_CAP}%</small>`:''}</span><div class="weight-controls"><span class="weight-input"><input type="number" min="0" max="${key==='animation'?CODE_ANIMATION_CAP:100}" step="1" value="${Number.isFinite(values[key])?values[key]:0}" data-weight="${key}" aria-label="${names[key]}, відсотків"><span aria-hidden="true">%</span></span><button type="button" class="weight-auto" data-weight-auto="${key}" aria-pressed="${autoFormats.has(key)}" aria-label="Авто, ${names[key]}">Авто</button></div>`;
    const input=row.querySelector('input'),auto=row.querySelector('button');
    if(unavailable){input.disabled=true;auto.disabled=true;box.append(row);return;}
    input.addEventListener('input',event=>{values[key]=event.target.value===''?NaN:Number(event.target.value);drawSummary();});
    auto.addEventListener('click',()=>{
      if(autoFormats.has(key))autoFormats.delete(key);else autoFormats.add(key);
      auto.setAttribute('aria-pressed',String(autoFormats.has(key)));
      drawSummary();
    });
    box.append(row);
  });
  $('normalize-weights').addEventListener('click',()=>{try{values=capCodeAnimation(normalizeWeights(values,keys),keys);box.querySelectorAll('input').forEach(input=>{input.value=values[input.dataset.weight];});drawSummary();}catch(error){$('settings-feedback').textContent=error.message;$('settings-feedback').classList.add('invalid');}});
  function validWeights(current=values){return keys.every(key=>Number.isInteger(current[key])&&current[key]>=0&&current[key]<=100)&&!(current.animation>CODE_ANIMATION_CAP)&&keys.reduce((total,key)=>total+current[key],0)===100;}
  function drawSummary(){
    const automatic=keys.filter(key=>autoFormats.has(key));
    const fixed=keys.filter(key=>!autoFormats.has(key));
    const fixedSum=fixed.reduce((sum,key)=>sum+values[key],0);
    if(automatic.length&&fixed.every(key=>Number.isInteger(values[key])&&values[key]>=0&&values[key]<=100)&&fixedSum<=100){
      // «Авто» formats share what is left equally; code animation never takes more than its cap, the rest goes to the others
      const remaining=100-fixedSum;let pool=automatic,rest=remaining;
      if(autoFormats.has('animation')&&Math.floor(remaining/automatic.length)+(automatic.indexOf('animation')<remaining%automatic.length?1:0)>CODE_ANIMATION_CAP){values.animation=CODE_ANIMATION_CAP;pool=automatic.filter(key=>key!=='animation');rest=remaining-CODE_ANIMATION_CAP;}
      if(pool.length){const each=Math.floor(rest/pool.length),extra=rest%pool.length;pool.forEach((key,index)=>{values[key]=each+(index<extra?1:0);});}
    }
    box.querySelectorAll('[data-weight]').forEach(input=>{
      const automatic=autoFormats.has(input.dataset.weight);input.readOnly=automatic;
      if(automatic)input.value=values[input.dataset.weight];
    });
    const finite=keys.every(key=>Number.isInteger(values[key])&&values[key]>=0&&values[key]<=100);
    const sum=finite?keys.reduce((total,key)=>total+values[key],0):NaN,valid=validWeights();
    $('settings-total').textContent=Number.isFinite(sum)?`Разом ${sum}% із 100%`:'Перевірте відсотки';
    $('settings-total').classList.toggle('invalid',!valid);$('settings-feedback').classList.toggle('invalid',!valid);
    // «Привести до 100%» is only offered while the shares do not add up to 100% (user, 1 November 2026)
    $('normalize-weights').hidden=valid || !finite || sum===0 || autoFormats.size>0;   // at 0% there is nothing to scale
    $('settings-feedback').textContent=!finite?'Укажіть ціле число від 0 до 100 для кожного формату.':values.animation>CODE_ANIMATION_CAP?`Кодова анімація займає не більше ${CODE_ANIMATION_CAP}% ролика.`:sum===100?'':sum===0?'Зараз усі частки 0%. Впишіть, скільки відсотків ролика займає кожен формат.':sum<100?`Не вистачає ${100-sum}%.`:`Забагато на ${sum-100}%.`;
    const bar=$('settings-bar'),legend=$('settings-legend');bar.replaceChildren();legend.replaceChildren();
    const scale=Math.max(100,keys.reduce((total,key)=>total+(Number.isFinite(values[key])&&values[key]>0?values[key]:0),0));
    keys.forEach((key,index)=>{
      const amount=Number.isFinite(values[key])&&values[key]>0?values[key]:0;if(!amount)return;
      const piece=document.createElement('span');piece.className='weight-segment';piece.style.width=(amount/scale*100)+'%';piece.style.background=colors[index];piece.title=`${index+1}. ${names[key]}: ${amount}%`;
      if(amount/scale>=.055)piece.textContent=`${index+1}`;
      bar.append(piece);
      const item=document.createElement('div');item.className='weight-legend-item';item.innerHTML=`<span class="weight-dot" style="background:${colors[index]}" aria-hidden="true">${index+1}</span><span>${names[key]}</span><strong>${amount}%</strong>`;legend.append(item);
    });
    bar.classList.toggle('invalid',!valid);settingsLayout.setValidity(valid);
  }
  drawSummary();settingsLayout.ready(saveChannelSettings);
}
// Code animation takes at most a tenth of a film on every channel (user, 2 December 2026: «більше 10 ніколи в ніяких
// проєктах»); store.cap_code_animation is the same rule on the server. The freed share goes to the other «Авто» formats
// equally, else to the picture formats by their shares.
const CODE_ANIMATION_CAP=10;
// Video made for a line is not possible yet (user, 3 December 2026: «немає ніякої можливості поки робити відео… завжди 0
// і сірим»): its share stays 0% and its row is greyed out; store.UNAVAILABLE_FORMATS holds it at 0 on the server.
const UNAVAILABLE_FORMATS=new Set(['generated_video']);
function capCodeAnimation(values,keys,auto=new Set()){
  if(!(values.animation>CODE_ANIMATION_CAP))return values;
  const freed=values.animation-CODE_ANIMATION_CAP,next={...values,animation:CODE_ANIMATION_CAP};
  const others=keys.filter(key=>auto.has(key)&&key!=='animation');
  if(others.length){const rest=others.reduce((sum,key)=>sum+(next[key]||0),0)+freed,each=Math.floor(rest/others.length),extra=rest%others.length;others.forEach((key,index)=>{next[key]=each+(index<extra?1:0);});return next;}
  let takers=['generated_photo','razgon_2d','generated_video'].filter(key=>keys.includes(key)&&next[key]>0);if(!takers.length)takers=['generated_photo'];
  const total=takers.reduce((sum,key)=>sum+(next[key]||0),0),exact=takers.map(key=>total?freed*next[key]/total:freed/takers.length),parts=exact.map(Math.floor);
  const left=Math.round(freed-parts.reduce((sum,value)=>sum+value,0));
  exact.map((value,index)=>[value-parts[index],index]).sort((a,b)=>b[0]-a[0]||a[1]-b[1]).slice(0,left).forEach(([,index])=>parts[index]++);
  takers.forEach((key,index)=>{next[key]=(next[key]||0)+parts[index];});return next;
}
function normalizeWeights(values,keys){if(keys.some(key=>!Number.isInteger(values[key])||values[key]<0||values[key]>100))throw new Error('Укажіть цілі числа від 0 до 100.');const total=keys.reduce((sum,key)=>sum+values[key],0);if(total===0)throw new Error('Сума 0%. Спочатку задайте хоча б одну частку.');const exact=keys.map(key=>values[key]/total*100),floors=exact.map(Math.floor),remain=100-floors.reduce((sum,value)=>sum+value,0);exact.map((value,index)=>[value-floors[index],index]).sort((a,b)=>b[0]-a[0]||a[1]-b[1]).slice(0,remain).forEach(([,index])=>floors[index]++);return Object.fromEntries(keys.map((key,index)=>[key,floors[index]]));}

// The studio's settings save themselves (user, 5 December 2026: «прибери кнопку зберегти… я перемкнув перемикач… все
// автоматично має примінятися»): a switch or a picked folder is saved at once, a typed field when the author leaves it
// (its 'change'), and anything still waiting when the window closes. Each save sends only what differs from what is
// saved; a failure is said in the window's footer and tried again with the next change.
var studioAutosave={timer:0,running:null,again:false,note:null};
function studioSaveNote(text,warn=false){const note=studioAutosave.note;if(!note?.isConnected)return;note.textContent=text;note.classList.toggle('warning',warn);note.hidden=!text;const box=note.parentElement;if(box)box.hidden=!text;}
async function saveStudioSettingsNow(){
  clearTimeout(studioAutosave.timer);studioAutosave.timer=0;
  if(studioAutosave.running){studioAutosave.again=true;return studioAutosave.running;}
  if(!$('studio-folder')?.isConnected)return;
  studioAutosave.running=(async()=>{
    studioSaveNote('Зберігаємо…');
    try{
      if(await saveStudioFolder())await loadChannels();
      await saveStudioWordBlacklist();await saveStudioRunway();
      if(typeof saveTypedServiceKeys==='function')await saveTypedServiceKeys();
      studioSaveNote('');
    }catch(error){studioSaveNote(error.message||'Не збережено',true);}
    finally{studioAutosave.running=null;}
    if(studioAutosave.again){studioAutosave.again=false;await saveStudioSettingsNow();}
  })();
  return studioAutosave.running;
}
function scheduleStudioSave(delay=300){clearTimeout(studioAutosave.timer);studioAutosave.timer=setTimeout(saveStudioSettingsNow,delay);}
function refreshStudioSave(){scheduleStudioSave(0);}   // the folder picker calls it after a choice
function watchStudioSettings(){
  const body=$('modal-body');
  // a switch or a choice applies at once; a typed field on leaving it
  body.addEventListener('change',event=>{if(event.target.closest?.('input,textarea,select'))scheduleStudioSave();});
  const note=document.createElement('p');note.className='studio-save-note';note.setAttribute('role','status');note.hidden=true;
  const box=$('modal-actions');box.replaceChildren(note);box.hidden=true;studioAutosave.note=note;
}

async function openStudioSettings(){
  try{
    modal('Загальні налаштування студії',`${studioFolderMarkup()}${studioWordBlacklistMarkup()}${studioRunwayMarkup()}${studioAvatarUniqueMarkup()}${studioSpaceMarkup()}${serviceKeyMarkup()}${claudeLoginMarkup()}${studioUpdateMarkup()}<section class="settings-section" id="extension-section"><h3>VideoKey Extension</h3><p id="extension-state" class="extension-state">Шукаю розширення в Chrome…</p><button id="extension-update" class="secondary" type="button" hidden>Оновити розширення</button></section>`);
    $('modal-backdrop').classList.add('settings-modal-open');
    watchStudioSettings();
    fillExtension();
    fillClaudeLogin();
    fillStudioUpdate();
    fillStudioSpace();
    fillStudioFolder();
    fillStudioWordBlacklist();fillStudioRunway();bindStudioAvatarUnique();
    await initServiceKeys();
  }catch(error){status(error.message,true);}
}

// «Оновлення студії» in the settings: the version, a manual check against GitHub and the update itself (user,
// 18 November 2026: «в настройки… щоб вручну оновити самому»; on another Mac the top button never appeared and nothing
// said why). The check asks GitHub now; «Оновити зараз» is the top button's own action (updates.js).
function studioUpdateMarkup(){
  return (typeof accountMarkup==='function'?accountMarkup():'')+`<section class="settings-section" id="studio-update-section"><h3>Оновлення студії</h3><p id="studio-update-state" class="extension-state">Перевіряю…</p><div class="claude-login-buttons"><button id="studio-update-check" class="secondary" type="button">Перевірити оновлення</button><button id="studio-update-now" class="primary" type="button" hidden>Оновити зараз</button><button id="studio-restart-now" class="secondary" type="button">Перезапустити студію</button></div><p id="studio-restart-state" class="extension-state" role="status" hidden></p></section>`;
}
function studioUpdateText(data){
  const when=v=>v?.date?new Date(v.date).toLocaleString('uk-UA',{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'}):'';
  const mine=data.version?.local?` Ваша версія ${data.version.local.commit} від ${when(data.version.local)}.`:'';
  const theirs=data.version?.remote?` На GitHub ${data.version.remote.commit} від ${when(data.version.remote)}.`:'';
  if(data.queued)return `Оновлення чекає: ${data.queued}. Студія оновиться, щойно робота закінчиться.`;
  return {current:'Студія оновлена до останньої версії.'+mine,
    available:'Є нова версія.'+mine+theirs,
    update_failed:'Минуле оновлення не вдалося, студія лишилась на попередній версії.'+(data.error?` Причина: ${data.error}`:'')+mine,
    offline:'Не вдалося зв’язатися з GitHub. Перевірте інтернет і вхід у GitHub на цьому Mac.'+(data.error?` Git відповів: ${data.error}`:'')+mine,
    not_configured:'Ця студія встановлена без git, тому сама оновитися не може. Завантажте її заново з GitHub через git clone.',
    unsafe_update:'Нова версія зачепила б особисті дані чи ключі, тому студія її не ставить.'+mine}[data.status]||`Стан оновлення: ${data.status}.`+mine;
}
async function fillStudioUpdate(){
  if(typeof fillAccountSection==='function')fillAccountSection();
  const box=$('studio-update-state');if(!box)return;
  const check=$('studio-update-check'),now=$('studio-update-now');
  const paint=data=>{if(!box.isConnected)return;box.textContent=studioUpdateText(data);
    box.classList.toggle('warning',['offline','not_configured','update_failed','unsafe_update'].includes(data.status));
    now.hidden=!['available','update_failed'].includes(data.status)||!!data.queued;};
  check.onclick=async()=>{check.disabled=true;box.textContent='Питаю GitHub…';try{paint(await api('/api/update/check','POST',{}));}catch(error){box.textContent=error.message;}finally{check.disabled=false;}};
  now.onclick=async()=>{now.disabled=true;box.textContent='Запускаю оновлення…';try{await applyStudioUpdate();box.textContent=updateQueued?'Оновлення чекає, поки закінчиться робота над випусками. Студія оновиться сама.':'Студія оновлюється. Сторінка перезавантажиться сама.';now.hidden=true;}finally{now.disabled=false;}};
  const restart=$('studio-restart-now'),restartState=$('studio-restart-state');
  restart.onclick=async()=>{
    restart.disabled=true;restartState.hidden=false;restartState.textContent='Перевіряю, чи можна перезапустити студію…';
    try{
      const {boot}=await api('/api/studio/restart','POST',{});
      restartState.textContent='Студія перезапускається…';
      const deadline=Date.now()+45000;
      while(Date.now()<deadline){
        await new Promise(resolve=>setTimeout(resolve,800));
        const data=await fetch('/api/studio/restart',{cache:'no-store',signal:AbortSignal.timeout(2500)})
          .then(response=>response.ok?response.json():null).catch(()=>null);
        if(!data)continue;
        if(data.boot!==boot){location.reload();return;}
        if(!data.restarting&&data.error)throw new Error(data.error);
      }
      throw new Error('Студія не підтвердила перезапуск. Перевірте, чи вона відкривається.');
    }catch(error){
      restartState.textContent=error.httpStatus===404
        ?'Поточна версія сервера ще не підтримує цю кнопку. Перший перезапуск зробіть через studio_restart.py.'
        :error.message;
      restart.disabled=false;
    }
  };
  check.onclick();
}

// Claude Code's sign-in on this Mac (backend/claude_login.py; user, 17 November 2026: «в студії в налаштуваннях… шоб
// залогінитись»): its state, «Увійти» that opens the sign-in page, and a field for the code the page may show.
function claudeLoginMarkup(){
  return `<section class="settings-section" id="claude-login-section"><h3>Claude Code</h3><p id="claude-login-state" class="extension-state">Перевіряю вхід…</p><button id="claude-login-start" class="secondary" type="button" hidden>Увійти</button><div id="claude-login-wait" class="claude-login-wait" hidden><p class="muted">Увійдіть у браузері, на сторінці, що відкрилася. <a id="claude-login-link" href="#" target="_blank" rel="noopener noreferrer" hidden>Відкрити сторінку входу</a></p><label class="claude-login-code">Якщо сторінка показала код, вставте його тут<input id="claude-login-code" type="text" autocomplete="off" spellcheck="false"></label><div class="claude-login-buttons"><button id="claude-login-send" class="secondary" type="button">Надіслати код</button><button id="claude-login-cancel" class="outline" type="button">Скасувати</button></div></div></section>`;
}
let claudeLoginTimer=null;
function claudeLoginPaint(data){
  const box=$('claude-login-state'),start=$('claude-login-start'),wait=$('claude-login-wait'),link=$('claude-login-link');if(!box)return false;
  const login=data.login,waiting=login?.state==='waiting';
  const until=data.expires_at?new Date(data.expires_at).toLocaleDateString('uk-UA',{day:'numeric',month:'long',year:'numeric'}):'';
  box.textContent=data.logged_in?`Студія увійшла в Claude${data.email?` як ${data.email}`:''}.${until?` Вхід дійсний до ${until}.`:''}`
    :data.error?data.error:'Claude Code не ввійшов. Без входу не працюють режисер, створення кадрів, зачини, сценарії й промпти прев’ю.';
  box.classList.toggle('warning',!data.logged_in);
  if(login?.state==='failed'&&login.error)box.textContent+=` Останній вхід не вдався: ${login.error}`;
  start.hidden=waiting;start.textContent=data.logged_in?'Увійти знову':'Увійти';start.classList.toggle('primary',!data.logged_in);start.classList.toggle('secondary',!!data.logged_in);
  wait.hidden=!waiting;
  if(link){link.hidden=!login?.url;if(login?.url)link.href=login.url;}
  return waiting;
}
async function fillClaudeLogin(){
  clearTimeout(claudeLoginTimer);
  const box=$('claude-login-state');if(!box)return;
  const start=$('claude-login-start'),send=$('claude-login-send'),cancel=$('claude-login-cancel'),code=$('claude-login-code');
  const poll=async()=>{
    if(!box.isConnected)return;
    try{const data=await api('/api/claude-login');if(!box.isConnected)return;if(claudeLoginPaint(data))claudeLoginTimer=setTimeout(poll,2000);}
    catch(error){if(box.isConnected)box.textContent=error.message;}
  };
  start.onclick=async()=>{start.disabled=true;try{const data=await api('/api/claude-login/start','POST',{});if(claudeLoginPaint(data)){clearTimeout(claudeLoginTimer);claudeLoginTimer=setTimeout(poll,2000);}}catch(error){status(error.message,true);}finally{start.disabled=false;}};
  send.onclick=async()=>{send.disabled=true;try{claudeLoginPaint(await api('/api/claude-login/code','POST',{code:code.value}));code.value='';clearTimeout(claudeLoginTimer);claudeLoginTimer=setTimeout(poll,1500);}catch(error){status(error.message,true);}finally{send.disabled=false;}};
  cancel.onclick=async()=>{try{await api('/api/claude-login/cancel','POST',{});}catch{}poll();};
  await poll();
}

// VideoKey Extension in the browser (Multi Bot until 5 December 2026): where it is, whether GitHub has a newer version,
// and one button that takes it (backend/extension.py). Chrome reloads an unpacked extension only by hand.
function extensionText(data){
  if(!data.found)return 'VideoKey Extension ще не встановлено в Chrome. Кнопка нижче завантажить його й покаже, що натиснути.';
  const where=`Версія ${esc(data.version || '?')} · <code>${esc(data.path.replace(/^\/Users\/[^/]+/,'~'))}</code>`;
  if(data.error)return `${where}<br>${esc(data.error)}`;
  if(data.git===false)return `${where}<br>Ця папка не зв’язана з GitHub, тому оновлень звідси не буде.`;
  if(data.dirty?.length)return `${where}<br>У папці є незбережені зміни (${esc(data.dirty.join(', '))}): студія їх не затиратиме, тож оновлення звідси чекає, поки їх збережуть у Git.`;
  if(data.behind)return `${where}<br>На GitHub є новіша версія.`;
  return `${where}<br>У вас найактуальніша версія.`;
}
async function fillExtension(){
  const box=$('extension-state'),button=$('extension-update');if(!box)return;
  try{
    const data=await api('/api/extension');if(!box.isConnected)return;
    box.innerHTML=extensionText(data);
    button.dataset.version=data.version||'';
    // the button always stands under the version: a click checks GitHub and takes a newer version (user, 5 December
    // 2026: «оновити розширення… буде кнопка… і версія… у вас сама актуальна версія… і папка»)
    button.hidden=data.found && data.git===false;
    button.disabled=false;
    // not in Chrome yet: the same button installs it (user, 5 December 2026: «якщо не встановлене розширення то буде
    // кнопка встановити… в настройках»)
    button.textContent=data.found?'Оновити розширення':'Встановити розширення';
  }catch(error){box.textContent=error.message;}
}
async function updateExtension(){
  const button=$('extension-update');button.disabled=true;button.textContent='Оновлюю…';
  try{
    const data=await api('/api/extension/update','POST',{});
    const before=button.dataset.version, got=data.version;
    $('extension-state').innerHTML=extensionText(data)+(before && got && before!==got?'<br><b>Оновлено.</b> Відкрийте chrome://extensions і натисніть у VideoKey Extension стрілку-кружечок, щоб Chrome підхопив нову версію.':'');
    button.disabled=false;button.textContent='Оновити розширення';
  }catch(error){button.disabled=false;button.textContent='Оновити розширення';$('extension-state').innerHTML+=`<br><span class="extension-error">${esc(error.message)}</span>`;}
}
const EXTENSION_STEPS='<br>Chrome додає розширення лише вашою рукою: на сторінці chrome://extensions, що відкрилась, увімкніть «Режим розробника» праворуч угорі, натисніть «Завантажити розпаковане» і виберіть папку <b>VideoKey Extension</b> (її вже показано у Finder). Потім відкрийте налаштування студії ще раз.';
async function installExtension(){
  const button=$('extension-update');button.disabled=true;button.textContent='Завантажую…';
  try{
    const data=await api('/api/extension/install','POST',{});
    if(data.found){$('extension-state').innerHTML=extensionText(data);button.textContent='Оновити розширення';}
    else{$('extension-state').innerHTML=`Розширення завантажено в ${esc(data.path)}.`+EXTENSION_STEPS;button.textContent='Встановити розширення';}
  }catch(error){button.textContent='Встановити розширення';$('extension-state').innerHTML+=`<br><span class="extension-error">${esc(error.message)}</span>`;}
  finally{button.disabled=false;}
}
document.addEventListener('click',event=>{const button=event.target.closest('#extension-update');if(!button)return;button.textContent==='Встановити розширення'?installExtension():updateExtension();});

function confirmDisableChannel(channel){modal(`Видалити канал «${channel.name}» зі списку?`,'<p>Канал зникне зі списку студії. Його папка та файли залишаться на комп’ютері.</p>',[{label:'Видалити канал зі списку',icon:'trash',danger:true,run:async()=>{try{await api(`/api/channels/${encodeURIComponent(channel.id)}`,'DELETE');closeModal();await loadChannels();status('Канал видалено зі списку.');}catch(error){status(error.message,true);}}}]);}

function exportIsActive(){return !!state.job && state.job.project_id===state.project?.id && ['queued','running','cancelling'].includes((state.job.status||'').toLowerCase());}
function exportTimeRemaining(seconds){
  if(!Number.isFinite(seconds) || seconds<0)return '';
  if(seconds<60)return 'Орієнтовно залишилося менше хвилини';
  const minutes=Math.ceil(seconds/60),hours=Math.floor(minutes/60),rest=minutes%60;
  return `Орієнтовно залишилося: ${hours?`${hours} год${rest?` ${rest} хв`:''}`:`${minutes} хв`}`;
}
function updateExportLock(){
  const locked=exportIsActive();
  // during an export the film can be watched, played, scrubbed and its text selected; only changes are held back
  // (the author, 2 December 2026: «не все блокувалось намертво… назву виділити, скопіювати»)
  for(const id of ['editor-workspace','timeline-content','project-plan','project-title'])$(id).inert=false;
  for(const control of $('editor-timeline').querySelector('.timeline-toolbar').children)control.inert=false;
  document.body.classList.toggle('export-locked',locked);
  $('undo').disabled=locked || !state.project?.can_undo;$('redo').disabled=locked || !state.project?.can_redo;
  if(locked)progressTo(state.job.id,state.job.progress);
  const exportMarkup=locked?`${exportSpinner}<span>${state.job.status==='queued'?exportQueueLabel(state.job):`Експорт триває · <span data-smooth-text="${esc(state.job.id)}"></span>`}</span>`:exportButtonLabel;
  if($('export-open')._markup!==exportMarkup){$('export-open').innerHTML=exportMarkup;$('export-open')._markup=exportMarkup;}
  paintSmoothProgress($('export-open'));
  $('export-open').classList.toggle('export-busy',locked);$('export-open').setAttribute('aria-busy',String(locked));
  {let stop=document.getElementById('export-stop');const live=locked&&state.job&&state.job.status!=='cancelling';
   if(!live)stop?.remove();
   else if(!stop||stop.dataset.job!==state.job.id){stop?.remove();stop=exportStopControl(state.job.id,async updated=>{if(updated)state.job=updated;updateExportLock();await pollJob();});stop.id='export-stop';stop.dataset.job=state.job.id;$('export-open').before(stop);}
   if(stop)stop.hidden=$('export-open').hidden;}
  if(state.job){if(['queued','running','cancelling'].includes(state.job.status))state.projectExports.set(state.job.project_id,state.job);else state.projectExports.delete(state.job.project_id);updateOverviewExports();}
  // no «Випуск заблоковано під час експорту» line (user, 26 November 2026: «удали цю взагалі рядок»): the export
  // button already says the export runs
  if(state.project)$('save-state').textContent='';
  updateFailedExport(locked);
  if(typeof updateProjectNextAction==='function')updateProjectNextAction();
}
// An export that stopped stays in sight beside the export button with «Продовжити» until a newer one starts (user,
// 26 November 2026: «а чому цього не бачу що зупинився експ… і кнопки нема продов»): it failed at 54% while its window
// was closed, and a passing banner was all the editor said. A new run takes the chunks and transitions already drawn.
let failedExportFor=null,failedExportJob=null;
async function refreshFailedExport(){
  const id=state.project?.id;if(!id)return;
  try{
    const data=await api(`/api/projects/${encodeURIComponent(id)}/exports`);
    if(state.project?.id!==id)return;
    const latest=(data.jobs||[])[0];
    failedExportFor=id;failedExportJob=!data.active&&latest&&['failed','error'].includes(String(latest.status))?latest:null;
    updateFailedExport(exportIsActive());
  }catch{}
}
function updateFailedExport(locked){
  const id=state.project?.id;let chip=document.getElementById('export-failed');
  if(id&&failedExportFor!==id){failedExportFor=id;failedExportJob=null;refreshFailedExport();}
  const job=!locked&&failedExportFor===id?failedExportJob:null;
  if(!job){chip?.remove();return;}
  if(!chip||chip.dataset.job!==job.id){
    chip?.remove();chip=document.createElement('button');chip.type='button';chip.id='export-failed';chip.className='export-failed';chip.dataset.job=job.id;
    chip.innerHTML=`<span aria-hidden="true">⚠</span><span>Експорт зупинився на ${Math.round(Number(job.progress)||0)}% · Продовжити</span>`;
    chip.title=String(job.error||'Експорт не завершився');
    chip.addEventListener('click',async()=>{
      chip.disabled=true;
      try{const result=await api(`/api/projects/${encodeURIComponent(id)}/export`,'POST',{confirm_export:true,channel_quality:true});
        failedExportJob=null;if(result.job&&state.project?.id===id){state.job=result.job;updateExportLock();scheduleJobPoll(0);}}
      catch(error){chip.disabled=false;status(error.message,true);}
    });
  }
  // beside the export button the author sees: the project's next step («Експорт MP4») when it shows, else the top one
  const anchor=$('project-next-step')&&!$('project-next-step').hidden?$('project-next-step'):$('export-open');
  if(chip.nextElementSibling!==anchor)anchor.before(chip);
  chip.hidden=false;
}
function exportActions(){
  const actions=[];
  if(state.job?.status!=='cancelling')actions.push({label:'Скасувати експорт',danger:true,run:async()=>{
    const button=[...$('modal-actions').querySelectorAll('button')].find(b=>b.textContent==='Скасувати експорт');
    if(button){button.disabled=true;button.textContent='Зупиняємо...';}
    try{const result=await api(`/api/jobs/${encodeURIComponent(state.job.id)}/cancel`,'POST',{});state.job=result.job;updateExportLock();await pollJob();}
    catch(error){if(button){button.disabled=false;button.textContent='Скасувати експорт';}status(error.message,true);}
  }});
  return actions;
}
// The film's quality in the export window, with what the file will weigh for this episode: 2 Mbit/s by default
// (user, 1 November 2026: «2 мегабіта мені в принципі подобалась якість», the others on choice). An all-Razgon film
// keeps the bridge's own encoding, so it shows no choice.
// The three bitrates grow with the episode's size and frame rate (the server's video_bitrates); the window starts from the
// channel's «Якість (бітрейт)» in its settings, «Висока» unless the channel chose «Найвища».
const exportQualityNames=[['standard','Стандартна','менший файл'],['high','Висока','чистіше на русі, для YouTube'],['max','Найвища','найбільший файл']];
// «Стандартна» (2 Mbit/s at Full HD) is not offered any more (user, 26 November 2026: «2 біт убери з рендера»)
function exportQualities(){const rates=state.project?.video_bitrates || [2000000,8000000,12000000];return exportQualityNames.map(([key,name,note],index)=>[rates[index],name,note,key]).filter(([,,,key])=>key!=='standard');}
const sizeNames={'1280x720':'HD','1920x1080':'Full HD','2560x1440':'2K','3840x2160':'4K'};
function exportSize(bitrate,duration=state.project?.duration){
  const bytes=(bitrate+192000)*Number(duration || 0)/8;
  return bytes>=1e9?`≈ ${(bytes/1e9).toFixed(1).replace('.',',')} ГБ`:`≈ ${Math.max(1,Math.round(bytes/1e6))} МБ`;
}
function exportQualityHtml(){
  const clips=filmClips(state.project);
  if(directorAnimated()&&clips.length&&clips.every(clip=>/^Razgon · кадр/.test(clip.title || '')))return '';
  const chosen=state.channel?.settings?.video_quality==='max'?'max':'high',size=`${state.project.width}x${state.project.height}`;
  const format=`${sizeNames[size] || ''} ${state.project.width}×${state.project.height} · ${state.project.fps} кадрів/с`.trim();
  return `<fieldset class="export-quality"><legend>Якість відео <small>${format}</small></legend>${exportQualities().map(([value,name,note,key])=>`<label class="export-quality-option"><input type="radio" name="export-quality" value="${value}" ${key===chosen?'checked':''}><span><b>${name} · ${String(value/1e6).replace('.',',')} Мбіт/с</b><small>${note}</small></span><em>${exportSize(value)}</em></label>`).join('')}</fieldset>`;
}

async function openExport() {
  if(!state.project)return;
  const projectId=state.project.id,navigation=state.navigation,generation=state.modalGeneration;
  const current=()=>state.project?.id===projectId&&state.navigation===navigation&&state.modalGeneration===generation;
  try{const result=await api(`/api/projects/${encodeURIComponent(projectId)}/export/active`);if(!current())return;if(result.job)state.job=result.job;updateExportLock();}catch(error){if(current())status(error.message,true);return;}
  if(!state.project.production?.export_ready){
    modal('Експорт',`<p>${esc(state.project.production?.reason || 'Спочатку додайте таймінги готової озвучки.')}</p>`,[]);
    return;
  }
  if(exportIsActive()){
    modal('Експорт','<div id="render-state" aria-live="polite"></div>',exportActions());
    pollJob();return;
  }
  const gaps=visualGaps(),shownGaps=gaps.slice(0,6);
  const gapWarning=gaps.length?`<div class="export-gaps" role="note"><p><strong>Без кадру: ${gaps.length} ${gaps.length===1?'місце':gaps.length<5?'місця':'місць'}.</strong> У готовому відео там буде порожній екран.</p><div class="export-gap-list">${shownGaps.map((gap,index)=>`<button type="button" data-gap="${index}">${clock(gap.start)}–${clock(gap.end)}</button>`).join('')}${gaps.length>shownGaps.length?`<span>і ще ${gaps.length-shownGaps.length}</span>`:''}</div></div>`:'';
  const streamMode=state.channel?.settings?.stream_24_7===true;
  let youtubeHours=7;   // the long YouTube copy: 7 hours by default, ± an hour up to YouTube's limit (user, 3 December 2026)
  setTimeout(()=>{for(const button of document.querySelectorAll('.export-hours button'))button.onclick=event=>{event.preventDefault();event.stopPropagation();youtubeHours=Math.min(12,Math.max(1,youtubeHours+Number(button.dataset.hours)));$('export-hours-value').textContent=youtubeHoursLabel(youtubeHours);$('export-youtube-size').textContent=exportSize(4000000,youtubeSeconds(youtubeHours));$('export-youtube-long').checked=true;};},0);
  const options=streamMode
    ? `<fieldset class="export-quality"><legend>Виберіть формати експорту</legend><label class="export-quality-option"><input type="checkbox" id="export-stream-optimized" checked><span><b>Stream Studio</b><small>${clock(state.project.duration)} · Оптимізований H.265</small></span><em >${exportSize(state.project.stream_live_bitrate || 23600000)}</em></label><label class="export-quality-option"><input type="checkbox" id="export-youtube-long"><span><b>YouTube</b><small><span class="export-hours"><button type="button" data-hours="-1" aria-label="На годину менше">−</button><span id="export-hours-value">${youtubeHoursLabel(7)}</span><button type="button" data-hours="1" aria-label="На годину більше">+</button></span> · Повтор усього ролика</small></span><em id="export-youtube-size">${exportSize(4000000,youtubeSeconds(7))}</em></label></fieldset>`
    : exportQualityHtml();   // the Stream Studio copy is a choice of a 24/7 channel only (user, 2 December 2026)
  modal('Експорт',`${gapWarning}${options}<div id="render-state" aria-live="polite"></div>`,[{label:'Почати експорт',icon:'export',primary:true,run:async()=>{
    if(streamMode&&!$('export-stream-optimized').checked&&!$('export-youtube-long').checked){
      $('render-state').textContent='Вибери хоча б один варіант експорту.';
      return;
    }
    const button=$('modal-actions').querySelector('.primary');
    const idleLabel=button.innerHTML;
    button.disabled=true;button.innerHTML=`${exportSpinner}<span>Додаємо до черги…</span>`;
    $('render-state').innerHTML=`<p class="export-status-line">${exportSpinner}<span>Готуємо випуск до експорту…</span></p>`;
    const renderState=$('render-state'),actionNavigation=state.navigation,actionGeneration=state.modalGeneration;
    const quality=document.querySelector('input[name="export-quality"]:checked');
    try{
      if(state.project?.id!==projectId)throw new Error('Відкрийте експорт для поточного випуску.');
      const capabilities=await api('/api/health');
      if(!capabilities.export_queue)throw new Error('Черга експорту стане доступною після безпечного перезапуску студії. Поточний експорт продовжує працювати.');
      const result=await api(`/api/projects/${encodeURIComponent(projectId)}/export`,'POST',{confirm_export:true,stream_optimized:$('export-stream-optimized')?.checked===true,youtube_long:$('export-youtube-long')?.checked===true,youtube_hours:youtubeHours,...(quality?{video_bitrate:Number(quality.value)}:{})});
      if(!result.job?.id)throw new Error('Сервер не повернув завдання експорту.');
      if(state.project?.id===projectId){
        state.job=result.job;updateExportLock();
        if(state.navigation===actionNavigation&&state.modalGeneration===actionGeneration&&renderState.isConnected){
          if(streamMode)modal('Експорт','<div id="render-state" aria-live="polite"></div>',exportActions());
          else {closeModal();showProjectList();}
        }
        pollJob();
      }
    }catch(error){
      if(state.project?.id===projectId&&state.navigation===actionNavigation&&state.modalGeneration===actionGeneration)status(error.message,true);
      if(renderState.isConnected)renderState.textContent=error.message;
      button.disabled=false;button.innerHTML=idleLabel;
    }
  }}]);
  for(const button of document.querySelectorAll('.export-gap-list button'))button.addEventListener('click',()=>{const gap=shownGaps[Number(button.dataset.gap)];closeModal();stopPlayback();state.playhead=gap.start;renderPreview();revealTimelineTime(gap.start);});
}
function exportFormatProgress(job, progress, complete){
  const target=job.export_target || (job.stream_optimized ? 'stream' : null);
  if(!['stream','youtube','both'].includes(target))return '';
  const rows=[];
  const percent=value=>complete?100:Math.min(99,Math.max(0,value));
  if(target!=='youtube')rows.push(['Stream Studio',target==='both'&&job.stream_output_path?100:percent(target==='both'?progress*100/40:progress)]);
  if(target!=='stream')rows.push(['YouTube',percent(target==='both'?(progress-55)*100/43:progress)]);
  return '<fieldset class="export-quality export-progress-formats"><legend>Вибрані формати експорту</legend>'+rows.map(([name,value])=>{
    const key=esc(job.id+':'+name);progressTo(job.id+':'+name,value);
    return `<div class="export-quality-option export-format-progress"><b>${name}</b><small data-smooth-text="${key}"></small><div class="render-progress" role="progressbar" aria-label="${name}"><span data-smooth="${key}"></span></div></div>`;}
  ).join('')+'</fieldset>';
}
function revealTimelineTime(time){
  const marks=document.querySelector('.time-ruler-marks'),scroller=document.querySelector('.timeline-scroll');if(!marks)return;
  const x=(time-timelineOrigin())/timelineSpan()*marks.offsetWidth;scroller.scrollLeft=Math.max(0,x-scroller.clientWidth/3);
}
// One request at a time, the next one 1.5 s after the answer: a busy export no longer piles requests up, and a lost
// answer retries (slower each time) instead of freezing the progress with the episode locked.
let jobPollInFlight=false,jobPollFailures=0;
function scheduleJobPoll(delay=700){if(delay>0&&document.hidden)delay=Math.max(delay,5000);if(state.poll)clearTimeout(state.poll);state.poll=setTimeout(()=>{state.poll=null;pollJob();},delay);}
async function pollJob(){
  if(!state.job || jobPollInFlight)return;
  const jobId=state.job.id;jobPollInFlight=true;
  try{
    const result=await api(`/api/jobs/${encodeURIComponent(jobId)}`);
    if(state.job?.id!==jobId){if(state.job)scheduleJobPoll(0);return;}
    state.job=result.job;
    const jobStatus=(state.job.status||'').toLowerCase();
    const complete=['done','complete','completed'].includes(jobStatus),failed=['failed','error'].includes(jobStatus),cancelled=jobStatus==='cancelled';
    updateExportLock();
    const progress=Math.max(0,Math.min(100,Math.round(state.job.progress||0)));
    const target=$('render-state'),ownsTarget=target&&state.project?.id===state.job.project_id;
    if(ownsTarget){
      progressTo(jobId,complete?100:state.job.progress);
      const label=cancelled?'Експорт скасовано':jobStatus==='cancelling'?'Зупиняємо експорт':failed?'Експорт не завершився':complete?'Експорт завершено':jobStatus==='queued'?exportQueueLabel(state.job):state.job.stage==='optimizing'?'Готуємо H.265 для Stream Studio':state.job.stage==='preparing_cloud'?'Завантажуємо матеріали з хмари':state.job.stage==='razgon_frames'?'Малюємо кадри VideoKey Motion':state.job.stage==='razgon_sound'?'Зводимо звук':state.job.stage==='verifying'?'Перевіряємо готовий файл':'Експорт триває';
      const detail=cancelled?'Випуск знову доступний для редагування.':jobStatus==='cancelling'?'Зачекайте, доки студія завершить зупинку.':failed?'Перевірте повідомлення нижче.':complete?'Готовий файл збережено у папці випуску.':jobStatus==='queued'?'Студія запустить цей експорт автоматично, коли надійде його черга.':state.job.stage==='razgon_frames'?`Готово ${Number(state.job.razgon_completed)||0} із ${Number(state.job.razgon_total)||0} кадрів.`:state.job.stage==='preparing_cloud'?`Завантажено ${Number(state.job.cloud_completed)||0} із ${Number(state.job.cloud_total)||0} матеріалів.`:state.job.gpu_fallback?'Швидкий режим недоступний, студія продовжує звичайний експорт.':progress===0?'Студія готує матеріали. На початку це може зайняти деякий час.':'';
      const remaining=exportTimeRemaining(state.job.remaining_seconds);
      const estimate=remaining&&!complete&&!failed&&!cancelled&&!['cancelling','queued'].includes(jobStatus)?remaining:'';
      const actionsBar=$('modal-actions');
      if(actionsBar?.querySelector('button')&&[...actionsBar.querySelectorAll('button')].some(b=>/^(Скасувати експорт|Зупиняємо)/.test(b.textContent))){let eta=actionsBar.querySelector('.export-eta');if(estimate){if(!eta){eta=document.createElement('span');eta.className='export-eta';actionsBar.prepend(eta);}eta.textContent=estimate;}else eta?.remove();}
      const hideStatusLine=label==='Експорт триває'&&!complete&&!failed&&!cancelled;
      paintExportProgress(target,`${hideStatusLine?'':`<p class="export-status-line">${!complete&&!failed&&!cancelled?exportSpinner:''}<span>${label}</span></p>`}${exportFormatProgress(state.job,state.job.progress||0,complete)||`<div class="render-progress" role="progressbar" aria-label="Експорт"><span data-smooth="${esc(jobId)}"></span></div><p data-smooth-text="${esc(jobId)}"></p>`}${detail?`<p>${detail}</p>`:''}${state.job.output_path?`<p>Файл: ${esc(state.job.output_path)}</p>`:''}${state.job.error?`<p class="render-error">${esc(state.job.error)}</p>`:''}`, jobId);
    }
    jobPollFailures=0;
    if(complete||failed||cancelled){if(state.poll)clearTimeout(state.poll);state.poll=null;if(ownsTarget){const box=$('modal-actions');box.replaceChildren();box.hidden=true;}if(!state.project||state.project.id===state.job.project_id)status(cancelled?'Експорт скасовано.':failed?'Експорт не завершився.':'Експорт завершено.',failed);if(state.project?.id===state.job.project_id)refreshFailedExport();return;}
    scheduleJobPoll();
  }catch(error){
    if(state.job?.id!==jobId){if(state.job)scheduleJobPoll(0);return;}
    jobPollFailures+=1;const target=$('render-state');
    if(target && state.project?.id===state.job.project_id && jobPollFailures>=3)target.querySelector('p')?.replaceChildren('Немає зв’язку зі студією, пробуємо ще раз…');
    scheduleJobPoll(Math.min(15000,1500*2**Math.min(jobPollFailures,4)));
  }finally{jobPollInFlight=false;}
}

$('add-channel').addEventListener('click',()=>{modal('Додати канал','<p>Новий канал: введіть назву й натисніть «Створити канал», студія створить його папку в YOUTUBE.</p><label>Назва нового каналу<input id="new-channel-name" type="text" maxlength="100" placeholder="Назва каналу"></label><p class="add-channel-or">Канал уже має свою папку? Натисніть «Додати наявну папку» й виберіть її.</p>',[{label:'Додати наявну папку',run:async()=>{try{const result=await api('/api/channels/pick','POST',{});if(!result.channel)throw new Error('Папку не додано.');closeModal();await loadChannels(result.channel.id);status(`Канал «${result.channel.name}» додано.`);}catch(error){status(error.message,true);}}},{label:'Створити канал',primary:true,run:async()=>{try{const name=$('new-channel-name').value.trim();if(!name)throw new Error('Введіть назву каналу.');const result=await api('/api/channels/create','POST',{name});closeModal();await loadChannels(result.channel.id);status(`Канал «${result.channel.name}» створено.`);}catch(error){status(error.message,true);}}}]);});
for(const logo of document.querySelectorAll('.brand-logo')){logo.addEventListener('click',showProjectList);logo.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();showProjectList();}});}
$('overview-channel-settings').addEventListener('click',()=>{if(state.channel)openChannelSettings(state.channel);});
$('overview-create').addEventListener('click',()=>openNewEpisodeWizard());
$('global-settings').addEventListener('click',openStudioSettings);
function selectLibraryTab(tab){state.libraryTab=tab;document.querySelectorAll('.library-tabs button').forEach(item=>{const active=item.dataset.tab===tab;item.classList.toggle('active',active);item.setAttribute('aria-selected',String(active));});renderAssets();}
document.querySelectorAll('.library-tabs button').forEach(button=>button.addEventListener('click',()=>selectLibraryTab(button.dataset.tab)));
$('add-file').addEventListener('click',()=>{if(!state.project){status('Оберіть випуск.',true);return;}$('local-media-file').click();});
async function uploadLocalMedia(file){
  if(!file||!state.project)return;
  const id=state.project.id,navigation=state.navigation,current=()=>state.project?.id===id&&state.navigation===navigation;
  try{
    status(`Додаю «${file.name}»...`);
    const response=await fetch(`/api/projects/${encodeURIComponent(id)}/assets/upload`,{method:'POST',headers:{'Content-Type':'application/octet-stream','X-File-Name':encodeURIComponent(file.name)},body:file});
    const result=await response.json();if(!response.ok)throw new Error(result.error || `Помилка ${response.status}`);
    if(!current())return;
    await refreshCurrentProject();if(current()){status(`Матеріал «${result.asset?.name || file.name}» додано.`);return result.asset;}
  }catch(error){if(current())status(error.message,true);}
}
$('local-media-file').addEventListener('change',event=>{const file=event.target.files?.[0];event.target.value='';uploadLocalMedia(file);});
$('apply-trim').addEventListener('click',()=>{if(!state.selected)return;const start=Number($('scene-start').value),duration=Number($('scene-duration').value);if(!Number.isFinite(start)||!Number.isFinite(duration)||start<0||duration<=0){status('Укажіть правильні початок і тривалість.',true);return;}action('trim_scene',{scene_id:state.selected,start,duration},'Час кадру оновлено.').catch(()=>{});});
$('add-scene').addEventListener('click',()=>{if(!state.project)return;modal('Новий кадр','<label>Назва<input id="new-scene-title" type="text" placeholder="Що буде у кадрі"></label><label>Тривалість, с<input id="new-scene-duration" type="number" min="0.1" step="0.1" value="5"></label><p>Матеріал можна додати пізніше з медіатеки.</p>',[{label:'Додати кадр',primary:true,run:async()=>{try{const title=$('new-scene-title').value.trim() || 'Новий кадр',duration=Number($('new-scene-duration').value);if(!Number.isFinite(duration)||duration<=0)throw new Error('Укажіть правильну тривалість.');await action('add_scene',{type:'color',title,duration},'Кадр додано.');closeModal();}catch(error){status(error.message,true);}}}]);});
$('apply-transition').addEventListener('click',()=>{if(!selectedScene())return;const type=$('transition-type').value;action('set_transition',{scene_id:state.selected,transition_type:type,duration:type==='cut'?0:Number($('transition-duration').value)},'Перехід оновлено.').catch(()=>{});});
$('transition-type').addEventListener('change',event=>{const cut=event.target.value==='cut';$('transition-duration').disabled=cut;if(!cut && Number($('transition-duration').value)<=0)$('transition-duration').value='0.4';});
$('clip-volume').addEventListener('input',event=>{$('clip-volume-value').textContent=event.target.value+'%';});
$('apply-volume').addEventListener('click',()=>{if(!state.selected)return;action('set_clip_volume',{clip_id:state.selected,volume:Number($('clip-volume').value)/100},'Гучність оновлено.').catch(()=>{});});
$('move-left').addEventListener('click',()=>moveSelected(-1));$('move-right').addEventListener('click',()=>moveSelected(1));
$('delete-selected').addEventListener('click',()=>{if(!state.selected)return;const scene=selectedScene();const type=scene?'delete_scene':'remove_track_clip';const payload=scene?{scene_id:scene.id}:{clip_id:state.selected};action(type,payload,'Фрагмент прибрано. Дію можна скасувати.').then(()=>{state.selected=null;state.selectedTrack=null;renderInspector();renderTimeline();}).catch(()=>{});});
function moveSelected(delta){const list=scenes(),index=list.findIndex(s=>s.id===state.selected);if(index<0)return;const to=Math.max(0,Math.min(list.length-1,index+delta));if(to!==index)action('move_scene',{scene_id:state.selected,to_index:to},'Кадр переміщено.').catch(()=>{});}
$('split-scene').addEventListener('click',()=>{const scene=selectedScene();if(!scene)return;const at=state.playhead>seconds(scene.start)&&state.playhead<seconds(scene.start)+seconds(scene.duration)?state.playhead:seconds(scene.start)+seconds(scene.duration)/2;action('split_scene',{scene_id:scene.id,at},'Кадр розділено.').catch(()=>{});});
$('add-transition').addEventListener('click',()=>{if(isUniversal()){openUniversalTransition();return;}if(!selectedScene()){status('Виберіть кадр перед переходом.',true);return;}modal('Перехід після кадру','<p>Виберіть тип переходу для поточного кадру.</p>',[{label:'Склейка',run:()=>{action('set_transition',{scene_id:state.selected,transition_type:'cut',duration:0},'Перехід оновлено.').then(closeModal).catch(()=>{});}},{label:'Плавний · 0,4 с',primary:true,run:()=>{action('set_transition',{scene_id:state.selected,transition_type:'crossfade',duration:.4},'Перехід додано.').then(closeModal).catch(()=>{});}}]);});
document.querySelectorAll('.transition-chip').forEach(button=>{button.addEventListener('dragstart',event=>event.dataTransfer.setData('application/x-videostudio-transition',button.dataset.transition));button.addEventListener('click',()=>{if(isUniversal()){const selected=universalSelection();if(!selected){status('Виберіть кліп для переходу.',true);return;}const type=button.dataset.transition;action('set_transition',{clip_id:selected.clip.id,type,duration:type==='cut'?0:.4},'Перехід оновлено.').catch(()=>{});return;}if(!selectedScene()){status('Виберіть кадр для переходу.',true);return;}const type=button.dataset.transition;action('set_transition',{scene_id:state.selected,transition_type:type,duration:type==='cut'?0:.4},'Перехід оновлено.').catch(()=>{});});});
$('add-text').addEventListener('click',()=>{if(!state.project)return;if(isUniversal()){openUniversalText();return;}modal('Додати текст',`<label>Текст<input id="new-text" type="text" placeholder="Важлива теза"></label><label>Початок, с<input id="new-text-start" type="number" min="0" step="0.1" value="${state.playhead.toFixed(1)}"></label><label>Тривалість, с<input id="new-text-duration" type="number" min="0.1" step="0.1" value="4"></label>`,[{label:'Додати',primary:true,run:async()=>{try{const text=$('new-text').value.trim();if(!text)throw new Error('Введіть текст.');await action('add_text',{start:Number($('new-text-start').value),duration:Number($('new-text-duration').value),text},'Текстову сцену додано.');closeModal();}catch(error){status(error.message,true);}}}]);});
$('undo').addEventListener('click',()=>action('undo',{},'Дію скасовано.').catch(()=>{}));$('redo').addEventListener('click',()=>action('redo',{},'Дію повторено.').catch(()=>{}));
$('export-open').addEventListener('click',openExport);
$('seek').addEventListener('input',event=>{state.playhead=timelineOrigin()+timelineSpan()*Number(event.target.value)/1000;renderPreview();updateTimelinePlayhead();});
$('play-pause').addEventListener('click',()=>{if(!state.project)return;state.playing=!state.playing;if(state.playing && state.playhead>=timelineOrigin()+timelineSpan()-.04)state.playhead=timelineOrigin();$('play-pause').textContent=state.playing?'❚❚':'▶';$('play-pause').setAttribute('aria-label',state.playing?'Пауза':'Відтворити');if(state.playing){syncStudioAudio();cancelAnimationFrame(tickFrame);tickFrame=requestAnimationFrame(tick);}else {state.audioNodes.forEach(stopLoop);$('preview-video').pause();state.previewNodes.forEach(node=>node.querySelectorAll('video').forEach(video=>video.pause()));state.audioNodes.forEach(item=>item.element.pause());}});
$('monitor-audio').addEventListener('click',()=>{
  if(state.monitorMuted || state.monitorVolume===0){state.monitorVolume=state.monitorPreviousVolume || 1;state.monitorMuted=false;}
  else{state.monitorPreviousVolume=state.monitorVolume;state.monitorVolume=0;state.monitorMuted=true;}
  saveMonitorSettings();updateMonitorControls();renderPreview();status(state.monitorMuted?'Звук перегляду вимкнено.':'Звук перегляду увімкнено.');
});
$('monitor-volume').addEventListener('input',event=>{state.monitorVolume=Number(event.target.value)/100;state.monitorMuted=state.monitorVolume===0;if(state.monitorVolume>0)state.monitorPreviousVolume=state.monitorVolume;saveMonitorSettings();updateMonitorControls();renderPreview();});
function savedTimelineRepeat(){try{return localStorage.getItem('videokey.timeline.repeat')==='1';}catch{return false;}}
let repeatTimeline=savedTimelineRepeat();
function updateTimelineRepeat(){const button=$('timeline-repeat');button.setAttribute('aria-pressed',String(repeatTimeline));button.title=repeatTimeline?'Повтор перегляду увімкнено':'Повторювати перегляд';}
updateTimelineRepeat();
$('timeline-repeat').addEventListener('click',()=>{repeatTimeline=!repeatTimeline;try{localStorage.setItem('videokey.timeline.repeat',repeatTimeline?'1':'0');}catch{}updateTimelineRepeat();});
let lastFrame=0,tickFrame=0;   // one playback loop: a quick pause and play no longer runs two
function tick(now){
  if(!state.playing){lastFrame=0;return;}if(!lastFrame)lastFrame=now;
  // real elapsed time: the browser may draw no frame for a whole second while a sound plays (5 December 2026, the
  // playhead crept at half speed with a 0.1 s cap: «пробіл нажимаю… лінія… не рухається»); only a stop of the page
  // itself (a hidden tab) is held to one second
  const delta=Math.min(1,(now-lastFrame)/1000);lastFrame=now;
  const master=state.audioNodes.find(({clip})=>state.playhead>=seconds(clip.start)&&state.playhead<seconds(clip.start)+seconds(clip.duration)&&Number(clip.volume ?? 1)>0&&!(isUniversal()&&clipIsMuted(clip)));
  // the picture never waits for the sound (user, 25 November 2026: «нажимаю play… не бачу адекватного переходу»): a voice
  // still seeking or loading froze the playhead for seconds and then jumped it past the seams. The clock runs on; it
  // follows the voice only while the voice really plays near it, and the voice is brought back to the picture otherwise.
  if(master){const audio=master.element;if(audio._studioSeekTarget!=null&&!audio.seeking&&audio.readyState>=2&&Math.abs(audio.currentTime-audio._studioSeekTarget)<.15)audio._studioSeekTarget=null;
    const next=state.playhead+delta,heard=seconds(master.clip.start)+audio.currentTime-seconds(master.clip.trim_start);
    // the picture moves by the screen's own even step and leans towards the voice by at most 2 ms a frame: the voice's
    // clock advances in uneven chunks, and taking it as it was moved the picture by 7, 18 and 37 ms on even 16.7 ms
    // frames, a zoom that jerked (user, 25 November 2026: «рвана анімація приближення… рвані моменти»)
    if(audio._studioSeekTarget==null&&audio.readyState>=2&&!audio.seeking&&!audio.paused&&Math.abs(heard-next)<.25)state.playhead=next+Math.max(-.002,Math.min(.002,(heard-next)*.1));
    // the voice plays on while the picture's frames stood still: the clock takes the voice's time, the voice is not pulled back
    else if(audio._studioSeekTarget==null&&audio.readyState>=3&&!audio.seeking&&!audio.paused&&heard>next&&heard-next<1.5)state.playhead=heard;
    else state.playhead=next;}
  else state.playhead+=delta;
  const start=timelineOrigin(),span=timelineSpan(),end=start+span;if(state.playhead>=end){if(repeatTimeline && duration()>0 && span>0){state.playhead=start+(state.playhead-end)%span;syncStudioAudio();}else{state.playhead=Math.max(start,end-.001);stopPlayback();lastFrame=0;}}
  if(now-warmedAt>1000){warmedAt=now;warmAudioAhead();}
  renderPreview();if(state.playing)tickFrame=requestAnimationFrame(tick);
}
// the buttons answer at once, the way a pinch does: the lanes stretch now, the ruler's labels and the waveforms are
// drawn again a moment after the last click (user, 25 November 2026: «затримка велика коли +- жму зроби 0 затримку»)
$('zoom-in').addEventListener('click',()=>setTimelineZoom(timelineZoomLevels.find(value=>value>state.zoom+1e-6) || timelineZoomLevels.at(-1),undefined,true));
$('zoom-out').addEventListener('click',()=>setTimelineZoom([...timelineZoomLevels].reverse().find(value=>value<state.zoom-1e-6) || timelineZoomLevels[0],undefined,true));
$('timeline-zoom-slider').addEventListener('input',event=>setTimelineZoom(2**event.currentTarget.valueAsNumber,undefined,true));

$('loading-go-home').addEventListener('click',()=>{
  cancelLocationRestore();++state.navigation;
  state.channel=null;state.projects=[];state.project=null;
  renderChannels();renderProject();
  history.pushState(null,'','/');restoreCurrentLocation();
});
window.addEventListener('popstate',()=>{closeModal();restoreCurrentLocation();});
window.addEventListener('DOMContentLoaded',restoreCurrentLocation);
// «Початок ролика»: the formats of the film's first three frames, «Авто» by default (user, 25 November 2026: «перший
// кадр, другий кадр, третій кадр. Все авто по дефолту»); a channel saved before keeps its single format and count
// «Кінець ролика»: the formats of the film's last three frames, the last one last, «Авто» by default (user, 26 November
// 2026: «є початок ролика, а ще хочу кінець ролика»)
function closingSequence(settings){
  const saved=Array.isArray(settings?.closing_sequence)?settings.closing_sequence:null;
  return [0,1,2].map(i=>saved?.[i]||'auto');
}
function openingSequence(settings){
  const saved=Array.isArray(settings?.opening_sequence)?settings.opening_sequence:null;
  if(saved&&saved.some(value=>value!=='auto'))return [0,1,2].map(i=>saved[i]||'auto');
  const old=settings?.first_clip_format;
  if(old&&old!=='auto'&&old!=='video')return [0,1,2].map(i=>i<Number(settings.first_clip_count||1)?old:'auto');
  return ['auto','auto','auto'];
}

// The studio updates itself and restarts (backend app.auto_update, 26 November 2026): an open page notices the new start
// and reloads, but only while the author is not typing, no dialog is open and nothing plays; otherwise it waits.
(()=>{
  let boot=null;
  const busy=()=>{
    const active=document.activeElement;
    return (active&&(active.matches('input,textarea,select,[contenteditable="true"]')))||!$('modal-backdrop')?.hidden||!!state?.playing||!!state?.scrubbing;
  };
  const tick=async()=>{
    const data=await fetch('/api/studio/restart',{cache:'no-store',signal:AbortSignal.timeout(4000)})
      .then(response=>response.ok?response.json():null).catch(()=>null);
    if(!data?.boot)return;
    if(boot===null){boot=data.boot;return;}
    if(data.boot!==boot&&!busy())location.reload();
  };
  tick();setInterval(tick,60000);
})();
