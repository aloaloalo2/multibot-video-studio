function studioWordBlacklistMarkup(){
  return `<section class="settings-section studio-word-blacklist" id="studio-word-blacklist"><h3><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/></svg>Чорний список слів</h3><p>Для сценаріїв і зачинів усіх каналів. Кожен запис з нового рядка. Попередні заборонені форми слів збережено.</p><label><span class="sr-only">Заборонені слова й фрази</span><textarea id="studio-word-blacklist-input" rows="4" placeholder="Слово або фраза" aria-label="Чорний список слів" spellcheck="false" disabled></textarea></label><p id="studio-word-blacklist-feedback" role="status" aria-live="polite"></p></section>`;
}
function studioBlacklistEntries(value){
  const seen=new Set();return value.split(/\r?\n/).map(line=>line.trim().normalize('NFC').replace(/\s+/g,' ')).filter(line=>{const key=line.toLowerCase().replace(/ё/g,'е').replace(/’/g,"'");if(!key||seen.has(key))return false;seen.add(key);return true;});
}
async function fillStudioWordBlacklist(){
  const input=$('studio-word-blacklist-input'),note=$('studio-word-blacklist-feedback');
  try{
    const data=await api('/api/settings');if(!input.isConnected)return;
    if(!Object.prototype.hasOwnProperty.call(data.settings,'word_blacklist')){input.dataset.unavailable='1';note.textContent='Буде доступно після безпечного перезапуску студії.';return;}
    const entries=data.settings.word_blacklist||[];
    input.value=Array.isArray(entries)?entries.join('\n'):String(entries);input.dataset.saved=JSON.stringify(studioBlacklistEntries(input.value));input.disabled=false;
  }catch(error){if(input.isConnected)note.textContent=error.message;}
}
async function saveStudioWordBlacklist(){
  const input=$('studio-word-blacklist-input');if(!input)return;
  if(input.disabled){if(input.dataset.unavailable==='1')return;throw Error('Не вдалося прочитати чорний список. Відкрийте налаштування ще раз.');}
  const entries=studioBlacklistEntries(input.value);if(JSON.stringify(entries)===input.dataset.saved)return;
  try{
    const data=await api('/api/settings','PATCH',{settings:{word_blacklist:entries}});
    if(input.isConnected){input.value=data.settings.word_blacklist.join('\n');input.dataset.saved=JSON.stringify(data.settings.word_blacklist);}
  }catch(error){if(input.isConnected)$('studio-word-blacklist-feedback').textContent=error.message;throw error;}
}

// «👌 N днів» beside the channels: can be switched off (user, 3 December 2026)
function studioRunwayMarkup(){
  return `<section class="settings-section" id="studio-runway"><h3>Запас роликів</h3><label class="studio-runway-toggle"><input type="checkbox" id="studio-runway-input" disabled> Показувати біля каналу «👌 N днів»: на скільки днів уперед заплановані ролики</label></section>`;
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
