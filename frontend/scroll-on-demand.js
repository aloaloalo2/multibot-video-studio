document.addEventListener('scroll', (event) => {
  const area = event.target;
  if (!(area instanceof Element) || !area.classList.contains('channel-overview')) return;
  area.classList.add('is-scrolling');
  clearTimeout(area.scrollbarHideTimer);
  area.scrollbarHideTimer = setTimeout(() => area.classList.remove('is-scrolling'), 900);
}, true);
