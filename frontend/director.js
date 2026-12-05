// Voice, direction and frame creation share the montage workspace.
// Only the latest activity is shown; frame edits and export keep their separate controls.
const directorRuns={};
let directorTimer=null,productionTimer=null;

function directorAnimated(){return projectAnimated();}

// An episode has no frames until the director writes them: the Studio's own split by sentences is only the timing
// behind them. Every channel goes this way (user, 31 October 2026: «план завжди робить клод-код, тобто режисер»); a
// photo episode already cut on an older plan keeps that plan.
function directorAwaited(){return !directMontage() && state.plan?.frame_source!=='razgon-direction' && (directorAnimated() || !montageStarted());}
// a picture, video or text of the film is on the timeline (the channel's plate and logo do not count): director.montage_started
function montageStarted(){
  const overlay=new Set((state.project?.scene_groups || []).filter(group=>group.role==='overlay').flatMap(group=>group.clip_ids || []));
  return (state.project?.tracks || []).some(track=>(track.clips || []).some(clip=>['image','video','text','animation'].includes(clip.kind)&&!overlay.has(clip.id)));
}
const narrationSeen={};   // the last narration state read for each episode (fillVoiceLine)
async function loadDirector(id){
  try{directorRuns[id]=(await api(`/api/projects/${encodeURIComponent(id)}/director`)).director || {status:'none'};}
  // a lost answer keeps what was known: «none» would offer to start a second director while one still works
  catch{directorRuns[id]=directorRuns[id] || {status:'none'};}
  return directorRuns[id];
}

function stepButton(label,run,primary=false){const b=document.createElement('button');b.type='button';b.className=primary?'primary':'secondary';b.textContent=label;b.addEventListener('click',run);return b;}

function episodeFold(title){
  const fold=document.createElement('details');fold.className='plan-script episode-fold';
  const summary=document.createElement('summary');summary.textContent=title;fold.append(summary);return fold;
}

const makeCount={},stripZoom={};
function renderMontageMake(){
  const panel=$('editor-production'),workspace=$('editor-workspace');
  const enabled=!!state.project&&state.view==='editor';
  panel.hidden=!enabled;workspace.classList.toggle('creation-workspace',enabled);
  if(!enabled){panel.episodeDraftDispose?.();panel.replaceChildren();delete panel.dataset.planKey;return;}
  if(renderStreamWorkspace(panel)){panel.dataset.planKey="stream:"+state.project.id;return;}
  delete panel.dataset.streamProject;
  if(renderInlineEpisodeDraft(panel)){panel.dataset.planKey="draft:"+state.project.id;return;}
  const id=state.project.id,frames=state.plan?.frames || [];
  const key=JSON.stringify([id,frames.map(frame=>[frame.number,frame.start,frame.end,frame.format]),state.plan?.timing?.status,state.plan?.timing?.audio?.asset_id,state.analysis?.status,state.analysis?.job_id,directMontage()]);
  if(panel.dataset.planKey!==key){
    panel.replaceChildren();panel.dataset.planKey=key;renderPlanSwitch(panel);
    if(frames.length||(directMontage()&&(state.plan?.timing?.audio||state.plan?.timing?.status==='audio_synced')))renderEpisode(panel);else renderVoiceStart(panel);
  }else{
    const episode=panel.querySelector('.episode');if(episode)refreshEpisode(episode);
  }
}

function renderEpisode(panel){
  if(!state.project)return;
  const id=state.project.id;
  // the director makes every plan from the voice (user, 31 October 2026), so there is no plan to rebuild by hand here
  // The project workflow heading and switch are rendered by renderPlan.

  const episode=document.createElement('div');episode.className='episode';episode.dataset.project=id;
  panel.append(episode);
  arrangeEpisode(episode);
  // read on every opening of the page: a director started (or a move that failed into a fresh one) while the author was
  // elsewhere is seen at once, the cached state only fills the wait (16 November 2026 stability pass)
  if(!directMontage())loadDirector(id).then(()=>{if(state.project?.id===id)refreshEpisode(episode);});   // the director works on every channel
  if(id in drawnFrames)loadDrawn(id);   // frames drawn while the page was closed
  refreshEpisode(episode);
}

// The blocks of the page in their order; refreshEpisode fills what changes. The voice is a stage already passed: its
// block is one line that opens on demand to the author's script, the recognised text with its report, the frame table and the director's
// report (user, 31 October 2026: «це все туди засунь… цей етап ми вже пройшли»). The next stage, «Створення ролика»,
// stands open under it.
const voiceOpen={};
function arrangeEpisode(episode){
  const id=state.project.id,direct=directMontage();
  if(direct && !(id in voiceOpen))voiceOpen[id]=true;
  const stage=document.createElement('section');stage.className='episode-voice-block';stage.classList.toggle('open',!!voiceOpen[id]);
  const voice=document.createElement('div');voice.className='episode-voice';voice.setAttribute('aria-live','polite');
  const body=document.createElement('div');body.className='episode-voice-body';body.id=`episode-voice-body-${id}`;body.hidden=!voiceOpen[id];
  const player=voicePlayer(id);
  if(player)body.append(player);
  stage.append(voice,body);
  episode.append(stage);
  if(!direct){
    const director=document.createElement('section');director.className='episode-director';director.hidden=true;
    // «Підготовка» has a block of its own under «План готовий» (user, 17 November 2026: «такий самий окремий блок»)
    const kit=document.createElement('section');kit.className='episode-director episode-kit';kit.hidden=true;
    const make=document.createElement('section');make.className='episode-make';buildMake(make);
    episode.append(director,kit,make);
  }
  // The author's script, then what the recognition heard in the voice with its report (user, 31 October 2026).
  const frames=state.plan?.frames || [];
  const scriptFold=episodeFold('Ваш сценарій');
  if(typeof addNarrationRevisionButton==='function')addNarrationRevisionButton(scriptFold,id);
  const script=state.project.voice_script?.source==='narration-revision'?state.project.voice_script.text:typeof state.plan?.script==='string'?state.plan.script:state.project.voice_script?.text || frames.map(frame=>(frame.sentences || []).join(' ')).join('\n\n');
  if(script.trim()){const text=document.createElement('div');text.className='plan-script-text';text.textContent=script;scriptFold.append(text);}
  const heard=episodeFold('Розпізнаний текст');
  const heardText=document.createElement('div');heardText.className='plan-script-text episode-heard';
  const reportSlot=document.createElement('div');reportSlot.className='episode-report';heard.append(heardText,reportSlot);
  const fillHeard=report=>{heardText.textContent=report.recognized_text || '';if(!reportSlot.children.length)appendSpeechReport(reportSlot,report,{transcript:false});};
  let reportLoading=false,reportLoaded=false;
  heard.addEventListener('toggle',async()=>{
    if(!heard.open||reportLoading||reportLoaded)return;reportLoading=true;
    heardText.textContent='Завантажуємо…';
    try{
      const saved=episodeAnalysis()?.report;
      const result=saved&&!saved.compact?{report:saved}:await loadAnalysis(id,true);
      if(state.project?.id!==id||!reportSlot.isConnected)return;
      if(result.report)fillHeard(result.report);
      else heardText.textContent='Таймінги додано без розпізнавання.';
      reportLoaded=true;
    }catch(error){if(reportSlot.isConnected)heardText.textContent=`Не вдалося завантажити розпізнаний текст: ${error.message}`;}
    finally{reportLoading=false;}
  });
  if(direct){body.append(scriptFold,heard);return;}
  const table=episodeFold(`Таблиця кадрів (${frames.length})`);table.append(planTable(frames,!!state.project.production?.plan_ready,madeSet(frames)));
  const directorReport=document.createElement('div');directorReport.className='episode-director-report';
  body.append(scriptFold,heard,table,directorReport);
}

// The voice itself, to listen to on the plan: play and pause, a bar to seek and the time (user, 31 October 2026).
const speakerIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path class="wave" d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/></svg>',
  muteIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path class="wave" d="m16 9.5 5 5m0-5-5 5"/></svg>';
const playIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z"/></svg>',pauseIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z"/></svg>';
// The recording to play: the plan's own voice file when the project has it. Timings attached by a file path name the
// voice by an id made before the project had the file (GORBUNOV-23: the player answered 404); then it is the recording
// on the timeline with the same bytes, the one the Studio levels to 100% (project.audio_gain, backend/audio_level.py).
function voiceAssetId(plan,project){
  const planned=plan?.timing?.audio?.asset_id;
  if(!planned)return plan?.timing?.audio?(Object.keys(project?.audio_gain || {})[0] || null):null;
  if((project?.assets || []).some(asset=>asset.id===planned))return planned;
  return Object.keys(project?.audio_gain || {})[0] || planned;
}
// src: another sound to play the same way (the «Мови» tab's translated voices)
// a voice the studio made is there before its recognition puts it into the plan (user, 28 November 2026: «чого нема
// плеєра як завжди»): the finished narration's own asset plays meanwhile
function narratedAssetId(id){const job=narrationSeen[id];return job?.status==='done'&&job.asset_id?job.asset_id:null;}
function ensureVoicePlayer(episode,id){
  const body=episode?.querySelector('.episode-voice-body');
  if(!body||body.querySelector(':scope>.voice-player'))return;
  const add=()=>{if(!body.isConnected||state.project?.id!==id||body.querySelector(':scope>.voice-player'))return;const player=voicePlayer(id);if(player)body.prepend(player);};
  if(voiceAssetId(state.plan,state.project)||narratedAssetId(id))return add();
  // a narration seen running is asked again (at most every 10 s) until it is done; none at all is asked once
  const asked=Number(body.dataset.narrationAsked)||0;
  if(narrationSeen[id]===null||narrationSeen[id]?.status==='done'||Date.now()-asked<10000)return;
  body.dataset.narrationAsked=String(Date.now());
  api(`/api/projects/${encodeURIComponent(id)}/narration`).then(({job})=>{narrationSeen[id]=job||null;add();}).catch(()=>{});
}
function voicePlayer(id,src=null,options={}){
  const asset=src?null:(voiceAssetId(state.plan,state.project) || narratedAssetId(id));
  if(!asset&&!src)return null;
  const box=document.createElement('div');box.className='voice-player';
  const audio=document.createElement('audio');audio.preload='metadata';audio.src=src || `/api/projects/${encodeURIComponent(id)}/assets/${encodeURIComponent(asset)}/file`;
  const playLabel=options.playLabel||(options.filename?'Відтворити приклад голосу':'Відтворити озвучку');
  const play=document.createElement('button');play.type='button';play.className='voice-player-play';play.setAttribute('aria-label',playLabel);play.innerHTML=playIcon;
  const now=document.createElement('time');now.className='voice-player-time';now.textContent=clock(0);
  const bar=document.createElement('input');bar.type='range';bar.min='0';bar.step='0.1';bar.value='0';bar.className='voice-player-bar';bar.setAttribute('aria-label','Перемотати озвучку');
  const total=document.createElement('time');total.className='voice-player-time';
  const length=()=>Number.isFinite(audio.duration)&&audio.duration>0?audio.duration:src?Number(options.duration)||0:Number(state.plan?.timing?.audio?.duration) || 0;
  const paint=()=>{const all=length();bar.max=String(all || 1);if(!bar.matches(':active'))bar.value=String(audio.currentTime);
    now.textContent=clock(audio.currentTime);total.textContent=clock(all);bar.style.setProperty('--fill',`${all?audio.currentTime/all*100:0}%`);};
  play.addEventListener('click',()=>{if(audio.paused){document.querySelectorAll('.voice-player audio,.lang-sample-audio').forEach(other=>{if(other!==audio)other.pause();});if(typeof stopPlayback==='function')stopPlayback();audio.play().catch(error=>status(`Не вдалося відтворити озвучку: ${error.message}`,true));}else audio.pause();});
  audio.addEventListener('play',()=>{play.innerHTML=pauseIcon;play.setAttribute('aria-label','Пауза');box.classList.add('playing');});
  audio.addEventListener('pause',()=>{play.innerHTML=playIcon;play.setAttribute('aria-label',playLabel);box.classList.remove('playing');});
  for(const name of ['timeupdate','loadedmetadata','ended'])audio.addEventListener(name,paint);
  bar.addEventListener('input',()=>{audio.currentTime=Number(bar.value);paint();});
  // ±5 s with the arrow keys on the bar comes from the range itself; the voice stops when the page changes
  const stop=()=>{if(!box.isConnected){audio.pause();audio.removeAttribute('src');audio.load();observer.disconnect();}};
  const observer=new MutationObserver(stop);queueMicrotask(()=>{const root=box.closest('.project-plan, .lang-view, .animation-production');if(root)observer.observe(root,{childList:true});});
  // the volume: a speaker that mutes and a short slider, remembered for the next voice
  const speaker=document.createElement('button');speaker.type='button';speaker.className='voice-player-mute';
  const level=document.createElement('input');level.type='range';level.min='0';level.max='1';level.step='0.05';level.className='voice-player-volume';level.setAttribute('aria-label','Гучність озвучки');
  let saved=1;try{saved=Number(localStorage.getItem('voicePlayerVolume') ?? 1);}catch{}
  audio.volume=Number.isFinite(saved)?Math.max(0,Math.min(1,saved)):1;
  const showVolume=()=>{const value=audio.muted?0:audio.volume;level.value=String(value);level.style.setProperty('--fill',`${value*100}%`);
    speaker.innerHTML=value===0?muteIcon:speakerIcon;speaker.setAttribute('aria-label',value===0?'Увімкнути звук':'Вимкнути звук');};
  level.addEventListener('input',()=>{audio.volume=Number(level.value);audio.muted=audio.volume===0;try{localStorage.setItem('voicePlayerVolume',String(audio.volume));}catch{}showVolume();});
  speaker.addEventListener('click',()=>{if(audio.muted||audio.volume===0){audio.muted=false;if(audio.volume===0)audio.volume=1;}else audio.muted=true;showVolume();});
  if(options.filename){
    box.classList.add('voice-player-reference');
    const name=document.createElement('span');name.className='voice-player-filename';name.textContent=options.filename;name.title=options.filename;
    box.append(audio,play,name,total);
  }else box.append(audio,play,now,bar,total,speaker,level);
  paint();showVolume();
  return box;
}

// The line of the voice opens and closes its stage; its buttons (add a voice, start over) keep their own clicks.
function voiceToggle(stage,id){
  const button=document.createElement('button');button.type='button';button.className='episode-voice-toggle';
  const body=stage.querySelector('.episode-voice-body'),open=!body.hidden;
  button.setAttribute('aria-expanded',String(open));button.setAttribute('aria-controls',body.id);
  button.setAttribute('aria-label',open?'Згорнути сценарій':'Розгорнути сценарій');
  button.title=open?'Згорнути сценарій':'Розгорнути сценарій';
  button.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
  button.addEventListener('click',event=>{event.stopPropagation();setVoiceOpen(stage,id,body.hidden);});
  return button;
}
function setVoiceOpen(stage,id,open){
  voiceOpen[id]=open;stage.querySelector('.episode-voice-body').hidden=!open;stage.classList.toggle('open',open);
  refreshEpisode(stage.closest('.episode'));
}

function episodeAnalysis(){return state.analysis?.job?.project_id===state.project?.id?state.analysis:null;}

function refreshEpisode(episode=document.querySelector('.episode')){
  if(state.view==='editor'&&!episode?.closest('#editor-production')){renderMontageMake();return;}
  if(!episode?.isConnected||episode.dataset.project!==state.project?.id)return;
  fillVoiceLine(episode.querySelector('.episode-voice'));
  ensureVoicePlayer(episode,state.project.id);
  if(directMontage())return;
  fillDirectorLine(episode.querySelector('.episode-director'));
  fillMake(episode.querySelector('.episode-make'));
  fillReports(episode);
}

const voiceIcon='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3M9 21h6"/></svg>';
// One line: the voice file, its length, how it was recognised, and the bin that starts the episode over.
const analysisLineTimers=new Map();   // one per episode: a switch to another episode never leaves it unwatched
function watchAnalysisLine(id){
  if(analysisLineTimers.has(id))return;
  analysisLineTimers.set(id,setTimeout(async()=>{
    analysisLineTimers.delete(id);
    if(state.project?.id!==id)return;
    // the small answer while the recognition runs (1 KB instead of up to 1.7 MB every 3 s), the full one once it ends
    // (17 November 2026 audit); the full report read before stays for the voice line
    let result;try{result=await api(`/api/projects/${encodeURIComponent(id)}/analysis?compact=1`);}catch{return watchAnalysisLine(id);}
    if(state.project?.id!==id)return;
    if(['queued','running'].includes(result?.job?.status))result={...result,report:{...(state.analysis?.report||{}),...(result.report||{})}};
    else{try{result=await api(`/api/projects/${encodeURIComponent(id)}/analysis`);}catch{return watchAnalysisLine(id);}if(state.project?.id!==id)return;}
    const before=state.analysis?.job?.status,after=result?.job?.status;
    state.analysis=result;
    // a recognition that ended and was applied changes the plan: the page is read again as a whole
    if(['queued','running'].includes(before)&&after==='complete'&&result.report?.applied){selectProject(id,{view:state.view==='editor'?'editor':'plan'});return;}
    if(typeof refreshEpisode==='function')refreshEpisode();
    if(typeof updateProjectNextAction==='function')updateProjectNextAction();
  },3000));
}
function fillVoiceLine(box){
  const id=state.project.id,analysis=episodeAnalysis(),report=analysis?.report,job=analysis?.job,synced=!!state.project.production?.plan_ready || state.plan?.timing?.status==='audio_synced';
  const audio=state.plan?.timing?.audio || {},frames=state.plan?.frames || [];
  const name=report?.source?.name || audio.name || (audio.path?String(audio.path).split('/').pop():'') || 'Озвучка';
  const length=Number(audio.duration) || Number(frames[frames.length-1]?.end) || 0;
  const working=!!job&&['queued','running'].includes(job.status);
  const percent=report?`${Number(report.word_match_percent).toFixed(1).replace('.',',')}%`:'';
  let state_,text;
  // the voice is recognised and only waits for the director's plan to take its times: no spinner on the voice
  // (user, 16 November 2026: «тут ж озвучка вже готова чому там спінер?»); the director's own line spins
  const waiting=working&&String(job.stage||'').startsWith('waiting_');
  if(waiting){state_='done';text=job.stage==='waiting_kit'?'розпізнано, час підставиться після підготовки':'розпізнано, час підставиться після плану режисера';}
  else if(working){state_='working';text=`${speechStageNames[job.stage] || 'Обробка'}: ${job.progress}%`;}
  // recognised by the studio, or timed from a file the author brought (then there is no recognition to speak of)
  else if(synced||state.plan?.timing?.status==='audio_synced'){state_='done';text=state.project.voice_script?.source==='narration-revision'?'озвучку оновлено, таймінги збережено':percent?`розпізнано, збіг ${percent}`:state.analysis&&!state.analysis.job&&!state.analysis.report?'таймінги з файлу':'за озвучкою';}
  else if(report){state_='warn';text=`текст не збігся з озвучкою (${percent}): перевірте звіт`;}
  else if(job?.status==='failed'){state_='warn';text=job.error || 'не вдалося розпізнати';}
  // the director planned the frames from the script while the voice is made (backend/script_timing.py)
  else if(state.plan?.timing?.status==='script_estimate'){state_='empty';text='кадри за сценарієм, час уточнить озвучка';}
  else{state_='empty';text='озвучку ще не додано';}
  box.dataset.state=state_;
  // the recognition goes on after its window is closed («Можна закрити вікно»): the line reads it again by itself, so
  // it never stays on an old percent (16 November 2026 stability pass)
  if(working)watchAnalysisLine(id);
  const script=state.project.voice_script?.text ?? state.plan?.script ?? frames.map(frame=>(frame.sentences||[]).join(' ')).join('\n\n');
  const words=scriptWordCount(script)?`<small class="episode-voice-word-count">${scriptWordCountLabel(script)}</small>`:'';
  box.innerHTML=`<span class="episode-voice-icon">${working&&!waiting?exportSpinner:voiceIcon}</span><span class="episode-voice-text">${state_==='empty'?'':`<span class="episode-voice-title"><b>${esc(name)}</b>${words}</span>`}${state_!=='empty'&&length?`<span>${clock(length)}</span>`:''}<span class="episode-voice-state">${esc(text)}</span></span>`;
  // a voice that is there but did not pass the check is recognised again, not added again (user, 27 November 2026:
  // «кнопка пише додати озвучку, хоча озвучка там є»): the saved words are reused, so it takes seconds
  const heardVoice=state_==='warn'&&report&&(report.source?.asset_id||report.audio?.asset_id);
  if(!synced&&!working)box.append(heardVoice?stepButton('Розпізнати ще раз',async()=>{
    try{await startVideoCreation(id,{asset_id:report.source?.asset_id||report.audio?.asset_id,script:narrationScriptValue(state.project,state.plan,job)});await selectProject(id,{view:'editor'});}
    catch(error){status(error.message,true);}}):stepButton('Додати озвучку',openNarrationBinding,state_==='empty'));
  // a narration being made shows here with its spinner and percent, and nothing offers another voice meanwhile
  // (user, 16 November 2026: «тут порядок наведи»); one answer per paint, so two paints never add two lines
  if(!synced&&!working){
    const token=String(Date.now()+Math.random());box.dataset.narrationToken=token;
    // the last known narration is drawn at once and the answer only refreshes it: the line never flashes back to
    // «озвучку ще не додано» between two reads
    const apply=job=>{
      if(!job||box.dataset.narrationToken!==token||!box.isConnected||state.project?.id!==id)return;
      // a narration stopped half way (by the author or by HeyGen's limit) says so and goes on with the round play
      if(['cancelled','failed'].includes(job.status)&&Number(job.total)>0&&Number(job.completed)<Number(job.total)&&state.project.episode_paused){
        box.dataset.state='warn';
        box.querySelector('.episode-voice-state').textContent=`Озвучка зупинилась · ${Math.floor(100*(Number(job.completed)||0)/Number(job.total))}%`;
        box.querySelector('.episode-voice-state').title=job.error||'';
        for(const button of box.querySelectorAll('button'))if(button.textContent.trim()==='Додати озвучку')button.remove();
        box.querySelector('.episode-voice>.production-control')?.remove();
        box.querySelector('.episode-voice-text')?.after(productionControl(id,false,'narration'));
        return;
      }
      if(!['queued','running','cancelling'].includes(job.status))return;
      const total=Number(job.total)||0,percent=total?` · ${Math.min(99,Math.floor(100*(Number(job.completed)||0)/total))}%`:'';
      box.dataset.state='working';
      box.querySelector('.episode-voice-icon').innerHTML=exportSpinner;
      box.querySelector('.episode-voice-state').textContent=job.status==='queued'?'Озвучка в черзі HeyGen':job.status==='cancelling'?'Зупиняємо озвучку…':'Озвучка'+percent;
      for(const button of box.querySelectorAll('button'))if(button.textContent.trim()==='Додати озвучку')button.remove();
      // the same round pause as on the card (user, 16 November 2026: «на проекті також нема плей, паузи»)
      if(job.status!=='cancelling'&&!box.querySelector('.episode-voice>.production-control'))box.querySelector('.episode-voice-text')?.after(productionControl(id,true,'narration'));
    };
    queueMicrotask(()=>apply(narrationSeen[id]));
    api(`/api/projects/${encodeURIComponent(id)}/narration`).then(({job})=>{
      narrationSeen[id]=job;apply(job);
      if(['queued','running','cancelling'].includes(job?.status)&&box.dataset.narrationToken===token){
        clearTimeout(box._narrationTimer);box._narrationTimer=setTimeout(()=>{if(box.isConnected&&box.dataset.narrationToken===token)fillVoiceLine(box);},5000);
      }
    }).catch(()=>{});
  }
  const stage=box.closest('.episode-voice-block');
  if(stage){
    box.append(voiceToggle(stage,id));
    // a click anywhere on the line opens the stage, a recognition that needs a look opens it by itself
    if(!box.dataset.wired){box.dataset.wired='1';box.addEventListener('click',event=>{if(!event.target.closest('button'))setVoiceOpen(stage,id,stage.querySelector('.episode-voice-body').hidden);});}
    if(state_==='warn'&&report&&!(id in voiceOpen))setVoiceOpen(stage,id,true);
  }
  // Once the voice is in, the only way to another voice is to start the episode over (user, 30 October 2026)
  if(synced||report||job)box.append(restartButton(id));
}

// «Почати заново»: the episode goes back to an empty one that waits for its script and voice. The agents stop, and what
// the Studio held moves into a backup next to the project (backend/episode_restart.py); drawn files stay in the episode.
function restartButton(id){
  const button=document.createElement('button');button.type='button';button.className='history-button episode-restart';
  setTrashButton(button,'Почати випуск заново',true);button.title='Почати заново';
  button.addEventListener('click',()=>confirmRestart(id));return button;
}

function confirmRestart(id){
  const action=directMontage()?'Студія прибере озвучку, розпізнаний текст і монтаж.':'Студія зупинить режисера й агента, прибере план кадрів, озвучку й кадри з таймлайну.';
  modal('Почати випуск заново?',`<p>${action} Сценарій лишиться в полі, ви додасте нову озвучку.</p><p>Нічого не зникне назавжди: попередній стан збережеться в резервній копії випуску, а створені файли лишаться в папці випуску.</p>`,
    [{label:'Почати заново',icon:'trash',danger:true,run:async()=>{
      const button=$('modal-actions').querySelector('.danger');button.disabled=true;
      try{
        await api(`/api/projects/${encodeURIComponent(id)}/restart`,'POST',{});
        clearTimeout(directorTimer);clearTimeout(productionTimer);
        delete directorRuns[id];delete makeCount[id];delete voiceScriptDraft[id];
        for(const kind of ['director','production'])delete teamFeeds[kind+id];
        state.analysis=null;closeModal();await selectProject(id,{view:'plan'});status('Випуск почато заново. Додайте сценарій та озвучку.');
      }catch(error){button.disabled=false;status(error.message,true);}
    }}]);
}

// The director shows only while it works, or when it needs the author: a stop, a pause on the limit, a changed text.
function fillDirectorLine(box){
  clearTimeout(directorTimer);
  // a director on the script while the voice is made shows here too (backend/script_timing.py)
  const id=state.project.id,run=directorRuns[id],synced=!!state.project.production?.plan_ready||state.plan?.timing?.status==='script_estimate'||run?.reason==='script';
  box.replaceChildren();box.hidden=true;box.classList.remove('working','done');
  const kitBox=box.parentElement?.querySelector('.episode-kit');
  if(kitBox){kitBox.replaceChildren();kitBox.hidden=true;kitBox.classList.remove('working','done');}
  if(!synced||!run)return;
  const line=(text,note,target=box)=>{const head=document.createElement('p');head.className='episode-director-line';head.innerHTML=`<strong>${esc(text)}</strong>${note?`<span>${esc(note)}</span>`:''}`;target.append(head);target.hidden=false;};
  const check=small=>`<svg class="episode-director-check${small?' small':''}" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  const planReady=()=>{
    const frames=(state.plan?.frames||[]).length;
    line('План готовий','');box.classList.add('done');
    box.querySelector('.episode-director-line strong')?.insertAdjacentHTML('afterbegin',check(false));
    if(frames){const note=document.createElement('span');note.className='episode-director-note';note.textContent=`${frames} ${planFrameWord(frames)}`;box.querySelector('.episode-director-line')?.append(note);}
  };
  if(kitBox&&run.stage==='kit'&&(run.status==='queued'||run.status==='running')){
    // the plan is written and «Підготовка» works beside the voice: two blocks, the plan done and the kit at work
    planReady();
    kitBox.classList.add('working');
    const minutes=run.started_at?Math.max(0,Math.floor((Date.now()/1000-Number(run.started_at))/60)):null;
    line('Підготовка',minutes===null?'':minutes<1?'Працює менше хвилини.':`Працює ${minutes} хв.`,kitBox);
    kitBox.querySelector('.episode-director-line strong')?.insertAdjacentHTML('afterbegin',exportSpinner);
    {const pause=productionControl(id,true,'director');pause.classList.add('episode-director-control');kitBox.append(pause);}
    directorTimer=setTimeout(()=>pollDirector(id),8000);
  }else if(run.status==='queued'||run.status==='running'){
    box.classList.add('working');
    // how long it works, so a long film (an hour of voice takes the director a while) reads as moving, not stuck
    const minutes=run.started_at?Math.max(0,Math.floor((Date.now()/1000-Number(run.started_at))/60)):null;
    const took=minutes===null?'':minutes<1?' Працює менше хвилини.':` Працює ${minutes} хв.`;
    line(run.stage==='kit'?'Підготовка':run.reason==='script'?'Режисер складає план за сценарієм':'Режисер складає план',took.trim());
    box.querySelector('.episode-director-line strong')?.insertAdjacentHTML('afterbegin',exportSpinner);
    {const pause=productionControl(id,true,'director');pause.classList.add('episode-director-control');box.append(pause);}

    // Keep the current stage compact; the work log stays out of the main plan.

    directorTimer=setTimeout(()=>pollDirector(id),8000);
  }else if(run.status==='paused'){
    // the episode's pause stopped the director; the same round button goes on (backend/episode_pause.py)
    line('Режисер на паузі','Кругла кнопка продовжить роботу: режисер складе план заново.');
    {const play=productionControl(id,false,'director');play.classList.add('episode-director-control');box.append(play);}
    directorTimer=setTimeout(()=>pollDirector(id),8000);
  }else if(run.creation_error&&!state.project.production_request){
    line('Не вдалося продовжити створення відео',run.creation_error);
    box.append(stepButton('Продовжити створення',async()=>{try{await startVideoCreation(id,{asset_id:voiceAssetId(state.plan,state.project)});await selectProject(id,{view:'editor'});}catch(error){status(error.message,true);}}));
  }else if(run.status==='failed'){
    // the subscription limit only pauses the director: once it resets, the same button goes on
    const signedOut=run.limit&&claudeSignedOut(run.error);
    line(signedOut?'Режисер на паузі: Claude Code вийшов з облікового запису':run.limit?'Режисер на паузі: закінчився ліміт підписки':run.interrupted?'Режисуру перервано':'Режисура не вдалася',signedOut?'Увійдіть у налаштуваннях студії (шестерня внизу, розділ «Claude Code») і натисніть «Продовжити режисуру».':run.limit?`${run.error || ''} Коли ліміт оновиться, натисніть «Продовжити режисуру».`:(run.error || ''));
    box.append(stepButton(run.limit||run.interrupted?'Продовжити режисуру':'Спробувати ще раз',()=>startDirector(id),true));
  }else if(run.status==='done'&&state.plan?.timing?.status==='script_estimate'){
    // the director has finished on the script and waits for the voice (user, 16 November 2026: «видно було, що
    // режисер галочка, він закінчив свою роботу, і що він очікує»)
    planReady();
    if(kitBox){
      if(run.kit==='ready'){
        line('Підготовка готова','',kitBox);kitBox.classList.add('done');
        kitBox.querySelector('.episode-director-line strong')?.insertAdjacentHTML('afterbegin',check(false));
      }else{
        // stopped by a pause or failed: the frames make it first, nothing is lost
        line('Підготовка не завершена','Буде на старті кадрів',kitBox);
      }
    }
  }else if(state.plan?.director_stale){
    line('Сценарій змінився після режисури','Режисер має заново розбити озвучку на кадри.');
    box.append(stepButton('Запустити режисуру',()=>startDirector(id),true));
  }else if(directorAwaited()&&run.status!=='done'){
    line('Режисер ще не розклав озвучку на кадри');
    box.append(stepButton('Запустити режисуру',()=>startDirector(id),true));
  }
}

// «Створення ролика»: the strip, the count, «Макс» and the start button, built once and refreshed by fillMake.
function productionStartLabel(request,made=0){
  return request||made>0?'Продовжити створення ролика':'Почати створення ролика';
}

function buildMake(make){
  make.innerHTML='<div class="episode-make-head"><h2>Створення ролика</h2><div class="episode-make-readout" aria-live="polite"></div></div>';
  const frames=state.plan?.frames || [];
  const row=document.createElement('div');row.className='frame-strip-row';
  const {strip,cells}=filmStrip(frames);strip.setAttribute('role','slider');strip.tabIndex=0;
  strip.setAttribute('aria-label','Скільки кадрів створити');strip.setAttribute('aria-valuemin','1');strip.setAttribute('aria-valuemax',String(frames.length));
  const handle=document.createElement('span');handle.className='frame-strip-handle';strip.append(handle);
  const max=document.createElement('button');max.type='button';max.className='secondary frame-strip-max';max.textContent='Макс';max.title=`Усі ${frames.length} ${planFrameWord(frames.length)}`;
  // the strip zooms like a timeline: pinch on the trackpad (or − and +), two fingers sideways to move along it
  const scroll=document.createElement('div');scroll.className='frame-strip-scroll';scroll.append(strip);
  const zoomBox=document.createElement('div');zoomBox.className='frame-strip-zoom';
  const zoomOut=document.createElement('button'),zoomIn=document.createElement('button');
  for(const [button,label,text] of [[zoomOut,'Зменшити смужку','−'],[zoomIn,'Збільшити смужку','+']]){button.type='button';button.textContent=text;button.title=label;button.setAttribute('aria-label',label);}
  zoomBox.append(zoomOut,zoomIn);
  row.append(scroll,zoomBox,max);
  const legend=document.createElement('p');legend.className='frame-strip-legend';
  const read=document.createElement('p');read.className='frame-plan-read';
  const actions=document.createElement('div');actions.className='episode-make-actions';
  const hint=document.createElement('p');hint.className='episode-make-hint';
  const start=document.createElement('button');start.type='button';start.className='secondary episode-make-start';start.textContent=productionStartLabel(state.project.production_request);
  actions.append(hint,start);
  const feed=document.createElement('div');feed.className='episode-make-feed';
  const report=document.createElement('div');report.className='episode-make-report';
  const edits=document.createElement('div');edits.className='frame-edit-queue';
  make.append(row,legend,read,actions,feed,report,edits);
  if(!frames.length)return;
  const total=Number(frames[frames.length-1].end) || 1,id=state.project.id;
  const at=event=>{const box=strip.getBoundingClientRect(),time=Math.max(0,Math.min(1,(event.clientX-box.left)/box.width))*total;
    const index=frames.findIndex(frame=>Number(frame.end)>=time);return index<0?frames.length:index+1;};
  const set=count=>{if(make.classList.contains('locked'))return;const floor=Number(make.dataset.floor) || 0;
    const next=Math.max(Math.min(frames.length,floor+1),Math.min(frames.length,count));
    if(next===makeCount[id])return;   // a drag inside one frame redraws nothing
    makeCount[id]=next;fillMake(make);};
  strip.addEventListener('pointerdown',event=>{if(make.classList.contains('locked'))return;strip.setPointerCapture(event.pointerId);set(at(event));});
  strip.addEventListener('pointermove',event=>{if(strip.hasPointerCapture(event.pointerId))set(at(event));else show(cells.indexOf(event.target.closest?.('.frame-strip-cell')));});
  strip.addEventListener('pointerleave',()=>show(-1));
  strip.addEventListener('keydown',event=>{const step={ArrowRight:1,ArrowUp:1,ArrowLeft:-1,ArrowDown:-1}[event.key];if(step){event.preventDefault();set((makeCount[id] || frames.length)+step);}});
  max.addEventListener('click',()=>set(frames.length));
  start.addEventListener('click',()=>startMaking(start));
  // Zoom: the strip grows inside its window around the point under the pointer (or the middle for the buttons).
  const zoomTo=(value,clientX)=>{
    const box=scroll.getBoundingClientRect(),x=clientX===undefined?box.width/2:clientX-box.left;
    const before=strip.offsetWidth || box.width,anchor=(scroll.scrollLeft+x)/before;
    make.querySelector('.frame-strip-tip')?.setAttribute('hidden','');
    const next=Math.max(1,Math.min(40,value));stripZoom[id]=next;strip.style.width=`${next*100}%`;
    // a long film (499 frames) packs its frames edge to edge until the zoom gives each a few pixels
    packStrip();
    scroll.scrollLeft=anchor*strip.offsetWidth-x;scroll.classList.toggle('zoomed',next>1);
    zoomOut.disabled=next<=1;zoomIn.disabled=next>=40;
  };
  scroll.addEventListener('wheel',event=>{if(!event.ctrlKey)return;event.preventDefault();zoomTo((stripZoom[id] || 1)*Math.exp(-event.deltaY*.01),event.clientX);},{passive:false});
  // Safari reports a pinch as gesture events
  let pinchFrom=1;
  scroll.addEventListener('gesturestart',event=>{event.preventDefault();pinchFrom=stripZoom[id] || 1;});
  scroll.addEventListener('gesturechange',event=>{event.preventDefault();zoomTo(pinchFrom*event.scale,event.clientX);});
  zoomOut.addEventListener('click',()=>zoomTo((stripZoom[id] || 1)/1.6));
  zoomIn.addEventListener('click',()=>zoomTo((stripZoom[id] || 1)*1.6));
  // a hairline between frames while each has 3 px, edge to edge below that, so a long film never spills out
  function packStrip(){const each=(strip.clientWidth || 1)/frames.length;strip.classList.toggle('tight',each<7);strip.classList.toggle('dense',each<3);}
  strip.classList.toggle('tight',frames.length>120);strip.classList.toggle('dense',frames.length>350);   // before the first layout
  requestAnimationFrame(()=>zoomTo(stripZoom[id] || 1));
  new ResizeObserver(()=>{if(scroll.isConnected)packStrip();}).observe(scroll);
  // Pointing at a format in the legend lights its frames on the strip; a click keeps it lit.
  const light=format=>{strip.classList.toggle('highlighting',!!format);cells.forEach((cell,index)=>cell.classList.toggle('lit',!!format&&frames[index].format===format));
    for(const chip of legend.querySelectorAll('[data-format]'))chip.classList.toggle('active',chip.dataset.format===format);};
  make.lightFormat=()=>light(make.dataset.pinned || '');
  legend.addEventListener('mouseover',event=>{const chip=event.target.closest('[data-format]');if(chip)light(chip.dataset.format);});
  legend.addEventListener('mouseleave',()=>light(make.dataset.pinned || ''));
  legend.addEventListener('click',event=>{const chip=event.target.closest('[data-format]');if(!chip)return;
    make.dataset.pinned=make.dataset.pinned===chip.dataset.format?'':chip.dataset.format;light(make.dataset.pinned);});
  // A tip over the frame under the pointer names its format, number and time.
  const tip=document.createElement('div');tip.className='frame-strip-tip';tip.hidden=true;make.append(tip);
  scroll.addEventListener('scroll',()=>{tip.hidden=true;});
  const tell=index=>{
    if(index<0){tip.hidden=true;return;}
    const frame=frames[index],cell=cells[index].getBoundingClientRect(),own=make.getBoundingClientRect(),view=scroll.getBoundingClientRect();
    if(cell.right<view.left||cell.left>view.right){tip.hidden=true;return;}   // a frame scrolled out of the window
    const format=directorAnimated()?'':`<b style="--format-color:${planFormatVisuals[frame.format]?.color || '#b8bec9'}"></b>${esc(planFormatNames[frame.format] || frame.format)} · `;
    tip.innerHTML=`${format}Кадр ${index+1} · ${clock(frame.start)}–${clock(frame.end)}${cells[index].classList.contains('made')?' · готовий':''}`;
    tip.hidden=false;
    const left=Math.max(view.left,Math.min(view.right,cell.left+cell.width/2))-own.left;
    tip.style.left=`${left}px`;tip.style.top=`${cell.top-own.top-8}px`;
  };
  // pointing at a frame reads its time, format and words below the strip
  let shown=-1;
  // while the strip can not be dragged (all made, the agent works, no voice yet) it only tells how to read a frame
  const hintText=()=>make.classList.contains('locked')?'Наведіть на кадр, щоб побачити його час і текст.':'Потягніть по смужці, щоб вибрати, скільки кадрів створити. Наведіть на кадр, щоб побачити його текст.';
  function show(index){
    if(index===shown)return;cells[shown]?.classList.remove('pointed');shown=index;tell(index);
    if(index<0){read.textContent=hintText();return;}
    const frame=frames[index];cells[index].classList.add('pointed');
    const format=directorAnimated()?'':` · ${planFormatNames[frame.format] || frame.format}`;
    read.innerHTML=`<b>Кадр ${index+1}${cells[index].classList.contains('made')?' · готовий':''}</b> · ${clock(frame.start)}–${clock(frame.end)}${esc(format)} · ${esc(planFrameSpeech(frame))}`;
  }
  read.textContent=hintText();make.addEventListener('episode-refresh',()=>{if(shown<0)read.textContent=hintText();});
}

// The film as a strip: every frame as wide as it sounds. On a photo channel each frame takes its format's colour.
function filmStrip(frames){
  const strip=document.createElement('div');strip.className='frame-strip';
  const formats=!directorAnimated();strip.classList.toggle('formats',formats);
  const cells=frames.map((frame,index)=>{const cell=document.createElement('span');cell.className='frame-strip-cell';
    cell.style.flexGrow=String(Math.max(.2,Number(frame.end)-Number(frame.start)));cell.dataset.frame=String(frame.number || index+1);
    if(formats)cell.style.setProperty('--format-color',planFormatVisuals[frame.format]?.color || '#b8bec9');
    strip.append(cell);return cell;});
  return {strip,cells};
}

// a run Claude Code stopped by itself: the subscription limit, or a login that expired on this Mac
function claudeSignedOut(error){return /claude auth login|Failed to authenticate|вийшов з облікового запису/i.test(String(error||''));}
function claudeStopped(error){return /hit your \w+ limit/i.test(String(error||''))||claudeSignedOut(error);}
function fillMake(make){
  if(!make)return;
  clearTimeout(productionTimer);
  // while the voice is made the director's line says all there is to say: no «Створення ролика» block yet
  // (user, 16 November 2026: «це удали»)
  const waitingVoice=state.plan?.timing?.status==='script_estimate';
  make.hidden=waitingVoice;if(waitingVoice)return;
  const id=state.project.id,frames=state.plan?.frames || [],request=state.project.production_request;
  const strip=make.querySelector('.frame-strip'),cells=[...make.querySelectorAll('.frame-strip-cell')],handle=make.querySelector('.frame-strip-handle');
  const max=make.querySelector('.frame-strip-max'),start=make.querySelector('.episode-make-start'),hint=make.querySelector('.episode-make-hint');
  const readout=make.querySelector('.episode-make-readout'),legend=make.querySelector('.frame-strip-legend'),feed=make.querySelector('.episode-make-feed');
  // until the director has laid the voice out, the plan holds draft sentences, not frames: no count, strip or start
  // button that could read as the film's frames (user, 1 November 2026: «487 кадрів… ця інформація не має бути»)
  // nor while the director still works: it writes the plan before it checks it, so its frames may change till it ends
  // (an unknown run is waited for too: renderEpisode asks for it, so a working director never flashes the strip)
  make.hidden=directorAwaited()||!directorRuns[id]||['queued','running'].includes(directorRuns[id].status);
  if(!frames.length||!start||make.hidden)return;
  refreshFrameEdits(make,id);
  const made=madeSet(frames);
  let floor=0;while(made.has(floor))floor++;
  if(directorRuns[id]?.create_video&&!directorRuns[id].creation_error&&!request&&floor<frames.length&&!state.project.episode_paused){
    // the director's state is read again too: a failure written after the page loaded ends this wait (it spun for good)
    start.disabled=true;start.innerHTML=`${exportSpinner}<span>Починаємо створення кадрів</span>`;
    hint.hidden=true;productionTimer=setTimeout(async()=>{await loadDirector(id);pollProduction(id);},1200);return;
  }
  make.dataset.floor=String(floor);
  const working=['requested','in_progress'].includes(request?.status);
  // a run the subscription limit stopped is a pause: what it made stays, and «Продовжити кадри» picks its session up
  // a limit or a login that expired (claude auth login) pauses: «Продовжити» goes on from the frames made
  // a run that stopped with frames made and frames left goes on too (26 November 2026: «не має вставати намертво»)
  // and so does a run whose frames are all made with a fault the check named: it used to read «не вдалися» beside a
  // disabled button (user, 2 December 2026: «Продовжити нічого не можна»). Only a run that made nothing starts anew.
  const paused=request?.status==='failed'&&(request.paused||request.limit||claudeStopped(request.error)||made.size>0);
  // Why the button can not start yet, in the author's words; empty when it can.
  const blocked=!state.project.production?.plan_ready?(state.plan?.timing?.status==='audio_synced'?(state.project.production?.reason || 'Сценарій розходиться з озвучкою. Додайте озвучку, що відповідає тексту.'):state.plan?.timing?.status==='script_estimate'?'Кадри почнуться, щойно озвучку буде готово й розпізнано.':'Спершу додайте озвучку: кадри підлаштуються під неї.')
    :state.plan?.director_stale?'Сценарій розходиться з озвучкою. Режисер має заново розбити кадри.'
    :directorAwaited()?'Кадри з’являться, коли режисер розкладе озвучку.'
    :'';
  const allMade=floor>=frames.length;
  const locked=working||paused||!!blocked||allMade;
  make.classList.toggle('locked',locked);make.dispatchEvent(new Event('episode-refresh'));make.classList.toggle('waiting',directorAwaited());
  const count=Math.max(Math.min(frames.length,floor+1),Math.min(frames.length,Number(makeCount[id]) || frames.length));
  const shownCount=working||paused?Number(request.frames):count;
  // the stretch this request or this choice covers: from the first frame not made before it
  const first=working||paused||request?.status==='failed'?Number(request.first || 1):floor+1;
  cells.forEach((cell,index)=>{cell.classList.toggle('made',made.has(index));cell.classList.toggle('chosen',index<shownCount&&!made.has(index)&&!blocked);
    cell.title=`Кадр ${index+1} · ${clock(frames[index].start)}–${clock(frames[index].end)}${made.has(index)?' · готовий':''}`;});
  handle.hidden=!!blocked||allMade;
  if(shownCount)handle.style.left=`${Number(frames[shownCount-1].end)/(Number(frames[frames.length-1].end) || 1)*100}%`;
  strip.setAttribute('aria-valuenow',String(shownCount));strip.setAttribute('aria-disabled',String(locked));
  max.disabled=locked;max.classList.toggle('active',!locked&&count===frames.length);
  const end=Number(frames[shownCount-1]?.end) || 0,all=Number(frames[frames.length-1].end) || 0;
  readout.innerHTML=(blocked||allMade)&&!working&&!paused?`<strong>${frames.length}</strong><span>${planFrameWord(frames.length)} · ${clock(all)}</span>`
    // a stretch after the made frames reads «Кадри 2–6 з 6 · 00:04–00:48», a count from the start «6 кадрів з 6 · до 00:48»
    :first>1?`<span>Кадри</span><strong>${first}–${shownCount}</strong><span>з ${frames.length} · ${clock(frames[first-1].start)}–${clock(end)}</span>`
    :`<strong>${shownCount}</strong><span>${planFrameWord(shownCount)} з ${frames.length} · до ${clock(end)} з ${clock(all)}</span>`;
  fillLegend(legend,frames,made.size);
  hint.textContent=blocked;hint.hidden=!blocked||working||paused;
  const completed=request?.status==='done'&&floor>=frames.length;
  const actions=make.querySelector('.episode-make-actions');
  actions.hidden=completed;start.hidden=completed;
  if(completed)make.append(hint);else actions.prepend(hint);
  feed.replaceChildren();
  make.querySelector('.production-control')?.remove();
  // Show the current activity in one muted status control, without a live work log.
  start.classList.remove('loading','glow-action');start.onclick=null;start.disabled=!!blocked||allMade;
  if(working){
    // the whole asked film with every frame made so far, earlier runs too: «86 з 107», never counted from the first gap
    const done=[...made].filter(index=>index<request.frames).length,total=request.frames;
    start.disabled=true;start.classList.add('loading');
    renderMakeStatus(start,id,request,done,total);
    start.after(productionControl(id,true));
    productionTimer=setTimeout(()=>pollProduction(id),8000);
  }else if(paused){
    start.disabled=false;
    start.textContent='Продовжити створення ролика';
    start.insertAdjacentHTML('afterbegin','<svg viewBox="0 0 24 24" aria-hidden="true" width="17" height="17"><path d="m9 5 10 7-10 7z" fill="currentColor"/></svg>');
    start.onclick=event=>{event.stopImmediatePropagation();resumeFrames(id,start);};
    const note=document.createElement('p');note.className='plan-note';note.textContent=request.paused?(/ліміт Codex/.test(request.error||'')?request.error:'Призупинено на ваше прохання. Готові кадри збережені.'):claudeSignedOut(request.error)?'Claude Code на цьому Mac вийшов з облікового запису. Увійдіть у налаштуваннях студії (шестерня внизу, розділ «Claude Code») і натисніть «Продовжити створення ролика». Готові кадри збережені.':(request.limit?`${request.error} Усе зроблене збережено. Коли ліміт оновиться, натисніть «Продовжити створення ролика».`:`Створення зупинилось: ${String(request.error||'невідома помилка').replace(/[║╔╗╚╝═]+/g,' ').replace(/\s+/g,' ').trim().slice(0,300)} Усе зроблене збережено, натисніть «Продовжити створення ролика».`);feed.append(note);
    if(request.paused&&/ліміт Codex/.test(request.error||'')){
      // Codex's limit is out for days: the episode may go on with every picture drawn through OpenRouter, paid from its
      // balance (user, 17 November 2026: «додай кнопку може продовжити з опен роутер»)
      const other=document.createElement('button');other.type='button';other.className='secondary production-openrouter';
      other.textContent='Продовжити через OpenRouter';other.title='Усі картинки цього випуску намалює OpenRouter, з балансу OpenRouter';
      other.onclick=async event=>{event.stopImmediatePropagation();other.disabled=true;
        try{await api(`/api/projects/${encodeURIComponent(id)}/image-provider`,'POST',{provider:'openrouter',all:true});}
        catch(error){other.disabled=false;status(error.message,true);return;}
        resumeFrames(id,other);};
      feed.append(other);
    }
  }else if(state.project.episode_paused&&!allMade){
    // the episode's pause holds the whole episode (backend/episode_pause.py): the button goes on with it, as the round
    // play does, instead of a start the pause would only note (user, 16 November 2026: «немає як зазвичай кнопки»)
    start.disabled=false;
    start.textContent='Продовжити створення ролика';
    start.insertAdjacentHTML('afterbegin','<svg viewBox="0 0 24 24" aria-hidden="true" width="17" height="17"><path d="m9 5 10 7-10 7z" fill="currentColor"/></svg>');
    start.onclick=event=>{event.stopImmediatePropagation();productionControl(id,false).click();};
  }else{
    start.textContent=completed?`Кадри створені · ${made.size} з ${frames.length}`:productionStartLabel(request,made.size);
    if(completed){
      hint.hidden=true;
      // the studio fixes what its reviews find by itself; the author only gets the finished film (17 November 2026:
      // «я взагалі не хочу нічого переглядати мені треба просто результат готове відео»)
      feed.innerHTML=`<div class="production-finished"><div class="production-finished-main"><span class="production-finished-icon" aria-hidden="true">✓</span><div><strong>Кадри створено</strong><span>Усі кадри на таймлайні</span></div><span class="production-finished-count">${made.size}<small> / ${frames.length}</small></span></div>${request.completion_note?`<div class="production-finished-review"><span aria-hidden="true">⚠</span><div><strong>Примітка перевірки</strong><span>${esc(request.completion_note)}</span></div></div>`:''}<div class="production-finished-export">Експорт MP4 доступний</div></div>`;
    }
    if(request?.status==='failed'){const note=document.createElement('p');note.className='plan-note';const error=(request.error || '').trim();
      note.textContent=`Кадри ${first}–${request.frames} не вдалися. ${error}${/почніть ще раз/.test(error)?'':' Виберіть кадри й почніть ще раз.'}`;feed.append(note);}
  }
}

function fillLegend(legend,frames,made){
  const parts=[];
  if(!directorAnimated()){
    const formats=[...new Set(frames.map(frame=>frame.format))];
    for(const format of formats)parts.push(`<span class="frame-strip-format" data-format="${esc(format)}" title="Показати ці кадри на смужці"><b style="--format-color:${planFormatVisuals[format]?.color || '#b8bec9'}"></b>${esc(planFormatNames[format] || format)}</span>`);
  }
  if(made)parts.push(directorAnimated()?`<span><b class="made"></b>Готові: ${made} з ${frames.length}</span>`:`<span class="frame-strip-made">✓ Готові: ${made} з ${frames.length}</span>`);
  legend.innerHTML=parts.join('');legend.hidden=!parts.length;
  legend.closest('.episode-make')?.lightFormat?.();
}

// «Почати створення ролика»: the request goes to the agent and the author goes back to the channel's projects, where
// the episode's card shows how the frames are made.
async function startMaking(button){
  if(!state.project||button.disabled||button.onclick)return;
  const id=state.project.id,frames=state.plan?.frames || [];
  const count=Math.max(1,Math.min(frames.length,Number(makeCount[id]) || frames.length));
  const first=(Number(button.closest('.episode-make')?.dataset.floor) || 0)+1,many=count-first+1;
  button.disabled=true;
  try{
    const result=await api(`/api/projects/${encodeURIComponent(id)}/production-request`,'POST',{frames:count});
    delete makeCount[id];
    if(button.closest('#editor-production')){
      if(state.project?.id===id){state.project={...state.project,production_request:result.project.production_request,production:result.project.production};renderMontageMake();}
      return;
    }
    showProjectList();status(`Агент почав створювати ${many} ${planFrameWord(many)}${first>1?` (кадри ${first}–${count})`:''}. Хід видно на картці випуску.`);
  }catch(error){button.disabled=false;status(error.message,true);}
}

// The director's report belongs to the voice stage, the agent's to «Створення ролика».
function fillReports(episode){
  const directorSlot=episode?.querySelector('.episode-director-report'),agentSlot=episode?.querySelector('.episode-make-report');
  // Reports stay in project storage; the compact workflow does not display them.
  directorSlot?.replaceChildren();agentSlot?.replaceChildren();
}

async function resumeFrames(id,button){
  button.disabled=true;
  try{
    const result=await api(`/api/projects/${encodeURIComponent(id)}/production-resume`,'POST',{});
    const refused=result.errors?.length?result.errors.join(' · '):'';   // a step of the pause that could not go on
    if(state.project?.id!==id){if(refused)status(refused,true);return;}
    if(button.closest('#editor-production')){state.project={...state.project,production_request:result.project.production_request,production:result.project.production};renderMontageMake();if(refused)status(refused,true);return;}
    showProjectList();
    if(refused)status(refused,true);else status('Агент продовжує створювати кадри. Хід видно на картці випуску.');
  }catch(error){button.disabled=false;status(error.message,true);}
}

// Frames of the plan that are made, by their index: a clip of the film covering the frame's middle (as
// store.made_frames counts them), or a frame of an animated film drawn as code. Code is a made frame the author
// reviews live; «Експорт MP4» only converts it into video (user, 30 October 2026).
function madeSet(frames){
  const drawn=framesDrawn(),clips=filmClips(state.project);
  return new Set(frames.map((frame,index)=>{
    const number=Number(frame.number || index+1);
    if(directorAnimated())return drawn?.has(number)?index:-1;
    const middle=(Number(frame.start)+Number(frame.end))/2;
    const found=clips.some(clip=>Number(clip.start)<=middle&&middle<Number(clip.start)+Number(clip.duration)&&(!/^Razgon · кадр \d{3}$/.test(clip.title || '')||clip.kind!=='animation'||drawn?.has(number)));
    return found?index:-1;
  }).filter(index=>index>=0));
}

// Frames the agent has drawn as scenes (backend/frame_progress.py): they are made, green on the strip and on the
// timeline, though only the export renders them.
const drawnFrames={};
function framesDrawn(){
  // an animated channel's film, or a mixed episode whose timeline holds Razgon frame blocks among photos and text
  const id=state.project?.id,blocks=(state.project?.tracks || []).some(track=>(track.clips || []).some(clip=>/^Razgon · кадр/.test(clip.title || '')));
  if(!id || !(directorAnimated() || blocks))return null;
  if(!(id in drawnFrames)){drawnFrames[id]=null;loadDrawn(id);}
  return drawnFrames[id];
}
async function loadDrawn(id){
  let numbers;
  try{numbers=(await api(`/api/projects/${encodeURIComponent(id)}/frames-drawn`)).drawn || [];}catch{return;}
  const before=[...(drawnFrames[id] || [])].join();drawnFrames[id]=new Set(numbers);
  if(state.project?.id!==id || before===numbers.join())return;
  if(state.view==='plan')refreshEpisode();
  if(state.view==='editor'){renderMontageMake();if(typeof renderTimeline==='function')renderTimeline();}
}

async function pollDirector(id){
  if(state.project?.id!==id)return;
  const before=directorRuns[id]?.status,run=await loadDirector(id);
  if(state.project?.id!==id)return;
  // The frames arrive with the finished run: reload the plan so the new frames show at once.
  if(before!==run.status && run.status==='done' && state.view==='plan'){await setProjectView('plan');return;}
  if(before!==run.status && run.status==='done' && state.view==='editor'){
    try{const result=await api(`/api/projects/${encodeURIComponent(id)}/plan`);if(state.project?.id!==id)return;state.plan=sourceForProject(result);state.planSettingsMatch=result.settings_match ?? null;if(run.create_video)await pollProduction(id);renderMontageMake();renderTimeline();renderPreview();}catch{}
  }
  refreshEpisode();
}

// The latest actions of a run, newest first, each with who did it: Opus directs, Codex draws, Razgon renders,
// helpers are agents Opus sends off in parallel.
const teamRoles={opus:['Режисер','Claude Code, керує створенням ролика'],codex:['Художник','Codex, малює картинки'],razgon:['Рендер','VideoKey Motion, збирає кадри'],helper:['Помічник','паралельне завдання']};
// The author never sees file names or the agent's English notes: reading and preparing read as one plain line, files
// written read as what they are for, and real steps keep their own words.
function humanStep(text){
  if(/рендер.*(?:аркуш|пробні кадри)|готую стоп-кадри/i.test(text))return 'Готує стоп-кадри для перевірки';
  const own=/^Команда: (.*)/.exec(text);
  if(own)return /[а-яіїєґ]/i.test(own[1])?own[1]:'Вивчає матеріали й готує роботу';
  if(/^Читає /.test(text))return 'Вивчає матеріали й готує роботу';
  if(/^Пише сцену /.test(text))return 'Пише сцени';
  if(/^Пише prompt/.test(text))return 'Описує предмети для художника';
  if(/^Пише (gen_shots|shots)/.test(text))return 'Пише режисуру шотів';
  if(/^Пише bible/.test(text))return 'Записує задум ролика';
  if(/^Пише /.test(text))return 'Готує допоміжні файли';
  return text;
}
// The Studio only receives what the director writes into it, so every step once credited to it is the director's.
function humanFeed(steps){const out=[];for(const raw of steps){const step=raw.who==='studio'?{...raw,who:'opus'}:raw;const text=humanStep(step.text);if(out[out.length-1]?.text===text&&out[out.length-1].who===step.who)continue;out.push({...step,text});}return out;}
const teamFeeds={};
function makeActivityLabel(text){
  text=humanStep(text);
  if(/стик|перех[оі]д/i.test(text))return /перевір/i.test(text)?'Перевіряє переходи':'Налаштовує переходи';
  if(/пробні кадри|рендер.*аркуш/i.test(text))return 'Готує стоп-кадри для перевірки';
  if(/переглядає кадри|перевір.*кадр/i.test(text))return 'Перевіряє кадри';
  if(/таймлайн/i.test(text))return 'Додає кадри в ролик';
  if(/на якому кроці|записався результат|результат заміру/i.test(text))return 'Перевіряє результат';
  if(/допоміжні файли|вивчає матеріали|читає |описує предмети/i.test(text))return 'Готує матеріали';
  if(/пише сцени|пише режисуру/i.test(text))return 'Створює кадри';
  return text;
}
function renderMakeStatus(button,id,request,done,total){
  const run=Number(request.started_at || request.created_at || 0);
  const current=()=>state.project?.id===id&&['requested','in_progress'].includes(state.project.production_request?.status)
    &&Number(state.project.production_request.started_at || state.project.production_request.created_at || 0)===run;
  const draw=()=>{
    if(!current())return;
    const steps=humanFeed(teamFeeds['production'+id] || []).filter(step=>!run||Number(step.t)>=run);
    const step=steps.at(-1);
    let action=step?makeActivityLabel(step.text):(done>=total?'Кадри створені':request.status==='requested'?'Готує матеріали':'Створює кадри');
    if(request.repair_frames?.length&&['Створює кадри','Кадри створені'].includes(action))action='Вносить правки';
    const preparing=request.stage==='kit';   // one session makes the film's heroes, props and helpers first (user, 15 November 2026)
    const role=step?.who==='razgon'?'Режисер':teamRoles[step?.who]?.[0] || (step?'Агент':'Режисер');
    const text=request.stage==='heygen'?'Створюємо HeyGen відео':preparing?'Підготовка':`${role} · ${action[0].toLocaleLowerCase('uk')}${action.slice(1)}`;
    const age=Math.max(0,Date.now()/1000-(Number(step?.t)||run));
    const idle=age>=120?`Без нових дій ${Math.floor(age/60)} хв`:'';
    const count=preparing?'':request.repair_frames?.length?(request.repair_frames.length>3?`${request.repair_frames.length} кадрів`:`${request.repair_frames.length===1?'Кадр':'Кадри'} ${request.repair_frames.join(', ')}`):`${done} з ${total}`;
    button.innerHTML=`${typeof exportSpinner==='string'?exportSpinner:''}<span class="episode-make-status">${esc(text)}</span>${idle?`<span class="episode-make-idle">${idle}</span>`:''}<span class="episode-make-count">${esc(count)}</span>`;
    button.setAttribute('aria-live','polite');button.title=text+(idle?` · ${idle}. Час завершення ще невідомий.`:'')+(request.repair_frames?.length?` · Кадри: ${request.repair_frames.join(', ')}`:'');
  };
  draw();
  api(`/api/projects/${encodeURIComponent(id)}/activity/production`).then(({activity})=>{
    if(!button.isConnected||!current())return;
    teamFeeds['production'+id]=activity;draw();
  }).catch(()=>{});
}
// While the agent works, the project is read again now and then: the request carries its state and spend.
const productionPolls=new Map();
async function pollProduction(id){
  if(state.project?.id!==id||productionPolls.has(id)&&productionPolls.get(id).navigation===state.navigation)return;
  const token={navigation:state.navigation};productionPolls.set(id,token);
  const navigation=state.navigation,revision=state.project.revision;
  const current=()=>state.project?.id===id&&state.navigation===navigation;
  try{const {project}=await api(`/api/projects/${encodeURIComponent(id)}`);if(!current()||state.project.revision!==revision)return;
    if(state.view==='editor'){
      // New frames update the actual timeline and media together, preserving the
      // playhead/selection. Unchanged status polls need no media-library read.
      if(project.revision!==revision&&!state.busy){
        if(!await refreshCurrentProject(project)||!current())return;
      }
      if(!current())return;
      state.project={...state.project,production_request:project.production_request,production:project.production};
      loadDrawn(id);renderMontageMake();return;
    }
    if(state.view!=='plan')return;
    const before=state.project.production_request?.status;
    state.project=project;
    loadDrawn(id);
    if(before!==project.production_request?.status&&state.view==='plan'){renderPlan();return;}}
  catch(error){console.warn('Стан створення кадрів тимчасово недоступний',error);}
  finally{if(productionPolls.get(id)===token)productionPolls.delete(id);if(current())refreshEpisode();}
}

async function startDirector(id){
  try{
    directorRuns[id]=(await api(`/api/projects/${encodeURIComponent(id)}/director`,'POST',{})).director;
    refreshEpisode();
  }catch(error){status(error.message,true);}
}
