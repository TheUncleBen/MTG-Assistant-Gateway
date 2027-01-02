from __future__ import annotations

PLACES = r"""() => {
  const KEEP_OUT = 'svg, header.topbar, .topbar, .tabbar, nav, .avatar, [class*=avatar]';
  const HIDDEN = '[hidden], .sr-only, details:not([open]) > :not(summary)';
  const seen = (e) => { const c = getComputedStyle(e);
    return e.getClientRects().length > 0 && c.visibility !== 'hidden' && !e.closest(HIDDEN); };
  const out = [];
  for (const e of document.querySelectorAll('body *')) {
    if (e instanceof SVGElement || e.closest(KEEP_OUT)) continue;
    const holds = [...e.children].some((k) => k.matches('img, .ph, .img-fallback, .thumb'));
    const is = e.matches('img, .ph, .img-fallback, .thumb, .pic, .cover') ||
      getComputedStyle(e).aspectRatio !== 'auto' || /url\(/.test(e.style.backgroundImage) ||
      (e.matches('button, a, span') && holds && !e.innerText.trim());
    if (!is || !seen(e)) continue;
    const r = e.getBoundingClientRect();
    if (r.width >= 24 && r.height >= 24) out.push(e);
  }
  return out;
}"""

MARK = (
    "() => { const list = ("
    + PLACES
    + """)();
  for (const e of list) { const r = e.getBoundingClientRect();
    e.setAttribute('data-w0', [r.width, r.height].join(',')); }
  return list.length; }"""
)

CHANGED = r"""(most) => {
  const out = new Map();
  const n = (e) => e ? e.tagName.toLowerCase() + '.' + [...e.classList].slice(0, 3).join('.') : '';
  for (const e of document.querySelectorAll('[data-w0]')) {
    const [w, h] = e.getAttribute('data-w0').split(',').map(Number), r = e.getBoundingClientRect();
    const tile = e.matches('ul.decklist.grid .thumb') && e.closest('li').getBoundingClientRect().width - 2;
    if (Math.abs(r.width - (tile || w)) <= most && Math.abs(r.height - h) <= most) continue;
    const f = {el: n(e.parentElement) + ' > ' + n(e), was: [w, h].map(Math.round),
      now: [r.width, r.height].map(Math.round)};
    out.set(JSON.stringify(f), f);
  }
  return [...out.values()];
}"""

LOADED = r"""([src, every]) => {
  let k = 0;
  for (const p of document.querySelectorAll('.ph:not(.img-fallback), span.thumb:not([style])')) {
    if (p.closest('.fm-post, ul.decklist') || !p.getClientRects().length || k++ % every) continue;
    const i = document.createElement('img');
    i.alt = '';
    i.src = src;
    i.className = p.matches('.thumb') ? 'thumb' : p.parentElement.matches('.deckview .c.custom') ? 'pic' : '';
    p.replaceWith(i);
  }
}"""

FAILED = r"""() => {
  for (const i of document.querySelectorAll('main img, .cardview img, .printpick img, .card img'))
    if (!i.matches('.av, .img-broken')) i.dispatchEvent(new Event('error'));
}"""

WORDS_OUT = r"""() => {
  const out = [];
  for (const p of document.querySelectorAll('.ph, .img-fallback')) {
    if (p.closest('.fm-post') || !p.getClientRects().length || p.matches('.img-fallback-mini')) continue;
    const up = p.parentElement;
    const b = (up.matches('.pic, .c, .gf-card, .ppimg, .thumbbtn') ? up : p).getBoundingClientRect();
    const w = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    for (let t = w.nextNode(); t; t = w.nextNode()) {
      const g = document.createRange();
      g.selectNodeContents(t);
      const r = g.getBoundingClientRect();
      if (!t.data.trim() || !r.width) continue;
      const over = [b.left - r.left, r.right - b.right, b.top - r.top, r.bottom - b.bottom].map(Math.round);
      if (Math.max(...over) > 1) out.push({text: t.data.trim().slice(0, 60), over});
    }
  }
  return out;
}"""
