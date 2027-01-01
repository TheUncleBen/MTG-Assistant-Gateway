  const CARD_SIDES = 63 / 88;
  const pictures = (root) => {
    const found = [];
    const painted = (cs) => /url\(/.test(cs.backgroundImage) || !/^rgba\(.*, 0\)$|transparent/.test(cs.backgroundColor);
    for (const el of root.querySelectorAll('*')) {
      if (el.matches('div.ph') && el.querySelector(':scope > .avatar')) continue;
      const named = el.matches('.pic, .ph, .thumb, .cover, .art, .cardimg, picture, [class*=thumb]');
      if (el instanceof SVGElement || (!named && el.matches('button, summary, a, input, select, textarea, video, canvas'))) continue;
      if (el.closest('header.topbar, .tabbar, .brand, .avatar, [class*=avatar], .menu, .ctxmenu, .mtgmenu, .switch, .curve, .bar, [class*=chart]')) continue;
      const cs = getComputedStyle(el);
      if (/^(inline|contents|none)$/.test(cs.display) && el.tagName !== 'IMG') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 30 || r.height < 30 || !el.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
      const image = el.tagName === 'IMG' || /url\(/.test(cs.backgroundImage);
      const held = cs.aspectRatio !== 'auto' && !/^auto/.test(cs.aspectRatio);
      const shaped = painted(cs) && Math.abs(r.width / r.height / CARD_SIDES - 1) < 0.02 && !el.matches('table, .ui-table, .wdg') && !el.querySelector('button, input, select, textarea, p, li, h1, h2, h3, tr, .tr');
      if (named || image || held || shaped) found.push(el);
    }
    return found;
  };
