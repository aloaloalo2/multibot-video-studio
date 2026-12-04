// The blacklist as tags, like YouTube's tags (user, 4 December 2026: «як теги в Ютубі… нажимаєш Enter, він добавляється
// окремою рамочкою. Можна навести, видалити»): Enter or a comma adds a word, × on hover removes it, Backspace in the
// empty field takes the last one back into the field; a paste of several lines adds each line
function studioWordBlacklistMarkup(){
  return `<section class="settings-section studio-word-blacklist" id="studio-word-blacklist"><h3><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/></svg>Чорний список слів</h3><p>Ці слова й фрази не з'являться в сценаріях і зачинах жодного каналу.</p><div class="word-tags" id="studio-word-blacklist-tags" aria-disabled="true"><input id="studio-word-blacklist-input" type="text" placeholder="Додайте слово й натисніть Enter" aria-label="Нове заборонене слово" spellcheck="false" autocomplete="off" disabled></div><p id="studio-word-blacklist-feedback" role="status" aria-live="polite"></p></section>`;
}
function studioBlacklistKey(word){return word.toLowerCase().replace(/ё/g,'е').replace(/’/g,"'");}
function studioBlacklistEntries(value){
  const seen=new Set();return (Array.isArray(value)?value:String(value).split(/\r?\n/)).map(line=>String(line).trim().normalize('NFC').replace(/\s+/g,' ')).filter(line=>{const key=studioBlacklistKey(line);if(!key||seen.has(key))return false;seen.add(key);return true;});
}
function studioBlacklistWords(){return [...document.querySelectorAll('#studio-word-blacklist-tags .word-tag')].map(tag=>tag.dataset.word);}
function studioBlacklistTag(word){
  const tag=document.createElement('span');tag.className='word-tag';tag.dataset.word=word;
  const text=document.createElement('span');text.textContent=word;
  const remove=document.createElement('button');remove.type='button';remove.className='word-tag-remove';remove.setAttribute('aria-label',`Прибрати «${word}»`);remove.textContent='×';
  remove.onclick=()=>{tag.remove();$('studio-word-blacklist-input')?.focus();};
  tag.append(text,remove);return tag;
}
function studioBlacklistAdd(raw){
  const box=$('studio-word-blacklist-tags'),input=$('studio-word-blacklist-input');if(!box||!input)return;
  const have=new Set(studioBlacklistWords().map(studioBlacklistKey));
  for(const word of studioBlacklistEntries(String(raw).split(/[\r\n,]+/))){if(have.has(studioBlacklistKey(word)))continue;have.add(studioBlacklistKey(word));box.insertBefore(studioBlacklistTag(word),input);}
}
async function fillStudioWordBlacklist(){
  const input=$('studio-word-blacklist-input'),box=$('studio-word-blacklist-tags'),note=$('studio-word-blacklist-feedback');
  try{
    const data=await api('/api/settings');if(!input.isConnected)return;
    if(!Object.prototype.hasOwnProperty.call(data.settings,'word_blacklist')){input.dataset.unavailable='1';note.textContent='Буде доступно після безпечного перезапуску студії.';return;}
    const entries=studioBlacklistEntries(data.settings.word_blacklist||[]);
    box.querySelectorAll('.word-tag').forEach(tag=>tag.remove());studioBlacklistAdd(entries.join('\n'));
    input.dataset.saved=JSON.stringify(entries);input.disabled=false;box.removeAttribute('aria-disabled');
    input.addEventListener('keydown',event=>{
      if((event.key==='Enter'||event.key===',')&&!event.isComposing){event.preventDefault();if(input.value.trim()){studioBlacklistAdd(input.value);input.value='';}}
      else if(event.key==='Backspace'&&!input.value){const last=box.querySelector('.word-tag:last-of-type');if(last){event.preventDefault();input.value=last.dataset.word;last.remove();}}
    });
    input.addEventListener('paste',event=>{const text=event.clipboardData?.getData('text')||'';if(/[\r\n,]/.test(text)){event.preventDefault();studioBlacklistAdd(text);}});
    input.addEventListener('blur',()=>{if(input.value.trim()){studioBlacklistAdd(input.value);input.value='';}});
    box.addEventListener('click',event=>{if(event.target===box)input.focus();});
  }catch(error){if(input.isConnected)note.textContent=error.message;}
}
async function saveStudioWordBlacklist(){
  const input=$('studio-word-blacklist-input');if(!input)return;
  if(input.disabled){if(input.dataset.unavailable==='1')return;throw Error('Не вдалося прочитати чорний список. Відкрийте налаштування ще раз.');}
  if(input.value.trim()){studioBlacklistAdd(input.value);input.value='';}
  const entries=studioBlacklistEntries(studioBlacklistWords());if(JSON.stringify(entries)===input.dataset.saved)return;
  try{
    const data=await api('/api/settings','PATCH',{settings:{word_blacklist:entries}});
    if(input.isConnected)input.dataset.saved=JSON.stringify(data.settings.word_blacklist);
  }catch(error){if(input.isConnected)$('studio-word-blacklist-feedback').textContent=error.message;throw error;}
}

// «👌 N днів» beside the channels: can be switched off (user, 3 December 2026)
function studioRunwayMarkup(){
  return `<section class="settings-section studio-runway" id="studio-runway"><label class="studio-runway-row" for="studio-runway-input"><span class="studio-runway-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/><path d="m9 14.5 2 2 4-4"/></svg></span><span class="studio-runway-text"><strong>Запас роликів</strong><small>Біля кожного каналу видно «👌 N днів», тобто на скільки днів уперед уже заплановані ролики.</small></span><span class="logo-switch"><input type="checkbox" role="switch" id="studio-runway-input" disabled><span aria-hidden="true"></span></span></label></section>`;
}
async function fillStudioRunway(){
  const input=$('studio-runway-input');
  try{const data=await api('/api/settings');if(!input?.isConnected)return;input.checked=data.settings.publish_runway!==false;input.dataset.saved=String(input.checked);input.disabled=false;}catch{}
}
async function saveStudioRunway(){
  const input=$('studio-runway-input');if(!input||input.disabled||String(input.checked)===input.dataset.saved)return;
  await api('/api/settings','PATCH',{settings:{publish_runway:input.checked}});input.dataset.saved=String(input.checked);
  if(typeof pollChannelActivity==='function')pollChannelActivity();
}

// «Унікалізація аватарів» (user, 4 December 2026): the button swaps the settings for a page with a round back arrow,
// the channels' HeyGen avatars to tick, one wish for all and «Унікалізувати»; Codex redraws each one with the same face
// in a new tilted pose, the pictures land in «<канал>/Аватар» with the date and show below. Nothing goes to HeyGen.
const avatarIcon='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20c1.2-3.8 4.2-5.6 7.5-5.6s6.3 1.8 7.5 5.6"/><path d="m18.5 3 .6 1.6 1.6.6-1.6.6-.6 1.6-.6-1.6-1.6-.6 1.6-.6z"/></svg>';
function studioAvatarUniqueMarkup(){
  return `<section class="settings-section studio-runway studio-avatar-unique" id="studio-avatar-unique"><div class="studio-runway-row"><span class="studio-runway-icon">${avatarIcon}</span><span class="studio-runway-text"><strong>Унікалізація аватарів</strong><small>Те саме обличчя, новий ракурс, одяг і фон.</small></span><button type="button" class="secondary" id="studio-avatar-unique-open">Унікалізувати</button></div></section>`;
}
function bindStudioAvatarUnique(){
  const button=$('studio-avatar-unique-open');if(!button)return;
  button.onclick=async()=>{try{await saveStudioWordBlacklist();await saveStudioRunway();}catch{}openAvatarUnique();};
}
function avatarUniqueJobText(job,avatars){
  const name=cid=>avatars.find(a=>a.channel_id===cid)?.channel_name||cid;
  if(!job||!job.status)return '';
  if(job.status==='running'){const total=(job.channels||[]).length,done=(job.done||[]).length+(job.errors||[]).length;return `Малюю ${job.current?name(job.current):''} · ${done} з ${total}`;}
  const errors=(job.errors||[]).map(e=>`${name(e.channel_id)}: ${e.error}`);
  if(job.status==='done')return `Готово: ${(job.done||[]).length}${errors.length?`. Не вийшло: ${errors.join('; ')}`:''}`;
  return job.error||errors.join('; ')||'Не вдалося.';
}
async function openAvatarUnique(){
  avatarUniqueBusy=false;
  modal('Унікалізація аватарів',`<div class="avatar-unique" id="avatar-unique"><div class="avatar-unique-head"><span>Аватари</span><button type="button" class="avatar-unique-all" id="avatar-unique-all" hidden>Виділити всі</button></div><div class="avatar-unique-grid" id="avatar-unique-grid"><p class="avatar-unique-empty">Завантажую аватари…</p></div><label class="avatar-unique-wishes"><span>Побажання до всіх</span><textarea id="avatar-unique-wishes" rows="3" maxlength="1500" placeholder="Наприклад: темний светр, тепле світло лампи збоку"></textarea></label><div class="avatar-unique-made" id="avatar-unique-made"></div></div>`,
    [{label:'Унікалізувати',primary:true,icon:'magic',enabled:()=>!avatarUniqueBusy&&!!document.querySelector('#avatar-unique-grid input:checked'),run:async()=>{
      const channels=[...document.querySelectorAll('#avatar-unique-grid input:checked')].map(input=>input.value);
      const data=await api('/api/avatar-unique','POST',{channels,wishes:$('avatar-unique-wishes').value});
      avatarUniqueBusy=true;renderAvatarUniqueJob(data);pollAvatarUnique(state.modalGeneration);
    }}]);
  $('modal-backdrop').classList.add('settings-modal-open');
  const back=document.createElement('button');back.type='button';back.id='modal-back';back.className='modal-back';back.setAttribute('aria-label','Назад до налаштувань');
  back.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg>';
  back.onclick=()=>openStudioSettings();
  $('modal-title').before(back);
  const line=document.createElement('p');line.className='avatar-unique-state';line.id='avatar-unique-state';line.setAttribute('role','status');line.setAttribute('aria-live','polite');
  $('modal-actions').prepend(line);
  const generation=state.modalGeneration;
  try{
    const data=await api('/api/avatar-unique');if(state.modalGeneration!==generation)return;
    avatarUniqueData=data;renderAvatarUniqueGrid(data.avatars);renderAvatarUniqueJob(data.job);
    if(data.job?.status==='running'){avatarUniqueBusy=true;pollAvatarUnique(generation);}
  }catch(error){if(state.modalGeneration===generation)$('avatar-unique-grid').innerHTML=`<p class="avatar-unique-empty">${esc(error.message)}</p>`;}
}
let avatarUniqueData={avatars:[]},avatarUniqueBusy=false;
function avatarUniqueSync(){
  const boxes=[...document.querySelectorAll('#avatar-unique-grid input')],all=$('avatar-unique-all');
  if(all){all.hidden=!boxes.length;all.textContent=boxes.length&&boxes.every(box=>box.checked)?'Зняти виділення':'Виділити всі';}const button=document.querySelector('#modal-actions .primary');if(button&&!button.getAttribute('aria-busy'))button.disabled=avatarUniqueBusy||!document.querySelector('#avatar-unique-grid input:checked');}
function renderAvatarUniqueGrid(avatars){
  const grid=$('avatar-unique-grid');if(!grid)return;
  if(!avatars.length){grid.innerHTML='<p class="avatar-unique-empty">У каналів немає аватарів HeyGen.</p>';return;}
  grid.innerHTML=avatars.map(a=>`<label class="avatar-unique-card"><input type="checkbox" value="${esc(a.channel_id)}"><span class="avatar-unique-photo"><img src="${esc(a.photo_url)}" alt="" loading="lazy"><span class="avatar-unique-check" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg></span></span><span class="avatar-unique-name">${esc(a.channel_name)}</span><small>${a.made.length?`Готово: ${a.made.length}`:''}</small></label>`).join('');
  grid.querySelectorAll('input').forEach(input=>input.addEventListener('change',avatarUniqueSync));
  const all=$('avatar-unique-all');
  if(all)all.onclick=()=>{const boxes=[...grid.querySelectorAll('input')],on=!boxes.every(box=>box.checked);boxes.forEach(box=>{box.checked=on;});avatarUniqueSync();};
  renderAvatarUniqueMade(avatars);avatarUniqueSync();
}
function renderAvatarUniqueMade(avatars){
  const box=$('avatar-unique-made');if(!box)return;
  const items=avatars.flatMap(a=>a.made.map(m=>({...m,channel:a.channel_name}))).sort((x,y)=>y.name.localeCompare(x.name)).slice(0,24);
  const key=items.map(m=>m.url).join('|');if(box.dataset.key===key)return;box.dataset.key=key;   // polling must not reload the pictures
  box.innerHTML=items.length?`<h3>Бібліотека аватарів</h3><div class="avatar-unique-gallery">${items.map(m=>`<a href="${esc(m.url)}" target="_blank" rel="noopener" title="${esc(m.channel)} · ${esc(m.name)}"><img src="${esc(m.url)}" alt="" loading="lazy"><span>${esc(m.channel)}</span></a>`).join('')}</div>`:'';
}
function renderAvatarUniqueJob(job){
  const line=$('avatar-unique-state');if(!line)return;
  line.textContent=avatarUniqueJobText(job,avatarUniqueData.avatars||[]);line.classList.toggle('is-running',job?.status==='running');
  avatarUniqueSync();
}
async function pollAvatarUnique(generation){
  while(state.modalGeneration===generation){
    await new Promise(resolve=>setTimeout(resolve,3000));if(state.modalGeneration!==generation)return;
    try{
      const data=await api('/api/avatar-unique');if(state.modalGeneration!==generation)return;
      avatarUniqueData=data;avatarUniqueBusy=data.job?.status==='running';
      renderAvatarUniqueJob(data.job);
      const counts=document.querySelectorAll('#avatar-unique-grid .avatar-unique-card small');
      data.avatars.forEach((a,i)=>{if(counts[i])counts[i].textContent=a.made.length?`Готово: ${a.made.length}`:'';});
      renderAvatarUniqueMade(data.avatars);
      if(!avatarUniqueBusy)return;
    }catch{}
  }
}

// The «+» to add a channel shows while the pointer is in the sidebar, from the «Канали» line down to the bottom of the
// third channel, gaps included, so it never blinks between the rows (user, 3 December 2026)
(function channelAddHover(){
  const bar=document.getElementById('channel-sidebar');if(!bar)return;
  const show=on=>bar.classList.toggle('show-channel-add',on);
  bar.addEventListener('mousemove',event=>{
    const heading=bar.querySelector('.channel-heading'),items=bar.querySelectorAll('.channel-list .channel-select');
    if(!heading)return show(false);
    const top=heading.getBoundingClientRect().top,last=items[Math.min(2,items.length-1)],bottom=last?last.getBoundingClientRect().bottom:heading.getBoundingClientRect().bottom;
    show(event.clientY>=top&&event.clientY<=bottom+4);
  });
  bar.addEventListener('mouseleave',()=>show(false));
})();
