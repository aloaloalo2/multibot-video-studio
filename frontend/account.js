// The VideoKey account (user, 5 December 2026: «логінитись… щоб можна було»): a sign-in screen over the studio while
// it has no account with a subscription, and an «Акаунт VideoKey» section in the settings with the email and sign-out.
(function(){
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  async function call(path,body){
    const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    const data=await r.json().catch(()=>({}));
    if(!r.ok)throw new Error(data.error||'Не вдалося зв’язатися зі студією.');
    return data;
  }
  function until(a){return a.lifetime?'безстроково':a.until?'до '+new Date(a.until).toLocaleDateString('uk-UA'):'';}

  function gate(a,byHand){
    let box=document.getElementById('account-gate');
    if(a.allowed){box?.remove();return;}
    if(!box){box=document.createElement('div');box.id='account-gate';box.className='account-gate';document.body.appendChild(box);}
    const signedNoPlan=a.email&&!a.active;
    box.innerHTML=`<form class="account-card" novalidate>
      <img src="/videokey-logo.svg" alt="VideoKey Studio" class="account-logo">
      <h2>${signedNoPlan?'Потрібна підписка':'Увійдіть у свій акаунт'}</h2>
      ${signedNoPlan?`<p class="account-text">Акаунт ${esc(a.email)} без активної підписки. Оформіть її в кабінеті на сайті й натисніть «Перевірити».</p>
        <div class="account-actions"><a class="primary account-link" href="${esc(a.server)}/account" target="_blank" rel="noopener">Відкрити кабінет</a><button type="button" class="secondary" data-check>Перевірити</button></div>
        <button type="button" class="account-switch" data-logout>Увійти в інший акаунт</button>`
      :`<label>Пошта<input name="email" type="email" autocomplete="email" required></label>
        <label>Пароль<input name="password" type="password" autocomplete="current-password" required></label>
        <button class="primary" type="submit">Увійти</button>
        <p class="account-text">Ще немає акаунта? <a href="${esc(a.register_url)}" target="_blank" rel="noopener">Зареєструйтесь на сайті VideoKey</a>.</p>`}
      <p class="account-note" role="alert"></p></form>`;
    const form=box.querySelector('form'),note=box.querySelector('.account-note');
    if(byHand){const close=document.createElement('button');close.type='button';close.className='account-switch';close.textContent='Закрити';close.onclick=()=>box.remove();form.appendChild(close);}
    const run=async fn=>{note.textContent='';form.querySelectorAll('button').forEach(b=>b.disabled=true);
      try{const next=await fn();gate(next,byHand);if(next.allowed){if(byHand){fillAccountSection();}else location.reload();}else if(next.email&&!next.active)note.textContent='Підписка ще не активна.';}
      catch(e){note.textContent=e.message;}finally{form.querySelectorAll('button').forEach(b=>b.disabled=false);}};
    form.addEventListener('submit',e=>{e.preventDefault();run(()=>call('/api/account/login',{email:form.email.value,password:form.password.value}));});
    box.querySelector('[data-check]')?.addEventListener('click',()=>run(async()=>{return call('/api/account/refresh',{});}));
    box.querySelector('[data-logout]')?.addEventListener('click',()=>run(()=>call('/api/account/logout',{})));
    form.querySelector('input')?.focus();
  }

  window.accountMarkup=()=>`<section class="settings-section" id="account-section"><h3>Акаунт VideoKey</h3><p id="account-state" class="extension-state">Перевіряю…</p><div class="claude-login-buttons"><button id="account-login" class="primary" type="button" hidden>Увійти</button><button id="account-logout" class="secondary" type="button" hidden>Вийти з акаунта</button></div></section>`;
  window.fillAccountSection=async()=>{
    const box=document.getElementById('account-state');if(!box)return;
    const a=await call('/api/account').catch(()=>null);if(!a){box.textContent='Не вдалося прочитати акаунт.';return;}
    box.textContent=a.email?`${a.email} · ${a.active?'підписка активна '+until(a):'підписки немає'}`:'Ви не ввійшли.';
    const out=document.getElementById('account-logout');out.hidden=!a.email;
    const login=document.getElementById('account-login');login.hidden=!!(a.email&&a.active);
    login.onclick=()=>gate({...a,allowed:false},true);
    out.onclick=async()=>{if(!confirm('Вийти з акаунта VideoKey на цьому комп’ютері?'))return;gate(await call('/api/account/logout',{}));fillAccountSection();};
  };
  call('/api/account').then(gate).catch(()=>{});
})();
