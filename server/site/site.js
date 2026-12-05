// Shared by the site's pages: JSON requests to the account server and the sign-in and sign-up forms.
async function api(path, body) {
  const response = await fetch(path, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(data.error || 'Сервер не відповів. Спробуйте ще раз.'), {status: response.status});
  return data;
}

function bindForm(id, path) {
  const form = document.getElementById(id), note = form.querySelector('.note'), button = form.querySelector('button');
  form.addEventListener('submit', async event => {
    event.preventDefault();
    note.textContent = '';
    button.setAttribute('aria-disabled', 'true');
    try {
      await api(path, {email: form.email.value, password: form.password.value});
      const next = new URLSearchParams(location.search).get('next');
      location.href = next && next.startsWith('/') && !next.startsWith('//') ? next : '/account';
    } catch (error) {
      note.textContent = error.message;
    } finally {
      button.removeAttribute('aria-disabled');
    }
  });
}

// the header's line once the page moves, and sections that rise into view
(() => {
  const top = document.querySelector('.top');
  if (top) { const set = () => top.classList.toggle('scrolled', scrollY > 8); set(); addEventListener('scroll', set, {passive: true}); }
  const items = document.querySelectorAll('.reveal');
  if (!('IntersectionObserver' in window)) { items.forEach(el => el.classList.add('in')); return; }
  const seen = new IntersectionObserver(entries => entries.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); seen.unobserve(e.target); } }), {rootMargin: '0px 0px -8% 0px'});
  items.forEach(el => seen.observe(el));
})();
