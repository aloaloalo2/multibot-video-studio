// Pills above the sidebar's round buttons, each with one round play for everything it counts (user, 2 December 2026):
// «4 проєкти на паузі» while episodes of any channel wait for play (the play resumes them all, as each card's own play
// does), and «2 експорти зупинено» while exports stopped half way (the play starts them all again, as the card's
// «Експорт зупинився · Продовжити» does; they stand in the one export queue).
(function(){
  const plural=(n,one,few,many)=>{const t=n%10,h=n%100;return t===1&&h!==11?one:t>=2&&t<=4&&(h<12||h>14)?few:many;};
  const PILLS=[
    {key:'projects',resume:'/api/paused-projects/resume',title:'Продовжити всі',aria:'Продовжити всі проєкти на паузі',
      text:n=>`${n} ${plural(n,'проєкт','проєкти','проєктів')} на паузі`,tip:item=>item.name},
    {key:'exports',resume:'/api/stopped-exports/resume',title:'Продовжити всі експорти',aria:'Продовжити всі зупинені експорти',
      // «зупинено» fits the sidebar's width up to nine; «зупинилися» was cut with an ellipsis already at two
      text:n=>`${n} ${plural(n,'експорт','експорти','експортів')} зупинено`,
      tip:item=>`${item.name} · ${Math.round(Number(item.progress)||0)}%`},
  ];
  let box=null,busy=false;
  function ensure(){
    if(box)return box;
    const bottom=document.querySelector('#channel-sidebar .sidebar-bottom');if(!bottom)return null;
    box=document.createElement('div');box.className='paused-pills';box.hidden=true;
    for(const kind of PILLS){
      const pill=document.createElement('div');pill.className='paused-pill';pill.dataset.kind=kind.key;pill.hidden=true;
      pill.innerHTML=`<span class="paused-pill-text"></span><button type="button" class="production-control paused-pill-play" title="${kind.title}" aria-label="${kind.aria}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 10 7-10 7z" fill="currentColor"/></svg></button>`;
      const button=pill.querySelector('button');
      button.addEventListener('click',async()=>{
        button.disabled=true;busy=true;
        try{const result=await api(kind.resume,'POST',{});
          if(result.errors?.length)status(result.errors.join(' · '),true);
        }catch(error){status(error.message,true);}
        finally{
          button.disabled=false;busy=false;refresh();
          if(typeof refreshProjects==='function')refreshProjects();
          if(kind.key==='exports'&&typeof pollOverviewExports==='function')pollOverviewExports(true);
        }
      });
      box.append(pill);
    }
    bottom.before(box);
    return box;
  }
  async function refresh(){
    if(document.hidden||busy)return;
    const holder=ensure();if(!holder)return;
    try{
      const answer=await api('/api/paused-projects');
      let shown=0;
      for(const kind of PILLS){
        const items=answer[kind.key]||[],pill=holder.querySelector(`[data-kind="${kind.key}"]`);
        pill.hidden=!items.length;if(items.length)shown++;
        const text=kind.text(items.length),label=pill.querySelector('.paused-pill-text');
        if(label.textContent!==text)label.textContent=text;
        pill.title=items.map(kind.tip).join('\n');
      }
      holder.hidden=!shown;
    }catch{}
  }
  window.refreshPausedPill=refresh;
  document.addEventListener('DOMContentLoaded',()=>{refresh();setInterval(refresh,20000);});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
})();
