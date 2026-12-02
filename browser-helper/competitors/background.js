// Content scripts cannot reach the studio's localhost from youtube.com; the service worker can (host_permissions).
const STUDIO = 'http://127.0.0.1:8770';
chrome.runtime.onMessage.addListener((message, _sender, reply) => {
  if (message?.type !== 'add-competitor') return false;
  fetch(STUDIO + '/api/competitors', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url: message.url})
  }).then(async response => {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { reply({ok: false, error: data.error || 'Студія відмовила (' + response.status + ')'}); return; }
    const row = (data.competitors || []).find(item => item.url === message.url || item.source_url === message.url) || null;
    reply({ok: true, name: row?.name || ''});
  }).catch(() => reply({ok: false, error: 'Студія не відповідає. Запустіть VideoKey Studio.'}));
  return true;
});
