// A 24/7 stream's «＋ Додати музику»: the studio's music library to hear and take, or a file of one's own (user,
// 2 December 2026: «щоб там просто тикати і вибирати музику»). The library fills from YouTube Studio's «Фонотека» through
// Multi Bot's button «→ VideoKey» (backend/music_library.py import_download).
async function placeStreamMusic(asset,pid,layerId,title){
  if(!asset||state.project?.id!==pid)return;
  const target=layers().find(item=>item.id===layerId);
  if(!target)throw new Error('Доріжка більше недоступна.');
  if((target.clips||[]).length)throw new Error('Доріжка вже містить матеріал. Файл збережено в медіатеці.');
  const duration=Number(asset.duration);
  if(asset.kind!=='audio'||!Number.isFinite(duration)||duration<=0)throw new Error('Не вдалося визначити тривалість аудіо.');
  await action('add_clip',{layer_id:layerId,kind:'audio',asset_id:asset.id,start:0,duration,volume:1,title:title||asset.name},'Музику додано на таймлайн.');
}

function openStreamMusicPicker(anchor,pid,layerId,pickFile){
  document.querySelector('.stream-music-picker')?.closeMenu?.();
  const panel=document.createElement('div');panel.className='stream-music-picker';panel.setAttribute('role','dialog');panel.setAttribute('aria-label','Бібліотека музики');
  const head=document.createElement('div');head.className='stream-music-head';
  const title=document.createElement('strong');title.textContent='Бібліотека музики';
  const own=document.createElement('button');own.type='button';own.className='stream-music-file';own.textContent='З файлу…';
  head.append(title,own);
  const list=document.createElement('div');list.className='stream-music-list';list.textContent='Завантажую…';
  const hint=document.createElement('p');hint.className='stream-music-hint';
  hint.textContent='Більше музики: YouTube Studio, «Фонотека», кнопка «→ VideoKey» біля треку.';
  panel.append(head,list,hint);document.body.append(panel);
  const box=anchor.getBoundingClientRect();
  panel.style.left=Math.max(8,Math.min(box.left,innerWidth-panel.offsetWidth-8))+'px';
  panel.style.top=(box.bottom+6+panel.offsetHeight>innerHeight?Math.max(8,box.top-panel.offsetHeight-6):box.bottom+6)+'px';
  let audio=null,playing=null;
  const PLAY='<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="m7 4 9 6-9 6Z"/></svg>',PAUSE='<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M6 4h3v12H6zM11 4h3v12h-3z"/></svg>';
  const clock=s=>{s=Math.max(0,Math.round(Number(s)||0));return `${Math.floor(s/60)}:${String(s%60).padStart(2,'0')}`;};
  const silence=()=>{if(audio){audio.pause();audio.removeAttribute('src');audio.load();audio=null;}if(playing){playing.innerHTML=PLAY;playing.classList.remove('playing');playing=null;}};
  const close=()=>{silence();panel.remove();document.removeEventListener('pointerdown',outside,true);document.removeEventListener('keydown',escape,true);};
  const outside=event=>{if(!panel.contains(event.target)&&event.target!==anchor)close();};
  const escape=event=>{if(event.key==='Escape'){event.stopPropagation();close();}};
  panel.closeMenu=close;
  document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',escape,true);
  own.addEventListener('click',()=>{close();pickFile();});
  channelSoundCatalog().then(data=>{
    if(!panel.isConnected)return;
    const rows=(data.music_library||[]).filter(row=>!row.vocals);
    list.textContent='';
    if(!rows.length){list.textContent='Бібліотека поки порожня.';return;}
    let heading=null;
    for(const row of rows){
      if(row.category!==heading){heading=row.category;const h=document.createElement('div');h.className='stream-music-group';h.textContent=heading[0].toUpperCase()+heading.slice(1);list.append(h);}
      const item=document.createElement('div');item.className='stream-music-track';
      const play=document.createElement('button');play.type='button';play.className='sound-preview';play.innerHTML=PLAY;play.setAttribute('aria-label',`Прослухати: ${row.title}`);
      const name=document.createElement('span');name.className='stream-music-name';name.textContent=row.title;name.title=`${row.title}, ${row.artist}`;
      const artist=document.createElement('small');artist.textContent=row.artist;
      const time=document.createElement('small');time.className='stream-music-time';time.textContent=clock(row.seconds);
      const take=document.createElement('button');take.type='button';take.className='stream-music-take';take.textContent='Додати';
      play.addEventListener('click',async()=>{
        if(playing===play){silence();return;}
        silence();audio=new Audio(row.preview_url);audio.volume=.5;playing=play;play.innerHTML=PAUSE;play.classList.add('playing');
        audio.addEventListener('ended',silence);
        try{await audio.play();}catch{silence();status('Не вдалося прослухати трек.',true);}
      });
      take.addEventListener('click',async()=>{
        panel.querySelectorAll('button').forEach(button=>button.disabled=true);take.textContent='Додаю…';
        try{
          const result=await api(`/api/projects/${encodeURIComponent(pid)}/assets/from-library`,'POST',{id:row.id});
          if(state.project?.id!==pid)return;
          await refreshCurrentProject();
          close();
          await placeStreamMusic(result.asset,pid,layerId,row.title);
          if(row.attribution)status(`Трек «${row.title}» під ліцензією CC BY: вкажіть автора (${row.artist}) в описі трансляції.`);
        }catch(error){status(error.message,true);if(panel.isConnected){panel.querySelectorAll('button').forEach(button=>button.disabled=false);take.textContent='Додати';}}
      });
      item.append(play,name,artist,time,take);list.append(item);
    }
  }).catch(()=>{if(panel.isConnected)list.textContent='Не вдалося прочитати бібліотеку.';});
}
