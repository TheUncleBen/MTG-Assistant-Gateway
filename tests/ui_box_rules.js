  const LONE_SKIP = '#back, .backcap, .ui-back, .back-link, .bx, .close, [aria-label^="Close"], .kebab, .menu *, .ctxmenu *, table *, li *, .ui-row *, .yrow *, .tabbar *, .ui-seg *, .sizeseg *, .segc *, .budget *, .hubseg *, [role=tablist] *, .msel-btn, .toast *, .ui-empty *, [role=option], [role^=menuitem]';
  const boxButton = (host, seen) => {
    const moved = [];
    const back = () => moved.forEach(([e, y]) => e.scrollTo({ top: y, behavior: 'instant' }));
    try { return boxButtonAt(host, seen, moved); } finally { back(); }
  };
  const viewOfList = (b, host) => {
    const list = host.querySelector(':scope > #scroll');
    return host.id === 'card' && b.id === 'viewbtn' && b.textContent.trim() === 'Pictures' && !!list && b.getBoundingClientRect().bottom <= list.getBoundingClientRect().top + 1;
  };
  const boxButtonAt = (host, seen, moved) => {
    const all = [...host.querySelectorAll('button, a.btn, .btn, input[type=submit], input[type=button], [role=button]')].filter((b) => !b.matches(LONE_SKIP) && !(b.parentElement.closest('button, .btn') && host.contains(b.parentElement.closest('button, .btn'))) && seen(b) && b.getBoundingClientRect().height > 8);
    if (all.length !== 1) return null;
    const b = all[0];
    if (viewOfList(b, host)) return null;
    for (let a = b.parentElement; a && a !== host.parentElement; a = a.parentElement)
      if (a.scrollHeight > a.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(a).overflowY)) { moved.push([a, a.scrollTop]); a.scrollTo({ top: a.scrollHeight, behavior: 'instant' }); }
    const r = b.getBoundingClientRect();
    const num = (v) => parseFloat(v) || 0, inner = (e) => {
      const cs = getComputedStyle(e), q = e.getBoundingClientRect();
      return { left: q.left + num(cs.borderLeftWidth) + num(cs.paddingLeft), right: q.right - num(cs.borderRightWidth) - num(cs.paddingRight), bottom: q.bottom - num(cs.borderBottomWidth) - num(cs.paddingBottom) };
    };
    const chain = [];
    for (let a = b.parentElement; a && a !== host; a = a.parentElement) if (!/^(inline|contents)$/.test(getComputedStyle(a).display)) chain.unshift(a);
    let { left, right } = inner(host);
    for (const a of chain) {
      const q = a.getBoundingClientRect();
      if (q.right < right - 1 || q.right > right + 1) break;
      right = inner(a).right;
      if (Math.abs(q.left - left) <= 1) left = inner(a).left;
    }
    const rects = [], rows = [];
    const walk = document.createTreeWalker(host, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const el = n.nodeType === 3 ? n.parentElement : n;
      if (b.contains(el) || (n.nodeType === 3 ? !n.nodeValue.trim() : !el.matches('img, svg, input:not([type=hidden]), select, textarea, button, a')) || !seen(el)) continue;
      const rg = document.createRange();
      if (n.nodeType === 3) rg.selectNodeContents(n);
      const drawnAt = (n.nodeType === 3 ? [...rg.getClientRects()] : [el.getBoundingClientRect()]).filter((x) => x.width > 1 && x.height > 1);
      let frame = el;
      while (frame !== host && !(frame.scrollHeight > frame.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(frame).overflowY))) frame = frame.parentElement;
      const foot = frame.contains(b) ? Infinity : frame.getBoundingClientRect().bottom;
      rects.push(...drawnAt.filter((x) => x.top < foot - 1));
      if (n.nodeType === 1 && el.matches('input, select, textarea, button, a')) rows.push(...drawnAt);
    }
    if (rows.some((x) => Math.min(x.bottom, r.bottom) - Math.max(x.top, r.top) > Math.min(x.height, r.height) * 0.5)) return null;
    if (right - r.right > 12 && !(r.left - left <= 12 && right - r.right <= 12)) return { el: b, msg: 'a box\'s only button stands ' + Math.round(right - r.right) + 'px from the box\'s right side, not at its bottom right' };
    const under = rects.filter((x) => x.top >= r.bottom - 1);
    if (under.length) return { el: b, msg: 'a box\'s only button has ' + Math.round(Math.max(...under.map((x) => x.bottom)) - r.bottom) + 'px of the box\'s content under it, so it is not at the box\'s bottom' };
    const foot = inner(host).bottom - r.bottom;
    return foot > 48 ? { el: b, msg: 'a box\'s only button stands ' + Math.round(foot) + 'px above the box\'s bottom' } : null;
  };
  const SWITCHES = '.hubseg, .ui-seg, .sizeseg, .segc, .budget, [role=tablist]';
  const stacked = (sg) => {
    const rs = [...sg.children].map((k) => k.getBoundingClientRect()).filter((q) => q.width > 1 && q.height > 1);
    return rs.length > 1 && (sg.classList.contains('seg-col') || rs.every((q, i) => !i || q.top >= rs[i - 1].bottom - 1));
  };
  const lineHolds = (sg) => {
    const kids = [...sg.children], keep = [sg, ...kids].map((e) => [e, e.getAttribute('style')]), was = sg.classList.contains('seg-col');
    const put = (e, rules) => Object.entries(rules).forEach(([k, v]) => e.style.setProperty(k, v, 'important'));
    const beside = sg.parentElement ? [...sg.parentElement.children].filter((e) => e !== sg).map((e) => [e, e.getBoundingClientRect().width]) : [];
    sg.classList.remove('seg-col');
    put(sg, { display: 'flex', 'flex-direction': 'row', 'flex-wrap': 'nowrap', flex: 'none', width: 'max-content', 'max-width': 'none', 'min-width': '0' });
    kids.forEach((k) => put(k, { flex: 'none', 'max-width': 'none', 'white-space': 'nowrap' }));
    const r = sg.getBoundingClientRect(), sides = document.documentElement.clientWidth;
    let fits = r.left >= -0.5 && r.right <= sides + 0.5 && beside.every(([e, w]) => e.getBoundingClientRect().width >= w - 1);
    for (let a = sg.parentElement; fits && a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a), q = a.getBoundingClientRect(), num = (v) => parseFloat(v) || 0;
      if (/^(inline|contents)$/.test(cs.display)) continue;
      fits = r.left >= q.left + num(cs.borderLeftWidth) + num(cs.paddingLeft) - 0.5 && r.right <= q.right - num(cs.borderRightWidth) - num(cs.paddingRight) + 0.5;
      if (cs.position === 'fixed' || cs.position === 'absolute') break;
    }
    keep.forEach(([e, v]) => (v === null ? e.removeAttribute('style') : e.setAttribute('style', v)));
    if (was) sg.classList.add('seg-col');
    return fits ? 'a stacked switch, though its parts need ' + Math.round(r.width) + 'px on one line and the line holds them' : '';
  };
