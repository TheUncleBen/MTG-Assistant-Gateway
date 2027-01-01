(() => {
  if (window.__pp) return;
  const P = (window.__pp = { base: {}, seen: {}, scale: 0 });
  const CTL =
    'button, a[href], input:not([type=hidden]), select, textarea, summary, [role=button], [role=menuitem], [role=menuitemcheckbox], [role=option], [role=tab]';
  const frame = () => new Promise((r) => requestAnimationFrame(() => r()));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const px = (v) => parseFloat(v) || 0;
  const squash = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const name = (el) => {
    if (!el) return 'nothing';
    let s = el.tagName.toLowerCase();
    const cls = typeof el.className === 'string' ? el.className : (el.className && el.className.baseVal) || '';
    if (el.id) s += '#' + el.id;
    else if (cls.trim()) s += '.' + cls.trim().split(/\s+/).slice(0, 3).join('.');
    return s;
  };
  const label = (el) =>
    squash(el.getAttribute('aria-label') || el.innerText || el.value || el.placeholder || el.title || '').slice(0, 60);
  P.name = name;

  const drawn = (el) => {
    if (!el.checkVisibility({ visibilityProperty: true })) return false;
    if (el.namespaceURI === 'http://www.w3.org/2000/svg' && el.closest('text')) {
      const q = el.getBoundingClientRect();
      if (q.width < 1 || q.height < 1) return false;
    }
    for (let a = el; a && a !== document.documentElement; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (px(cs.opacity) === 0) return false;
      if (cs.clip !== 'auto' && cs.position === 'absolute') return false;
      if (cs.clipPath === 'inset(50%)' || cs.clipPath === 'inset(100%)') return false;
      if (a === el) continue;
      if (/hidden|clip/.test(cs.overflowX + cs.overflowY) && (a.clientWidth <= 2 || a.clientHeight <= 2)) return false;
    }
    return true;
  };
  P.drawn = drawn;

  const collect = (root) => {
    const out = [];
    const known = new Map();
    const shown = (el) => {
      if (!known.has(el)) known.set(el, drawn(el));
      return known.get(el);
    };
    for (const el of root.querySelectorAll(CTL)) {
      if (el.matches('.msel-native, [data-pp-skip]') || !shown(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;
      out.push({ kind: 'control', el, box: () => el.getBoundingClientRect(), what: name(el) + ' "' + label(el) + '"' });
    }
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const el = n.parentElement;
      if (!el || !n.nodeValue.trim() || el.closest('script, style, noscript, textarea, option, svg title, .msel-native, header.topbar .brand, .pip, .thumb .ini')) continue;
      if (!shown(el)) continue;
      const rg = document.createRange();
      rg.selectNodeContents(n);
      const count = [...rg.getClientRects()].filter((q) => q.width > 1 && q.height > 1).length;
      const text = squash(n.nodeValue);
      for (let i = 0; i < count; i++) {
        out.push({
          kind: 'text',
          el,
          node: n,
          line: i,
          text,
          box: () => [...rg.getClientRects()].filter((q) => q.width > 1 && q.height > 1)[i],
          trail: () => {
            const q = [...rg.getClientRects()].filter((c) => c.width > 1 && c.height > 1)[i], one = document.createRange();
            for (let k = 0; k < n.length; k++) {
              if (n.data[k] !== ' ') continue;
              one.setStart(n, k); one.setEnd(n, k + 1);
              const c = one.getBoundingClientRect();
              if (Math.abs(c.right - q.right) < 0.6 && Math.abs(c.top - q.top) < 2) return true;
            }
            return false;
          },
          what: name(el) + ' "' + text.slice(0, 60) + '"' + (count > 1 ? ' line ' + (i + 1) + ' of ' + count : ''),
        });
      }
    }
    return out;
  };
  P.collect = collect;

  const clipper = (el, x, y, own) => {
    let skipTo = null;
    for (let a = el; a && a !== document.documentElement; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if ((a !== el || own) && !(skipTo === 'fixed') && !(skipTo === 'absolute' && cs.position === 'static')) {
        if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
          if (a !== document.body) {
            const r = a.getBoundingClientRect();
            const l = r.left + a.clientLeft, t = r.top + a.clientTop;
            const outX = cs.overflowX !== 'visible' && (x < l - 0.5 || x > l + a.clientWidth + 0.5);
            const outY = cs.overflowY !== 'visible' && (y < t - 0.5 || y > t + a.clientHeight + 0.5);
            if (outX || outY) return a;
          }
        }
        if (skipTo === 'absolute' && cs.position !== 'static') skipTo = null;
      }
      if (cs.position === 'fixed') skipTo = 'fixed';
      else if (cs.position === 'absolute' && a !== el.parentElement) skipTo = 'absolute';
      else if (cs.position === 'absolute') skipTo = 'absolute';
    }
    return null;
  };

  const scrolls = (el, axis) => {
    const cs = getComputedStyle(el);
    return axis === 'y'
      ? /(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1
      : /(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1;
  };

  const icon = (el) => {
    const c = el.closest('button, a, summary');
    if (!c || squash(c.innerText)) return null;
    const g = c.querySelector('svg');
    const cs = getComputedStyle(c);
    if (!g || !/^rgba\(.*, 0\)$|transparent/.test(cs.backgroundColor) || (px(cs.borderTopWidth) && !/^rgba\(.*, 0\)$|transparent/.test(cs.borderTopColor))) return null;
    return g.getBoundingClientRect();
  };
  const SPOTS = [
    ['its middle', (r) => [r.left + r.width / 2, r.top + r.height / 2]],
    ['its top edge', (r) => [r.left + r.width / 2, r.top + Math.min(3, r.height / 4)]],
    ['its bottom edge', (r) => [r.left + r.width / 2, r.bottom - Math.min(3, r.height / 4)]],
    ['its left edge', (r) => [r.left + Math.min(5, r.width / 4), r.top + r.height / 2]],
    ['its right edge', (r) => [r.right - Math.min(5, r.width / 4), r.top + r.height / 2]],
  ];

  const paints = (e) => {
    const cs = getComputedStyle(e);
    return !/^rgba\(.*, 0\)$|transparent/.test(cs.backgroundColor) || cs.backgroundImage !== 'none' || e.matches('img, video, canvas');
  };
  const throughout = document.createElement('style');
  throughout.textContent = '*{pointer-events:auto!important}';
  const letsThrough = (it) => it.kind !== 'control' && getComputedStyle(it.el).pointerEvents === 'none';
  const asDrawn = (it, x, y) => {
    if (!letsThrough(it)) return document.elementsFromPoint(x, y);
    document.head.appendChild(throughout);
    try { return document.elementsFromPoint(x, y); } finally { throughout.remove(); }
  };
  const faded = (e) => { for (let q = e; q; q = q.parentElement) if (getComputedStyle(q).opacity === '0') return true; return false; };
  const lies = (e) => getComputedStyle(e).pointerEvents !== 'none' || (paints(e) && !faded(e));
  const topmost = (it, x, y) => letsThrough(it)
    ? asDrawn(it, x, y).find((e) => e === it.el || it.el.contains(e) || e.contains(it.el) || lies(e))
    : document.elementFromPoint(x, y);

  const hit = (it, spot) => {
    const r = it.box();
    if (!r) return { ok: true };
    const [x, y] = SPOTS[spot][1](r);
    const vw = document.documentElement.clientWidth, vh = innerHeight;
    if (y < 0 || y > vh) return { why: Math.round(y < 0 ? -y : y - vh) + 'px ' + (y < 0 ? 'above' : 'below') + ' the window' };
    if (x < 0 || x > vw) return { why: Math.round(x < 0 ? -x : x - vw) + 'px past the window\'s side' };
    const cut = clipper(it.el, x, y, it.kind === 'text');
    if (cut) return { why: 'cut off by ' + name(cut) };
    const at = topmost(it, x, y);
    if (!at) return { why: 'nothing drawn there' };
    if (at === it.el || it.el.contains(at) || at.contains(it.el)) return { ok: true };
    const lab = it.el.closest('label');
    if (lab && lab.contains(at)) return { ok: true };
    if (at.closest('.toast') && !it.el.closest('.toast')) return { ok: true };
    const own = at.getBoundingClientRect();
    if (at.matches(CTL) && getComputedStyle(at).display !== 'inline' && (x < own.left || x > own.right || y < own.top || y > own.bottom)) return { ok: true };
    const g = it.kind === 'text' && icon(at);
    if (g && (x < g.left - 1 || x > g.right + 1 || y < g.top - 1 || y > g.bottom + 1)) return { ok: true };
    return { why: 'under ' + name(at) + (at.closest('.tabbar') ? ' (the bottom menu)' : at.closest('header.topbar') ? ' (the top bar)' : '') };
  };

  const settleScroll = async () => { await frame(); await frame(); };

  const seeThrough = (b) => {
    const cs = getComputedStyle(b);
    if (!cs.maskImage || cs.maskImage === 'none' || !/transparent|, 0\)/.test(cs.maskImage)) return false;
    const solid = (e, part) => {
      const c = getComputedStyle(e, part);
      return !(part && (c.content === 'none' || c.display === 'none')) && !/^rgba\(.*, 0(\.\d+)?\)$|transparent/.test(c.backgroundColor);
    };
    if (!solid(b)) return false;
    for (let a = b.parentElement; a && a !== document.body; a = a.parentElement)
      if (solid(a) || solid(a, '::before') || solid(a, '::after')) return false;
    return true;
  };

  const CLOSE = '.bx, .close, [aria-label^="Close"]';
  const closeWatch = (root, items, out) => {
    const all = [...root.querySelectorAll(CLOSE)].filter((e) => drawn(e) && !e.closest('.toast'));
    const x = all.find((e) => /^Close/.test(e.getAttribute('aria-label') || '')) || all[0];
    if (!x) return null;
    const pics = pictures(root).filter(drawn).map((el) => ({ kind: 'picture', el, box: () => el.getBoundingClientRect(), what: name(el) }));
    const told = new Set();
    const tell = (kind, el, msg) => { if (!told.has(kind)) out.push({ kind, el, msg }); told.add(kind); };
    const me = { kind: 'control', el: x, box: () => x.getBoundingClientRect() };
    return () => {
      const at = hit(me, 0), q = x.getBoundingClientRect();
      if (!at.ok) { tell('close-away', name(x), 'the Close button does not stay in view while the pop-up scrolls: ' + at.why); return; }
      const all = root.getBoundingClientRect(), far = Math.min(all.right, innerWidth) - q.right, low = q.top - Math.max(0, all.top);
      if (far > Math.max(24, q.width) || low > Math.max(24, q.height * 1.5))
        tell('close-away', name(x), 'the Close button is not at the pop-up\'s top right: ' + Math.round(far) + 'px from its right side, ' + Math.round(low) + 'px from its top');
      const cx = q.left + q.width / 2, cy = q.top + q.height / 2, half = 22, tall = 22;
      const l = cx - half, r = Math.min(cx + half, document.documentElement.clientWidth), t = cy - tall, b = cy + tall;
      for (const it of [...items, ...pics]) {
        if (it.el === x || x.contains(it.el) || (it.kind !== 'text' && it.el.contains(x))) continue;
        const o = it.box();
        if (!o) continue;
        const x0 = Math.max(l, o.left), x1 = Math.min(r, o.right), y0 = Math.max(t, o.top), y1 = Math.min(b, o.bottom);
        if (x1 - x0 <= 1 || y1 - y0 <= 1) continue;
        const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
        if (clipper(it.el, mx, my, it.kind === 'text')) continue;
        const over = asDrawn(it, mx, my).filter((e) => e !== x && !x.contains(e));
        const top = over.findIndex((e) => e === it.el || it.el.contains(e));
        if (top < 0 ? getComputedStyle(it.el).pointerEvents !== 'none' : over.slice(0, top).some((e) => paints(e) && !faded(e) && !e.contains(it.el))) continue;
        tell('close-covers', it.what, 'lies ' + Math.round(x1 - x0) + 'x' + Math.round(y1 - y0) + 'px under the Close button\'s 44px corner');
      }
    };
  };

  const CUT_STEP = 20;
  const cutByClose = (root, items, boxes, out) => {
    const all = [...root.querySelectorAll(CLOSE)].filter((e) => drawn(e) && !e.closest('.toast'));
    const x = all.find((e) => /^Close/.test(e.getAttribute('aria-label') || '')) || all[0];
    const b = x && boxes.find((e) => e.contains(x));
    if (!b) return;
    const hold = x.closest('.bxhold, .xhold, .hold') || x, was = b.scrollTop, told = new Set();
    b.scrollTo({ top: 0, behavior: 'instant' });
    const flow = items.filter((it) => it.el !== x && !hold.contains(it.el) && !it.el.contains(x)).map((it) => [it, it.box()]).filter(([, r]) => r);
    const most = b.scrollHeight - b.clientHeight;
    for (let y = CUT_STEP; y < most + CUT_STEP; y += CUT_STEP) {
      b.scrollTo({ top: Math.min(y, most), behavior: 'instant' });
      b.dispatchEvent(new Event('scroll'));
      const q = x.getBoundingClientRect(), at = b.scrollTop;
      for (const [it, first] of flow) {
        if (told.has(it) || first.bottom - at < q.top - 60 || first.top - at > q.bottom + 60) continue;
        const r = it.box();
        if (!r || r.width < 8) continue;
        const top = Math.max(r.top, q.top), low = Math.min(r.bottom, q.bottom);
        if (low - top < 4 || r.right < q.left + 2 || r.left > q.right - 2) continue;
        const mid = (top + low) / 2, right = Math.min(r.right - 3, q.right - 3);
        const open = document.elementFromPoint(r.left + 3, mid), shut = document.elementFromPoint(right, mid);
        const own = (e) => e && (e === it.el || it.el.contains(e) || (it.kind === 'text' && e.contains(it.el)));
        if (!own(open) || !shut || !(shut === x || x.contains(shut) || shut === hold)) continue;
        told.add(it);
      }
    }
    b.scrollTo({ top: was, behavior: 'instant' });
    if (!told.size) return;
    const first = [...told][0];
    out.push({ kind: 'close-cuts', el: first.what, msg: 'loses its end under the Close button while the pop-up scrolls' + (told.size > 1 ? ', like ' + (told.size - 1) + ' more' : '') });
  };

  const paneFaults = (root, out) => {
    const whole = (e) => e.matches('.mtgbox, .cardview .box, .mtgbox > .body, .printpick > *') || e === root;
    const faded = (e) => { const m = getComputedStyle(e).maskImage; return !!m && m !== 'none' ? 24 : 0; };
    for (const act of root.querySelectorAll('button.primary, .btn.primary, button.btn-primary, .btn-primary')) {
      if (!drawn(act)) continue;
      let pane = act.parentElement;
      while (pane && pane !== root && !scrolls(pane, 'y')) pane = pane.parentElement;
      if (!pane || whole(pane) || pane.scrollTop > 1) continue;
      const r = act.getBoundingClientRect(), q = pane.getBoundingClientRect(), past = Math.round(r.bottom - (q.bottom - faded(pane)));
      if (past > 1) out.push({ kind: 'act-away', el: name(act) + ' "' + label(act) + '"', msg: 'the pane\'s main button ends ' + past + 'px past what its pane shows when it opens' });
    }
    for (const field of root.querySelectorAll('textarea')) {
      if (!drawn(field)) continue;
      const pane = field.closest('.xpane, .body');
      if (!pane) continue;
      const r = field.getBoundingClientRect(), q = pane.getBoundingClientRect(), pad = px(getComputedStyle(pane).paddingBottom);
      const under = [...pane.querySelectorAll('*')].some((e) => !e.contains(field) && !field.contains(e) && drawn(e) && e.getBoundingClientRect().height > 1 && e.getBoundingClientRect().top >= r.bottom - 1);
      if (under) continue;
      const past = Math.round(r.bottom - q.bottom), hole = Math.round(q.bottom - pad - r.bottom);
      if (past > 1 && !scrolls(pane, 'y')) out.push({ kind: 'field-pane', el: name(field), msg: 'the field ends ' + past + 'px below its pane, so the pane\'s fade lies over its words' });
      else if (hole > 24) out.push({ kind: 'field-pane', el: name(field), msg: 'the field ends ' + hole + 'px above the end of its pane' });
    }
  };

  P.reach = async (root, opts) => {
    const out = [];
    root.setAttribute('data-pp-root', '');
    const items = collect(root);
    const left = items.map(() => [0, 1, 2, 3, 4]);
    const why = items.map(() => ({}));
    const probe = (only) => {
      items.forEach((it, i) => {
        if (only !== undefined && i !== only) return;
        if (!left[i].length) return;
        left[i] = left[i].filter((s) => {
          const h = hit(it, s);
          if (h.ok) return false;
          why[i][s] = h.why;
          return true;
        });
      });
    };
    probe();
    if (root !== document.body) {
      const lone = root.closest('.mtgbox, [role=dialog]') || root.querySelector('.mtgbox, [role=dialog]');
      const bad = lone && boxButton(lone, drawn);
      if (bad) out.push({ kind: 'box-button', el: name(bad.el) + ' "' + label(bad.el) + '"', msg: bad.msg });
    }
    for (const sg of root.querySelectorAll(SWITCHES)) {
      const why = drawn(sg) && stacked(sg) && lineHolds(sg);
      if (why) out.push({ kind: 'seg-wrap', el: name(sg), msg: why });
    }
    const boxes = [root, ...root.querySelectorAll('*')].filter((e) => !e.matches('textarea') && scrolls(e, 'y') && drawn(e));
    for (let a = root.parentElement; a && a !== document.body; a = a.parentElement) if (scrolls(a, 'y')) boxes.push(a);
    const start = boxes.map((b) => b.scrollTop);
    if (root !== document.body) {
      paneFaults(root, out);
      cutByClose(root, items, boxes, out);
    }
    const floats = (e) => {
      for (let a = e; a && a !== document.body; a = a.parentElement) if (getComputedStyle(a).position === 'fixed') return true;
      return false;
    };
    const said = (e) => squash(e.getAttribute('aria-label') || e.title || e.innerText);
    const high = (e) => {
      const r = e.getBoundingClientRect(), q = root.getBoundingClientRect();
      return (r.top + r.bottom) / 2 < (q.top + q.bottom) / 2;
    };
    const shuts = !floats(root) ? [] : [...root.querySelectorAll('button, a')].filter((e) => drawn(e) && !e.closest('.toast') &&
      /^(close|dismiss|×)(?![-\w])/i.test(said(e)));
    const shutSeen = (e) => hit({ el: e, kind: 'control', box: () => e.getBoundingClientRect() }, 0);
    const staysShut = async (b) => {
      const was = b.scrollTop;
      b.scrollTop = 0;
      await frame();
      const mine = shuts.filter((e) => b.contains(e) && high(e) && shutSeen(e).ok);
      for (const part of mine.length ? [0.25, 0.5, 1] : []) {
        b.scrollTop = (b.scrollHeight - b.clientHeight) * part;
        await frame();
        for (const e of mine) {
          const h = shutSeen(e), el = name(e) + ' "Close"';
          if (!h.ok && !out.some((f) => f.kind === 'close-gone' && f.el === el))
            out.push({ kind: 'close-gone', el, msg: 'the close button leaves the view while ' + name(b) + ' scrolls: ' + h.why });
        }
      }
      b.scrollTop = was;
      await frame();
    };
    let steps = 0;
    const watch = root === document.body ? null : closeWatch(root, items, out);
    if (watch && boxes.length) watch();
    for (const b of boxes) {
      if (shuts.length) await staysShut(b);
      for (let k = 0; k < 80 && b.scrollTop + b.clientHeight < b.scrollHeight - 1; k++) {
        const was = b.scrollTop;
        b.scrollTop = was + Math.max(24, b.clientHeight * 0.7);
        await frame();
        steps++;
        probe();
        if (watch) watch();
        if (seeThrough(b) && !out.some((f) => f.kind === 'pop-through'))
          out.push({ kind: 'pop-through', el: name(b), msg: 'its own ground fades out at its edge while it scrolls, so the page or a bar shows through it' });
        if (b.scrollTop === was) break;
      }
      await settleScroll();
      probe();
      const cs = getComputedStyle(b);
      const mask = cs.maskImage && cs.maskImage !== 'none' ? cs.maskImage : '';
      const ends = /^linear-gradient\(to top,/.test(mask) ? /^linear-gradient\(to top, (transparent|rgba\(0, 0, 0, 0\))/ : /transparent\)?\s*(100%)?\)?$|rgba\(0, 0, 0, 0\)( 100%)?\)$/;
      if (mask && ends.test(mask) && b.scrollTop + b.clientHeight >= b.scrollHeight - 2)
        out.push({ kind: 'pop-end', el: name(b), msg: 'its end is still faded out when it is scrolled to its end' });
    }
    const fixed = (() => {
      for (let a = root; a && a !== document.body; a = a.parentElement) if (getComputedStyle(a).position === 'fixed') return true;
      return false;
    })();
    const locked = /hidden|clip/.test(getComputedStyle(document.documentElement).overflowY) || /hidden|clip/.test(getComputedStyle(document.body).overflowY);
    const y0 = scrollY;
    for (const [i, it] of items.entries()) {
      for (const s of [...left[i]]) {
        for (let a = it.el; a; a = a.parentElement) {
          if (a === document.body || a === document.documentElement) break;
          const r = it.box();
          if (!r) break;
          const [x, y] = SPOTS[s][1](r);
          const q = a.getBoundingClientRect();
          if (scrolls(a, 'y')) a.scrollTop += y - (q.top + a.clientHeight / 2);
          if (scrolls(a, 'x')) a.scrollLeft += x - (q.left + a.clientWidth / 2);
        }
        if (!fixed && !locked) {
          const r = it.box();
          if (r) scrollBy(0, SPOTS[s][1](r)[1] - innerHeight / 2);
        }
        await settleScroll();
        const h = hit(it, s);
        if (h.ok) left[i] = left[i].filter((k) => k !== s);
        else why[i][s] = h.why;
      }
    }
    if (!fixed) scrollTo(0, y0);
    boxes.forEach((b, i) => { b.scrollTop = start[i]; });
    const last = items.length - 1;
    const told = new Set();
    items.forEach((it, i) => {
      if (!left[i].length) return;
      const s = left[i][0], reason = why[i][s];
      const key = it.what.replace(/\d+/g, '#') + reason.replace(/\d+/g, '#');
      if (told.has(key)) return;
      told.add(key);
      out.push({
        kind: 'pop-end',
        el: it.what,
        msg: (left[i].length === 5 ? 'it' : SPOTS[s][0]) + ' can\'t be brought into view: ' + reason + (i >= last - 1 ? ' (the last thing in the pop-up)' : ''),
      });
    });
    for (const i of root.querySelectorAll('input[placeholder], textarea[placeholder]')) {
      if (!drawn(i) || !i.placeholder) continue;
      const cs = getComputedStyle(i), q = i.getBoundingClientRect();
      const pen = document.createElement('canvas').getContext('2d');
      pen.font = cs.font;
      const x0 = q.left + px(cs.borderLeftWidth) + px(cs.paddingLeft), x1 = Math.min(q.right, x0 + pen.measureText(i.placeholder).width);
      for (const g of i.parentElement.querySelectorAll('svg')) {
        const b = g.getBoundingClientRect();
        const w = Math.min(b.right, x1) - Math.max(b.left, x0);
        if (drawn(g) && w > 3 && b.top < q.bottom && b.bottom > q.top)
          out.push({ kind: 'hint-covered', el: name(i) + ' "' + i.placeholder + '"', msg: 'an icon covers ' + Math.round(w) + 'px of its hint' });
      }
    }
    await frame();
    root.removeAttribute('data-pp-root');
    return { out, items: items.length, scrollers: boxes.length, steps };
  };

  const fontPx = (el) => {
    const size = px(getComputedStyle(el).fontSize), box = el instanceof SVGGraphicsElement && el.ownerSVGElement && el.getScreenCTM();
    return size * (box ? Math.hypot(box.b, box.d) : el.currentCSSZoom || 1);
  };

  const pathOf = (el, root) => {
    const parts = [];
    for (let a = el; a && a !== root; a = a.parentElement) {
      let i = 0;
      for (let b = a.previousElementSibling; b; b = b.previousElementSibling) if (b.tagName === a.tagName) i++;
      parts.push(a.tagName + i);
    }
    return parts.reverse().join('>');
  };

  const foldsWith = (box) => [...document.querySelectorAll('button[aria-expanded=false][aria-controls]')].some((b) => b.getAttribute('aria-controls') === box.id && drawn(b));
  const CLEAR = /^rgba\(.*, 0\)$|transparent/;
  const inked = (it, r) => {
    const cs = getComputedStyle(it.el);
    if (it.kind === 'text') {
      if (cs.whiteSpace !== 'pre-wrap' || cs.display !== 'block' || !it.trail()) return r;
      const end = it.el.getBoundingClientRect().right - px(cs.borderRightWidth) - px(cs.paddingRight), past = r.right - end;
      return past > 0 && past < 0.7 * fontPx(it.el) ? new DOMRect(r.left, r.top, r.width - past, r.height) : r;
    }
    if (cs.backgroundClip !== 'padding-box' || ![cs.borderTopColor, cs.borderRightColor, cs.borderBottomColor, cs.borderLeftColor].every((c) => CLEAR.test(c))) return r;
    const [t, e, b, l] = ['Top', 'Right', 'Bottom', 'Left'].map((s) => px(cs['border' + s + 'Width']));
    return new DOMRect(r.left + l, r.top + t, r.width - l - e, r.height - t - b);
  };
  const seenBox = (it) => {
    const r = it.box() && inked(it, it.box());
    if (!r) return null;
    const folded = new Set();
    const cut = [
      ['left', r.left + Math.min(1.5, r.width / 4), r.top + r.height / 2],
      ['right', r.right - Math.min(1.5, r.width / 4), r.top + r.height / 2],
      ['top', r.left + r.width / 2, r.top + Math.min(3, r.height / 4)],
      ['bottom', r.left + r.width / 2, r.bottom - Math.min(3, r.height / 4)],
    ].map(([side, x, y]) => {
      const by = clipper(it.el, x, y, it.kind === 'text');
      if (by && !scrolls(by, 'y') && !scrolls(by, 'x')) { if (by.matches('.ui-fold.folded') && foldsWith(by)) folded.add(side); return side + ' by ' + name(by); }
      return '';
    }).filter(Boolean);
    return { r: { l: r.left, t: r.top + scrollY, w: r.width, h: r.height }, cut: folded.size === 4 ? [] : cut };
  };
  const layerOf = (el) => {
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const p = getComputedStyle(a).position;
      if (p === 'fixed' || p === 'sticky') return a;
    }
    return null;
  };

  const OFF = 2000;
  const strip = (el, r) => {
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      if (!/auto|scroll/.test(getComputedStyle(a).overflowX) || a.scrollWidth <= a.clientWidth + 1) continue;
      const left = a.getBoundingClientRect().left - a.scrollLeft;
      return r.right > left && r.left < left + a.scrollWidth;
    }
    return false;
  };
  const clear = (el) => /^rgba\(.*, 0\)$|^transparent$/.test(getComputedStyle(el).color) && getComputedStyle(el).backgroundClip !== 'text';
  const keyOf = (el) => 'control ' + (el.matches('input, select, textarea') && (el.id || el.name || el.getAttribute('aria-label')) || label(el).replace(/, \d+ new$/, '')).replace(/\d+/g, '#');
  const worded = (root) => [...root.querySelectorAll(CTL)].filter((e) => squash(e.innerText) && !e.matches(':disabled') && e.offsetWidth > 2 && e.offsetHeight > 2 && drawn(e));
  P.snap = (root, unlocked) => {
    if (window.MtgGuard && !unlocked) window.MtgGuard.restart();
    const rec = { text: new Map(), pics: new Map(), words: '', hid: new Map() };
    const lines = new Map();
    for (const it of collect(root)) {
      if (it.kind !== 'text') continue;
      const r = it.box();
      if (!r || (r.right < -OFF && !strip(it.el, r)) || r.bottom + scrollY < -OFF || (r.left > document.documentElement.scrollWidth + OFF && !strip(it.el, r)) || (!(it.el instanceof SVGElement) && clear(it.el))) continue;
      let t = lines.get(it.node);
      if (!t) {
        t = { node: it.node, el: it.el, live: !!it.el.closest('[role=status], [aria-live], .toast'), text: it.text, h: fontPx(it.el), head: headOf(it.el) && fontPx(headOf(it.el)), title: titleOf(it.el) && fontPx(titleOf(it.el)), what: name(it.el) + ' "' + it.text.slice(0, 60) + '"' };
        lines.set(it.node, t);
      }
    }
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (lines.has(n) || !n.nodeValue.trim() || !n.parentElement || n.parentElement instanceof SVGElement) continue;
      const cs = getComputedStyle(n.parentElement);
      rec.hid.set(n, px(cs.fontSize));
    }
    const nth = new Map();
    for (const t of lines.values()) {
      const p = pathOf(t.el, root) + '|' + t.text;
      const n = nth.get(p) || 0;
      nth.set(p, n + 1);
      rec.text.set(p + '|' + n, t);
    }
    const spots = new Set(pictures(root).filter(drawn));
    const inside = (el) => {
      for (let a = el.parentElement; a && root.contains(a); a = a.parentElement) if (spots.has(a)) return true;
      return false;
    };
    for (const el of spots) {
      if (inside(el)) continue;
      const r = el.getBoundingClientRect();
      rec.pics.set(pathOf(el, root), { el, w: r.width, h: r.height, what: name(el) + ' in ' + name(el.parentElement) });
    }
    rec.words = squash([...rec.text.values()].map((t) => t.text).join(' ')).toLowerCase();
    rec.beside = wordsBesideNames(rec);
    rec.bare = new Map();
    rec.cells = new Set([...root.querySelectorAll('.ui-table.stk .cel')].filter(drawn));
    for (const el of root.querySelectorAll(CTL + ', svg, img')) {
      if (el.parentElement.closest('svg') || (el.tagName === 'IMG' && spots.has(el)) || el.closest('.toast, .msel-native, [data-pp-skip]') || !drawn(el)) continue;
      const r = el.getBoundingClientRect(), field = el.matches('input, select, textarea');
      if (r.width < 6 || r.height < 6 || (!field && el.matches(CTL) && squash(el.innerText))) continue;
      const art = !el.matches(CTL), key = art ? 'svg ' + (el.innerHTML.replace(/ style="[^"]*"/g, '') || el.getAttribute('src') || el.alt) : keyOf(el);
      const mark = field && getComputedStyle(el, '::placeholder'), shown = mark && !/^rgba\(.*, 0\)$|^transparent$/.test(mark.color) && px(mark.opacity) !== 0;
      rec.bare.set(el, { el, inner: inside(el), key, art, full: field && !!el.value, hint: shown && !el.value ? el.placeholder || '' : '', field: field && !el.matches('[type=checkbox], [type=radio], [type=range], [type=file], [type=color]') && fontPx(el),
        what: name(el) + ' "' + label(art ? el.parentElement : el) + '"' + (art ? ' in ' + name(el.parentElement) : '') });
    }
    rec.worded = new Map();
    for (const e of worded(root)) rec.worded.set(keyOf(e), (rec.worded.get(keyOf(e)) || 0) + 1);
    rec.bar = root.querySelector('header.topbar') && barName();
    rec.split = new Set([...rec.text.values()].filter((t) => nameInPlace(t.el) && !wordsWhole(t.el)).map((t) => t.node));
    rec.flat = new Set();
    P.flat(root, (kind, key) => rec.flat.add(kind + '|' + key), '');
    return rec;
  };


  const overlaps = (root) => {
    const list = [];
    const layers = new Map();
    for (const it of collect(root)) {
      const r = it.box();
      if (!r || r.width < 3 || r.height < 3) continue;
      let l = r.left, t = r.top, rt = r.right, b = r.bottom;
      const g = it.kind === 'control' && icon(it.el);
      if (g) { l = g.left; t = g.top; rt = g.right; b = g.bottom; }
      let gone = false;
      for (let a = it.el; a && a !== root && a !== document.body; a = a.parentElement) {
        const cs = getComputedStyle(a);
        if (a !== it.el || it.kind === 'text') {
          if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
            const q = a.getBoundingClientRect();
            l = Math.max(l, q.left); t = Math.max(t, q.top); rt = Math.min(rt, q.right); b = Math.min(b, q.bottom);
          }
        }
        if (cs.position === 'fixed') break;
      }
      if (rt - l < 3 || b - t < 3) gone = true;
      if (gone) continue;
      if (!layers.has(it.el)) layers.set(it.el, layerOf(it.el));
      const trim = it.kind === 'text' ? Math.min((b - t) * 0.18, 6) : 1;
      const link = it.kind === 'control' && it.el.matches('a:not(.btn)');
      const tile = link && ((/^inline/.test(getComputedStyle(it.el).display) && /^rgba\(.*, 0\)$|transparent/.test(getComputedStyle(it.el).backgroundColor)) || [...it.el.children].some((k) => !/^inline/.test(getComputedStyle(k).display)));
      list.push({ it, tile, stack: it.el.closest('.stacks .cards > *'), l, t: t + trim, r: rt, b: b - trim, layer: layers.get(it.el) });
    }
    list.sort((x, y) => x.t - y.t);
    const out = [];
    for (let i = 0; i < list.length; i++) {
      const a = list[i];
      for (let j = i + 1; j < list.length; j++) {
        const c = list[j];
        if (c.t >= a.b - 1) break;
        if (a.layer !== c.layer || a.it.el === c.it.el) continue;
        if (a.it.el.contains(c.it.el) || c.it.el.contains(a.it.el)) continue;
        if (a.tile || c.tile) continue;
        if (a.stack && c.stack && a.stack !== c.stack) continue;
        const w = Math.min(a.r, c.r) - Math.max(a.l, c.l), h = Math.min(a.b, c.b) - Math.max(a.t, c.t);
        if (w <= 2 || h <= 2) continue;
        out.push({ a: a.it, b: c.it, w: Math.round(w), h: Math.round(h) });
      }
    }
    return out;
  };
  P.overlaps = overlaps;

  const wordFills = (h) => {
    let box = h;
    while (getComputedStyle(box).display === 'inline') box = box.parentElement;
    const cs = getComputedStyle(box);
    const room = (box.clientWidth - px(cs.paddingLeft) - px(cs.paddingRight)) * (box.currentCSSZoom || 1);
    let widest = 0;
    const walk = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      for (const m of n.nodeValue.matchAll(/\S+/g)) {
        const rg = document.createRange();
        rg.setStart(n, m.index);
        rg.setEnd(n, m.index + m[0].length);
        widest = Math.max(widest, [...rg.getClientRects()].reduce((s, q) => s + q.width, 0));
      }
    }
    return widest > room * 0.97 - 2;
  };
  const headOf = (el) => {
    const h = el.closest('h1, h2, h3'), count = el.closest('.cn');
    const nm = el.closest('.mm-sum .nm');
    if (nm) return nm;
    return h && h.matches('h2, h3') ? h : count && (count.closest('h2') || count.parentElement.querySelector(':scope > h2'));
  };
  const textPx = () => px(getComputedStyle(document.documentElement).fontSize), SECTION_PX = 1.2 * textPx();
  const excused = (t, grew, was, factor) => {
    if (t.el.closest('.tabbar') && grew > 1.1) return 'nav-label';
    const h = t.el.closest('h1, h2, h3');
    const titled = atTitleLimit(t.el, grew, was.title);
    if (titled) return titled;
    if (placeNameFault(t.el, grew, factor) === '') return 'place-name';
    const head = headOf(t.el);
    const text = textPx();
    const written = head && Math.max(head.matches('h3') ? 1.05 : 1.2, Math.min(1.25, (was.head || 0) * factor / text));
    if (head && grew < factor / written - 0.03) return '';
    const least = Math.max(text, innerWidth * 0.06);
    if (head && fontPx(head) >= least - 0.6 && (Math.abs(fontPx(t.el) - fontPx(head)) < 0.5 || grew >= Math.max(fontPx(head) / (was.head || SECTION_PX), innerWidth * 0.06 / SECTION_PX) - 0.03)) return 'section-heading';
    if (h && h.style.zoom && grew > 0.9 && fontPx(h) >= px(getComputedStyle(document.body).fontSize) - 0.6 && Math.abs(fontPx(t.el) - fontPx(h)) < 0.5 && (wordFills(h) || wordFillsTitle(h))) return 'whole-word';
    if (keepsOwnSize(t.el, grew)) return 'own-size';
    return '';
  };

  const namedOnesOf = (el) => {
    const row = el.closest('.ui-table.stk .tr:not(.th)');
    if (!row) return [];
    return [...row.querySelectorAll(':scope > .cel')].filter((c) => drawn(c) && [...c.querySelectorAll(':scope > .cl')].some(drawn) && [...c.querySelectorAll(':scope > .cv')].some(drawn));
  };
  const toWords = (s) => squash(s).toLowerCase().split(' ').filter(Boolean);
  const stem = (w) => w.replace(/:$/, '').replace(/ies$/, 'y').replace(/(ss|sh|ch|x)es$/, '$1').replace(/([^s])s$/, '$1');
  const newNamedCells = (el, now, base) => namedOnesOf(el).filter((c) => !base.cells.has(c)).map((c) => {
    const shown = [...now.text.values()].filter((t) => c.contains(t.el));
    return { c, names: shown.filter((t) => t.el.closest('.cl')).flatMap((t) => toWords(t.text).map(stem)), values: shown.filter((t) => t.el.closest('.cv')) };
  }).filter((c) => c.names.length && c.values.length);
  const movedToNamedCell = (was, now, base, used) => {
    const cells = newNamedCells(was.el, now, base), parts = was.text.split('·').map(squash).filter(Boolean);
    const taken = [...used];
    const bare = (t) => toWords(t.text.replace(/^\s*·|·\s*$/g, '')).join(' ');
    const free = (unit) => !taken.some((u) => u.nodes.some((node) => unit.nodes.includes(node)) && (u.piece < 0 || unit.piece < 0 || u.piece === unit.piece));
    const all = parts.length > 0 && parts.every((part) => {
      const said = toWords(part), words = said.length > 1 && said[0] === 'in' ? said.slice(1) : said;
      return cells.some((c) => {
        const wanted = [said, words, words.filter((w) => !c.names.includes(stem(w)))].map((w) => w.join(' ')).filter(Boolean);
        const units = c.values.map((t) => ({ said: bare(t), nodes: [t.node], piece: -1 }));
        units.push({ said: toWords(c.values.map((t) => t.text).join(' ')).join(' '), nodes: c.values.map((t) => t.node), piece: -1 });
        if (parts.length > 1)
          for (const t of c.values) t.text.split('·').forEach((piece, n) => units.push({ said: toWords(piece).join(' '), nodes: [t.node], piece: n }));
        const hit = units.find((u) => u.said && wanted.includes(u.said) && free(u));
        if (hit) taken.push(hit);
        return !!hit;
      });
    });
    if (all) used.splice(0, used.length, ...taken);
    return all;
  };
  const captionOfNewCell = (was, now, base) => {
    const row = was.el.closest('.ui-table.stk .tr:not(.th)'), caption = toWords(was.text).map(stem).join(' ');
    if (!row) return false;
    let whole = was.el;
    while (whole !== row && toWords(whole.textContent).map(stem).join(' ') === caption) whole = whole.parentElement;
    if (whole === row || !toWords(whole.textContent).map(stem).join(' ').startsWith(caption + ' ')) return false;
    const value = toWords(whole.textContent).slice(toWords(was.text).length).join(' ');
    return newNamedCells(was.el, now, base).some((c) => c.names.join(' ') === caption && (' ' + toWords(c.values.map((t) => t.text).join(' ')).join(' ') + ' ').includes(' ' + value + ' '));
  };
  const signOfWords = (was, now, base) => {
    const link = was.el.closest(CTL), before = new Set([...base.text.values()].flatMap((t) => [t.node, t.el]));
    if (!link || link === was.el || /[\p{L}\p{N}]/u.test(was.text)) return false;
    return [...now.text.values()].some((t) => link.contains(t.el) && !before.has(t.node) && /\p{L}/u.test(t.text));
  };
  const guardOpened = (el) => {
    const hint = el.closest('.guard-hint'), sign = el.closest('button[data-guard] .lk'), button = sign && sign.closest('button');
    return !!(hint && hint.hidden) || !!(button && !button.disabled && button.getAttribute('aria-disabled') !== 'true');
  };
  const inStackedRow = (el) => !!el.closest('.ui-table.stk .tr:not(.th)');
  const wordsBesideNames = (rec) => squash([...rec.text.values()].filter((t) => !t.el.closest('.ui-table.stk .cel > .cl')).map((t) => t.text).join(' ')).toLowerCase();

  const GROWTH_SLACK = 0.02;
  const CLOCK = /under a minute|\d+ h \d+ min|\d+ (s|sec|min|h)\b/g;
  const foldedAway = (el) => {
    const pane = el.closest('[id]:not([id=""])');
    for (let p = pane; p; p = p.parentElement && p.parentElement.closest('[id]')) {
      const way = document.querySelector('button[aria-expanded=false][aria-controls="' + CSS.escape(p.id) + '"]');
      const usable = way && drawn(way) && !way.disabled && way.getBoundingClientRect().right > 0;
      if (usable && getComputedStyle(p).display === 'none') return true;
    }
    return false;
  };
  const placeKept = (was) => {
    const here = [...document.querySelectorAll('nav a[aria-current=page]')].find((a) => drawn(a) && (squash(a.innerText) + ' ').startsWith(was.text + ' '));
    if (!here) return false;
    return !!was.el.closest('nav a[aria-current=page]') || (!!was.el.closest('h1') && [...document.querySelectorAll('h1')].some((h) => h !== was.el && drawn(h)));
  };
  const madeRoom = (el, r, width) => {
    const stack = el.closest('.stack');
    const all = stack && stack.closest('.stacks');
    const half = all && innerWidth <= 600 ? Math.max(all.clientWidth, px(all.style.getPropertyValue('--full-w')) || 0) / 2 - 12 : Infinity;
    const room = stack && Math.min(stack.clientWidth, half);
    if (stack && room < width && r.width >= room * 0.97 && (room === stack.clientWidth || width <= half * 1.15)) return true;
    const pane = el.closest('.pppreview'), acts = pane && pane.querySelector('.ppacts');
    if (!acts || r.width < 129) return false;
    const words = pane.querySelector('.ppinfo'), name = pane.querySelector('.ppinfo > h3');
    const beside = !!name && name.getBoundingClientRect().left >= r.right;
    const a = acts.getBoundingClientRect(), left = pane.getBoundingClientRect().bottom - a.bottom;
    const over = a.top - Math.max(r.bottom, beside ? words.getBoundingClientRect().bottom : 0);
    if (over > 48) return false;
    if (beside && r.width >= acts.clientWidth * 0.39) return true;
    return a.top >= r.bottom - 1 && a.bottom <= innerHeight && left <= 48;
  };
  P.compare = (root, base, opts) => {
    const out = [];
    out.excused = [];
    const told = new Set();
    const add = (kind, key, el, msg) => {
      const k = kind + '|' + key;
      if (told.has(k)) return;
      told.add(k);
      out.push({ kind, el, msg });
    };
    const now = P.snap(root, opts.unlocked);
    now.nodes = new Map([...now.text.values()].map((t) => [t.node, t]));
    const wasThere = new Set([...base.text.values()].flatMap((t) => [t.node, t.el]));
    const words = now.words, times = (all, part) => all.split(part).length;
    const shorts = opts.shorts || [], used = [], besideNow = wordsBesideNames(now), besideWas = base.beside;
    for (const [k, was] of base.text) {
      let t = now.text.get(k);
      if (!t && was.el.isConnected && was.node.isConnected && root.contains(was.el)) t = now.nodes.get(was.node);
      if (!t) {
        const low = was.text.toLowerCase();
        if (was.live || (was.text === 'Copied' && words.includes('copy'))) continue;
        const like = [...now.text.values()].find((o) => o.text === was.text && !wasThere.has(o.node) && !wasThere.has(o.el) && !base.hid.has(o.node));
        if (was.el.matches('.ui-table.stk > .th > :not(.cel)') && !was.el.checkVisibility()) continue;
        const inRow = inStackedRow(was.el);
        const line = was.el.matches('.cl') && was.el.closest('.tr');
        if (line && [...now.text.values()].some((o) => o.text === was.text && o.el.matches('.cl') && !wasThere.has(o.node) && line.contains(o.el) && o.h / was.h >= opts.factor - GROWTH_SLACK)) continue;
        if (inRow ? times(besideNow, low) >= times(besideWas, low) : times(words, low) >= times(base.words, low)) {
          if (like && /[\p{L}\p{N}]/u.test(was.text) && like.h / was.h < opts.factor - GROWTH_SLACK) t = like;
          else continue;
        }
      }
      if (!t) {
        const low = was.text.toLowerCase();
        if (/ so far\.?$|^\d+ (s|sec|min|h)$/.test(low) && low.replace(CLOCK, '@') !== low && words.replace(CLOCK, '@').includes(low.replace(CLOCK, '@'))) continue;
        if (movedToNamedCell(was, now, base, used) || captionOfNewCell(was, now, base) || signOfWords(was, now, base)) continue;
        if (shorts.some(([a, b]) => a === was.text && words.includes(b.toLowerCase()))) continue;
        if (foldedAway(was.el)) continue;
        if (placeKept(was)) continue;
        add('gone-200', was.what.replace(/\d+/g, '#'), was.what, 'shown at 100% text, not drawn at ' + opts.pct + '%');
        continue;
      }
      const grew = t.h / was.h;
      if (grew < opts.factor - GROWTH_SLACK) {
        const rule = excused(t, grew, was, opts.factor);
        if (rule) { out.excused.push({ rule, el: t.what, grew: +grew.toFixed(2) }); continue; }
        add('text-stays', name(t.el) + '|' + grew.toFixed(1), t.what, 'type of ' + was.h.toFixed(1) + 'px at 100% and ' + t.h.toFixed(1) + 'px at ' + opts.pct + '% (' + grew.toFixed(2) + ' times, not ' + opts.factor + ')');
      }
    }
    for (const [k, was] of base.pics) {
      const el = was.el.isConnected && root.contains(was.el) ? was.el : (now.pics.get(k) || {}).el;
      if (!el || !drawn(el)) {
        if (now.pics.size < base.pics.size) add('gone-200', 'pic|' + was.what, was.what, 'a picture shown at 100% text, not drawn at ' + opts.pct + '%');
        continue;
      }
      const r = el.getBoundingClientRect(), tile = el.parentElement;
      if (Math.abs(r.height - was.h) <= 1 && r.width <= was.w && Math.abs(r.width - tile.clientWidth) <= 1) continue;
      if (r.width < was.w && madeRoom(el, r, was.w)) continue;
      if (Math.abs(r.width - was.w) > 1 || Math.abs(r.height - was.h) > 1)
        add('pic-grew', was.what, was.what, 'a picture ' + was.w.toFixed(1) + 'x' + was.h.toFixed(1) + 'px at 100% and ' + r.width.toFixed(1) + 'x' + r.height.toFixed(1) + 'px at ' + opts.pct + '%');
    }
    for (const t of now.text.values()) {
      const was = base.hid.get(t.node), grew = was && px(getComputedStyle(t.el).fontSize) / was;
      if (was && !base.words.includes(t.text.toLowerCase()) && grew < opts.factor - GROWTH_SLACK && !excused({ ...t, h: fontPx(t.el) }, grew, {}, opts.factor))
        add('text-stays', name(t.el) + '|new' + grew.toFixed(1), t.what, 'words that show only at large text: type of ' + was.toFixed(1) + 'px at 100% and ' + (was * grew).toFixed(1) + 'px at ' + opts.pct + '% (' + grew.toFixed(2) + ' times, not ' + opts.factor + ')');
    }
    const count = (rec, key) => [...rec.bare.values()].filter((b) => b.key === key).length;
    for (const [el, was] of base.bare) {
      const on = el.isConnected && root.contains(el) && drawn(el);
      const t = now.bare.get(el) || (!on && [...now.bare.values()].find((b) => b.key === was.key));
      if (t && was.field && t.field) {
        const grew = t.field / was.field;
        if (grew < opts.factor - GROWTH_SLACK)
          add('text-stays', was.what + '|field', was.what, 'the field\'s type is ' + was.field.toFixed(1) + 'px at 100% and ' + t.field.toFixed(1) + 'px at ' + opts.pct + '% (' + grew.toFixed(2) + ' times, not ' + opts.factor + ')');
        const wrong = was.hint && !t.full && t.hint !== was.hint && !shorts.some(([a, b]) => a === was.hint && b === t.hint) && (!t.hint && (on ? el : t.el).placeholder ? 'is gone' : hintFault(on ? el : t.el, was.hint));
        if (wrong)
          add('gone-200', was.what + '|hint', was.what, 'its hint "' + was.hint + '" at 100% text is ' + (t.hint ? '"' + t.hint + '"' : 'gone') + ' at ' + opts.pct + '%, which ' + wrong);
      }
      if (on || was.inner) continue;
      if (count(now, was.key) >= count(base, was.key)) continue;
      if (!was.art && !was.field) {
        if (el.href && !/^\s*(#|javascript:)/i.test(el.getAttribute('href')) && worded(root).some((e) => e.href === el.href)) continue;
        const more = worded(root).filter((e) => keyOf(e) === was.key).length - (base.worded.get(was.key) || 0);
        if (count(now, was.key) + Math.max(0, more) >= count(base, was.key)) continue;
      }
      if (was.art && namedOnesOf(el).some((c) => [...now.bare.values()].some((b) => b.what === was.what && b.key === was.key && c.contains(b.el) && !base.cells.has(c)))) continue;
      if (was.art && guardOpened(el) || foldedAway(el)) continue;
      const holder = was.art && el.parentElement && el.parentElement.closest(CTL);
      if (holder && !drawn(holder)) continue;
      add('gone-200', was.what.replace(/\d+/g, '#'), was.what, (was.art ? 'an icon' : 'a control') + ' shown at 100% text, not drawn at ' + opts.pct + '%');
    }
    if (base.bar && base.bar.shown) for (const msg of barNameFaults(base.bar.size, opts.factor)) add('server-name', msg, name(base.bar.brand) + ' "' + base.bar.says + '"', msg + ' at ' + opts.pct + '%');
    for (const t of now.text.values()) {
      const broken = nameInPlace(t.el) && !base.split.has(t.node) && !wordsWhole(t.el);
      if (broken) add('place-name', name(t.el), t.what, 'a card name in an empty picture place breaks inside a word at ' + opts.pct + '%');
    }
    P.flat(root, (kind, key, el, msg) => { if (!base.flat.has(kind + '|' + key)) add(kind, key, el, msg); }, opts.pct + '%');
    return out;
  };

  P.flat = (root, add, at) => {
    for (const it of collect(root)) {
      const s = seenBox(it);
      if (s && s.cut.length) add('cut-200', it.what.replace(/\d+/g, '#') + s.cut[0], it.what, 'cut off at ' + at + ' text: its ' + s.cut.join(', its '));
    }
    for (const o of overlaps(root))
      add('overlap-200', name(o.a.el) + '|' + name(o.b.el), o.a.what, 'overlaps ' + o.b.what + ' by ' + o.w + 'x' + o.h + 'px at ' + at + ' text');
  };

  const scaleRules = (rules, f, undo) => {
    for (const rule of rules) {
      if (rule.cssRules && rule.cssRules.length) scaleRules(rule.cssRules, f, undo);
      if (!rule.style) continue;
      const was = rule.style.getPropertyValue('font-size');
      if (!was || !/\d(\.\d+)?px/.test(was)) continue;
      if (/^(html|:root)\b[^ ,]*$/.test(rule.selectorText || '')) continue;
      const pr = rule.style.getPropertyPriority('font-size');
      rule.style.setProperty('font-size', was.replace(/(\d*\.?\d+)px/g, (m, n) => +n * f + 'px'), pr);
      undo.push(() => rule.style.setProperty('font-size', was, pr));
    }
  };
  let undo = [];
  P.unscale = async () => {
    undo.reverse().forEach((go) => go());
    undo = [];
    window.dispatchEvent(new Event('resize'));
    await settleScroll();
  };
  P.setScale = async (mode, f) => {
    if (undo.length) await P.unscale();
    const html = document.documentElement;
    const hold = (el) => {
      const v = el.style.getPropertyValue('font-size'), pr = el.style.getPropertyPriority('font-size');
      undo.push(() => (v ? el.style.setProperty('font-size', v, pr) : el.style.removeProperty('font-size')));
    };
    if (mode === 'browser') {
      hold(html);
      html.style.setProperty('font-size', px(getComputedStyle(html).fontSize) * f + 'px', 'important');
    } else if (mode === 'text') {
      const els = [html, ...document.querySelectorAll('body, body *')];
      const sizes = els.map((el) => px(getComputedStyle(el).fontSize));
      els.forEach((el, i) => {
        if (!sizes[i] || !el.style) return;
        hold(el);
        el.style.setProperty('font-size', sizes[i] * f + 'px', 'important');
      });
      for (const sheet of document.styleSheets) {
        let rules = null;
        try { rules = sheet.cssRules; } catch (e) { rules = null; }
        if (rules) scaleRules(rules, f, undo);
      }
    }
    window.dispatchEvent(new Event('resize'));
    await settleScroll();
    await settleScroll();
  };

  const pending = () =>
    Object.keys(window).filter((k) => k.startsWith('Mtg')).some((k) => {
      const o = window[k];
      return !!(o && ((o.backPending && o.backPending()) || (o.backLanding && o.backLanding())));
    });
  P.quiet = async () => {
    await frame();
    for (let i = 0; i < 400 && (pending() || document.querySelector('.mtgbox-scrim.out')); i++) await sleep(4);
    await frame();
  };
  let sent = 0, open = 0;
  const ask = window.fetch;
  window.fetch = (...a) => {
    sent++;
    open++;
    return ask.apply(window, a).finally(() => { open--; });
  };
  P.answered = async (before) => {
    if (sent === before) return;
    for (let i = 0; i < 100 && open; i++) await sleep(20);
    await sleep(60);
    await P.quiet();
  };
  P.sent = () => sent;
  P.waiting = () => open;
  P.loaded = async () => {
    await frame();
    for (let i = 0; i < 150; i++) {
      if (!open && ![...document.querySelectorAll('.loading, .skel, [aria-busy=true]')].some((e) => drawn(e) && e.closest('[role=dialog], .printpick, .cardview, .mtgbox'))) break;
      await sleep(10);
    }
  };

  const floating = () => {
    const out = [];
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT, (el) => {
      if (el instanceof SVGElement) return NodeFilter.FILTER_REJECT;
      const cs = getComputedStyle(el);
      if (cs.display === 'none') return NodeFilter.FILTER_REJECT;
      return cs.position === 'fixed' || cs.position === 'absolute' ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
    });
    for (let el = walk.nextNode(); el; el = walk.nextNode()) {
      if (!el.checkVisibility({ visibilityProperty: true })) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 40 || r.height < 20 || el.tagName === 'LABEL') continue;
      out.push(el);
    }
    return out;
  };
  P.mark = () => { P.before = new Set(floating()); };
  P.fresh = (than) => {
    const old = than || P.before;
    let news = floating().filter((e) => !old.has(e) && drawn(e));
    news = news.filter((e) => !news.some((o) => o !== e && o.contains(e)));
    const roots = [];
    for (let e of news) {
      if (!e.querySelector(CTL) && squash(e.innerText).length < 3) continue;
      if (e.matches('.pppreview .ppbig')) continue;
      for (;;) {
        const r = e.getBoundingClientRect();
        const full = r.width >= innerWidth - 1 && r.height >= innerHeight - 1;
        const kids = [...e.children].filter((k) => drawn(k) && k.getBoundingClientRect().height > 1);
        if (full && kids.length === 1 && !squash([...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.nodeValue).join(''))) { e = kids[0]; continue; }
        break;
      }
      roots.push(e);
    }
    return roots;
  };

  const OPEN = 'details.dd > summary, details.pickm > summary, [aria-haspopup]:not([aria-haspopup=false]), .kebab, [data-box-open], .sp-open, .msel-btn, input[role=combobox], input[list], ' +
    '.cardlink, button[data-card], a[data-card], .deckview .row, .deckview .c, .bn-open, [data-bell], [data-bell-open]';
  P.openers = (root) => {
    const out = [], count = {}, words = {};
    const all = [...new Set([...root.querySelectorAll(OPEN), ...[...root.querySelectorAll('button, a.btn')].filter((b) => /…\s*$/.test(squash(b.textContent))),
      ...[...root.querySelectorAll('button:not([role=option], [role=menuitemcheckbox], [role=tab], [role=switch], .bx, .close), [role=button]' + (root === document.body ? ', main a[href][class]' : ', a[href][role=menuitem], .menu a[href]'))]])];
    for (const el of all) {
      if (!drawn(el) || el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
      if (el.tagName === 'SUMMARY' && el.parentElement.open) continue;
      if (root === document.body && el.closest('.menu:not(.navmenu), .ctxmenu, .mtgbox-scrim, .sp-filters.open')) continue;
      const card = el.matches('.cardlink, [data-card], .deckview .row, .deckview .c');
      const up = el.parentElement && el.parentElement.closest('[class]');
      const box = el.getAttribute('data-box-open') || '';
      const sig = [el.tagName, [...el.classList].filter((c) => !/^(on|sel|active|mv-|wide-word)/.test(c)).sort().join('.'), el.getAttribute('aria-haspopup') || '', box,
        /…\s*$/.test(squash(el.textContent)) || el.matches('.msel-btn, input') || root !== document.body ? label(el).replace(/“[^”]*”/g, '“”') : '', card ? 'card' : '', up ? up.classList[0] || '' : ''].join('|');
      const plain = !el.matches(OPEN) && !/…\s*$/.test(squash(el.textContent));
      const many = plain && root === document.body, word = label(el).replace(/“[^”]*”/g, '“”').replace(/\d+/g, '#');
      if (many && (words[sig] = words[sig] || new Set()).has(word)) continue;
      if (many) words[sig].add(word);
      const n = (count[sig] = (count[sig] || 0) + 1);
      if (n > (many ? 4 : el.matches('.kebab, summary') && root === document.body ? 2 : 1)) continue;
      out.push({ el, plain, more: many && n > 1 ? 'more|' + location.pathname.replace(/\d+/g, '#') + '|' + sig + word : '', sig: sig + '#' + n, what: name(el) + ' "' + label(el).slice(0, 40) + '"' });
    }
    return out;
  };
  const CONTEXT = 'main li, main tr, main .tr, main .row, main .c, main .rd, main article, main [data-card], main [data-deck-id], main .tile, main .post, main [class*=row], main [data-list], main [class*=cmt], .mtgbox li, .mtgbox [class*=row]';
  P.contexts = (root) => {
    const out = [], count = {};
    for (const el of document.querySelectorAll(CONTEXT)) {
      if (!drawn(el) || el.closest('.menu, .ctxmenu') || (root ? !root.contains(el) : el.closest('.mtgbox'))) continue;
      const sig = 'context|' + el.tagName + '|' + [...el.classList].filter((c) => !/^(on|sel|wide-word)/.test(c)).sort().join('.');
      if (count[sig]) continue;
      count[sig] = 1;
      out.push({ el, sig, what: name(el) + ' (long press)', context: true });
    }
    return out;
  };
  P.press = (op) => {
    const el = op.el;
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect();
    const at = { bubbles: true, cancelable: true, clientX: r.left + Math.min(20, r.width / 2), clientY: r.top + Math.min(12, r.height / 2) };
    if (op.context) { el.dispatchEvent(new MouseEvent('contextmenu', at)); return; }
    if (el.matches('input')) {
      el.focus();
      el.setAttribute('data-pp-typed', el.value);
      el.value = 'so';
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return;
    }
    if (el.focus) el.focus({ preventScroll: true });
    el.dispatchEvent(new PointerEvent('pointerdown', at));
    el.dispatchEvent(new PointerEvent('pointerup', at));
    el.click();
  };
  const until = async (find) => {
    for (let i = 0; i < 200; i++) {
      const got = find();
      if (got) return got;
      await sleep(20);
    }
    return null;
  };
  P.unlock = () => {
    document.dispatchEvent(new Event('pointermove'));
    return until(() => [...document.querySelectorAll('button[data-guard]')].filter(drawn).every((b) => !b.disabled && b.getAttribute('aria-disabled') !== 'true'));
  };
  const go = {
    find: async (what, hidden) => {
      const one = typeof what === 'function' ? what : () => [...document.querySelectorAll(what)].find((e) => hidden || drawn(e));
      const el = await until(one);
      if (!el) throw new Error('not on this page: ' + what);
      for (let a = el; a; a = a.parentElement) if (a.tagName === 'DETAILS' && !a.open) a.open = true;
      return el;
    },
    row: (fits) => go.find(() => [...document.querySelectorAll('.deckview .row[data-card], .deckview .c[data-card]')].find((c) => drawn(c) && fits(c))),
    type: (el, words) => {
      el.focus();
      el.setAttribute('data-pp-typed', '');
      el.value = words;
      el.dispatchEvent(new Event('input', { bubbles: true }));
    },
    menu: (el) => P.press({ el, context: true }),
    close: async () => { await P.quiet(); await P.loaded(); await P.closeAll(); },
    item: async (words) => {
      const el = await until(() => [...document.querySelectorAll('.ctxmenu [role^=menuitem], .ctxmenu button, .ctxmenu a')].find((e) => drawn(e) && words.test(squash(e.innerText))));
      if (!el) throw new Error('no menu entry ' + words);
      const from = el.closest('.ctxmenu');
      el.click();
      await until(() => !from || !from.isConnected || !drawn(from));
      await P.quiet();
    },
  };
  P.closeAll = async () => {
    for (const i of document.querySelectorAll('input[data-pp-typed]')) {
      i.value = i.getAttribute('data-pp-typed');
      i.removeAttribute('data-pp-typed');
      i.dispatchEvent(new Event('input', { bubbles: true }));
      i.blur();
    }
    for (let i = 0; i < 8; i++) {
      if (!P.fresh().length) break;
      const at = document.activeElement && document.activeElement !== document.body ? document.activeElement : document;
      if (at.matches && at.matches('input')) at.blur();
      at.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
      await P.quiet();
      if (i > 1) {
        const call = (o, f, ...a) => { try { if (window[o] && window[o][f]) window[o][f](...a); } catch (e) { return; } };
        call('MtgMenu', 'close', false); call('MtgBox', 'close'); call('MtgCardView', 'close'); call('MtgPrintPick', 'close');
        call('MtgSearchPanel', 'closeSheet');
        document.querySelectorAll('details.dd[open], details.pickm[open]').forEach((d) => { d.open = false; });
        document.querySelectorAll('.toast').forEach((t) => { const x = t.querySelector('.close'); if (x) x.click(); else t.remove(); });
        const scrim = document.querySelector('.msel-scrim, .cs-scrim, .pickm-scrim');
        if (scrim) scrim.click();
        await P.quiet();
      }
    }
    const said = () => P.fresh().length && P.fresh().every((e) => e.matches('[role=status]'));
    for (let i = 0; i < 25 && said(); i++) await sleep(100);
    return P.fresh().map(name);
  };
  const hash = (s) => {
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(36) + '.' + s.length.toString(36);
  };
  P.shape = (root) => hash([...root.querySelectorAll('*')].map((e) => e.tagName + '.' + (typeof e.className === 'string' ? e.className : '')).join(' ') +
    squash(root.innerText));
  P.look = (root) => hash([...root.querySelectorAll('*')].map((e) => e.tagName + '.' + (typeof e.className === 'string' ? e.className : '')).join(' ') +
    squash(root.innerText).replace(/\d+/g, '#'));

  P.fixedOver = () => {
    const out = [];
    const each = (rules) => {
      for (const r of rules) {
        if (r.cssRules && r.cssRules.length) each(r.cssRules);
        if (r.style && r.style.position === 'fixed') out.push(r.selectorText);
      }
    };
    for (const s of document.styleSheets) { try { each(s.cssRules); } catch (e) { continue; } }
    return [...new Set(out)];
  };
  const chainMatches = (root) => {
    const found = [];
    for (const sel of P.fixedOver()) {
      try {
        if (root.closest(sel) || root.querySelector(sel)) found.push(sel);
      } catch (e) { continue; }
    }
    return found;
  };

  P.card = async (opts) => {
    const res = { found: [], excused: [], panels: [] };
    const roots = opts.ids.map((i) => document.getElementById(i)).filter((e) => e && drawn(e));
    for (const root of [document.body, ...roots]) {
      const at = root === document.body ? 'the card' : '#' + root.id;
      if (root.id) res.panels.push(root.id);
      const got = await P.reach(root, opts);
      const over = [...document.querySelectorAll('[role=dialog][aria-modal=true]')].some(drawn);
      if (root !== document.body || !over) for (const f of got.out) res.found.push({ ...f, el: f.el + ' in ' + at });
      if (opts.factor === 1) { P.base[at] = P.snap(root); continue; }
      const diff = P.compare(root, P.base[at], opts);
      for (const f of diff) res.found.push({ ...f, el: f.el + ' in ' + at });
      res.excused.push(...diff.excused);
    }
    return res;
  };

  P.run = async (opts) => {
    const res = { found: [], popups: [], stuck: [], excused: [], changed: [] };
    const seen = new Map(opts.seen || []);
    const deadline = performance.now() + opts.budget;
    const texts = opts.scales;
    for (let i = 0; i < 4; i++) history.pushState(history.state, '');
    const theme0 = document.documentElement.getAttribute('data-theme');
    const theme = (t) => document.documentElement.setAttribute('data-theme', t);
    let pressed = [];
    const opened = new Set(), lost = new Map(), sure = new Set();
    const wide0 = innerWidth;
    let before = '', wide1 = wide0;
    const widest = new Map();
    const pageWide = () => {
      if (!document.getElementById('pp-clip')) return document.documentElement.scrollWidth;
      const main = document.querySelector('main') || document.body;
      return Math.max(wide0, main.getBoundingClientRect().left + main.scrollWidth);
    };
    const again = async (path) => {
      await P.closeAll();
      if (path[path.length - 1].plain) before = behindIt();
      wide1 = pageWide();
      P.mark();
      let top = [document.body];
      pressed = [];
      for (const step of path) {
        if (step.go !== undefined) {
          const was = new Set(floating());
          try { await P.places[step.go](go); } catch (e) { res.stuck.push(step.what + ': ' + e.message); return []; }
          const open = () => (step.root ? [...document.querySelectorAll(step.root)].filter(drawn) : P.fresh(was)).filter((e) => !e.closest('.toast'));
          await P.quiet();
          await until(() => open().length);
          await P.quiet();
          await P.loaded();
          pressed.push(step.what);
          top = open();
          const over = top.filter((e) => e.closest('[aria-modal=true], .mtgbox-scrim'));
          if (over.length) top = over;
          continue;
        }
        if (step.load) {
          if (!drawn(step.load) && window.MtgBox && window.MtgBox.openElement) { window.MtgBox.openElement(step.load.id); await P.quiet(); }
          if (!drawn(step.load)) return [];
          top = [step.load];
          pressed.push(step.what);
          continue;
        }
        const scope = step.depth ? top : [document.body];
        let op = null;
        for (const sc of scope) {
          if (step.el && step.el.isConnected && drawn(step.el) && !step.el.disabled) op = { ...step };
          else {
            const all = step.context ? P.contexts(step.depth ? sc : null) : P.openers(sc);
            const word = step.el && label(step.el);
            op = all.find((o) => o.sig === step.sig) || (word && all.find((o) => label(o.el).replace(/\d+/g, '#') === word.replace(/\d+/g, '#')));
          }
          if (op) break;
        }
        pressed.push(step.sig + (op ? label(op.el) : ''));
        const was = new Set(floating());
        const shapes = top.map((t) => P.shape(t));
        const calls = P.sent();
        if (step.run) document.body.dispatchEvent(new KeyboardEvent('keydown', { key: step.run, bubbles: true, cancelable: true }));
        else if (op) P.press(op);
        else return [];
        await P.quiet();
        await P.loaded();
        const onlyToasts = () => P.fresh(was).every((e) => e.closest('.toast'));
        const typed = !step.run && op.el.matches('input');
        if (!P.fresh(was).length) { await P.answered(calls); await P.loaded(); }
        for (let i = 0; typed && i < 40 && !P.fresh(was).length; i++) await sleep(20);
        if (opts.first && step.depth && step.plain && onlyToasts()) { for (let i = 0; i < (P.waiting() ? 60 : 15) && onlyToasts(); i++) await sleep(20); await P.quiet(); }
        if (step.depth && !P.fresh(was).length && top.every((t) => !drawn(t))) { for (let i = 0; i < 6 && !P.fresh(was).length; i++) await sleep(15); await P.quiet(); await P.loaded(); }
        const news = P.fresh(was);
        const kept = step.depth && !typed ? top.filter((t, i) => t.isConnected && drawn(t) && P.shape(t) !== shapes[i]) : [];
        top = news.length ? news : kept;
        if (!top.length) return top;
      }
      return top;
    };
    const pageTold = new Set();
    const changes = new Map();
    const stillGone = async (root, found, mode) => {
      await P.unscale();
      await P.quiet();
      const plain = P.snap(root);
      await P.setScale(mode.name, mode.factor);
      await P.quiet();
      const now = new Set(P.compare(root, plain, { ...opts, factor: mode.factor, pct: mode.pct }).filter((f) => f.kind === 'gone-200').map((f) => f.el));
      return found.filter((f) => f.kind !== 'gone-200' || now.has(f.el));
    };
    const pageAfter = async (path, way, said, mode) => {
      if (mode.factor === 1) { changes.set(way, P.look(ground())); return; }
      const states = new Set();
      for (let i = 0; i < 3; i++) {
        if (i) await again(path);
        await P.unscale();
        await P.quiet();
        const state = P.look(ground()), known = states.has(state) || behindIt() === asOpened, plain = known ? null : P.snap(document.body);
        await P.setScale(mode.name, mode.factor);
        await P.quiet();
        if (states.has(state)) break;
        states.add(state);
        if (known) continue;
        const got = P.compare(document.body, plain, { ...opts, factor: mode.factor, pct: mode.pct });
        let all = got;
        if (got.some((f) => f.kind === 'gone-200')) {
          all = await stillGone(document.body, got, mode);
        }
        for (const f of all) {
          if (pageTold.has(mode.key + f.kind + f.el)) continue;
          pageTold.add(mode.key + f.kind + f.el);
          res.found.push({ ...f, theme: opts.themes[0], mode: mode.key, at: 'the page after ' + said });
        }
        for (const x of got.excused) res.excused.push({ ...x, theme: opts.themes[0], mode: mode.key, at: 'the page after ' + said });
        if (state === changes.get(way)) break;
      }
      res.changed.push(said + ' [' + mode.key + ']');
    };
    const clipped = (e) => { for (let a = e.parentElement; a && a !== document.body; a = a.parentElement) if (getComputedStyle(a).overflowX !== 'visible') return true; return false; };
    const farthest = () => {
      const past = [...document.querySelectorAll('body *')].filter((e) => drawn(e) && e.getBoundingClientRect().right > innerWidth + 1 && !clipped(e)).sort((a, b) => b.getBoundingClientRect().right - a.getBoundingClientRect().right)[0];
      return past ? name(past) + ' in ' + name(past.parentElement) : 'nothing drawn';
    };
    const stands = async (root) => {
      const got = await P.reach(root, opts);
      if (got.out.some((f) => !sure.has(f.kind + f.el))) {
        let last = null;
        for (let i = 0; i < 5; i++) {
          await sleep(100);
          await P.quiet();
          last = new Set((drawn(root) ? (await P.reach(root, opts)).out : []).map((f) => f.kind + f.el));
          const open = got.out.filter((f) => !sure.has(f.kind + f.el)), again = open.filter((f) => last.has(f.kind + f.el));
          if (!again.length || (i && again.length === open.length)) break;
        }
        got.out = got.out.filter((f) => last.has(f.kind + f.el));
        got.out.forEach((f) => sure.add(f.kind + f.el));
      }
      return got;
    };
    const visit = async (path, mode) => {
      if (performance.now() > deadline) { res.stuck.push('out of time at ' + path.map((s) => s.what).join(' > ')); return; }
      const way = path.map((s) => s.sig || s.what).join(' > ');
      if (dead.has(way)) return;
      const roots = await again(path);
      const wide = pageWide(), said = path.map((s) => s.what).join(' > ');
      if (wide > (widest.get(mode.key) || wide0) + 1) {
        const late = wide1 > wide0 + 1 ? ' or an earlier press' : '';
        res.found.push({ kind: 'page-wide', el: said.slice(0, 120), msg: 'the page is ' + Math.round(wide - wide0) + 'px wider than the screen after this' + late + ', out to ' + farthest(), theme: opts.themes[0], mode: mode.key, at: said });
        widest.set(mode.key, wide);
      }
      if (wide > wide0 + 1 && !document.getElementById('pp-clip')) {
        const st = document.createElement('style');
        st.id = 'pp-clip';
        st.textContent = 'html,body{overflow-x:clip!important}';
        document.head.appendChild(st);
        await frame();
        await frame();
      }
      if (!roots.length) {
        if (path.length === 1 && path[0].plain && !opts.only && !opts.first && (mode.factor === 1 ? behindIt() !== before : changes.has(way))) await pageAfter(path, way, said, mode);
        (document.activeElement || document.body).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
        await P.quiet();
        if (mode.factor === 1 && !opened.has(way)) {
          if (!changes.has(way)) dead.add(way);
          for (const m of opts.scales) lost.delete(way + '|' + m.key);
        } else if ((opts.only || opened.has(way)) && path.length === 1) {
          lost.set(way + '|' + mode.key, [path[0].sig || path[0].what, path[0].what, mode.key]);
        }
        return;
      }
      if (mode.factor === 1) opened.add(way);
      if (mode.factor === 1 && opts.only) return;
      const title = path.map((s) => s.what).join(' > ');
      const ways = pressed.join('>');
      const behind = roots.some((e) => e.closest('[aria-modal=true], .mtgbox-scrim'));
      for (const root of roots) for (const e of [root, ...root.querySelectorAll('[role=dialog][id]')]) if (e.id) boxes.add(e.id);
      for (const root of roots) {
        if ((behind || opts.first) && root.closest('.toast')) continue;
        const at = ways + '|' + roots.indexOf(root), alike = way + '|' + roots.indexOf(root);
        const keep = (tail) => { P.base[at + tail] = P.snap(root); P.base['alike ' + alike + tail] = P.base[at + tail]; };
        const versus = async (tail) => {
          const near = P.base['alike ' + alike + tail];
          let own = P.base[at + tail];
          if (!own && !near) {
            await P.unscale();
            await P.quiet();
            own = P.snap(root);
            P.base[at + tail] = own;
            await P.setScale(mode.name, mode.factor);
            await P.quiet();
          }
          const look = () => P.compare(root, own || near, { ...opts, factor: mode.factor, pct: mode.pct });
          let diff = look();
          if (own && diff.some((f) => f.kind === 'gone-200')) {
            for (let i = 0; i < 7 && diff.some((f) => f.kind === 'gone-200'); i++) {
              await sleep(100);
              await P.loaded();
              diff = look();
            }
          }
          let out = own ? diff : diff.filter((f) => f.kind !== 'gone-200' && f.kind !== 'pic-grew');
          if (out.some((f) => f.kind === 'gone-200')) {
            out = await stillGone(root, out, mode);
          }
          out.excused = diff.excused;
          return out;
        };
        const shape = mode.key + '|' + P.shape(root) + (root.matches('.ctxmenu') ? '|' + (window.__opener || '') : '');
        const known = seen.has(shape);
        if (known && mode.factor === 1) keep('');
        if (!known || seen.get(shape) > path.length) seen.set(shape, path.length);
        else continue;
        if (!known) {
          const row = { path: title, root: name(root), mode: mode.key, fixed: chainMatches(root), id: root.id, themes: [] };
          for (const t of opts.themes) {
            theme(t);
            const got = await stands(root);
            row.items = got.items; row.scrollers = got.scrollers; row.steps = got.steps; row.themes.push(t);
            for (const f of got.out) res.found.push({ ...f, theme: t, mode: mode.key, at: title });
            if (mode.factor === 1) {
              if (t === opts.themes[0]) keep('');
            } else {
              const diff = (await versus('')) || [];
              row.compared = !!P.base[at] || !!P.base['alike ' + alike];
              for (const f of diff) res.found.push({ ...f, theme: t, mode: mode.key, at: title });
              for (const x of diff.excused || []) res.excused.push({ ...x, theme: t, mode: mode.key, at: title });
            }
          }
          theme(opts.themes[0]);
          const folds = [...root.querySelectorAll('details:not([open]):not(.dd):not(.pickm), button[aria-expanded=false]:not([aria-haspopup]):not(.msel-btn)')].filter(drawn);
          if (folds.length) {
            const before = new Map(folds.map((d) => [d, d.textContent]));
            const answered = new Set();
            for (const d of folds) {
              if (d.matches('details')) d.open = true; else d.click();
              if (d.matches('details') || !d.isConnected || d.getAttribute('aria-expanded') !== 'false') answered.add(d);
            }
            await P.quiet();
            await P.loaded();
            row.folds = folds.length;
            const shut = (d) => d.isConnected && d.getAttribute('aria-expanded') === 'false' && d.textContent === before.get(d);
            const waiting = (d) => !answered.has(d) && !d.disabled && d.getAttribute('aria-disabled') !== 'true';
            for (let i = 0; i < 25 && folds.some(waiting); i++) {
              for (const d of folds) if (!shut(d)) answered.add(d);
              if (folds.some(waiting)) await sleep(20);
            }
            const still = [];
            for (const d of folds) {
              if (answered.has(d) || d.disabled || d.getAttribute('aria-disabled') === 'true' || !shut(d)) continue;
              d.click();
              for (let i = 0; i < 10 && shut(d); i++) await sleep(50);
              if (shut(d)) still.push(d);
            }
            if (still.length < folds.length) await P.quiet();
            for (const d of still) res.found.push({ kind: 'dead-fold', el: name(d) + ' "' + before.get(d).trim().slice(0, 60) + '"', msg: 'opens nothing when pressed', theme: opts.themes[0], mode: mode.key, at: title });
            const told = new Set(res.found.filter((g) => g.at === title && g.mode === mode.key).map((g) => g.theme + g.kind + g.el + g.msg));
            const add = (f, t) => { if (!told.has(t + f.kind + f.el + f.msg)) res.found.push({ ...f, theme: t, mode: mode.key, at: title + ' (its folds open)' }); };
            for (const t of drawn(root) ? opts.themes : []) {
              theme(t);
              (await stands(root)).out.forEach((f) => add(f, t));
              if (mode.factor === 1) { if (t === opts.themes[0]) keep('|folds'); continue; }
              ((await versus('|folds')) || []).forEach((f) => add(f, t));
            }
            theme(opts.themes[0]);
          }
          res.popups.push(row);
        }
        {
          if (path.length < opts.depth && !opts.places) {
            const held = path.length === 1 && !path[0].context ? P.contexts(root).map((o) => ({ ...o, plain: true })) : [];
            const kids = [...P.openers(root), ...held].filter((o) => !o.plain || (path.length === 1 && !path[0].load)).map((o) => ({ sig: o.sig, what: o.what, depth: path.length, plain: o.plain, context: !!o.context }));
            for (const k of kids) {
              const key = 'plain|' + name(root).replace(/\d+/g, '#') + '|' + k.sig;
              if (k.plain && dead.has(key) && (!acts.has(key) || acts.get(key).has(mode.key))) continue;
              const was = res.popups.length;
              await visit([...path, k], mode);
              if (k.plain && res.popups.length === was) {
                dead.add(key);
                await P.closeAll();
                if (behindIt() !== before && !acts.has(key)) acts.set(key, new Set());
                if (acts.has(key)) acts.get(key).add(mode.key);
              }
            }
            if (roots.length > 1 && kids.length) return;
          }
        }
      }
    };
    for (let y = 0; y < document.body.scrollHeight && !opts.only; y += innerHeight) { scrollTo(0, y); await frame(); }
    for (let i = 0; i < 80 && [...document.querySelectorAll('main [role=status]')].some((e) => drawn(e) && /^(Loading|Reading)/.test(squash(e.textContent))); i++) await sleep(25);
    scrollTo(0, 0);
    await P.quiet();
    addEventListener('click', (e) => { if (e.target.closest && e.target.closest('a[href]')) e.preventDefault(); });
    P.mark();
    const open = [...document.querySelectorAll('[role=dialog]')].filter((e) => {
      if (!drawn(e) || e.getAttribute('aria-modal') !== 'true') return false;
      for (let a = e; a && a !== document.body; a = a.parentElement) if (getComputedStyle(a).position === 'fixed') return true;
      return false;
    });
    const bars = new Set(opts.bars || []);
    const dead = new Set(opts.dead || []);
    const acts = new Map();
    const ground = () => document.querySelector('main') || document.body, behindIt = () => P.shape(ground()), asOpened = behindIt();
    const boxes = new Set(opts.boxes || []);
    const closed = [];
    const steps = opts.places ? opts.places.map((s) => ({ ...s, sig: s.what, depth: 0 })) : opts.pops === false || opts.rest ? [] : open.length ? open.map((e) => ({ load: e, what: 'open with the page', depth: 0 })) : [...P.openers(document.body), ...P.contexts()].filter((o) => {
      if (opts.first && !new RegExp(opts.first, 'i').test(o.sig + ' ' + o.what)) return false;
      if (dead.has(o.sig) || (opts.only && !opts.only.includes(o.sig))) return false;
      if (o.more && !opts.only) { if (bars.has(o.more)) return false; bars.add(o.more); }
      if (!o.el.closest('header.topbar, .tabbar')) return true;
      if (!opts.only && bars.has(o.sig)) return false;
      bars.add(o.sig);
      return true;
    }).map((o) => ({ el: o.el, sig: o.sig, what: o.what, plain: o.plain, context: !!o.context, depth: 0 }));
    res.dialogs = [...document.querySelectorAll('.mtgbox[role=dialog][id]')].map((e) => e.id);
    for (const r of opts.places || opts.pops === false || opts.rest || opts.first ? [] : opts.recipes || []) if (!bars.has(r.what)) { if (!opts.only) steps.push({ run: r.key, what: r.what, sig: r.what, depth: 0 }); bars.add(r.what); }
    const pageModes = opts.places || opts.only || opts.first || opts.rest ? [] : texts;
    const readings = pageModes.map((mode) => ({ mode, at: 'the page', unlocked: false }));
    if (window.MtgGuard && [...document.querySelectorAll('button[data-guard]')].some(drawn)) readings.push(...pageModes.map((mode) => ({ mode, at: 'the page once its buttons unlock', unlocked: true })));
    let whole = null;
    for (const { mode, at, unlocked } of readings) {
      if (unlocked && !await P.unlock()) { res.stuck.push('its buttons never unlock'); break; }
      if (mode.name) await P.setScale(mode.name, mode.factor);
      if (mode.factor === 1) {
        whole = P.snap(document.body, unlocked);
        if (!unlocked) res.page = whole.text.size;
      } else {
        for (const t of opts.themes) {
          theme(t);
          const diff = P.compare(document.body, whole, { ...opts, factor: mode.factor, pct: mode.pct, unlocked });
          for (const f of diff) {
            pageTold.add(mode.key + f.kind + f.el);
            res.found.push({ ...f, theme: t, mode: mode.key, at });
          }
          for (const x of diff.excused) res.excused.push({ ...x, theme: t, mode: mode.key, at });
        }
        theme(opts.themes[0]);
      }
      if (mode.name) await P.unscale();
    }
    for (const mode of texts) {
      if (mode.name) await P.setScale(mode.name, mode.factor);
      P.mark();
      for (const s of steps) {
        const on = s.el && s.el.getAttribute('aria-pressed');
        await visit([s], mode);
        if (on === 'false' && s.el.isConnected && s.el.getAttribute('aria-pressed') === 'true') { await P.closeAll(); s.el.click(); await P.quiet(); }
      }
      if (mode === texts[0] && opts.pops !== false && !opts.places && !opts.only && !opts.first) {
        await P.closeAll();
        for (const e of document.querySelectorAll('.mtgbox[role=dialog][id]')) if (!drawn(e) && !boxes.has(e.id)) closed.push({ load: e, what: '#' + e.id, depth: 0 });
      }
      for (const s of closed) await visit([s], mode);
      const left = await P.closeAll();
      if (left.length) res.stuck.push('stays open: ' + left.join(', '));
      if (mode.name) await P.unscale();
    }
    if (theme0 === null) document.documentElement.removeAttribute('data-theme');
    else theme(theme0);
    res.seen = [...seen];
    res.lost = [...lost.values()];
    res.bars = [...bars];
    res.boxes = [...boxes];
    res.dead = [...dead].filter((k) => k.startsWith('plain|') && !acts.has(k));
    return res;
  };
})();
