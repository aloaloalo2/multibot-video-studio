/* Saved competitor identities, independent of the channel settings form. */
function competitorAddress(item){
  const source=item.source_url||item.url||'';
  let title=source;
  try{title=decodeURI(source);}catch{}
  try{
    const url=new URL(source);
    if(!['youtube.com','www.youtube.com','m.youtube.com'].includes(url.hostname))return {label:'YouTube',title};
    const path=decodeURIComponent(url.pathname).replace(/^\/+|\/+$/g,'');
    return {label:path&&!path.startsWith('channel/')?path:'YouTube',title};
  }catch{return {label:'YouTube',title};}
}
function bindChannelCompetitors(channel,panel=document.querySelector('[data-settings-panel="competitors"]')){
  if(!panel)return;
  const root=document.createElement('section');root.className='settings-section channel-competitors';
  root.innerHTML='<p>Збережіть канали конкурентів для майбутнього пошуку ідей.</p><form class="competitor-add"><label><span class="sr-only">Посилання на канал конкурента</span><input type="text" inputmode="url" autocomplete="off" placeholder="https://www.youtube.com/@channel" aria-label="Посилання на канал конкурента" required></label><button type="submit" class="secondary">Додати</button></form><p class="competitor-feedback muted" role="status" aria-live="polite">Завантажуємо список…</p><div class="competitor-list"></div>';
  panel.append(root);
  const form=root.querySelector('form'),input=form.querySelector('input'),add=form.querySelector('button'),feedback=root.querySelector('.competitor-feedback'),list=root.querySelector('.competitor-list');
  const endpoint=`/api/channels/${channel.id}/competitors`;
  let busy=false,items=[];
  function render(){
    if(!root.isConnected)return;
    list.innerHTML=items.map(item=>{
      const image=typeof item.icon_url==='string'&&(/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(item.icon_url)||/^\/api\/channels\/[0-9a-f]{16}\/competitors\/UC[A-Za-z0-9_-]{22}\/icon\?v=[0-9a-f]{12}$/.test(item.icon_url))?`<img src="${item.icon_url}" alt="" width="36" height="36" loading="lazy" decoding="async">`:'<span class="competitor-avatar-placeholder" aria-hidden="true">▶</span>';
      const url=/^https:\/\/www\.youtube\.com\/channel\/UC[A-Za-z0-9_-]{22}$/.test(item.url)?item.url:'#';
      const address=competitorAddress(item);
      return `<div class="competitor-row">${image}<a href="${esc(url)}" target="_blank" rel="noopener noreferrer"><strong title="${esc(item.name)}">${esc(item.name)}</strong><small title="${esc(address.title)}">${esc(address.label)}</small></a><button type="button" class="icon-button competitor-remove" data-id="${esc(item.id)}" title="Видалити конкурента" aria-label="Видалити ${esc(item.name)}" ${busy?'disabled':''}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button></div>`;
    }).join('');
    list.querySelectorAll('.competitor-remove').forEach(button=>button.onclick=()=>mutate('DELETE',endpoint+'/'+encodeURIComponent(button.dataset.id)));
  }
  async function mutate(method,url,body){
    if(busy)return;busy=true;add.disabled=true;input.disabled=true;
    feedback.textContent=method==='POST'?'Отримуємо назву й логотип…':'Видаляємо…';render();
    try{
      const result=await api(url,method,body);
      if(!root.isConnected)return;
      items=result.competitors||[];feedback.textContent=items.length?'Збережено':'Додайте перший канал конкурента';
      if(method==='POST')input.value='';
    }catch(error){if(root.isConnected)feedback.textContent=error.message;}
    finally{busy=false;if(root.isConnected){add.disabled=false;input.disabled=false;render();}}
  }
  form.onsubmit=event=>{event.preventDefault();const url=input.value.trim();if(url)mutate('POST',endpoint,{url});};
  add.disabled=true;input.disabled=true;
  // the list loads when its panel is first shown: its 77 pictures are not needed on every opening of the settings
  const load=()=>api(endpoint).then(result=>{if(!root.isConnected)return;items=result.competitors||[];feedback.textContent=items.length?'':'Додайте перший канал конкурента';render();}).catch(error=>{if(root.isConnected)feedback.textContent=error.message;}).finally(()=>{if(root.isConnected){add.disabled=false;input.disabled=false;}});
  if(!panel.hidden)load();else panel.addEventListener('settings-panel-shown',load,{once:true});
}

// «Зараз у тренді» has its own round button with the competitors (user, 29 November 2026: «додай кнопку круглу конкуренти
// без текста»): the same list as the channel's settings, for the channel picked in the window
function openCompetitorsWindow(preferred=''){
  const channels=(state.channels||[]).filter(channel=>!channel.disabled);
  if(!channels.length)return;
  const first=channels.find(channel=>channel.id===preferred)||channels[0];
  modal('Конкуренти',`<div class="competitors-window"><label class="competitors-channel"><span class="sr-only">Канал</span><select aria-label="Канал">${channels.map(channel=>`<option value="${esc(channel.id)}" ${channel.id===first.id?'selected':''}>${esc(channel.name)}</option>`).join('')}</select></label><div class="competitors-window-list"></div></div>`,[]);
  const body=$('modal-body'),select=body.querySelector('select'),holder=body.querySelector('.competitors-window-list');
  const show=()=>{holder.replaceChildren();bindChannelCompetitors(channels.find(channel=>channel.id===select.value)||first,holder);};
  select.onchange=show;show();
}
