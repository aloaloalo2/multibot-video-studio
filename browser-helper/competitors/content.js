// A «+ у конкуренти» button on YouTube: beside «Підписатися» on a channel page, on video cards and beside the author on a
// watch page (user, 3 December 2026). It sends the channel's address to the studio; YouTube's markup changes now and then,
// so every place is found by what it holds (a channel link), not by one fragile selector.
(() => {
  const LABEL = '+ у конкуренти';
  const CARDS = 'ytd-rich-item-renderer,ytd-video-renderer,ytd-compact-video-renderer,ytd-grid-video-renderer,yt-lockup-view-model,ytd-playlist-video-renderer';

  const channelUrl = href => {
    try {
      const url = new URL(href, location.origin);
      if (url.hostname !== 'www.youtube.com') return null;
      const parts = url.pathname.split('/').filter(Boolean);   // a handle may hold letters like «é»: it stays percent-encoded
      if (parts[0] && /^@[^\s/?#]{1,300}$/.test(parts[0])) return 'https://www.youtube.com/' + parts[0];
      if (parts[0] === 'channel' && /^UC[\w-]{22}$/.test(parts[1] || '')) return 'https://www.youtube.com/channel/' + parts[1];
    } catch {}
    return null;
  };
  const channelLink = root => [...root.querySelectorAll('a[href]')].map(a => channelUrl(a.getAttribute('href'))).find(Boolean) || null;

  function press(button, url) {
    if (button.dataset.state === 'busy') return;
    const before = button.textContent;
    button.dataset.state = 'busy'; button.textContent = '…';
    let finished = false;
    const finish = (state, text) => {
      if (finished) return; finished = true;
      button.dataset.state = state; button.textContent = text; button.title = state === 'error' ? text : '';
      setTimeout(() => { button.dataset.state = ''; button.textContent = before; button.title = ''; }, state === 'error' ? 4500 : 3000);
    };
    try {
      chrome.runtime.sendMessage({type: 'add-competitor', url}, answer => {
        if (chrome.runtime.lastError || !answer) finish('error', 'Студія не відповідає');
        else if (answer.ok) finish('done', '✓ Додано');
        else finish('error', answer.error || 'Не вдалося');
      });
    } catch { finish('error', 'Перезавантажте сторінку'); }
  }
  function make(url, mini) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'vk-comp' + (mini ? ' vk-mini' : ''); button.textContent = mini ? '+ конкурент' : LABEL;
    button.dataset.vk = url;
    button.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); press(button, url); }, true);
    return button;
  }

  function channelHeader() {
    const url = channelUrl(location.href); if (!url) return;
    // the row that holds «Підписатися» (a flex row), else the block around it
    const row = document.querySelector('yt-flexible-actions-view-model .ytFlexibleActionsViewModelActionRow')
      || document.querySelector('yt-flexible-actions-view-model,#subscribe-button,ytd-c4-tabbed-header-renderer #buttons');
    if (!row || document.querySelector('.vk-comp[data-where=header]')) return;
    const button = make(url, false); button.dataset.where = 'header';
    if (row.matches('.ytFlexibleActionsViewModelActionRow')) row.append(button); else row.after(button);
  }
  function watchOwner() {
    if (location.pathname !== '/watch') return;
    const owner = document.querySelector('ytd-watch-metadata #owner,#owner ytd-video-owner-renderer,#owner');
    if (!owner || owner.querySelector('.vk-comp')) return;
    const url = channelLink(owner); if (!url) return;
    (owner.querySelector('#subscribe-button')?.parentElement || owner).append(make(url, false));
  }
  function cards() {
    for (const card of document.querySelectorAll(CARDS)) {
      if (card.parentElement?.closest(CARDS)) continue;   // the home page nests a lockup inside a rich item: one button per video
      if (card.querySelector(':scope .vk-comp')) continue;
      const url = channelLink(card); if (!url) continue;
      const host = card.querySelector('ytd-thumbnail,yt-thumbnail-view-model,a#thumbnail,.yt-lockup-view-model__content-image') || card;
      host.classList.add('vk-host'); host.append(make(url, true));
    }
  }
  let queued = false;
  const scan = () => { queued = false; channelHeader(); watchOwner(); cards(); };
  new MutationObserver(() => { if (!queued) { queued = true; setTimeout(scan, 400); } }).observe(document.documentElement, {childList: true, subtree: true});
  scan();
})();
