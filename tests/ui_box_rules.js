  const LONE_SKIP = '#back, .backcap, .ui-back, .back-link, .bx, .close, [aria-label^="Close"], .kebab, .menu *, .ctxmenu *, table *, li *, .ui-row *, .yrow *, .tabbar *, .ui-seg *, .sizeseg *, .segc *, .budget *, .hubseg *, [role=tablist] *, .msel-btn, .toast *, .ui-empty *, [role=option], [role^=menuitem]';
  const boxButton = (host, seen) => {
    const moved = [];
    host = host.querySelector(':scope > .ppbox') || host;
    const back = () => moved.forEach(([e, y]) => e.scrollTo({ top: y, behavior: 'instant' }));
    try { return boxButtonAt(host, seen, moved); } finally { back(); }
  };
  const viewOfList = (b, host) => {
    const list = host.querySelector(':scope > #scroll');
    return host.id === 'card' && b.id === 'viewbtn' && b.textContent.trim() === 'Pictures' && !!list && b.getBoundingClientRect().bottom <= list.getBoundingClientRect().top + 1;
  };
  const boxButtonAt = (host, seen, moved) => {
    const all = [...host.querySelectorAll('button, a.btn, .btn, input[type=submit], input[type=button], [role=button], #card a.link')].filter((b) => !b.matches(LONE_SKIP) && (!b.matches('a.link') || parseFloat(getComputedStyle(b).borderTopWidth) > 0) && !(b.parentElement.closest('button, .btn') && host.contains(b.parentElement.closest('button, .btn'))) && seen(b) && b.getBoundingClientRect().height > 8);
    if (all.length !== 1 || all[0].closest('#card [role=listitem]')) return null;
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
    const at = [];
    for (let a = sg.parentElement; a; a = a.parentElement) if (a.scrollTop || a.scrollLeft) at.push([a, a.scrollTop, a.scrollLeft]);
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
    at.forEach(([e, y, x]) => { e.scrollTop = y; e.scrollLeft = x; });
    return fits ? 'a stacked switch, though its parts need ' + Math.round(r.width) + 'px on one line and the line holds them' : '';
  };
  const styleNum = (v) => parseFloat(v) || 0;
  const shownPx = (el) => styleNum(getComputedStyle(el).fontSize) * (el.currentCSSZoom || 1);
  const wordsWidth = (el, text, pseudo) => {
    const cs = getComputedStyle(el), at = pseudo ? getComputedStyle(el, pseudo) : cs, probe = document.createElement('span');
    probe.style.cssText = 'position:absolute;visibility:hidden;white-space:pre;left:-9999px;top:0';
    for (const k of ['fontStyle', 'fontWeight', 'fontSize', 'fontFamily', 'letterSpacing', 'fontStretch']) probe.style[k] = at[k] || cs[k];
    probe.textContent = text;
    document.body.appendChild(probe);
    const width = probe.getBoundingClientRect().width;
    probe.remove();
    return width;
  };
  const fieldRoom = (el) => ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight'].reduce((w, k) => w - styleNum(getComputedStyle(el)[k]), el.offsetWidth);
  const namedBySight = (el) => {
    const seen = (e) => e.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && e.getBoundingClientRect().width > 3 && e.getBoundingClientRect().height > 3;
    const labels = [...(el.labels || [])].some((l) => [l, ...l.querySelectorAll('*')].some((e) => seen(e) && [...e.childNodes].some((n) => n.nodeType === 3 && n.nodeValue.trim())));
    return labels || (!!el.parentElement && [...el.parentElement.querySelectorAll(':scope > svg')].some((e) => seen(e) && /M20 20l-4-4/.test(e.innerHTML)));
  };
  const hintFault = (el, from) => {
    const last = el.hasAttribute('data-ph') ? el.getAttribute('data-ph').split('|').pop() : null;
    if ((last === '' || (!el.placeholder && from)) && !namedBySight(el)) return 'may show no hint, though no visible label or icon names the field';
    const whole = el.getAttribute('data-full-ph') || el.getAttribute('data-ph-full') || from, short = el.placeholder;
    if (!whole || short === whole) return '';
    const asks = [el.getAttribute('aria-label') || '', ...[...(el.labels || [])].map((l) => l.textContent)].join(' ');
    const chains = FIELD_HINTS.filter(([at, full, ...steps]) => el.matches(at) && (!full || full === whole) && steps.includes(short)
      && (at !== '#mb-typed' || steps.includes('Folder name') === /folder/i.test(asks)));
    if (!chains.length) return 'is not an approved short form of "' + whole + '"';
    const longer = [whole, ...chains[0].slice(2)], room = fieldRoom(el);
    const fits = longer.slice(0, longer.indexOf(short)).find((h) => wordsWidth(el, h, '::placeholder') <= room - 1.5);
    return fits ? 'shows where "' + fits + '" fits: ' + Math.round(wordsWidth(el, fits, '::placeholder')) + ' of ' + Math.round(room) + 'px' : '';
  };
  const titleOf = (el) => {
    const count = el.closest('.cn');
    return el.closest('h1') || (count && count.parentElement.querySelector(':scope > h1'));
  };
  const besideTitle = (h) => { const css = getComputedStyle(h.parentElement, '::before'); return css.cssFloat === 'right' ? styleNum(css.width) : 0; };
  const wordFillsTitle = (h) => {
    if (!h.style.zoom) return false;
    const words = document.createRange(), css = getComputedStyle(h);
    words.selectNodeContents(h);
    const wide = Math.max(...[...words.getClientRects()].map((r) => r.width));
    const room = h.clientWidth * (h.currentCSSZoom || 1) - styleNum(css.paddingLeft) - styleNum(css.paddingRight) - besideTitle(h);
    return wide > room * 0.95 - 2;
  };
  const atTitleLimit = (el, grew, titleWas) => {
    const h = titleOf(el);
    if (!h) return '';
    const deck = h.matches('.banner h1.deckname'), share = deck ? (innerWidth < 600 ? 0.06 : 0.05) : 0.1;
    const text = styleNum(getComputedStyle(document.documentElement).fontSize);
    if (shownPx(h) < text - 0.6) return '';
    if (wordFillsTitle(h)) return 'title-word';
    if (shownPx(h) < innerWidth * share - 0.6) return '';
    if (h.contains(el) && Math.abs(shownPx(el) - shownPx(h)) < 0.5) return deck ? 'deck-title' : 'page-title';
    const count = el.closest('.cn');
    return !deck && count && /\d/.test(count.textContent) && titleWas && grew >= shownPx(h) / titleWas - 0.03 ? 'title-count' : '';
  };
  const CARD_PLACE = '[data-card], .cardgrid .pic, .deckview .c, .gf-card, .pptile, .pppreview, .cardview';
  const NEXT_SIZE = 1.25;
  const nameInPlace = (el) => {
    const box = el.closest('.ph, .img-fallback');
    if (!box || !box.closest(CARD_PLACE) || box.closest('.deckart') || !(el === box || el.closest('.nm, .t'))) return null;
    return box;
  };
  const wordsWhole = (el) => {
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode())
      for (const m of n.nodeValue.matchAll(/\S+/g)) {
        const rg = document.createRange();
        rg.setStart(n, m.index);
        rg.setEnd(n, m.index + m[0].length);
        const tops = [...rg.getClientRects()].filter((q) => q.width > 0.5).map((q) => q.top);
        if (tops.some((t) => Math.abs(t - tops[0]) > 2)) return false;
      }
    return true;
  };
  const placeHolds = (el, box, times) => {
    const kept = [[el, el.getAttribute('style')], [box, box.getAttribute('style')]], pads = getComputedStyle(box);
    const put = (e, k, v) => e.style.setProperty(k, v, 'important');
    for (const side of ['top', 'right', 'bottom', 'left']) put(box, 'padding-' + side, pads.getPropertyValue('padding-' + side));
    put(el, 'overflow-wrap', 'normal');
    put(el, 'word-break', 'normal');
    put(el, 'font-size', styleNum(getComputedStyle(el).fontSize) * times + 'px');
    const r = box.getBoundingClientRect(), rg = document.createRange();
    rg.selectNodeContents(el);
    const q = rg.getBoundingClientRect(), marks = box.parentElement ? [...box.parentElement.querySelectorAll(':scope > :is(.owned, .finish, .tagdot, .wbtn)')].map((m) => m.getBoundingClientRect()) : [];
    const pad = r.width / (box.offsetWidth || 1);
    const joined = [...el.textContent.matchAll(/[^\s-]+(?:[-\u2011][^\s-]+)+/g)].some((m) => wordsWidth(el, m[0]) > 0.95 * (box.clientWidth - styleNum(pads.paddingLeft) - styleNum(pads.paddingRight)));
    const holds = !joined && box.scrollHeight <= box.clientHeight + 1 && box.scrollWidth <= box.clientWidth + 1 && wordsWhole(el)
      && q.left >= r.left + styleNum(pads.paddingLeft) * pad - 1 && q.right <= r.right - styleNum(pads.paddingRight) * pad + 1
      && !marks.some((m) => m.width > 0 && m.left < q.right && q.left < m.right && m.top < q.bottom && q.top < m.bottom);
    kept.forEach(([e, v]) => (v === null ? e.removeAttribute('style') : e.setAttribute('style', v)));
    return holds;
  };
  const placeNameFault = (el, grew, factor) => {
    const box = nameInPlace(el);
    if (!box) return null;
    if (!wordsWhole(el)) return 'a card name in an empty picture place breaks inside a word';
    return placeHolds(el, box, Math.min(NEXT_SIZE, factor / grew)) ? 'a card name in an empty picture place has room for a larger size' : '';
  };
  const cornerHolds = (corner) => {
    const at = corner.getBoundingClientRect(), words = document.createRange();
    words.selectNodeContents(corner);
    const r = words.getBoundingClientRect(), line = r.height * 0.22;
    return at.width > 0 && r.left >= at.left - 0.5 && r.top >= at.top - 0.5 && (r.right - at.left) + (r.bottom - line - at.top) <= at.width + 1;
  };
  const keepsOwnSize = (el, grew) => {
    if (el.matches('.deckview .c > .qty')) return grew > 0.97 && cornerHolds(el);
    const box = el.closest('.lp-crop, .img-fallback');
    if (!box || (box.matches('.lp-crop') ? !box.style.fontSize : box.textContent.trim() !== 'Image unavailable')) return false;
    return grew > 0.97 && wordsWhole(el);
  };
  const BAR_SIDE = 18;
  const barName = () => {
    const brand = document.querySelector('header.topbar .brand'), word = brand && brand.querySelector('.word');
    if (!word || !word.textContent.trim()) return null;
    const b = brand.getBoundingClientRect(), w = word.getBoundingClientRect();
    const shown = word.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && w.width > 2 && word.scrollWidth <= word.clientWidth + 1 && w.right <= b.right + 1 && w.left >= b.left - 1 && Math.min(w.bottom, b.bottom) - Math.max(w.top, b.top) > w.height / 2;
    return { word, brand, shown, size: shownPx(word), says: word.textContent.replace(/\s+/g, ' ').trim() };
  };
  const nameHasRoom = ({ word, brand, says }) => {
    const wrap = brand.closest('.wrap') || brand.closest('header'), cs = getComputedStyle(wrap), field = document.querySelector('header.topbar #site-q');
    const seen = (e) => e.checkVisibility({ visibilityProperty: true }) && e.getBoundingClientRect().width > 1;
    const host = field && seen(field) ? field.closest('.ui-search, .topsearch, [role=search]') || field : null;
    const rest = [...wrap.querySelectorAll('a, button, summary')].filter((e) => seen(e) && !brand.contains(e) && !(host && host.contains(e)) && !e.closest('.menu, .suggest-list') && !e.parentElement.closest('a, button, summary'));
    const mark = brand.querySelector('.mark, svg, img');
    const name = (mark ? mark.getBoundingClientRect().width + styleNum(getComputedStyle(brand).columnGap) : 0) + wordsWidth(word, says);
    const search = host ? host.getBoundingClientRect().width - fieldRoom(field) + wordsWidth(field, 'Search', '::placeholder') : 0;
    const need = name + search + rest.reduce((w, e) => w + e.getBoundingClientRect().width, 0) + 8 * (rest.length + (host ? 1 : 0));
    return need <= wrap.clientWidth - Math.min(BAR_SIDE, styleNum(cs.paddingLeft)) - Math.min(BAR_SIDE, styleNum(cs.paddingRight)) - 1;
  };
  const barNameFaults = (was, factor) => {
    const at = barName(), out = [];
    if (!at) return out;
    if (at.shown) {
      if (at.size < was * (factor - 0.03)) out.push('the server name grows ' + (at.size / was).toFixed(2) + ' times, not ' + factor);
      return out;
    }
    const touch = matchMedia('(pointer: coarse), (hover: none)').matches;
    const logoOnly = touch && innerWidth >= 600 && innerWidth <= 884;
    if (!logoOnly) out.push('the server name is not shown');
    else if (nameHasRoom(at)) out.push('the server name is not shown, though it fits beside the hint "Search"');
    const logo = at.brand.querySelector('.mark, svg, img');
    if (!logo || !logo.checkVisibility({ visibilityProperty: true }) || logo.getBoundingClientRect().width < 8) out.push('neither the server name nor the logo is shown');
    const title = document.querySelector('main h1');
    if (logoOnly && title && title.textContent.trim() === 'Account details') {
      const head = [...document.querySelectorAll('main :is(h2, h3, .gh, legend)')].find((h) => h.textContent.trim() === 'This gateway');
      let group = head && head.parentElement;
      while (group && !group.matches('main') && group.textContent.trim() === 'This gateway') group = group.parentElement;
      const holds = head && [...group.querySelectorAll('*')].some((e) => e.checkVisibility({ visibilityProperty: true }) && e.innerText !== undefined && e.innerText.replace(/\s+/g, ' ').trim() === at.says);
      if (!holds) out.push('Account details does not show the server name under "This gateway"');
    }
    return out;
  };
