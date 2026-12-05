// «Встановити програму» at the foot of the sidebar, only in a browser on a Mac where VideoKey Studio.app is not
// installed (user, 5 December 2026: «якщо людина захоче встановити цю програму… якусь кнопку»). The server builds the
// app from the studio's desktop/ folder, puts it into «Програми» and opens it (backend/desktop_app.py); the button shows
// the step while it works and why it stopped when it fails.
(function(){
  if(/Electron/i.test(navigator.userAgent))return;   // the app itself never offers to install the app
  const ICON='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14"/></svg>';
  let box=null,timer=0;
  function ensure(){
    if(box)return box;
    const bottom=document.querySelector('#channel-sidebar .sidebar-bottom');if(!bottom)return null;
    box=document.createElement('button');box.type='button';box.className='desktop-install outline';box.hidden=true;
    box.innerHTML=`${ICON}<span class="desktop-install-text">Встановити програму</span>`;
    box.addEventListener('click',async()=>{
      box.disabled=true;
      try{paint(await api('/api/desktop-app/install','POST',{}));}
      catch(error){status(error.message,true);box.disabled=false;}
    });
    bottom.before(box);return box;
  }
  function paint(data){
    const button=ensure();if(!button)return;
    const job=data.job||{},running=job.status==='running';
    button.hidden=!data.supported||(data.installed&&!running);
    button.disabled=running;button.classList.toggle('working',running);
    button.querySelector('.desktop-install-text').textContent=running?`${job.step||'Встановлюємо'}…`:job.status==='failed'?'Спробувати ще раз':'Встановити програму';
    button.title=job.status==='failed'?`Не вдалося: ${job.error}`:running?'Програма встановлюється, це кілька хвилин':'Встановити VideoKey Studio як програму для Mac: своє вікно та значок у Dock';
    clearTimeout(timer);if(running)timer=setTimeout(refresh,2000);
    if(job.status==='done'&&data.installed)status('Програму VideoKey Studio встановлено й відкрито.');
  }
  async function refresh(){try{paint(await api('/api/desktop-app'));}catch{}}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',refresh);else refresh();
})();
