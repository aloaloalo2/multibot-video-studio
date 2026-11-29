function channelHeyGenAvatars(channel){
  const section=document.createElement('details');
  section.className='channel-settings-group heygen-avatar-gallery';
  section.innerHTML=`<summary><span class="heygen-avatar-cover heygen-avatar-badge">${channelSettingsIcon('hero')}</span><span><strong class="heygen-avatar-brand"><img src="/heygen-symbol.png" alt="" width="15" height="15">HeyGen</strong><small>Мій аватар не вибрано</small></span><svg class="channel-settings-chevron" viewBox="0 0 20 20" aria-hidden="true"><path d="m7 4 6 6-6 6"/></svg></summary>`;
  const body=document.createElement('div');
  body.className='channel-settings-group-body';
  section.append(body);
  const endpoint=`/api/channels/${encodeURIComponent(channel.id)}/heygen-avatars`;
  const galleryTitle=section.querySelector('summary');
  const badge=galleryTitle.querySelector('.heygen-avatar-badge');
  const summary=galleryTitle.querySelector('small');
  const primary=document.createElement('button');
  primary.type='button';primary.className='heygen-avatar-primary';
  const groups=document.createElement('div');
  const selectionField=document.createElement('input');
  selectionField.type='hidden';
  body.append(selectionField,primary,groups);
  let selected=channel.settings?.heygen_avatar||null, preview=null, badgeUrl=null;
  // the chosen avatar's picture comes from the studio's own copy, made once (backend heygen_avatars.cached_photo)
  const cachedPhoto=avatar=>avatar?.id?`/api/channels/${encodeURIComponent(channel.id)}/heygen-avatar-photo?id=${encodeURIComponent(avatar.id)}`:null;
  // opening the card shows HeyGen's avatars at once, the chosen one open with its looks and the chosen look marked
  // (user, 25 November 2026: «нажав на Хейген… має відкритися одразу… які вигляди він має. І вибраний має показуватись»);
  // the list still loads only when the card is opened
  let browsing=true, initialAvatarId=selected?.id;
  section.avatarSelection=()=>selected;
  section.avatarPreview=()=>preview;

  function addPhoto(cover, url, loading='lazy'){
    if(!url)return;
    const photo=document.createElement('img');
    photo.alt='';photo.loading=loading;photo.decoding='async';photo.referrerPolicy='no-referrer';
    photo.addEventListener('error',()=>photo.remove(),{once:true});
    photo.src=url;
    cover.append(photo);
  }

  function portrait(parent, avatar){
    const cover=document.createElement('span');
    cover.className='heygen-avatar-cover';
    cover.innerHTML=channelSettingsIcon('hero');
    addPhoto(cover,avatar.preview_image_url);
    const name=document.createElement('strong');
    name.textContent=avatar.name||'Без назви';
    parent.append(cover,name);
    return cover;
  }

  function showLarge(look){
    const dialog=document.createElement('dialog'), close=document.createElement('button'), photo=document.createElement('img'), name=document.createElement('p');
    dialog.className='heygen-avatar-large';
    close.type='button';close.className='heygen-avatar-large-close';close.setAttribute('aria-label','Закрити');
    close.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>';
    photo.alt=look.name||'';photo.decoding='async';photo.referrerPolicy='no-referrer';photo.src=look.preview_image_url;
    name.textContent=look.name||'';
    const wait=document.createElement('span');
    wait.className='export-spinner heygen-avatar-large-wait';wait.setAttribute('aria-hidden','true');
    dialog.classList.add('is-loading');
    photo.addEventListener('load',()=>dialog.classList.remove('is-loading'),{once:true});
    photo.addEventListener('error',()=>{dialog.classList.remove('is-loading');name.textContent='HeyGen не віддав це фото.';},{once:true});
    dialog.append(close,wait,photo,name);
    close.addEventListener('click',()=>dialog.close());
    dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    document.body.append(dialog);dialog.showModal();
  }

  function showSelection(){
    // the picture beside «HeyGen» already shows the chosen avatar (user, 25 November 2026: «Мій аватар… прибери»)
    summary.textContent=selected?'':'Мій аватар не вибрано';summary.hidden=!!selected;
    if(badgeUrl!==preview){
      badgeUrl=preview;
      badge.querySelector('img')?.remove();
      addPhoto(badge,preview,'eager');
      section.dispatchEvent(new Event('heygen-avatar-preview',{bubbles:true}));
    }
    if(!selected)return;
    primary.replaceChildren();
    portrait(primary,{...selected,preview_image_url:preview});
    const name=primary.lastElementChild;
    const label=document.createElement('span'), note=document.createElement('small');
    note.textContent=selected.look?.name||'Образ не вибрано';
    label.append(name,note);primary.append(label);
  }

  function showBrowseMode(){
    primary.hidden=browsing;
    groups.hidden=!browsing;
    if(browsing&&section.open)loadAvatars();
  }

  function revealGallery(){
    if(!browsing||!section.open||!section.getClientRects().length)return;
    const panel=section.closest('.channel-settings-panel');
    const target=section.offsetHeight+16<=panel.clientHeight?section:galleryTitle;
    target.scrollIntoView({block:'nearest',inline:'nearest'});
  }

  // which other channels already have this avatar or this look (user, 29 November 2026: «якщо вже до когось прив'язаний
  // цей аватар, то хай це буде видно… таблетка… який канал»), read from the channels' own saved choice
  function usedBy(kind,id){
    if(!id)return [];
    return (state.channels||[]).filter(other=>other.id!==channel.id&&!other.disabled)
      .filter(other=>{const chosen=other.settings?.heygen_avatar;return kind==='look'?chosen?.look?.id===id:chosen?.id===id;})
      .map(other=>other.name||'Канал');
  }
  function usedPill(names){
    const pill=document.createElement('span');
    pill.className='heygen-avatar-used';
    pill.textContent=names.join(', ');
    pill.title=`Уже в каналі: ${names.join(', ')}`;
    return pill;
  }

  function avatarIdentity(avatar){
    return {id:avatar.id,name:avatar.name?.trim().slice(0,200)||'Без назви'};
  }

  function updateField(notify=false){
    selectionField.value=JSON.stringify([selected?.id,selected?.look?.id]);
    if(notify)selectionField.dispatchEvent(new Event('change',{bubbles:true}));
  }

  let requestedPreview=false,cachedProbe=Promise.resolve(false);
  section.loadSelectedPortrait=async()=>{
    if(!selected||preview||requestedPreview)return;
    requestedPreview=true;
    if(await cachedProbe&&preview||!selected){requestedPreview=false;return;}
    const id=selected.id;
    try{
      const {avatar}=await api(`${endpoint}/selected`);
      if(section.isConnected&&selected?.id===id&&avatar?.id===id&&!preview){
        preview=avatar.preview_image_url||null;
        showSelection();
      }
    }catch{} // Try the catalogue if this avatar has a cover there.
    if(section.isConnected&&selected?.id===id&&!preview)loadAvatars();
  };

  function pagedList(root, {groupId, row, empty, onFirstPage}){
    const list=document.createElement('div'), status=document.createElement('p'), more=document.createElement('button');
    list.className=groupId?'heygen-avatar-looks':'heygen-avatar-groups';
    status.className='heygen-avatar-status';status.setAttribute('role','status');
    more.type='button';more.className='secondary';more.hidden=true;
    root.append(list,status,more);
    let loaded=false, loading=false, token=null;
    const seen=new Set();
    const load=async()=>{
      if(loading)return;
      loading=true;more.hidden=true;
      status.classList.add('is-loading');
      status.innerHTML='<span class="export-spinner" aria-hidden="true"></span><span>Завантажуємо з HeyGen…</span>';
      const query=new URLSearchParams();
      if(groupId)query.set('group_id',groupId);
      if(token)query.set('token',token);
      try{
        const suffix=query.toString();
        const {items,next_token}=await api(suffix?`${endpoint}?${suffix}`:endpoint);
        if(!root.isConnected)return;
        for(const avatar of items){
          if(seen.has(avatar.id))continue;
          list.append(row(avatar));seen.add(avatar.id);
        }
        const firstPage=!loaded;
        token=next_token;loaded=true;
        status.classList.remove('is-loading');
        status.textContent=seen.size||token?'':empty;
        more.textContent='Показати ще';more.hidden=!token;
        if(firstPage)onFirstPage?.();
      }catch(error){
        if(!root.isConnected)return;
        status.classList.remove('is-loading');
        status.textContent=error.httpStatus===404&&error.message==='Невідомий запит'
          ?'Щоб підключити галерею HeyGen, перезапустіть VideoKey Studio.'
          :error.message;
        more.textContent='Повторити';more.hidden=false;
      }finally{loading=false;}
    };
    more.addEventListener('click',load);
    return ()=>{if(!loaded)load();};
  }


  const loadAvatars=pagedList(groups,{
    onFirstPage:revealGallery,
    row:avatar=>{
      const group=document.createElement('details'), title=document.createElement('summary');
      group.className='heygen-avatar-details';
      group.name='heygen-avatar-groups';
      portrait(title,avatar);group.append(title);
      {const names=usedBy('avatar',avatar.id);if(names.length)title.querySelector('strong')?.after(usedPill(names));}
      // an open avatar's name is an outlined pill: a click closes it and shows every avatar (user, 26 November 2026)
      group.addEventListener('toggle',()=>{title.title=group.open?'Вибрати інший аватар':'';});
      if(avatar.id===selected?.id&&avatar.preview_image_url&&!preview){
        preview=avatar.preview_image_url;
        showSelection();
      }
      const loadLooks=pagedList(group,{
        groupId:avatar.id,
        empty:'Для цього аватара HeyGen не повернув образів.',
        onFirstPage:()=>{if(group.open)revealGallery();},
        row:look=>{
          const card=document.createElement('div'), button=document.createElement('button'), zoom=document.createElement('button');
          card.className='heygen-avatar-look-card';
          button.type='button';button.className='heygen-avatar-look';
          const cover=portrait(button,look);
          cover.insertAdjacentHTML('beforeend','<span class="heygen-avatar-look-action" aria-hidden="true">Вибрати</span><span class="heygen-avatar-look-star" aria-hidden="true">★</span>');
          // a magnifier in the picture's top left corner shows the look large (user, 26 November 2026: «лупу… щоб я
          // нажав на неї і міг приблизити глянути на картинку»); it sits beside the choose button, not inside it
          zoom.type='button';zoom.className='heygen-avatar-zoom';
          zoom.title='Переглянути більше';zoom.setAttribute('aria-label',`Переглянути «${look.name||'образ'}» більше`);
          zoom.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5M10.5 8v5M8 10.5h5"/></svg>';
          zoom.hidden=!look.preview_image_url;
          zoom.addEventListener('click',()=>showLarge(look));
          card.append(button,zoom);
          {const names=usedBy('look',look.id);if(names.length)card.append(usedPill(names));}
          button.setAttribute('aria-pressed',String(selected?.id===avatar.id&&selected.look?.id===look.id));
          button.addEventListener('click',()=>{
            groups.querySelector('.heygen-avatar-look[aria-pressed=true]')?.setAttribute('aria-pressed','false');
            button.setAttribute('aria-pressed','true');
            preview=avatar.preview_image_url||(selected?.id===avatar.id?preview:null);
            selected={...avatarIdentity(avatar),look:avatarIdentity(look)};
            showSelection();updateField(true);
          });
          return card;
        }
      });
      group.addEventListener('toggle',()=>{
        if(group.open)loadLooks();
        revealGallery();
      });
      if(avatar.id===initialAvatarId){
        initialAvatarId=null;
        group.open=true;
      }
      return group;
    },
    empty:'У підключеному акаунті HeyGen немає власних аватарів.'
  });
  primary.addEventListener('click',()=>{
    browsing=true;
    showBrowseMode();
    (groups.querySelector('summary')||galleryTitle).focus({preventScroll:true});
    revealGallery();
  });
  section.addEventListener('toggle',()=>{
    if(!section.open)return;
    showBrowseMode();
    revealGallery();
  });
  // the studio's copy is tried as a picture (not fetch): the page's own <img> then reuses it instead of downloading
  // the 1.6 MB photo a second time, and HeyGen is asked for the portrait only when there is no copy
  cachedProbe=new Promise(resolve=>{
    const url=cachedPhoto(selected);if(!url)return resolve(false);
    const probe=new Image();
    probe.onload=()=>{if(!preview&&selected&&cachedPhoto(selected)===url){preview=url;showSelection();}resolve(true);};
    probe.onerror=()=>resolve(false);
    probe.src=url;
  });
  showSelection();showBrowseMode();updateField();
  return section;
}
