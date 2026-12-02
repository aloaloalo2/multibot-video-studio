// A pill above the sidebar's round buttons while any episode of any channel waits for play: «4 проєкти на паузі» and
// one round play that resumes them all, as each card's own play does (user, 2 December 2026).
(function(){
  const word=n=>{const t=n%10,h=n%100;return t===1&&h!==11?'проєкт':t>=2&&t<=4&&(h<12||h>14)?'проєкти':'проєктів';};
  let pill=null,busy=false;
  function ensure(){
    if(pill)return pill;
    const bottom=document.querySelector('#channel-sidebar .sidebar-bottom');if(!bottom)return null;
    pill=document.createElement('div');pill.className='paused-pill';pill.hidden=true;
    pill.innerHTML='<span class="paused-pill-text"></span><button type="button" class="production-control paused-pill-play" title="Продовжити всі" aria-label="Продовжити всі проєкти на паузі"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 10 7-10 7z" fill="currentColor"/></svg></button>';
    bottom.before(pill);
    pill.querySelector('button').addEventListener('click',async()=>{
      const button=pill.querySelector('button');button.disabled=true;busy=true;
      try{const result=await api('/api/paused-projects/resume','POST',{});
        if(result.errors?.length)status(result.errors.join(' · '),true);
      }catch(error){status(error.message,true);}
      finally{button.disabled=false;busy=false;refresh();if(typeof refreshProjects==='function')refreshProjects();}
    });
    return pill;
  }
  async function refresh(){
    if(document.hidden||busy)return;
    const box=ensure();if(!box)return;
    try{
      const {projects=[]}=await api('/api/paused-projects');
      box.hidden=!projects.length;
      const text=`${projects.length} ${word(projects.length)} на паузі`;
      const label=box.querySelector('.paused-pill-text');if(label.textContent!==text)label.textContent=text;
      box.title=projects.map(p=>p.name).join('\n');
    }catch{}
  }
  window.refreshPausedPill=refresh;
  document.addEventListener('DOMContentLoaded',()=>{refresh();setInterval(refresh,20000);});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
})();
