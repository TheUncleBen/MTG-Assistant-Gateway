(function () {
  "use strict";
  var frames = [];
  window.MtgFrame = function (read) {
    frames.push(read);
    if (frames.length > 1) return;
    requestAnimationFrame(function () {
      var them = frames;
      frames = [];
      them.map(function (f) { return f(); }).forEach(function (write) { if (write) write(); });
    });
  };
  (function () {
    function probe(parent, css) {
      var em = document.createElement("span");
      em.setAttribute("aria-hidden", "true");
      if (css) { em.setAttribute("data-em", ""); em.style.cssText = css; } else em.className = "lbl-em";
      parent.appendChild(em);
    }
    var nav = document.querySelector(".topbar nav.site"), tabs = document.querySelector(".tabbar");
    probe(document.body, "position:absolute;left:-9999px;top:0;width:1em;height:1em;visibility:hidden");
    if (nav && !document.body.classList.contains("app")) probe(document.querySelector(".topbar .wrap") || nav.parentNode);
    if (tabs) probe(tabs);
  })();
  (function () {
    var HEAD = "h1, h2, h3, h4, legend, summary, dt, th, label, .lab, .ui-group";
    var HY = /[“‘(]?[0-9A-Za-zÀ-ɏ]+(?:(?:-[0-9A-Za-zÀ-ɏ]+)+(?:\.[0-9A-Za-z]+)*)?[”’)]?[?!:,.]?/g;
    var PARTS = /([\/_.:?&=|])(?=[0-9A-Za-z])/;
    function texts(el, test) {
      var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), out = [];
      for (var t = w.nextNode(); t; t = w.nextNode()) {
        var p = t.parentElement;
        if (p && test.test(t.nodeValue) && !p.closest(".hyw, .brk, .brk-long, textarea, input, select, option, script, style, pre" +
            (test === PARTS ? "" : ", code, kbd, samp, .sr-only"))) out.push(t);
      }
      return out;
    }
    function each(root, sel, fn) {
      if (root.nodeType !== 1) return;
      if (root.matches(sel)) fn(root);
      var all = root.querySelectorAll(sel);
      for (var i = 0; i < all.length; i++) fn(all[i]);
    }
    function prose(root) {
      if (root.nodeType !== 1) return [];
      return texts(root, /\w-\w/).filter(function (t) {
        var p = t.parentElement;
        return !(p.closest(HEAD) || p.closest(".glue, .name, .nm, .title, [data-name], [data-card], .ui-seg, .msel-btn, [data-noglue]"));
      }).map(function (t) {
        return [t, /flex|grid/.test(getComputedStyle(t.parentElement).display), "glue"];
      });
    }
    function wrap(found) {
      found.forEach(function (tf) {
        var t = tf[0], v = t.nodeValue, frag = document.createDocumentFragment(), last = 0, m;
        HY.lastIndex = 0;
        while ((m = HY.exec(v))) {
          if (m[0].indexOf("-") < 0) continue;
          frag.appendChild(document.createTextNode(v.slice(last, m.index)));
          var s = document.createElement("span");
          s.className = tf[2];
          s.textContent = m[0];
          frag.appendChild(s);
          last = m.index + m[0].length;
        }
        frag.appendChild(document.createTextNode(v.slice(last)));
        if (tf[1]) { var run = document.createElement("span"); run.appendChild(frag); frag = run; }
        t.parentNode.replaceChild(frag, t);
      });
    }
    function heads(root) {
      var all = [];
      each(root, HEAD, function (h) {
        texts(h, /\w-\w/).forEach(function (t) { if (all.indexOf(t) < 0) all.push(t); });
      });
      return all.map(function (t) {
        return [t, /flex|grid/.test(getComputedStyle(t.parentNode).display), "hyw"];
      });
    }
    function codes(root) {
      each(root, "code:not(.copyval)", function (c) {
        if (c.querySelector(".brk, .brk-long")) return;
        texts(c, PARTS).forEach(function (t) {
          var frag = document.createDocumentFragment();
          t.nodeValue.split(/(\s+)/).forEach(function (w) {
            if (!w) return;
            if (/^\s+$/.test(w) || !PARTS.test(w)) { frag.appendChild(document.createTextNode(w)); return; }
            var box = document.createElement("span");
            box.className = "brk";
            w.replace(/([\/_.:?&=|-])(?=[0-9A-Za-z])/g, "$1\u0000").split("\u0000").forEach(function (p, i) {
              if (i) box.appendChild(document.createElement("wbr"));
              box.appendChild(document.createTextNode(p));
            });
            frag.appendChild(box);
          });
          t.parentNode.replaceChild(frag, t);
        });
      });
    }
    function mend(root) {
      var found = heads(root).concat(prose(root));
      codes(root);
      wrap(found);
    }
    var root = document.documentElement, link = document.querySelector("link[href^='/static/site.css']");
    function lift() {
      void document.body.offsetWidth;
      root.classList.remove("preload");
    }
    var ready = !link || link.sheet;
    if (ready) void document.body.offsetWidth;
    mend(document.body);
    if (ready) root.classList.remove("preload");
    else {
      link.addEventListener("load", lift);
      link.addEventListener("error", lift);
    }
    if (window.MutationObserver) new MutationObserver(function (recs) {
      for (var i = 0; i < recs.length; i++)
        for (var j = 0; j < recs[i].addedNodes.length; j++) {
          var n = recs[i].addedNodes[j];
          if (n.nodeType === 1 && !n.classList.contains("hyw")) mend(n);
          else if (n.nodeType === 3 && n.parentElement && !n.parentElement.closest(".hyw")) mend(n.parentElement);
        }
    }).observe(document.body, {childList: true, subtree: true});
  })();
})();
(function () {
  "use strict";
  var bar = document.querySelector(".tabbar");
  if (!bar) return;
  var tabs = Array.prototype.filter.call(bar.querySelectorAll(":scope > a, :scope > details.more > summary"),
    function (t) { return t.querySelector(".lbl"); });
  if (!tabs.length) return;
  var ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return;
  var last = "";
  function shown(t) { return t.getClientRects().length > 0; }
  function widest(lbl, cs, px) {
    ctx.font = cs.fontStyle + " " + cs.fontWeight + " " + px + "px " + cs.fontFamily;
    var words = lbl.textContent.trim().split(/\s+/), w = 0;
    for (var j = 0; j < words.length; j++) w = Math.max(w, ctx.measureText(words[j]).width);
    return w;
  }
  function fit() {
    var body = document.body, rail = getComputedStyle(bar).flexDirection === "column";
    var lbls = [];
    var need = 0, most = 0, n = 0;
    for (var i = 0; i < tabs.length; i++) {
      if (!shown(tabs[i])) continue;
      var lbl = tabs[i].querySelector(".lbl"), cs = getComputedStyle(lbl);
      if (cs.display === "none") continue;
      lbls.push(lbl);
      var pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
      var w = Math.ceil(widest(lbl, cs, parseFloat(cs.fontSize)) + pad);
      most = Math.max(most, w); need += w; n++;
    }
    if (!n) return;
    var key;
    if (rail) {
      key = "r" + most;
      if (key !== last) body.style.setProperty("--rail-fit", (most + 16) + "px");
      for (var r = 0; r < lbls.length; r++) lbls[r].style.zoom = "";
    } else {
      body.style.removeProperty("--rail-fit");
      var room = Math.floor(bar.clientWidth / n) - 4;
      var z = most > room ? String(Math.floor(room / most * 1000) / 1000) : "";
      key = "b" + z;
      for (var k = 0; k < lbls.length; k++) if (lbls[k].style.zoom !== z) lbls[k].style.zoom = z;
    }
    last = key;
    counts(rail);
  }
  function counts(rail) {
    var nbs = bar.querySelectorAll(":scope > a .nb");
    for (var i = 0; i < nbs.length; i++) {
      var nb = nbs[i];
      if (nb.style.fontSize) nb.style.removeProperty("font-size");
      if (rail || !shown(nb)) continue;
      var t = nb.closest("a").getBoundingClientRect(), b = nb.getBoundingClientRect();
      var room = t.right - 2 - (t.left + t.width / 2 + 5);
      if (b.width > room && room > 0) {
        nb.style.fontSize = (parseFloat(getComputedStyle(nb).fontSize) * room / b.width).toFixed(2) + "px";
      }
    }
  }
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(fit);
    ro.observe(bar);
    ro.observe(bar.querySelector(":scope > .lbl-em"));
  } else fit();
  window.addEventListener("resize", fit);
})();

(function () {
  "use strict";
  var bar = document.querySelector(".topbar");
  if (!bar) return;
  var root = document.documentElement;
  var feet = document.querySelectorAll(".tabbar, .gtop, .apply form.guarded .choice");
  function footRoom() {
    var room = 0;
    for (var i = 0; i < feet.length; i++) {
      var el = feet[i], hidden = el.classList.contains("gtop") && el.classList.contains("hide");
      if (hidden) el.classList.remove("hide");
      var style = getComputedStyle(el), box = el.getBoundingClientRect();
      if (style.display !== "none" && box.height) {
        if (style.position === "fixed" && box.top > window.innerHeight / 2)
          room = Math.max(room, window.innerHeight - box.top);
        else if (style.position === "sticky" && !el.matches(".choice"))
          room = Math.max(room, box.height + (parseFloat(style.bottom) || 0));
      }
      if (hidden) el.classList.add("hide");
    }
    return room;
  }
  var tabs = document.querySelector(".tabbar");
  var last = {};
  function put(name, value) {
    if (last[name] === value) return;
    last[name] = value;
    if (value === null) root.style.removeProperty(name);
    else root.style.setProperty(name, value);
  }
  function fit() {
    var high = Math.ceil(bar.getBoundingClientRect().height) + 10 + "px";
    var tab = tabs && tabs.getBoundingClientRect();
    var tabRoom = tab && tab.height && tab.top > window.innerHeight / 2
      ? Math.floor(window.innerHeight - tab.top) + "px" : null;
    var room = footRoom();
    return function () {
      put("--bar-room", high);
      put("--tab-room", tabRoom);
      put("--foot-room", room ? Math.ceil(room) + 10 + "px" : null);
    };
  }
  function fitNow() { fit()(); }
  window.MtgFrame(fit);
  if (window.ResizeObserver) {
    var watch = new ResizeObserver(fitNow);
    watch.observe(bar);
    for (var i = 0; i < feet.length; i++) watch.observe(feet[i]);
  }
  window.addEventListener("resize", fitNow);
})();

(function () {
  "use strict";
  var SEL = ".hubseg, .ui-chips, .ui-seg, .sizeseg, .spanel .segc, .budget";
  var navs = [];
  function edges(ns) {
    ns.map(function (n) {
      var over = n.scrollWidth > n.clientWidth;
      return [n, over && n.scrollLeft > 0.5, over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5];
    }).forEach(function (x) {
      x[0].classList.toggle("more-start", x[1]);
      x[0].classList.toggle("more-end", x[2]);
    });
  }
  var PEEK_CHIP = 28, PEEK_TEXT = 30;
  function unpeek(n) {
    if (!n.classList.contains("peeks")) return;
    n.classList.remove("peeks");
    n.style.removeProperty("column-gap");
    partsOf(n).forEach(function (k) { k.style.removeProperty("padding-inline"); });
  }
  function peek(n) {
    var ks = partsOf(n);
    unpeek(n);
    if (n.scrollWidth <= n.clientWidth + 1 || !ks.length) return;
    var from = n.getBoundingClientRect().left - n.scrollLeft, end = n.clientWidth, at = 1;
    var side = n.matches(".hubseg") ? px(getComputedStyle(ks[0]).paddingLeft) : 0, PEEK = side ? side + PEEK_TEXT : PEEK_CHIP;
    while (at < ks.length && ks[at].getBoundingClientRect().left - from <= end - PEEK) at++;
    if (at >= ks.length || ks[at - 1].getBoundingClientRect().right - side - from > end + 1) return;
    var gap = px(getComputedStyle(n).columnGap), cs = getComputedStyle(ks[0]), left = px(cs.paddingLeft), right = px(cs.paddingRight);
    var short = ks[at].getBoundingClientRect().left - from - (end - PEEK), less = Math.min(gap / 2, short / at);
    var by = Math.max(0, (short / at - less) / 2);
    if (by > Math.min(left, right) - 4) {
      if (at < 2) return;
      by = -(end - (ks[at - 1].getBoundingClientRect().right - side - from) + 14) / (2 * at - 1);
      less = 0;
    }
    n.classList.add("peeks");
    n.style.columnGap = gap - less + "px";
    ks.forEach(function (k) { k.style.paddingInline = left - by + "px " + (right - by) + "px"; });
  }
  var COMPACT = ".ui-seg, .sizeseg, .spanel .segc, .budget, .hubseg.segc[role=tablist]";
  var asked = [], naturals = new WeakMap(), placed = new WeakMap();
  function px(v) { return parseFloat(v) || 0; }
  function sides(cs) {
    return px(cs.paddingLeft) + px(cs.paddingRight) + px(cs.borderLeftWidth) + px(cs.borderRightWidth);
  }
  function partsOf(n) {
    return Array.prototype.filter.call(n.children, function (k) {
      return k.getClientRects().length && getComputedStyle(k).position !== "absolute";
    });
  }
  function natural(k) {
    var cs = getComputedStyle(k), w = 0, n = 0;
    Array.prototype.forEach.call(k.childNodes, function (c) {
      var r = null, m = 0;
      if (c.nodeType === 3 && c.nodeValue.trim()) {
        var g = document.createRange();
        g.selectNodeContents(c);
        r = g.getBoundingClientRect();
      } else if (c.nodeType === 1) {
        var s = getComputedStyle(c);
        if (s.position === "absolute" || s.display === "none") return;
        r = c.getBoundingClientRect();
        m = px(s.marginLeft) + px(s.marginRight);
      }
      if (r) { w += r.width + m; n++; }
    });
    if (/flex/.test(cs.display) && n > 1) w += (n - 1) * px(cs.columnGap);
    return Math.max(w + sides(cs), px(cs.minWidth)) + px(cs.marginLeft) + px(cs.marginRight);
  }
  function roomOf(n) {
    var ps = getComputedStyle(n.parentElement);
    return Math.min(n.parentElement.clientWidth - px(ps.paddingLeft) - px(ps.paddingRight), document.documentElement.clientWidth);
  }
  function sizeOf(n) { return window.innerWidth + "|" + getComputedStyle(n).fontSize + "|" + n.textContent; }
  function balance(n, out) {
    var ks = partsOf(n), was = naturals.get(n);
    if (ks.length < 2 || !was) return;
    var cs = getComputedStyle(n), gaps = (ks.length - 1) * px(cs.columnGap), room = roomOf(n) - sides(cs) + 0.5;
    var on = ks.length * was.most + gaps <= room ? ["seg-row", "seg-eq"] : was.sum + gaps <= room ? ["seg-row"] : ["seg-scroll"];
    out.push(function () {
      ["seg-row", "seg-eq", "seg-scroll"].forEach(function (c) { n.classList.toggle(c, on.indexOf(c) >= 0); });
      n.style.setProperty("--seg-part", was.most + "px");
    });
  }
  function stack(n, out) {
    var was = n.classList.contains("seg-col");
    if (was) n.classList.remove("seg-col");
    var snug = !n.matches(".hubseg") && n.classList.contains("seg-tight");
    if (snug) n.classList.remove("seg-tight");
    var cs = getComputedStyle(n), ks = partsOf(n), room = roomOf(n);
    var hub = n.matches(".hubseg") ? naturals.get(n) : null;
    var need = (hub ? hub.sum : ks.reduce(function (w, k) { return w + natural(k); }, 0)) +
      (ks.length - 1) * px(cs.columnGap) + sides(cs);
    var slack = hub ? hub.slack : ks.reduce(function (w, k) { return w + slackOf(k, natural(k)); }, 0);
    var over = need > room + 0.5, tight = over && need - slack <= room + 0.5;
    var on = (over && !tight) || (!hub && !over && n.scrollWidth > n.clientWidth + 1);
    if (was) n.classList.add("seg-col");
    if (snug) n.classList.add("seg-tight");
    out.push(function () {
      n.classList.toggle("seg-col", on);
      n.classList.toggle("seg-tight", tight);
      if (on || tight) n.classList.remove("seg-scroll", "more-start", "more-end");
      if (n.matches("[role=tablist]")) n.setAttribute("aria-orientation", on ? "vertical" : "horizontal");
    });
  }
  function slackOf(k, w) {
    var cs = getComputedStyle(k), least = parseFloat(getComputedStyle(document.documentElement).fontSize) * 0.3;
    return Math.max(0, Math.min(px(cs.paddingLeft) + px(cs.paddingRight) - 2 * least, w - 44));
  }
  function measure(hubs) {
    var them = hubs.filter(function (n) {
      var was = naturals.get(n);
      return !was || was.key !== sizeOf(n);
    });
    if (!them.length) return;
    them.forEach(function (n) { n.classList.remove("seg-col", "seg-row", "seg-eq", "seg-scroll", "seg-tight"); n.classList.add("seg-measure"); });
    them.forEach(function (n) {
      var most = 0, sum = 0, slack = 0, drawn = n.getBoundingClientRect().width / n.offsetWidth || 1;
      partsOf(n).forEach(function (k) {
        var w = k.getBoundingClientRect().width / drawn;
        most = Math.max(most, w); sum += w;
        slack += slackOf(k, w);
      });
      naturals.set(n, { key: sizeOf(n), most: most, sum: sum, slack: slack });
    });
    them.forEach(function (n) { n.classList.remove("seg-measure"); });
  }
  function letters(next) {
    var t = next && document.createTreeWalker(next, NodeFilter.SHOW_TEXT).nextNode();
    if (!t || t.nodeValue.length < 2) return 0;
    var g = document.createRange();
    g.setStart(t, 0); g.setEnd(t, 2);
    return g.getBoundingClientRect().right - next.getBoundingClientRect().left + 3;
  }
  function neighbour(n) {
    n.classList.remove("seg-peek");
    n.style.removeProperty("--seg-zoom");
    var cur = n.querySelector("[aria-current=page], [aria-selected=true], [aria-pressed=true]");
    if (!cur || n.scrollWidth <= n.clientWidth + 1) return;
    var w = letters(cur.nextElementSibling);
    if (!w || cur.getBoundingClientRect().width + w <= n.clientWidth) return;
    n.classList.add("seg-peek");
    var fits = (n.clientWidth - 6) / (cur.getBoundingClientRect().width + letters(cur.nextElementSibling));
    if (fits < 1) n.style.setProperty("--seg-zoom", String(Math.max(0.8, Math.floor(fits * 100) / 100)));
  }
  function cutWords(n, cur, to, left) {
    var most = n.scrollWidth - n.clientWidth, start = left - n.scrollLeft, c = cur.getBoundingClientRect(), best = null;
    if (to >= most - 1) return to;
    for (var k = cur.nextElementSibling; k; k = k.nextElementSibling) {
      var g = document.createRange();
      g.selectNodeContents(k);
      var w = g.getBoundingClientRect();
      if (!w.width) continue;
      var end = to + n.clientWidth, at = Math.max(w.left - start + Math.min(24, w.width / 2), Math.min(end, w.right - start - 6)) - n.clientWidth;
      if (at < 0 || at > most || at > c.left - start || at + n.clientWidth < c.right - start) continue;
      if (best === null || Math.abs(at - to) < Math.abs(best - to)) best = at;
    }
    return best === null ? to : best;
  }
  function centred(n) {
    var cur = n.querySelector("[aria-current=page], [aria-current=true], [aria-selected=true], [aria-pressed=true]") || n.querySelector("input:checked");
    if (cur && cur.matches("input")) cur = cur.closest("label") || cur;
    if (!cur || n.scrollWidth <= n.clientWidth + 1) return 0;
    var r = n.getBoundingClientRect(), c = cur.getBoundingClientRect();
    if (n.matches(".ui-chips") && placed.has(n) && Math.abs(placed.get(n) - n.scrollLeft) > 1) return 0;
    if (n.matches(".hubseg") && (!placed.has(n) || Math.abs(placed.get(n) - n.scrollLeft) <= 1)) {
      var off = Math.max(0, Math.min(Math.max(0, r.width - c.width) / 2, r.width - c.width - letters(cur.nextElementSibling)));
      var to = Math.max(0, Math.min(n.scrollWidth - n.clientWidth, n.scrollLeft + c.left - r.left - off));
      if (to < 8) to = 0;
      return cutWords(n, cur, to, r.left) - n.scrollLeft;
    }
    var f = 2.5 * (parseFloat(getComputedStyle(document.documentElement).fontSize) || 14);
    f = Math.max(0, Math.min(f, (r.width - c.width) / 2));
    var left = c.left - r.left - f, right = c.right - r.right + f;
    var by = left < 0 || c.width > r.width ? left : Math.max(0, right);
    return Math.abs(by) < 1 ? 0 : by;
  }
  function show(ns) {
    ns = ns.filter(function (n) { return n.isConnected && n.parentElement && n.getClientRects().length; });
    if (!ns.length) return;
    var hubs = ns.filter(function (n) { return n.matches(".hubseg"); }), out = [];
    hubs.forEach(unpeek);
    measure(hubs);
    hubs.forEach(function (n) { balance(n, out); });
    ns.forEach(function (n) { if (n.matches(COMPACT)) stack(n, out); });
    out.forEach(function (f) { f(); });
    hubs.forEach(neighbour);
    ns.forEach(function (n) { if (n.matches(".ui-chips, .hubseg.seg-scroll:not(.seg-peek)")) peek(n); });
    var by = ns.map(centred);
    ns.forEach(function (n, i) {
      var own = !placed.has(n) || Math.abs(placed.get(n) - n.scrollLeft) <= 1;
      if (by[i]) n.scrollLeft += by[i];
      if (own) placed.set(n, n.scrollLeft);
    });
    edges(ns);
  }
  function ask(n) {
    if (asked.indexOf(n) >= 0) return;
    asked.push(n);
    if (asked.length > 1) return;
    requestAnimationFrame(function () {
      var them = asked;
      asked = [];
      show(them);
    });
  }
  function watch(n) {
    if (navs.indexOf(n) >= 0) return false;
    navs.push(n);
    n.addEventListener("scroll", function () { edges([n]); }, { passive: true });
    if (window.ResizeObserver) {
      var ro = new ResizeObserver(function () { ask(n); });
      ro.observe(n);
      Array.prototype.forEach.call(n.children, function (k) { ro.observe(k); });
      if (n.parentElement) ro.observe(n.parentElement);
    }
    return true;
  }
  function watchIn(roots) {
    var fresh = [];
    roots.forEach(function (root) {
      if (!root || root.nodeType !== 1) return;
      if (root.matches(SEL) && watch(root)) fresh.push(root);
      Array.prototype.forEach.call(root.querySelectorAll(SEL), function (n) { if (watch(n)) fresh.push(n); });
    });
    show(fresh);
  }
  watchIn([document.body]);
  if (window.MutationObserver && document.body) {
    new MutationObserver(function (muts) {
      var roots = [];
      muts.forEach(function (m) { Array.prototype.push.apply(roots, Array.prototype.slice.call(m.addedNodes)); });
      watchIn(roots);
    }).observe(document.body, { childList: true, subtree: true });
  }
  var across = window.innerWidth;
  window.addEventListener("resize", function () {
    if (window.innerWidth === across) return;
    across = window.innerWidth;
    show(navs);
  });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { show(navs); });
})();

(function () {
  "use strict";
  var wide = window.matchMedia ? window.matchMedia("(min-width:600px)") : null;
  var bars = [];
  function pieces(b) {
    return Array.prototype.filter.call(b.children, function (k) {
      return !k.matches(".brk, .brka") && k.getBoundingClientRect().width > 0;
    });
  }
  function oneLine(ks) {
    if (ks.length < 2) return true;
    var top = -Infinity, bottom = Infinity;
    ks.forEach(function (k) {
      var r = k.getBoundingClientRect();
      top = Math.max(top, r.top);
      bottom = Math.min(bottom, r.bottom);
    });
    return top < bottom - 0.5;
  }
  function fill(b) {
    var ks = pieces(b);
    var sws = ks.filter(function (k) { return k.matches(".segc, .size, .cardsize, .view"); });
    if (!sws.length) return;
    var others = ks.filter(function (k) { return sws.indexOf(k) < 0; });
    var alone = !others.some(function (o) {
      return sws.some(function (w) { return oneLine([o, w]); });
    });
    if (alone && others.length) b.classList.add("rb-fill");
  }
  function lay(b) {
    b.classList.remove("rb-fill");
    layout(b);
    if (b.classList.contains("rb") && !b.classList.contains("rb-one")) fill(b);
  }
  function layout(b) {
    b.classList.remove("rb-one", "rb-two", "rb-three", "rb-four", "rb-five", "rb-six");
    if (!wide || !wide.matches || !b.getClientRects().length) { b.classList.remove("rb"); return; }
    b.classList.add("rb", "rb-one");
    b.classList.remove("rb-icons");
    var count = b.querySelector(":scope > .cnt"), view = b.querySelector(":scope > .view, :scope > .g.view");
    if (view && view.querySelector(".tx")) {
      var tight = count && view.getBoundingClientRect().left - count.getBoundingClientRect().right < 24;
      if (tight || !oneLine(pieces(b))) {
        b.classList.add("rb-icons");
        if (oneLine(pieces(b))) return;
        b.classList.remove("rb-icons");
      }
    }
    if (oneLine(pieces(b))) return;
    var sort = b.querySelector(":scope > .g.sort");
    var sw = function () { return pieces(b).filter(function (k) { return k.matches(".segc, .size, .cardsize, .view"); }); };
    var lead = function () { return pieces(b).filter(function (k) { return k.matches(".cnt, .more, .cnt + .btn"); }); };
    if (sort) {
      b.classList.replace("rb-one", "rb-three");
      if (oneLine(lead().concat(sw()))) return;
      b.classList.replace("rb-three", "rb-one");
    }
    b.classList.replace("rb-one", "rb-two");
    var clear = pieces(b).filter(function (k) { return k.matches(".clr"); });
    if (!sort || oneLine([sort].concat(sw(), clear))) return;
    b.classList.replace("rb-two", "rb-four");
    var cnt = pieces(b).filter(function (k) { return k.matches(".cnt, .more"); });
    var sel = pieces(b).filter(function (k) { return k.matches(".cnt + .btn"); });
    if (oneLine(cnt.concat(sw())) && oneLine(sel.concat([sort]))) return;
    b.classList.replace("rb-four", "rb-five");
    if (oneLine(sel.concat(sw()))) return;
    b.classList.replace("rb-five", "rb-six");
  }
  function all() { bars.forEach(lay); }
  Array.prototype.forEach.call(document.querySelectorAll(".spanel .rbar"), function (b) { bars.push(b); });
  if (!bars.length) return;
  all();
  var queued = false;
  function soon() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () { queued = false; all(); });
  }
  if (window.MutationObserver) {
    var parts = new MutationObserver(soon);
    bars.forEach(function (b) { parts.observe(b, { childList: true, characterData: true, subtree: true }); });
  }
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(soon);
    bars.forEach(function (b) {
      ro.observe(b);
      Array.prototype.forEach.call(b.children, function (k) { ro.observe(k); });
    });
  }
  window.addEventListener("resize", all);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(all);
})();

(function () {
  "use strict";
  var groups = document.querySelectorAll(".ygrp .rows");
  if (!groups.length) return;
  function valueOf(r) {
    var row = r.matches("details") ? r.querySelector(":scope > summary") : r;
    var v = row && row.querySelector(":scope > .val"), l = row && row.querySelector(":scope > .lbl");
    if (!v || !l || !v.textContent.trim()) return null;
    return { r: r, row: row, v: v, l: l, count: /^\d[\d,]*$/.test(v.textContent.trim()) };
  }
  function fitRow(x) {
    var r = x.r, row = x.row, v = x.v, l = x.l;
    r.classList.add("fits");
    var tops = [];
    Array.prototype.forEach.call(l.childNodes, function (n) {
      if (n.nodeType !== 3 || !n.textContent.trim()) return;
      var rg = document.createRange();
      rg.selectNodeContents(n);
      Array.prototype.forEach.call(rg.getClientRects(), function (q) {
        if (q.width > 1 && !tops.some(function (t) { return Math.abs(t - q.top) < q.height / 2; })) tops.push(q.top);
      });
    });
    var whole = v.scrollWidth <= v.clientWidth + 1 && l.scrollWidth <= l.clientWidth + 1 &&
        row.scrollWidth <= row.clientWidth + 1 && r.scrollWidth <= r.clientWidth + 1;
    return whole && tops.length <= 1;
  }
  function group(gs) {
    var rows = [];
    Array.prototype.forEach.call(gs, function (g) { Array.prototype.forEach.call(g.querySelectorAll(":scope > .yrow"), function (r) {
      r.classList.remove("fits");
      var x = valueOf(r);
      if (x) rows.push(x);
    }); });
    var ok = rows.map(fitRow);
    rows.forEach(function (x) { x.r.classList.remove("fits"); });
    var all = ok.every(Boolean);
    rows.forEach(function (x) { if (all || x.count) x.r.classList.add("fits"); });
  }
  function all() { group(groups); }
  all();
  if (window.ResizeObserver) {
    var queued = false, ro = new ResizeObserver(function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; all(); });
    });
    Array.prototype.forEach.call(groups, function (g) { ro.observe(g); });
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(all);
})();

(function () {
  "use strict";
  function clipped(e, top) {
    for (; e && e !== top; e = e.parentElement) {
      var c = getComputedStyle(e);
      if (c.textOverflow === "ellipsis" || c.overflowX !== "visible") return true;
    }
    return false;
  }
  function widestWord(el) {
    var w = 0, tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), n, m, re = /[^\s-]+-*|-+/g;
    while ((n = tw.nextNode())) {
      if (clipped(n.parentElement, el)) continue;
      re.lastIndex = 0;
      while ((m = re.exec(n.textContent))) {
        var r = document.createRange(), sum = 0, rs;
        r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        rs = r.getClientRects();
        for (var i = 0; i < rs.length; i++) sum += rs[i].width;
        if (sum > w) w = sum;
      }
    }
    return w;
  }
  function sizeBelow(h) {
    var box = h.closest("[role=dialog]"), most = 0, level = Number(h.tagName.charAt(1));
    var all = (box || document.querySelector("main") || document).querySelectorAll("h2, h3, h4");
    Array.prototype.forEach.call(all, function (x) {
      if (Number(x.tagName.charAt(1)) > level && x.closest("[role=dialog]") === box)
        most = Math.max(most, parseFloat(getComputedStyle(x).fontSize));
    });
    return most;
  }
  function keepEnd(h) {
    var n = h.lastChild, m = n && n.nodeType === 3 && /[\p{L}\p{N}]{3}[^\p{L}\p{N}\s]+\s*$/u.exec(n.data);
    if (!m || !m.index) return;
    var g = document.createRange();
    g.setStart(n, m.index); g.setEnd(n, m.index + m[0].trimEnd().length);
    var tops = Array.prototype.map.call(g.getClientRects(), function (q) { return q.top; });
    if (!tops.length || tops[tops.length - 1] - tops[0] < 2) return;
    var end = document.createElement("span");
    end.className = "glue end";
    end.textContent = m[0];
    n.data = n.data.slice(0, m.index);
    h.appendChild(end);
  }
  function linesOf(h) {
    var tops = [], g = document.createRange();
    g.selectNodeContents(h);
    Array.prototype.forEach.call(g.getClientRects(), function (r) {
      if (r.width > 1 && !tops.some(function (t) { return Math.abs(t - r.top) < r.height / 2; })) tops.push(r.top);
    });
    return tops.length;
  }
  function towers(h) {
    var n = h.closest(".banner .content") ? linesOf(h) : 0;
    if (n < 5) return false;
    h.classList.add("long-word");
    var less = n - linesOf(h);
    h.classList.remove("long-word");
    return less > 1;
  }
  function fitHeading(h) {
    if (h.style.zoom) h.style.removeProperty("zoom");
    if (h.classList.contains("long-word")) h.classList.remove("long-word");
    if (!h.getClientRects().length || h.querySelector("button, summary, a, input, select")) return;
    var cs = getComputedStyle(h), w = widestWord(h);
    var beside = getComputedStyle(h.parentElement, "::before"), taken = beside.cssFloat === "right" ? parseFloat(beside.width) || 0 : 0;
    function inside() { return h.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - taken; }
    var room = inside();
    var root = parseFloat(getComputedStyle(document.documentElement).fontSize), large = root > 14.5;
    var single = h.matches(".banner .content h1") && !/\S\s\S/.test(h.textContent.trim());
    if (room > 1 && (w > room * (single ? 1 : 1.15) || (large && towers(h)))) { h.classList.add("long-word"); room = inside(); }
    if (room <= 1 || w <= room - 1) return;
    var size = parseFloat(cs.fontSize), least = size < root ? 0 : Math.min(size, Math.max(root, sizeBelow(h))) / size;
    h.style.zoom = String(Math.max(least, Math.floor((room - 1) / w * 1000) / 1000));
    if (least * w > room) keepEnd(h);
  }
  function lineRights(b) {
    var tops = {}, right = -Infinity, left = Infinity, lines = 0;
    for (var c = b.firstChild; c; c = c.nextSibling) {
      if (c.nodeType === 1 && (c.tagName !== "SPAN" || c.classList.contains("sr-only"))) continue;
      if (c.nodeType !== 1 && c.nodeType !== 3) continue;
      var texts = [c];
      if (c.nodeType === 1) {
        texts = [];
        var tw = document.createTreeWalker(c, NodeFilter.SHOW_TEXT), tn;
        while ((tn = tw.nextNode())) if (!tn.parentElement.closest(".sr-only")) texts.push(tn);
      }
      for (var j = 0; j < texts.length; j++) {
        var r = document.createRange();
        r.selectNodeContents(texts[j]);
        var rs = r.getClientRects();
        for (var i = 0; i < rs.length; i++) {
          if (!rs[i].width) continue;
          var t = Math.round(rs[i].top);
          if (!tops[t]) { tops[t] = 1; lines++; }
          if (rs[i].right > right) right = rs[i].right;
          if (rs[i].left < left) left = rs[i].left;
        }
      }
    }
    return { lines: lines, right: right, left: left };
  }
  function centre(b) {
    if (b.hasAttribute("data-fit-pad")) {
      b.style.removeProperty("padding-left");
      b.style.removeProperty("padding-right");
      b.removeAttribute("data-fit-pad");
    }
    var svg = b.querySelector(":scope > svg");
    if (!svg || !b.getClientRects().length || !svg.getBoundingClientRect().width ||
      getComputedStyle(svg).position === "absolute") return;
    var cs = getComputedStyle(b);
    if (!/center/.test(cs.display.indexOf("flex") >= 0 ? cs.justifyContent : cs.textAlign)) return;
    var got = lineRights(b);
    if (got.lines < 2) return;
    var pl = parseFloat(cs.paddingLeft), pr = parseFloat(cs.paddingRight), bl = parseFloat(cs.borderLeftWidth);
    var brw = parseFloat(cs.borderRightWidth);
    function off(at) {
      var br = b.getBoundingClientRect(), sr = svg.getBoundingClientRect();
      return br.right - brw - Math.max(at.right, sr.right) - (Math.min(at.left, sr.left) - br.left - bl);
    }
    var add = 0, d = Math.abs(off(got)), step = Math.max(1, Math.floor(d / 2));
    for (var round = 0; round < 12 && d > 2 && step >= 1; round++) {
      b.setAttribute("data-fit-pad", "");
      b.style.paddingLeft = pl + add + step + "px";
      b.style.paddingRight = pr + add + step + "px";
      var now = lineRights(b), nd = Math.abs(off(now));
      if (now.lines !== got.lines || nd >= d) { step = Math.floor(step / 2); continue; }
      add += step;
      d = nd;
      step = Math.max(1, Math.floor(d / 2));
    }
    if (add) {
      b.style.paddingLeft = pl + add + "px";
      b.style.paddingRight = pr + add + "px";
    } else {
      b.style.removeProperty("padding-left");
      b.style.removeProperty("padding-right");
      b.removeAttribute("data-fit-pad");
    }
  }
  var CHART_GAP = 8;
  function thin(svg, sel) {
    var ts = svg.querySelectorAll(sel), i;
    for (i = 0; i < ts.length; i++) ts[i].removeAttribute("display");
    var near = function (a, b) { return b.left < a.right + CHART_GAP; };
    for (var step = 2; step <= ts.length; step++) {
      var shown = [], hit = false;
      for (i = 0; i < ts.length; i++) {
        if (i % (step - 1) && i !== ts.length - 1) ts[i].setAttribute("display", "none");
        else { ts[i].removeAttribute("display"); shown.push([ts[i], ts[i].getBoundingClientRect()]); }
      }
      var n = shown.length;
      if (n > 2 && near(shown[n - 2][1], shown[n - 1][1])) {
        shown[n - 2][0].setAttribute("display", "none");
        shown.splice(n - 2, 1);
      }
      for (i = 1; i < shown.length; i++) if (near(shown[i - 1][1], shown[i][1])) { hit = true; break; }
      if (!hit) return;
    }
    for (i = 1; i < ts.length; i++) ts[i].setAttribute("display", "none");
  }
  function fitChart(svg) {
    if (!svg.getClientRects().length) return;
    if (!svg.hasAttribute("data-vb")) svg.setAttribute("data-vb", svg.getAttribute("viewBox") || "");
    var o = svg.getAttribute("data-vb").split(/[\s,]+/).map(Number);
    if (o.length !== 4 || !(o[2] > 0)) return;
    var want = parseFloat(getComputedStyle(svg.closest(".chart") || svg.parentNode).fontSize);
    var wrap = svg.parentNode.classList.contains("chart-x") ? svg.parentNode : null;
    var props = ["width", "max-width", "max-height"], j;
    if (wrap) for (j = 0; j < props.length; j++) svg.style.removeProperty(props[j]);
    sizeChart(svg, o, want);
    if (wrap) { wrap.parentNode.insertBefore(svg, wrap); wrap.remove(); }
  }
  function sizeChart(svg, o, want) {
    var ts = svg.querySelectorAll("text"), ys = svg.querySelectorAll("text.y"), i, k;
    for (i = 0; i < ts.length; i++) ts[i].removeAttribute("display");
    var gap = ys.length > 1 ? Math.abs(ys[1].getAttribute("y") - ys[0].getAttribute("y")) : Infinity;
    var vb = o.slice();
    svg.setAttribute("viewBox", vb.join(" "));
    for (var round = 0; round < 6; round++) {
      var sc = svg.getScreenCTM();
      if (!sc || !(sc.a > 0)) return;
      var f = want / sc.a;
      for (i = 0; i < ts.length; i++) ts[i].style.setProperty("font-size", f + "px", "important");
      var every = 1;
      while (every < 4 && every * gap < f * 1.2 + CHART_GAP / sc.a) every *= 2;
      for (i = 0; i < ys.length; i++) {
        if (i % every && i !== ys.length - 1) ys[i].setAttribute("display", "none");
        else ys[i].removeAttribute("display");
      }
      if (every === 4 && ys.length === 5) ys[2].setAttribute("display", "none");
      stagger(svg, f);
      var b = svg.getBBox(), pad = 1;
      var x0 = Math.min(o[0], b.x - pad), y0 = Math.min(o[1], b.y - pad);
      var x1 = Math.max(o[0] + o[2], b.x + b.width + pad), y1 = Math.max(o[1] + o[3], b.y + b.height + pad);
      var nb = [x0, y0, x1 - x0, y1 - y0];
      for (k = 0; k < 4 && Math.abs(nb[k] - vb[k]) < 0.25; k++);
      vb = nb;
      svg.setAttribute("viewBox", vb.map(function (v) { return Math.round(v * 100) / 100; }).join(" "));
      if (k === 4) break;
    }
    sc = svg.getScreenCTM();
    if (k !== 4 && sc && sc.a > 0)
      for (i = 0; i < ts.length; i++) ts[i].style.setProperty("font-size", want / sc.a + "px", "important");
    thin(svg, "text.x");
  }
  function stagger(svg, f) {
    var vs = Array.prototype.slice.call(svg.querySelectorAll("text.v")), i, r;
    for (i = 0; i < vs.length; i++) vs[i].removeAttribute("dy");
    var sc = svg.getScreenCTM();
    if (vs.length < 2 || !sc || !(sc.a > 0)) return;
    var line = f * 1.2 + CHART_GAP / sc.a, up = line * sc.a, placed = [];
    var meet = function (a, b) {
      return a.left < b.right + CHART_GAP && b.left < a.right + CHART_GAP &&
        a.top < b.bottom + CHART_GAP && b.top < a.bottom + CHART_GAP;
    };
    for (i = 0; i < vs.length; i++) {
      var q = vs[i].getBoundingClientRect();
      for (r = 0; r < vs.length; r++) {
        var at = { left: q.left, right: q.right, top: q.top - r * up, bottom: q.bottom - r * up };
        if (!placed.some(function (p) { return meet(p, at); })) { placed.push(at); break; }
      }
      if (r) vs[i].setAttribute("dy", String(-r * line));
    }
  }

  var ctx = document.createElement("canvas").getContext("2d");
  var hintRO = window.ResizeObserver ? new ResizeObserver(function (es) {
    for (var i = 0; i < es.length; i++) fitHint(es[i].target);
  }) : null;
  function textRoom(el, cs) {
    return ["borderLeftWidth", "borderRightWidth", "paddingLeft", "paddingRight"].reduce(function (w, k) {
      return w - (parseFloat(cs[k]) || 0);
    }, el.offsetWidth);
  }
  function fitHint(el) {
    if (!el.hasAttribute("data-ph-full")) el.setAttribute("data-ph-full", el.getAttribute("placeholder") || "");
    var hints = [el.getAttribute("data-ph-full")].concat(el.getAttribute("data-ph").split("|"));
    if (!el.getClientRects().length) return;
    if (!ctx) return;
    var cs = getComputedStyle(el), room = textRoom(el, cs), pick = hints[hints.length - 1];
    ctx.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
    for (var i = 0; i < hints.length; i++) if (ctx.measureText(hints[i]).width <= room) { pick = hints[i]; break; }
    if (el.getAttribute("placeholder") !== pick) el.setAttribute("placeholder", pick);
  }
  function fitIn(root) {
    var ph = Array.prototype.slice.call(root.querySelectorAll("input[data-ph]")), k;
    if (root.matches("input[data-ph]")) ph.push(root);
    for (k = 0; k < ph.length; k++) {
      fitHint(ph[k]);
      if (hintRO) hintRO.observe(ph[k]);
    }
    var cs2 = root.querySelectorAll(".chart svg");
    for (k = 0; k < cs2.length; k++) { fitChart(cs2[k]); seen(cs2[k]); }
    var hs = root.querySelectorAll("h1, h2, h3"), i;
    for (i = 0; i < hs.length; i++) { fitHeading(hs[i]); seen(hs[i]); }
    var bs = root.querySelectorAll("button, .btn");
    for (i = 0; i < bs.length; i++) if (bs[i].querySelector(":scope > svg")) { centre(bs[i]); seen(bs[i]); }
  }
  var widths = new WeakMap();
  var widthRO = window.ResizeObserver ? new ResizeObserver(function (es) {
    for (var i = 0; i < es.length; i++) {
      var el = es[i].target, bb = es[i].borderBoxSize, before = widths.get(el);
      var w = bb && bb[0] ? bb[0].inlineSize : el.getBoundingClientRect().width;
      widths.set(el, w);
      if (w > 0 && Math.abs(w - before) > 0.5) later(el.parentElement || el);
    }
  }) : null;
  function seen(el) {
    if (!widthRO || widths.has(el)) return;
    widths.set(el, el.getBoundingClientRect().width);
    widthRO.observe(el, { box: "border-box" });
  }
  var queued = false, roots = [], whole = false;
  function later(root) {
    if (root && !whole) { if (roots.indexOf(root) < 0) roots.push(root); } else whole = true;
    if (queued) return;
    queued = true;
    window.MtgFrame(function () {
      var them = whole ? [document.body] : roots;
      queued = false; roots = []; whole = false;
      for (var i = 0; i < them.length; i++) if (them[i].isConnected) fitIn(them[i]);
    });
  }
  fitIn(document.body);
  document.addEventListener("mtg:heading-room", function (e) { fitIn(e.detail); });
  document.addEventListener("mtg:short-words", function (e) {
    var els = e.detail || [];
    for (var i = 0; i < els.length; i++) {
      var b = els[i].closest("button, .btn");
      if (b && b.parentElement && b.isConnected) fitIn(b.parentElement);
    }
  });
  window.addEventListener("resize", function () { later(); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { later(); });
  if (window.ResizeObserver) {
    var em = document.querySelector("body > [data-em]");
    var first = true;
    new ResizeObserver(function () { if (first) { first = false; return; } later(); }).observe(em);
  }
  if (window.MutationObserver) {
    new MutationObserver(function (muts) {
      var FIT = "h1, h2, h3, button, .btn, input[data-ph], .chart", fitNow = [];
      for (var i = 0; i < muts.length; i++) {
        for (var j = 0; j < muts[i].addedNodes.length; j++) {
          var n = muts[i].addedNodes[j];
          if (n.nodeType === 3 && muts[i].target.matches("h1, h2, h3")) n = muts[i].target;
          if (n.nodeType !== 1 || !(n.matches(FIT) || n.querySelector(FIT))) continue;
          var at = n.parentElement && n.parentElement !== document.body ? n.parentElement : n;
          if (fitNow.indexOf(at) < 0) fitNow.push(at);
        }
      }
      if (fitNow.some(function (at) { return at.querySelector("h2, h3, h4"); }))
        document.querySelectorAll("h1, h2, h3").forEach(function (h) {
          if (h.style.zoom && fitNow.indexOf(h.parentElement) < 0) fitNow.push(h.parentElement);
        });
      fitNow.forEach(later);
    }).observe(document.body, { childList: true, subtree: true });
  }
})();

(function () {
  "use strict";
  var app = window.MtgNative;
  if (!app || typeof app.pullAllowed !== "function") return;
  function scrollsItself(el) {
    for (; el && el !== document.body && el !== document.documentElement; el = el.parentElement) {
      var s = getComputedStyle(el), y = s.overflowY, x = s.overflowX;
      if ((y === "auto" || y === "scroll") && el.scrollHeight > el.clientHeight) return true;
      if ((x === "auto" || x === "scroll") && el.scrollWidth > el.clientWidth) return true;
    }
    return false;
  }
  function boxOpen() {
    if (getComputedStyle(document.documentElement).overflow === "hidden") return true;
    if (getComputedStyle(document.body).overflow === "hidden") return true;
    return !!document.querySelector(
      "dialog[open], .ctxmenu, details.dd[open], .msel-list:not([hidden]), .suggest-list:not([hidden])");
  }
  var typed = [];
  function track(e) {
    var el = e.target;
    if (el && /^(TEXTAREA|INPUT|SELECT)$/.test(el.tagName) && typed.indexOf(el) < 0) typed.push(el);
  }
  document.addEventListener("input", track, true);
  document.addEventListener("change", track, true);
  function changedChoice(sel) {
    for (var i = 0; i < sel.options.length; i++) if (sel.options[i].selected !== sel.options[i].defaultSelected) return true;
    return false;
  }
  document.addEventListener("submit", function (e) {
    typed = typed.filter(function (el) { return el.form !== e.target; });
  }, true);
  function unsent() {
    typed = typed.filter(function (el) { return el.isConnected; });
    return typed.some(function (el) {
      if (el.tagName === "SELECT") return changedChoice(el);
      if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
      return el.value !== el.defaultValue;
    });
  }
  function holding() {
    var holds = window.mtgHolds || [];
    for (var i = 0; i < holds.length; i++) {
      try { if (holds[i]()) return true; } catch (err) { return true; }
    }
    return false;
  }
  function mayPull(target) {
    if (window.scrollY > 0 || boxOpen() || unsent()) return false;
    if (document.documentElement.hasAttribute("data-no-pull") || document.body.hasAttribute("data-no-pull")) return false;
    if (holding()) return false;
    var el = target && target.nodeType === 1 ? target : null;
    if (el && el.closest("input, textarea, select, [contenteditable=''], [contenteditable=true], [draggable=true]")) return false;
    return !scrollsItself(el);
  }
  window.mtgMayPull = mayPull;
  document.addEventListener("touchstart", function (e) {
    var ok = mayPull(e.target);
    try { app.pullAllowed(ok); } catch (err) {  }
  }, { capture: true, passive: true });
})();

(function () {
  "use strict";
  var body = document.body, nav = document.querySelector(".topbar nav.site");
  if (!nav || body.classList.contains("app")) return;
  function wraps() {
    if (getComputedStyle(nav).display === "none") return false;
    var more = nav.querySelector(".navmore");
    if (window.innerWidth >= 1280 && more && getComputedStyle(more).display !== "none"
        && more.getClientRects().length) return true;
    var ks = Array.prototype.filter.call(nav.children, function (k) { return k.getClientRects().length; });
    if (!ks.length) return false;
    var brand = document.querySelector(".topbar .brand"), right = document.querySelector(".topbar .right");
    [brand, right].forEach(function (e) { if (e && e.getClientRects().length) ks.push(e); });
    var mid = function (k) { var r = k.getBoundingClientRect(); return (r.top + r.bottom) / 2; };
    var first = mid(ks[0]), row = ks[0].getBoundingClientRect().height;
    return ks.some(function (k) { return Math.abs(mid(k) - first) > row / 3; });
  }
  function fit() {
    var had = body.classList.contains("navrail");
    var at = had ? [].map.call(document.querySelectorAll(".hubseg, .ui-chips"), function (n) { return [n, n.scrollLeft]; }) : [];
    if (had) body.classList.remove("navrail");
    nav.closest(".topbar").classList.remove("named", "nameless");
    var on = wraps();
    if (on !== had || on) body.classList.toggle("navrail", on);
    if (on) at.forEach(function (x) { if (x[0].scrollLeft !== x[1]) x[0].scrollLeft = x[1]; });
  }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(fit);
    ro.observe(document.querySelector(".topbar .lbl-em"));
  }
  window.addEventListener("resize", fit);
})();

(function () {
  "use strict";
  var body = document.body;
  var bar = document.querySelector(".topbar"), word = bar && bar.querySelector(".brand .word");
  var RAIL = window.matchMedia("(min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none))");
  function seen() {
    var r = word.getBoundingClientRect();
    return r.width > 0 && r.bottom <= word.parentElement.getBoundingClientRect().bottom + 1;
  }
  function searchKept() {
    var field = bar.querySelector(".topsearch input[type=search], .topsearch input[name=q]");
    if (!field || !field.getClientRects().length) return true;
    var cs = getComputedStyle(field), pen = document.createElement("canvas").getContext("2d");
    if (!pen) return true;
    pen.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
    return pen.measureText(field.getAttribute("data-ph-full") || field.placeholder).width <=
      ["borderLeftWidth", "borderRightWidth", "paddingLeft", "paddingRight"].reduce(function (room, side) {
        return room - parseFloat(cs[side]);
      }, field.getBoundingClientRect().width);
  }
  function name() {
    bar.classList.remove("named", "nameless");
    if (window.innerWidth < 600 || seen()) return;
    var size = parseFloat(getComputedStyle(document.documentElement).fontSize);
    var touch = RAIL.matches || body.classList.contains("app");
    if (touch ? size > 14.5 : size >= 28 && body.classList.contains("navrail")) bar.classList.add("named");
    else if (!touch && window.innerWidth >= 900 && window.innerWidth <= 1080 && !body.classList.contains("navrail")) {
      bar.classList.add("named");
      if (!searchKept()) bar.classList.remove("named");
    }
    if (!seen()) { bar.classList.remove("named"); bar.classList.add("nameless"); }
  }
  if (!word) return;
  name();
  if (window.ResizeObserver) {
    var sizes = new ResizeObserver(name);
    [word, bar.querySelector(".brand .mark"), bar.querySelector(".lbl-em")].forEach(function (e) { if (e) sizes.observe(e); });
  }
  window.addEventListener("resize", name);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(name);
})();

(function () {
  "use strict";
  if (!document.body.classList.contains("app")) return;
  var n = 0;
  [].forEach.call(document.querySelectorAll("form"), function (f) {
    var row = f.querySelector(":scope > :is(.form-save,.set-save,.bn-save,.ds-save)");
    if (!row || !row.querySelector(":scope > button")) return;
    var prev = f.previousElementSibling, subs = [];
    if (prev && prev.matches(".ui-head") && prev.querySelector(":scope > h1")) {
      var b = row.firstElementChild;
      if (row.children.length !== 1 || !b.matches("button") || prev.querySelector(":scope > .acts")) return;
      if (!f.id) f.id = "page-form-" + (++n);
      b.setAttribute("form", f.id);
      var acts = document.createElement("div");
      acts.className = "acts";
      acts.appendChild(b);
      prev.appendChild(acts);
      prev.classList.add("phead");
      row.remove();
      return;
    }
    while (prev && prev.matches(".ui-sub, p:not(.notice)")) { subs.unshift(prev); prev = prev.previousElementSibling; }
    if (!prev || !prev.matches("h2, h3, .gh")) return;
    var line = document.createElement("div");
    line.className = "save-head";
    f.insertBefore(line, f.firstChild);
    line.appendChild(prev);
    line.appendChild(row);
    subs.forEach(function (s) { s.classList.add("save-sub"); line.appendChild(s); });
    if (!subs.length) return;
    function under() {
      line.classList.remove("save-under");
      line.classList.toggle("save-under", row.getBoundingClientRect().top >= prev.getBoundingClientRect().bottom - 1);
    }
    under();
    if (window.ResizeObserver) new ResizeObserver(under).observe(line);
  });
})();

(function () {
  "use strict";
  var heads = [].slice.call(document.querySelectorAll(".ui-head.phead, .home .hero, section.profile"));
  if (!heads.length) return;
  function linesOf(t) {
    var g = document.createRange(), n = 0, mid = -Infinity;
    g.selectNodeContents(t);
    [].filter.call(g.getClientRects(), function (q) { return q.width > 0; })
      .sort(function (a, b) { return a.top + a.bottom - b.top - b.bottom; })
      .forEach(function (q) { if ((q.top + q.bottom) / 2 > mid + q.height / 2) { n++; mid = (q.top + q.bottom) / 2; } });
    return n;
  }
  var queued = false;
  function fit() {
    queued = false;
    heads.forEach(function (h) {
      var t = h.querySelector(":scope > h1, :scope > .who > h1"), a = h.querySelector(":scope > .acts, :scope > .al-acts, .hero > .btn, :scope > .social");
      if (!t || !a) return;
      var had = h.classList.contains("acts-under"), zoom = t.style.zoom, long = t.classList.contains("long-word");
      h.classList.remove("acts-under");
      if (!a.getClientRects().length) return;
      t.style.removeProperty("zoom");
      t.classList.remove("long-word");
      var under = a.getBoundingClientRect().top >= t.getBoundingClientRect().bottom - 2;
      if (!under) {
        var lines = linesOf(t);
        under = lines >= 2;
      }
      h.classList.toggle("acts-under", under);
      if (zoom) t.style.zoom = zoom;
      t.classList.toggle("long-word", long);
      if (under !== had) document.dispatchEvent(new CustomEvent("mtg:heading-room", { detail: h }));
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(fit); } }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(later);
    heads.forEach(function (h) { ro.observe(h.matches(".profile") ? h : h.querySelector(":scope > h1") || h); });
  }
  window.addEventListener("resize", later);
})();

(function () {
  "use strict";
  var parts = [], q = false;
  var ro = window.ResizeObserver ? new ResizeObserver(function (es) { fades(es.map(function (e) { return e.target; })); }) : null;
  function fades(list) {
    list.map(function (s) {
      var on = /(auto|scroll)/.test(getComputedStyle(s).overflowY) && s.scrollHeight > s.clientHeight + 1;
      return [s, on && s.scrollTop > 1, on && s.scrollTop + s.clientHeight < s.scrollHeight - 1];
    }).forEach(function (x) {
      x[0].classList.toggle("more-start", x[1]);
      x[0].classList.toggle("more-end", x[2]);
    });
  }
  function bind() {
    Array.prototype.forEach.call(document.querySelectorAll(".cardview .box, .cardview .info, .qtyscroll, .spanel .sp-filters, .tabbar"), function (s) {
      if (parts.indexOf(s) >= 0) return;
      parts.push(s);
      s.addEventListener("scroll", function () { fades([s]); }, { passive: true });
    });
  }
  function later() {
    if (q) return; q = true;
    requestAnimationFrame(function () {
      q = false;
      bind();
      if (!ro) { fades(parts); return; }
      parts.forEach(function (s) { ro.unobserve(s); ro.observe(s); });
    });
  }
  later();
  window.addEventListener("resize", later);
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (t === document.body || (t.closest && t.closest(".cardview, .sp-filters")) ||
          (t.querySelector && ms[i].type === "childList" && t.querySelector(".qtyscroll"))) { later(); return; }
    }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
})();

(function () {
  "use strict";
  var q = false, drawn = false, asked = false;
  function run() {
    q = false;
    var todo = [], full = asked;
    asked = false;
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks .c > .ph"), function (ph) {
      var c = ph.parentElement, next = c.nextElementSibling, t = ph.querySelector(".t");
      if (!t) return;
      var need = Math.ceil(t.getBoundingClientRect().bottom - c.getBoundingClientRect().top + 4) + "px";
      if (next && next.style.getPropertyValue("--above") !== need) todo.push([next, need]);
      if (c.style.getPropertyValue("--name-low") !== need) c.style.setProperty("--name-low", need);
    });
    full = full || todo.length > 0;
    todo.forEach(function (x) { x[0].style.setProperty("--above", x[1]); });
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks"), function (d) {
      var w = 0, heads = [];
      Array.prototype.forEach.call(d.querySelectorAll(".stackhead .title"), function (t) {
        if (!t.getClientRects().length) return;
        var head = t.closest(".stackhead");
        if (head.style.getPropertyValue("--word-zoom")) head.style.removeProperty("--word-zoom");
        var own = 0;
        var tw = document.createTreeWalker(t, NodeFilter.SHOW_TEXT), n, m, re = /\S+/g;
        while ((n = tw.nextNode())) {
          re.lastIndex = 0;
          while ((m = re.exec(n.nodeValue))) {
            var r = document.createRange(), sum = 0, rs;
            r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
            rs = r.getClientRects();
            for (var i = 0; i < rs.length; i++) sum += rs[i].width;
            if (sum > own) own = sum;
          }
        }
        if (own) heads.push([t, own]);
      });
      var was = d.style.getPropertyValue("--head-w");
      d.style.removeProperty("--head-w");
      var apart = d.style.getPropertyValue("--full-w");
      var inRow = d.style.getPropertyValue("--cols");
      d.style.removeProperty("--full-w");
      d.style.removeProperty("--cols");
      var pile = d.querySelector(".cards"), sw = pile && parseFloat(getComputedStyle(pile).maxWidth) || 187;
      var held = d.style.maxWidth, count = d.style.columnCount, one = d.querySelector(".stack");
      d.style.maxWidth = d.style.columnCount = "";
      var wide = d.clientWidth;
      if (one && one.offsetWidth) sw = Math.min(sw, one.getBoundingClientRect().width);
      if (held) d.style.maxWidth = held;
      if (count) d.style.columnCount = count;
      if (apart) d.style.setProperty("--full-w", apart);
      if (inRow) d.style.setProperty("--cols", inRow);
      heads.forEach(function (h) { w = Math.max(w, h[1]); });
      var half = (wide - (parseFloat(getComputedStyle(d).columnGap) || 0)) / 2 - 4, em = parseFloat(getComputedStyle(d).fontSize);
      if (w > half && half > sw - 2 && window.innerWidth >= 600 && half / w >= Math.max(0.7, 12 / em)) {
        heads.forEach(function (h) {
          if (h[1] > half) h[0].closest(".stackhead").style.setProperty("--word-zoom", String(Math.floor(half / h[1] * 1000) / 1000));
        });
        w = half;
      } else if (w > wide - 3) {
        w = heads.reduce(function (most, h) { return h[1] > wide - 3 ? most : Math.max(most, h[1]); }, 0);
      }
      var want = w > sw - 2 ? Math.ceil(w + 3) + "px" : "";
      if (want) d.style.setProperty("--head-w", want);
      if (was !== want) full = true;
    });
    var key = window.innerWidth + "|" + getComputedStyle(document.body).fontSize + "|" +
      document.documentElement.getAttribute("data-card-size");
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks"), function (d) {
      if (d._fillKey === key && !full && !drawn) return;
      var was = d.style.getPropertyValue("column-count") + "|" + d.style.getPropertyValue("max-width");
      if (d._fillKey !== key || drawn) { d._fillKey = key; d._flips = 0; }
      if (d._flips >= 3) return;
      d.style.removeProperty("column-count");
      d.style.removeProperty("max-width");
      d.style.removeProperty("--full-w");
      d.style.removeProperty("--cols");
      fill(d);
      if (d.style.getPropertyValue("column-count") + "|" + d.style.getPropertyValue("max-width") !== was) d._flips++;
    });
    drawn = false;
  }
  function alone(d, kids) {
    var stacks = kids.filter(function (k) { return k.matches(".stack"); });
    if (stacks.length < 2) return stacks.length === 1;
    var gap = parseFloat(getComputedStyle(d).columnGap) || 0;
    var scale = parseFloat(getComputedStyle(document.documentElement).fontSize) / 14;
    return parseFloat(d.style.getPropertyValue("--head-w")) / scale > (d.clientWidth - gap) / 2;
  }
  function fill(d) {
    var kids = Array.prototype.filter.call(d.children, function (k) { return k.getClientRects().length; });
    if (!kids.length) return;
    var narrow = !window.matchMedia("(min-width:600px)").matches;
    if (narrow && alone(d, kids)) { d.style.setProperty("--full-w", "200vw"); return; }
    if (kids.length < 2) return;
    var cs = getComputedStyle(d), gap = parseFloat(cs.columnGap) || 0, w = kids[0].getBoundingClientRect().width;
    var room = Math.max(1, Math.min(parseInt(cs.columnCount, 10) || Infinity, Math.floor((d.clientWidth - (parseFloat(cs.paddingRight) || 0) + gap) / (w + gap) + 0.01)));
    var lefts = {};
    kids.forEach(function (k) { lefts[Math.round(k.getBoundingClientRect().left)] = 1; });
    var used = Object.keys(lefts).length;
    if (used >= room) return;
    d.style.setProperty("column-count", String(used));
    if (!narrow) { d.style.setProperty("--cols", String(used)); return; }
    var cards = d.querySelectorAll(".cards"), cap = (parseFloat(cs.columnWidth) || w) * 1.35;
    d.style.setProperty("--full-w", d.clientWidth + "px");
    Array.prototype.forEach.call(cards, function (c) { cap = Math.max(cap, c.getBoundingClientRect().width); });
    if ((d.clientWidth - (used - 1) * gap) / used > cap) d.style.setProperty("max-width", Math.ceil(used * cap + (used - 1) * gap) + "px");
  }
  function soon() { if (q) return; q = true; requestAnimationFrame(run); }
  function later() { asked = true; soon(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  var key = "";
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== key) { key = k; later(); }
  }).observe(document.body);
  if (window.MutationObserver) new MutationObserver(function (ms) {
    var first = [];
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (ms[i].type === "attributes") {
        if (first.some(function (x) { return x[0] === t; })) continue;
        first.push([t, ms[i].oldValue]);
        if ((ms[i].oldValue || "") === (t.getAttribute("class") || "")) continue;
      }
      if (t.closest && t.closest(".deckview")) {
        if (ms[i].type === "childList") drawn = true;
        later(); return;
      }
      for (var j = 0; j < ms[i].addedNodes.length; j++) {
        var n = ms[i].addedNodes[j];
        if (n.nodeType === 1 && (n.matches(".deckview") || n.querySelector(".deckview"))) {
          drawn = true; later(); return;
        }
      }
    }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"],
    attributeOldValue: true });
  document.addEventListener("mtg:wide-word", later);
  document.addEventListener("mtg:words-fit", soon);
  if (window.MutationObserver) new MutationObserver(later).observe(document.documentElement,
    { attributes: true, attributeFilter: ["data-card-size"] });
})();

(function () {
  function cellMin(t) {
    var cs = getComputedStyle(t), v = (cs.getPropertyValue("--cell-min") || "6.5rem").trim();
    var n = parseFloat(v) || 6.5;
    if (/rem$/.test(v)) return n * parseFloat(getComputedStyle(document.documentElement).fontSize);
    if (/em$/.test(v)) return n * parseFloat(cs.fontSize);
    return n;
  }
  function strips() {
    return Array.prototype.filter.call(document.querySelectorAll(".tiles"), function (t) {
      return t.children.length > 1 && t.getClientRects().length &&
        Array.prototype.every.call(t.children, function (k) { return k.classList.contains("tile"); });
    });
  }
  function cols(n, fit) {
    for (var c = Math.max(1, Math.min(n, fit)); c > 1; c--) if (c === n || n % c !== 1) return c;
    return 1;
  }
  var q = false;
  function run() {
    q = false;
    var plan = strips().map(function (t) {
      var cs = getComputedStyle(t), gap = parseFloat(cs.columnGap) || 0;
      var w = t.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
      return [t, cols(t.children.length, Math.floor((w + gap) / (cellMin(t) + gap)))];
    });
    plan.forEach(function (p) {
      var t = p[0], c = p[1], n = t.children.length, r = n % c, last = r ? n - r : -1;
      var tpl = "repeat(" + c + ",minmax(0,1fr))";
      if (t.style.gridTemplateColumns !== tpl) { t.style.display = "grid"; t.style.gridTemplateColumns = tpl; }
      t.setAttribute("data-cols", String(c));
      Array.prototype.forEach.call(t.children, function (k, i) {
        var span = i === last ? "span " + (c - r + 1) : "";
        if (k.style.gridColumn !== span) k.style.gridColumn = span;
        k.setAttribute("data-row", String(Math.floor(i / c)));
        k.setAttribute("data-col", String(i % c));
      });
    });
  }
  function later() { if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later);
  else later();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(later);
    var seen = [];
    var watch = function () {
      strips().forEach(function (t) { if (seen.indexOf(t) < 0) { seen.push(t); ro.observe(t); } });
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch); else watch();
    document.addEventListener("toggle", function () { watch(); later(); }, true);
  }
  window.addEventListener("resize", later);
})();

(function () {
  "use strict";
  var FitText = function (opts) {
    var SLACK = 0.5, SLICE = 40, NB = "\u00a0", HY = "\u2011";
    var BLOCKS = /^(block|flex|grid|table|list-item|flow-root)$/;
    var kept = new WeakMap(), known = new WeakMap(), states = new WeakMap(), blocks = [], widths = new WeakMap(), glyphs = {};
    var ctx = document.createElement("canvas").getContext("2d");
    var dirty = [document.body], due = [], queued = false, seen, clips, sizeKey = "";
    var rows = opts.rows ? opts.rows({ fits: fits, css: css, inner: inner, watch: watch }) : null;

    function fits(run, room) { return run <= room - SLACK; }
    function Look(s) { this.s = s; this.display = s.display; this.kept = {}; }
    function px(s, names) { return names.reduce(function (w, k) { return w + (parseFloat(s[k]) || 0); }, 0); }
    var LOOKS = {
      out: function (s) { return s.position === "absolute" || s.position === "fixed" || s.cssFloat !== "none"; },
      nowrap: function (s) { return s.whiteSpace === "nowrap" || s.whiteSpace === "pre"; },
      clip: function (s) { return s.overflowX !== "visible"; },
      padL: function (s) { return px(s, ["paddingLeft", "borderLeftWidth"]); },
      padR: function (s) { return px(s, ["paddingRight", "borderRightWidth"]); },
      left: function (s) { return px(s, ["marginLeft", "paddingLeft", "borderLeftWidth"]); },
      right: function (s) { return px(s, ["marginRight", "paddingRight", "borderRightWidth"]); },
      font: function (s) { return s.fontStyle + " " + s.fontWeight + " " + s.fontSize + " " + s.fontFamily; }
    };
    Object.keys(LOOKS).forEach(function (k) {
      Object.defineProperty(Look.prototype, k, { get: function () {
        return k in this.kept ? this.kept[k] : (this.kept[k] = LOOKS[k](this.s));
      } });
    });
    function css(e) {
      var c = seen.get(e);
      if (!c) seen.set(e, c = new Look(getComputedStyle(e)));
      return c;
    }
    function glyph(e, ch) {
      var s = css(e).s, font = css(e).font, key = font + ch;
      if (!(key in glyphs)) {
        if (ctx) { ctx.font = font; glyphs[key] = ctx.measureText(ch).width; }
        else glyphs[key] = parseFloat(s.fontSize) * 0.35;
      }
      return glyphs[key] + (parseFloat(s.letterSpacing) || 0) + (ch === NB ? parseFloat(s.wordSpacing) || 0 : 0);
    }
    function shrunk(e) { return e.matches(".ph") && e.offsetWidth ? e.getBoundingClientRect().width / e.offsetWidth : 1; }
    function inner(e) { var c = css(e); return e.getBoundingClientRect().width - (c.padL + c.padR) * shrunk(e); }
    function beside(e) {
      var c = css(e), out = 0;
      if (!/flex$/.test(c.display) || /^column/.test(c.s.flexDirection) || c.s.flexWrap !== "nowrap") return 0;
      for (var n = e.firstElementChild; n; n = n.nextElementSibling) {
        if (n.textContent.trim() || css(n).out || !n.getClientRects().length) continue;
        out += n.getBoundingClientRect().width + px(css(n).s, ["marginLeft", "marginRight"]) + (parseFloat(c.s.columnGap) || 0);
      }
      return out;
    }
    function clipOf(e) {
      if (!e || e === document.body || e === document.documentElement) return document.documentElement.clientWidth;
      if (!clips.has(e)) clips.set(e, Math.min(css(e).clip ? inner(e) : Infinity, clipOf(e.parentElement)));
      return clips.get(e);
    }
    function blockOf(e) {
      while (e && e !== document.body && (/^(inline|contents)$/.test(css(e).display) || e.matches(".hyw, .brk"))) e = e.parentElement;
      return e;
    }
    function above(e) {
      do e = e.parentElement; while (e && css(e).display === "contents");
      return e;
    }
    function wider(e) {
      var out = 0, room = 0;
      for (var i = 0; i < 4 && above(e) && e !== document.body; i++) {
        var c = css(e), p = above(e), pc = css(p), flex = /flex/.test(pc.display);
        if (!(flex && !/^column/.test(pc.s.flexDirection)) && !/grid/.test(pc.display) && !/^inline-|^table-cell$/.test(c.display) && !c.out) break;
        out += c.left + c.right;
        room = Math.max(room, inner(p) - out);
        e = p;
      }
      return room;
    }
    function grows(e) {
      var pc = css(above(e));
      return /flex/.test(pc.display) && !/^column/.test(pc.s.flexDirection) && css(e).s.minWidth === "auto" && !css(e).clip;
    }

    function record(t) {
      var r = kept.get(t);
      if (r && r.drawn === t.nodeValue) return r;
      r = { src: t.nodeValue, drawn: t.nodeValue, marks: {}, no: {} };
      kept.set(t, r);
      return r;
    }
    function place(r, i) {
      for (var k in r.marks) if (+k < i) i += r.marks[k].ch.length - r.marks[k].n;
      return i;
    }
    function draw(src, marks, from, to) {
      var out = "", at = from;
      Object.keys(marks).map(Number).sort(function (a, b) { return a - b; }).forEach(function (k) {
        if (k < at || k >= to) return;
        out += src.slice(at, k) + marks[k].ch;
        at = k + marks[k].n;
      });
      return out + src.slice(at, to);
    }

    function flow(block) {
      var segs = [], cur = null, link, pre;
      function reset() { link = { sp: [], nb: [], hy: null, free: false, fixed: false, box: false, hyw: null, glue: null, el: null }; }
      function end() { cur = null; pre = 0; reset(); }
      function chunk(c) {
        if (!cur) { cur = { c: [], l: [], block: block }; segs.push(cur); }
        if (cur.c.length) {
          link.brk = !link.fixed && (link.sp.length > 0 || link.free || link.box || !!link.hy);
          cur.l.push(link);
        }
        c.pre = pre; c.post = 0;
        cur.c.push(c);
        pre = 0;
        reset();
      }
      function text(t, hyw) {
        var p = t.parentElement, r = record(t), re = /[ \t\n\r\f]+|\u00a0|[^ \t\n\r\f\u00a0]+/g, m;
        var glue = p.closest(".glue"), nowrap = css(glue && glue !== block ? glue.parentElement : p).nowrap || !!hyw;
        while ((m = re.exec(r.src))) {
          if (/^[ \t\n\r\f\u00a0]/.test(m[0])) {
            if (/\n/.test(m[0]) && /^(pre|break-spaces)/.test(css(p).s.whiteSpace)) { end(); continue; }
            link.el = p; link.glue = glue; link.fixed = nowrap;
            if (m[0] === NB) link.nb.push({ t: t, a: m.index, n: 1 });
            else if (cur) link.sp.push({ t: t, a: m.index, n: m[0].length });
            continue;
          }
          if (!link.el) link.el = p;
          if (cur && glue && cur.c.length && !link.sp.length && !link.nb.length && css(block).s.overflowWrap !== "normal" &&
              !glue.contains(cur.c[cur.c.length - 1].el) && /\/$/.test(word(cur.c[cur.c.length - 1]))) { link.free = true; link.slash = glue; }
          var w = m[0], at = 0, i, ch;
          for (i = 1; i <= w.length; i++) {
            ch = w.charAt(i - 1);
            if (i < w.length && !((i > 1 && /[-\u2010\u2013\u2026\u2011\u00ad\u200b]/.test(ch)) || ch === "\u2014" ||
                (ch === "?" && /[A-Za-z]/.test(w.charAt(i))) || (ch === "}" && w.charAt(i) === "{"))) continue;
            chunk({ t: t, r: r, a: m.index + at, b: m.index + i, el: p, hyw: hyw });
            at = i;
            if (i === w.length) break;
            link.el = p; link.glue = glue; link.fixed = nowrap;
            if (ch === "-" || ch === HY) link.hy = { t: t, a: m.index + i - 1, n: 1, ch: ch };
            else link.free = true;
          }
        }
      }
      function walk(e, hyw) {
        for (var n = e.firstChild; n; n = n.nextSibling) {
          if (n.nodeType === 3) { if (n.nodeValue) text(n, hyw); continue; }
          if (n.nodeType !== 1) continue;
          var c = css(n);
          if (c.display === "none" || c.out) continue;
          if (n.tagName === "BR") { end(); continue; }
          if (n.tagName === "WBR") { link.free = true; continue; }
          if (c.display === "contents") { walk(n, hyw); continue; }
          if (BLOCKS.test(c.display)) { end(); continue; }
          if (n.matches(".hyw")) {
            link.box = c.display !== "inline"; link.hyw = n; walk(n, n);
            link.box = c.display !== "inline"; link.hyw = n; link.glue = n.closest(".glue");
            continue;
          }
          if (c.display !== "inline" || /^(IMG|svg|INPUT|SELECT|TEXTAREA|CANVAS|VIDEO)$/i.test(n.tagName)) {
            var g = n.closest(".glue"), fast = css(g ? g.parentElement : e).nowrap;
            if (fast) link.fixed = true;
            link.box = true; chunk({ atom: n, el: n }); link.box = true;
            link.fixed = fast; link.glue = g;
            continue;
          }
          pre += c.left;
          walk(n, hyw);
          var end1 = cur && cur.c[cur.c.length - 1];
          if (end1 && n.contains(end1.el)) {
            end1.post += c.right;
            if (opts.boxes && n.matches(opts.boxes)) end1.opened = n;
          }
        }
      }
      end();
      walk(block, null);
      return segs;
    }
    function rects(c) {
      if (c.rs) return c.rs;
      if (c.atom) {
        var q = c.atom.getBoundingClientRect(), s = css(c.atom).s;
        c.w = q.width + (parseFloat(s.marginLeft) || 0) + (parseFloat(s.marginRight) || 0);
        return (c.rs = [q]);
      }
      var g = document.createRange();
      g.setStart(c.t, place(c.r, c.a)); g.setEnd(c.t, place(c.r, c.b));
      c.rs = Array.prototype.filter.call(g.getClientRects(), function (x) { return x.width > 0; });
      c.w = c.rs.reduce(function (w, x) { return w + x.width; }, 0);
      return c.rs;
    }
    function below(a, b) {
      return (b.top + b.bottom) / 2 - (a.top + a.bottom) / 2 > Math.min(a.height, b.height) / 2;
    }
    function strands(seg, i) {
      if (i < 1) return false;
      var before = rects(seg.c[i - 1]), one = rects(seg.c[i]);
      return !!before.length && !!one.length && below(before[before.length - 1], one[0]);
    }
    function lighter(seg, end, last) {
      function w(cs) { return cs.reduce(function (sum, c) { rects(c); return sum + (c.w || 0); }, 0); }
      return w(seg.c.slice(0, end)) <= w(seg.c.slice(last));
    }
    function split(seg, lo, hi) {
      var last = null;
      for (var i = lo; i <= hi; i++) {
        var rs = rects(seg.c[i]);
        for (var k = 0; k < rs.length; k++) { if (last && below(last, rs[k])) return true; last = rs[k]; }
      }
      return false;
    }
    function held(l) { return l.join === undefined ? !l.brk : l.join; }
    function linkWidth(l) {
      if (!held(l)) return 0;
      var w = (l.nb.length + (l.sp.length ? 1 : 0)) * (l.nb.length || l.sp.length ? glyph(l.el, NB) : 0);
      if (l.hy) {
        var now = (l.hy.t && kept.get(l.hy.t).marks[l.hy.a] || l.hy).ch;
        if (now !== HY && !l.glue) w += glyph(l.el, HY) - glyph(l.el, "-");
      }
      return w;
    }
    function run(seg, i) {
      var lo = i, hi = i + 1, w = 0, k;
      while (lo > 0 && held(seg.l[lo - 1])) lo--;
      while (hi < seg.l.length && held(seg.l[hi])) hi++;
      for (k = lo; k <= hi; k++) { rects(seg.c[k]); w += seg.c[k].pre + seg.c[k].w + seg.c[k].post; }
      for (k = lo; k < hi; k++) w += linkWidth(seg.l[k]);
      return { lo: lo, hi: hi, w: w };
    }
    function drawn(l) {
      if (l.bound) return !l.bound.classList.contains("apart");
      if (l.glue) return l.glue.style.whiteSpace !== "normal";
      var part = l.sp[0] || l.nb[0] || l.hy, m = part && kept.get(part.t).marks[part.a];
      if (l.hy) return (m || l.hy).ch === HY;
      if (l.sp.length) return !!m && m.ch === NB;
      return l.nb.length ? !m : false;
    }
    function heldNow(l) { return l.fixed || l.brk || l.nb.length || l.bound || l.glue ? l.fixed || drawn(l) : true; }
    function settled(seg, r) {
      for (var i = r.lo; i < r.hi; i++) if (!heldNow(seg.l[i])) return false;
      return !(r.lo > 0 && heldNow(seg.l[r.lo - 1])) && !(r.hi < seg.l.length && heldNow(seg.l[r.hi]));
    }
    function state(e) {
      if (!states.has(e)) states.set(e, {});
      return states.get(e);
    }
    function idOf(l) {
      var part = l.sp[0] || l.nb[0] || l.hy;
      var no = part ? kept.get(part.t).no : l.bound || l.glue ? state(l.bound || l.glue) : {}, k = part ? part.a : "bound";
      return no[k] || (no[k] = { at: "", bad: {} });
    }

    function plan(b) {
      if (!b.text) {
        var s = css(b.el).s, lh = parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.2;
        if (b.el.getBoundingClientRect().height - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom) < lh * 1.6) return [];
      }
      var segs = flow(b.el), own = Math.min(inner(b.el) - beside(b.el), clipOf(b.el.parentElement)), wide = -1;
      var key = Math.round(own * 2) + "|" + css(b.el).s.fontSize, lone = b.lone;
      function roomFor(seg, r) {
        if (fits(r.w, own)) return true;
        if (wide < 0) wide = Math.min(wider(b.el), clipOf(b.el.parentElement));
        if (!wide || !fits(r.w, wide)) return false;
        return !split(seg, r.lo, r.hi) || grows(b.el);
      }
      function spills(seg, r) {
        if (wide < 0) wide = Math.min(wider(b.el), clipOf(b.el.parentElement));
        if (!wide) return false;
        var c = seg.c[r.hi], q = rects(c)[rects(c).length - 1], right = q ? q.right + c.post : 0;
        for (var a = b.el, i = 0; a && a !== document.body && i < 4; a = above(a), i++) {
          if (css(a).clip && /auto|scroll/.test(css(a).s.overflowX)) return false;
          if (right > a.getBoundingClientRect().right - css(a).padR * shrunk(a) + SLACK) return true;
        }
        return false;
      }
      function join(seg, is, room) {
        var ls = is.map(function (i) { return seg.l[i]; }), was = ls.map(function (l) { return l.join; });
        ls.forEach(function (l) { l.want = true; l.join = true; });
        var r = run(seg, is[0]), ids = ls.map(idOf);
        var ok = !ids.some(function (x) { return x.bad[key]; }) && (room ? fits(r.w, own) : roomFor(seg, r));
        if (ok && settled(seg, r) && (split(seg, r.lo, r.hi) || spills(seg, r))) {
          ok = false;
          ids.forEach(function (x) { x.bad[key] = x.bad[x.at] = 1; });
        }
        if (ok) ids.forEach(function (x, k) { if (!drawn(ls[k])) x.at = key; });
        if (!ok) ls.forEach(function (l, k) { l.join = was[k] === undefined ? false : was[k]; });
        return ok;
      }
      function squeeze(seg, is) {
        var i = is[0], g = seg.l[i].glue, before = seg.l[i - 1];
        if (!g || !before || before.slash !== g) return;
        var was = is.map(function (k) { return seg.l[k].join; });
        is.forEach(function (k) { seg.l[k].join = true; });
        var r = run(seg, i), n = g.textContent.length, w = r.w - n * (parseFloat(g.style.letterSpacing) || 0);
        var over = w + SLACK + 0.2 - own, end = seg.c[r.hi];
        var tight = over > 0.2 && !g.contains(end.el) && over < end.w ? -Math.ceil(over / n * 1000) / 1000 : 0;
        if (!tight) is.forEach(function (k, x) { seg.l[k].join = was[x]; });
        before.tight = tight ? tight + "px" : "";
      }
      function free(l) { return l.brk && !l.box && !l.fixed; }

      segs.forEach(function (seg) {
        var i, k, l, L = seg.l;
        for (i = 0; i < L.length; i++) {
          l = L[i];
          if (l.nb.length && !l.brk && !l.fixed && !l.box && !l.el.closest(opts.hard)) {
            if (!join(seg, [i]) && /^[\u00b7\u203a]/.test(word(seg.c[i + 1])) && !fits(rects(seg.c[i]) && seg.c[i].w, own)) l.join = true;
          }
        }
        for (i = 0; i < L.length; i = k + 1) {
          for (k = i; k < L.length && L[k].hy; k++);
          if (k === i) continue;
          var is = [];
          for (var j = i; j < k; j++) if (!L[j].fixed && (L[j].glue || L[j].hy.ch === HY || named(L[j]))) is.push(j);
          if (is.length) { join(seg, is); squeeze(seg, is); }
        }
        for (i = 0; i < L.length; i++) {
          if (!L[i].glue || !L[i].brk || L[i].hy || join(seg, [i])) continue;
          if (tailed(seg, i, own)) L[i].join = true;
          else if (parted(seg, i)) L[i].mend = true;
        }
        units(b, seg, join);
        for (i = 0; i < L.length; i++) {
          l = L[i];
          if (l.sp.length && free(l) && !l.glue && /^[\u00b7\u203a]/.test(word(seg.c[i + 1])) && l.el.closest(opts.read) && !l.el.closest(opts.hard)) {
            if (!join(seg, [i])) tail(seg, i);
          }
        }
        for (i = 0; i < L.length; i++) {
          l = L[i];
          var to = seg.c[i + 1], h = to.el.closest(opts.counts);
          if (!h || !b.el.contains(h) || h.contains(seg.c[i].el)) continue;
          if (!l.sp.length && !l.nb.length && opts.bound) { l.bound = h; join(seg, [i]); }
          else if (l.sp.length && free(l)) join(seg, [i]);
        }
      });
      lone.forEach(function (e) {
        if (!e.getClientRects().length || e.closest(opts.loneSkip)) return;
        var at = null;
        segs.forEach(function (seg) {
          for (var i = 0; i < seg.c.length; i++) if (e.contains(seg.c[i].el)) at = [seg, i];
        });
        if (!at) return;
        var seg = at[0], i = at[1], after = seg.l[i];
        if (after && !after.bound) return;
        while (i > 0 && !seg.l[i - 1].sp.length && !seg.l[i - 1].nb.length) i--;
        var l = seg.l[i - 1];
        if (!l || !l.sp.length || l.nb.length || !l.brk || l.fixed || l.join) return;
        if (l.box && !l.hyw) return;
        var a = rects(seg.c[i - 1]), c = rects(seg.c[i]);
        if (!a.length || !c.length || (!drawn(l) && !below(a[a.length - 1], c[0]))) return;
        if (e.matches("h1, h2, h3, h4") && /:$/.test(word(seg.c[i - 1]))) return;
        var from = i - 1;
        while (from > 0 && (seg.l[from - 1].nb.length || (seg.l[from - 1].sp.length && seg.l[from - 1].join))) from--;
        if (!l.hyw && seg.l.slice(from, i - 1).some(function (k) { return k.nb.length; }) && from > 0 && (from === 1 || strands(seg, from - 1))) return;
        var third = null, before = i - 1;
        while (before > 0 && !seg.l[before - 1].sp.length) before--;
        for (var lead = 0; lead < before && !word(seg.c[lead]).trim();) lead++;
        var tied = i > 1 && !l.hyw && seg.l[i - 2].sp.length > 0 && drawn(l) && drawn(seg.l[i - 2]);
        var pair = i > 1 && !l.hyw && !seg.l[i - 2].sp.length;
        if (!pair && (before - lead > 1 || e.closest(opts.titles)) && (tied || (before - lead === 1 && lighter(seg, before, i)) || strands(seg, i - 2))) {
          third = seg.l[i - 2];
          if (tied && strands(seg, i - 3)) [third, l].forEach(function (x) { idOf(x).bad[key] = 1; });
          if (l.hyw || strands(seg, i - 3) || !third.sp.length || third.nb.length || !third.brk || third.fixed || third.box) return;
        }
        var hs = [];
        var k;
        if (l.hyw) {
          for (k = i - 2; k >= 0 && seg.l[k].hy; k--) hs.push(k);
          for (k = i; k < seg.l.length && seg.l[k].hy; k++) hs.push(k);
        }
        if (l.hyw) {
          for (k = i; k < seg.l.length && !seg.l[k].sp.length && !seg.l[k].nb.length; k++) if (hs.indexOf(k) < 0) hs.push(k);
          var start = seg.c[i - 1], to = seg.c[k], tops = [start.hyw || start.t, l.sp[0].t, to.hyw || to.t];
          if (tops.some(function (n) { return !n || n.parentNode !== tops[0].parentNode; })) return;
          if (join(seg, [i - 1].concat(hs), true)) l.bond = [start, to];
          return;
        }
        join(seg, third ? [i - 2, i - 1] : [i - 1], true);
      });
      if (lone.length) plainly(b, segs, key);
      segs.key = key;
      segs.space = function () { return grows(b.el) || /^inline-/.test(css(b.el).display) ? Math.min(wider(b.el), clipOf(b.el.parentElement)) : own; };
      return segs;
    }
    function plainly(b, segs, key) {
      var no = state(b.el), now = key + "|" + segs.reduce(function (w, seg) { return w + seg.c.map(word).join(" ") + "|"; }, "");
      if (no.plain && no.plain !== now) { no.plain = ""; segs.wrap = ""; return; }
      if (no.plain || css(b.el).s.textWrapStyle !== "pretty") return;
      var alone = segs.some(function (seg) {
        var n = seg.c.length - 1;
        while (n > 0 && !seg.l[n - 1].sp.length) n--;
        if (n < 2 || held(seg.l[n - 1]) && seg.l[n - 1].join) return false;
        var m = n - 1;
        while (m > 0 && !seg.l[m - 1].sp.length) m--;
        if (m < 1 || !seg.l[m - 1].brk || strands(seg, n) || !strands(seg, m)) return false;
        var k = m - 1;
        while (k > 0 && !seg.l[k - 1].sp.length) k--;
        return k === 0 ? lighter(seg, m, n) : strands(seg, k);
      });
      if (alone) { no.plain = now; segs.wrap = "wrap"; }
    }
    function word(c) { return c.t ? c.r.src.slice(c.a, c.b) : ""; }
    function named(l) {
      var h = l.el.closest(opts.holders);
      if (!h || l.el.closest("script, style, textarea, input, option")) return false;
      var name = h.getAttribute("data-card") || h.textContent.trim(), src = kept.get(l.hy.t).src;
      name = name.replace(/\u2011/g, "-");
      for (var at = src.indexOf(name); at >= 0 && name; at = src.indexOf(name, at + 1)) if (l.hy.a >= at && l.hy.a < at + name.length) return true;
      return false;
    }
    function units(b, seg, join) {
      var i, t, last = null;
      for (i = 0; i < seg.l.length; i++) {
        t = seg.c[i].t;
        if (!t || t === last || !opts.unitOk(t.parentElement, css)) continue;
        last = t;
        var src = seg.c[i].r.src, m;
        opts.units.lastIndex = 0;
        while ((m = opts.units.exec(src))) {
          for (var k = i; k < seg.l.length && seg.c[k].t === t; k++) {
            var l = seg.l[k], from = m.index, to = from + m[0].length;
            if (seg.c[k + 1].t !== t || !l.sp.length || l.fixed || l.glue || l.sp[0].a <= from || l.sp[0].a >= to) continue;
            if (join(seg, [k]) && opts.span) l.wrap = [from, to];
          }
        }
      }
    }
    function tailed(seg, i, room) {
      var g = seg.l[i].glue, a = seg.c[i - 1], c = seg.c[i];
      if (!a || !a.t || !c.t || seg.l[i - 1].brk || g.contains(a.el) || !g.contains(c.el) || !g.contains(seg.c[i + 1].el)) return false;
      if (!/^[\u00b7\u203a]/.test(word(seg.c[i + 1]))) return false;
      rects(a);
      rects(c);
      return /_$/.test(word(a)) || !fits(a.w + c.w, room);
    }
    function parted(seg, i) {
      var g = seg.l[i].glue, a = seg.c[i - 1], c = seg.c[i];
      return !!a && !!a.t && !!c.t && g.className === "glue" && g.previousSibling === a.t && g.firstChild === c.t && g.lastChild === c.t &&
        !seg.l[i - 1].brk && /^[\u00b7\u203a]/.test(word(seg.c[i + 1])) && /[^_\s]$/.test(word(a));
    }
    function mend(g) {
      var t = g.previousSibling, src = kept.get(t).src + kept.get(g.firstChild).src;
      g.remove();
      kept.delete(t);
      t.nodeValue = src;
    }
    function tail(seg, i) {
      var c = seg.c[i], l = seg.l[i], d = seg.c[i + 1], own = seg.block;
      if (!opts.span || !c.t || c.t !== d.t || c.b - c.a < 3) return;
      var a = rects(c), z = rects(d), from = c.b - 1;
      if (fits(c.w, Math.min(inner(own), clipOf(own.parentElement)))) from = c.a + word(c).slice(0, -1).lastIndexOf("_") + 1;
      if (from === c.a || !a.length || !z.length || !below(a[a.length - 1], z[0])) return;
      l.join = true;
      l.wrap = [from, d.a + 1];
    }

    function changes(b, segs, out) {
      var texts = new Map(), glues = new Map(), bonds = [], mends = [];
      if (segs.wrap !== undefined) { out.push(function () { b.el.style.textWrap = segs.wrap; }); return out; }
      segs.forEach(function (seg) { seg.l.forEach(function (l) { if (l.mend) mends.push(l.glue); }); });
      if (mends.length) { out.push(function () { mends.forEach(mend); }); return out; }
      function slot(t) {
        if (!texts.has(t)) texts.set(t, { t: t, r: kept.get(t), marks: {}, wraps: [] });
        return texts.get(t);
      }
      function mark(part, ch) { slot(part.t).marks[part.a] = { n: part.n, ch: ch }; }
      segs.forEach(function (seg) {
        seg.c.forEach(function (c) { if (c.t) slot(c.t); });
        seg.l.forEach(function (l, i) {
          var on = held(l), box = seg.c[i].atom || seg.c[i].opened;
          if (box && opts.boxes && box.matches(opts.boxes) && /^[.,;:!?)\]»”’]/.test(word(seg.c[i + 1]))) stop(box, seg.c[i + 1], segs, out);
          if (l.slash && l.tight !== undefined && l.slash.style.letterSpacing !== l.tight)
            out.push(function () { l.slash.style.letterSpacing = l.tight; });
          if (l.slash && !/^WBR$/.test((l.slash.previousSibling || {}).nodeName))
            out.push(function () { l.slash.parentNode.insertBefore(document.createElement("wbr"), l.slash); });
          if (l.bound) { if (on !== drawn(l)) out.push(function () { l.bound.classList.toggle("apart", !on); }); return; }
          if (l.bond) { bonds.push(l.bond); return; }
          if (l.glue) {
            if (l.want) glues.set(l.glue, on && glues.get(l.glue) !== false);
            return;
          }
          if (l.wrap) { mark(l.sp[0], NB); slot(l.sp[0].t).wraps.push(l.wrap); return; }
          if (l.fixed && !l.want) return;
          if (on && l.join) l.sp.forEach(function (p, k) { mark(p, k || l.nb.length ? "" : NB); });
          if (!on && !l.sp.length) l.nb.forEach(function (p) { mark(p, " "); });
          if (l.hy && l.want && (on ? HY : "-") !== l.hy.ch) mark(l.hy, on ? HY : "-");
        });
      });
      glues.forEach(function (on, g) {
        var want = on ? "" : "normal";
        if (g.style.whiteSpace !== want) out.push(function () { g.style.whiteSpace = want; });
      });
      texts.forEach(function (x) {
        var now = draw(x.r.src, x.marks, 0, x.r.src.length);
        if (x.wraps.length || now !== x.r.drawn) out.push(function () { write(x, now); });
      });
      bonds.forEach(function (x) { out.push(function () { bond(x[0], x[1]); }); });
      return out;
    }
    function cut(t, at) {
      var r = kept.get(t), tail = t.splitText(at);
      function part(node, from, to) {
        var marks = {};
        Object.keys(r.marks).forEach(function (k) { if (+k >= from && +k < to) marks[k - from] = r.marks[k]; });
        kept.set(node, { src: r.src.slice(from, to), drawn: node.nodeValue, marks: marks, no: {} });
      }
      part(tail, at, r.src.length);
      part(t, 0, at);
      return tail;
    }
    function bond(from, to) {
      var first = from.hyw || from.t, last = to.hyw || to.t, home = first.parentNode;
      if (!home || last.parentNode !== home || first.closest && first.closest(".glue") || home.closest(".glue")) return;
      if ([from, to].some(function (c) { return !c.hyw && kept.get(c.t).drawn.length !== kept.get(c.t).src.length; })) return;
      if (!to.hyw && to.b < last.nodeValue.length) cut(last, to.b);
      if (!from.hyw && from.a > 0) { var tail = cut(first, from.a); if (last === first) last = tail; first = tail; }
      var g = document.createElement("span");
      g.className = "glue";
      home.insertBefore(g, first);
      while (g.lastChild !== last) g.appendChild(g.nextSibling);
    }
    function stop(box, c, segs, out) {
      var end = c.el.closest(".stop") || c.t, whole = end.previousSibling, g = document.createRange();
      if (!whole || whole.nodeType !== 1 || !whole.contains(box) || c.a !== 0) return;
      rects(c);
      g.selectNodeContents(box);
      var w = Array.prototype.reduce.call(g.getClientRects(), function (a, q) { return a + q.width; }, 0);
      var n = box.textContent.length, was = parseFloat(box.style.letterSpacing) || 0, room = segs.space();
      var plain = state(box), key = css(box).font + n;
      if (!was) { plain.key = key; plain.w = w; }
      else if (plain.key !== key) { out.push(function () { box.style.letterSpacing = ""; }); return; }
      w = plain.w;
      var long = !fits(w, room), over = w + c.w + SLACK + 0.2 - room;
      var tight = !long && over > 0.2 ? -Math.ceil(over / n * 1000) / 1000 : 0;
      if (box.classList.contains("brk") === long) out.push(function () { box.className = long ? "brk-long" : "brk"; });
      if (tight !== was) out.push(function () { box.style.letterSpacing = tight ? tight + "px" : ""; });
      if (end.nodeType === 1) return;
      out.push(function () {
        var tie = document.createElement("span"), s = document.createElement("span"), size = c.b - c.a;
        tie.className = "glue";
        s.className = "stop";
        s.textContent = word(c);
        end.nodeValue = end.nodeValue.slice(size);
        whole.parentNode.insertBefore(tie, whole);
        tie.appendChild(whole);
        tie.appendChild(s);
      });
    }
    function write(x, now) {
      if (x.t.nodeValue !== x.r.drawn) return;
      if (!x.wraps.length) { x.r.marks = x.marks; x.r.drawn = now; x.t.nodeValue = now; return; }
      var f = document.createDocumentFragment(), at = 0, src = x.r.src;
      function put(from, to, into) {
        if (from >= to) return;
        var t = document.createTextNode(draw(src, x.marks, from, to)), marks = {};
        Object.keys(x.marks).forEach(function (k) { if (+k >= from && +k < to) marks[k - from] = x.marks[k]; });
        kept.set(t, { src: src.slice(from, to), drawn: t.nodeValue, marks: marks, no: {} });
        into.appendChild(t);
      }
      x.wraps.sort(function (a, b) { return a[0] - b[0]; }).forEach(function (w) {
        if (w[0] < at) return;
        put(at, w[0], f);
        var s = document.createElement("span");
        s.className = "glue";
        s.textContent = src.slice(w[0], w[1]).replace(/[ \t\n\r\f]+/, " ");
        f.appendChild(s);
        at = w[1];
      });
      put(at, src.length, f);
      x.t.parentNode.replaceChild(f, x.t);
    }

    function watch(e) {
      if (widths.has(e)) return;
      widths.set(e, extent(e));
      if (sizes) sizes.observe(e);
    }
    function block(e, lone) {
      var el = blockOf(e);
      if (!el || el.closest("svg, script, style, textarea, select")) return;
      var b = known.get(el);
      if (!b) { b = { el: el, lone: [] }; known.set(el, b); blocks.push(b); watch(el); }
      if (!lone) b.text = true;
      else if (b.lone.indexOf(lone) < 0) b.lone.push(lone);
      redo(b);
    }
    function redo(b) { if (due.indexOf(b) < 0) due.push(b); }
    function each(root, sel, fn) {
      if (root.matches(sel)) fn(root);
      Array.prototype.forEach.call(root.querySelectorAll(sel), fn);
    }
    function blockKid(el) {
      for (var c = el.firstElementChild; c; c = c.nextElementSibling)
        if (c.namespaceURI !== "http://www.w3.org/2000/svg" && c.textContent.trim() && BLOCKS.test(css(c).display)) return true;
      return false;
    }
    function sole(e) {
      while (blockKid(e)) {
        var kids = Array.prototype.filter.call(e.childNodes, function (n) { return n.textContent.trim(); });
        if (kids.length !== 1 || kids[0].nodeType !== 1) return e;
        e = kids[0];
      }
      return e;
    }
    function find(root, out) {
      var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t;
      while ((t = w.nextNode())) {
        var v = t.nodeValue, p = t.parentElement;
        if (!p || v.length < 1 || p.closest(opts.hard)) continue;
        opts.units.lastIndex = 0;
        if (/[\u00b7\u203a\u00a0\u2011]/.test(v) || p.closest(".glue") || (/\S-\S/.test(v) && p.closest(opts.holders)) ||
            (/[\d(]/.test(v) && opts.units.test(v) && opts.unitOk(p, css))) block(p);
      }
      each(root, opts.counts, function (e) { if (!e.closest(opts.hard)) block(e.parentElement); });
      var over = root.parentElement && root.parentElement.closest(opts.lone);
      if (over) lonely(over);
      each(root, opts.lone, lonely);
      function lonely(e) {
        if (e.matches("h1, h2, h3, h4, .msel-list button, .menu :is(a, button)")) e = sole(e);
        if (e.closest(opts.loneSkip) || (opts.loneNest && e.querySelector(opts.loneNest)) || (blockKid(e) && !e.matches(opts.loneAlways)) || !/\S\s+\S+\s+\S/.test(e.textContent)) return;
        block(e, e);
      }
      if (opts.boxes) each(root, opts.boxes, function (e) { block(e.parentElement); });
      if (opts.stops) opts.stops(root, out, css, wake);
      if (rows) rows.find(root);
    }

    function changed(ms) {
      ms.forEach(function (m) { Array.prototype.forEach.call(m.addedNodes, wake); if (m.type === "characterData") wake(m.target); });
    }
    var ready = document.readyState === "complete";
    if (!ready) document.addEventListener("DOMContentLoaded", function () { ready = true; later(); });
    function step() {
      if (!queued) return null;
      queued = false;
      if (!ready) return null;
      seen = new Map(); clips = new Map();
      var roots = dirty, out = [], again = [], from = performance.now(), rest = false;
      dirty = [];
      roots.forEach(function (r, i) {
        if (r.isConnected && !roots.some(function (o, k) { return o !== r && (o.contains(r) && (k < i || !r.contains(o))); })) find(r, out);
      });
      var them = due;
      due = [];
      them.forEach(function (b, i) {
        rest = rest || (i > 0 && performance.now() - from > SLICE);
        if (rest) { due.push(b); return; }
        if (!b.el.isConnected || !b.el.getClientRects().length) return;
        widths.set(b.el, b.el.getBoundingClientRect().width);
        var n = out.length;
        changes(b, plan(b), out);
        if (out.length > n) { again.push(b); if (rows) rows.sized(b.el); }
      });
      if (rows && !rest) rows.read(out);
      if (rest) later();
      blocks = blocks.filter(function (b) { return b.el.isConnected; });
      return out.length ? function () {
        if (nodes) changed(nodes.takeRecords());
        out.forEach(function (f) { f(); });
        if (nodes) nodes.takeRecords();
        again.forEach(function (b) { redo(b); if (rows) rows.sized(b.el); });
        later();
      } : null;
    }
    function now() {
      var write = step();
      if (write) write();
    }
    function later(soon) {
      if (!queued) {
        queued = true;
        if (window.MtgFrame) window.MtgFrame(step); else requestAnimationFrame(now);
      }
      if (soon) setTimeout(now, 0);
    }
    function wake(root) {
      if (root && root.nodeType === 3) root = root.parentElement;
      if (!root || root.nodeType !== 1) return;
      if (dirty.indexOf(root) < 0) dirty.push(root);
      later();
    }
    function all() {
      blocks.forEach(redo);
      if (rows) rows.all();
      later(true);
    }
    function extent(e) { var b = e.getBoundingClientRect(); return e.matches(".thumb") ? b.height : e.matches(".cardgrid .nm") ? b.width * 8192 + b.height : b.width; }
    var sizes = window.ResizeObserver ? new ResizeObserver(function (es) {
      var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
      if (k !== sizeKey) { if (sizeKey) all(); sizeKey = k; }
      es.forEach(function (e) {
        var w = extent(e.target), was = widths.get(e.target);
        widths.set(e.target, w);
        if (e.target === document.body || Math.abs(w - was) <= SLACK) return;
        var b = known.get(e.target);
        if (b && b.el) redo(b);
        if (rows) rows.sized(e.target);
        later(true);
      });
    }) : null;
    var nodes = window.MutationObserver ? new MutationObserver(changed) : null;
    if (sizes) sizes.observe(document.body);
    if (nodes) nodes.observe(document.body, { childList: true, subtree: true, characterData: !!opts.chars });
    document.addEventListener("toggle", function (e) { wake(e.target); }, true);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { if (document.fonts.size) all(); });
    later();
    return { wake: wake };
  };
  window.MtgPlain = function (n) {
    return n ? n.textContent.replace(/\u2011/g, "-").replace(/\u00ad/g, "").replace(/\s+/g, " ").trim() : "";
  };
  document.addEventListener("copy", function (e) {
    var sel = window.getSelection(), held = document.activeElement;
    if (e.defaultPrevented || !e.clipboardData || !sel || !sel.rangeCount || (held && held.matches("input, textarea"))) return;
    var text = sel.toString();
    if (text.indexOf("\u2011") < 0) return;
    var box = document.createElement("div");
    for (var i = 0; i < sel.rangeCount; i++) {
      var range = sel.getRangeAt(i), top = range.commonAncestorContainer, out = [];
      if (top.nodeType === 1) out = Array.prototype.filter.call(top.querySelectorAll("*"), function (x) {
        return x.matches(".sr-only, script, style") || getComputedStyle(x).display === "none";
      });
      out.forEach(function (x) { x.setAttribute("data-uncopied", ""); });
      box.appendChild(range.cloneContents());
      out.forEach(function (x) { x.removeAttribute("data-uncopied"); });
    }
    box.querySelectorAll("[data-uncopied]").forEach(function (x) { x.remove(); });
    box.querySelectorAll("a[href]").forEach(function (a) { a.setAttribute("href", a.href); });
    e.clipboardData.setData("text/plain", text.replace(/\u2011/g, "-").replace(/\u00a0/g, " "));
    e.clipboardData.setData("text/html", box.innerHTML.replace(/\u2011/g, "-"));
    e.preventDefault();
  });
  window.MtgNbName = function (s) { return String(s).replace(/(\S)-(?=\S)/g, "$1\u2011"); };
  var READ = "p, li, dd, dt, td, th, h1, h2, h3, h4, label, summary, figcaption, blockquote, .ui-sub, .hint, .meta, .det, .sub, .ty, .rv-stats .tile > span, .cardview .ph .ty";
  var HARD = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable]";
  var SKIP = HARD + ", .sw-s, .glue, .name, .nm, .title, [data-name], .msel-btn, .ui-dots:not(.balanced), [data-noglue]";
  var UNITS = "cards?|decks?|cop(?:y|ies)|entries|entry|sets?|days?|hours?|minutes?|min|seconds?|sec|h|d|life|damage|weeks?|months?|years?|" +
    "games?|turns?|words?|lines?|members?|packages?|folders?|lists?|alerts?|changes?|rows?|tags?|" +
    "categories|category|printings?|reports?|times?|items?|results?|pages?|files?|px|MB|KB|GB|%";
  FitText({
    read: READ, hard: HARD, span: true, boxes: ".brk, .brk-long", holders: "[data-card], .tagrow .t",
    units: new RegExp("(?<![\\p{L}\\p{N}])\\d[\\d,.]*\\s(?:" + UNITS + ")(?![\\p{L}])|(?<![\\p{L}])(?:[Tt]urn|[Bb]racket)\\s\\d+|(?<!\\S)\\d+\\sfrom\\syou(?![\\p{L}])|(?<!\\S)\\S+\\s\\(\\S{1,6}\\)", "gu"),
    unitOk: function (p, css) { return !!p.closest(READ) && !p.closest(SKIP) && !/(flex|grid)$/.test(css(p).display); },
    counts: ":is(h1, h2) > :is(.cn, .ui-sub)",
    lone: "p, li, dd, dt, figcaption, blockquote, .ui-sub, .hint, h1, h2, h3, h4, label, summary, td, th, legend, summary .nm, .yrow .lbl, .yrow .lbl > span, .yrow .lbl > small, .yrow .val, " +
      ".ui-dots:not(.balanced) > span, .wdg .ui-dots > span, .ui-actions > :is(button, .btn), .wdg .lab > .t, .wdg .tx, .mode-pick > span, .cardgrid .add, .wdg .go .btn, .cardgrid .ty, .cardview .ph .ty, .toast > .msg, .notice, .notice > span, .msel-list button, .menu :is(a, button)",
    loneSkip: "pre, code, textarea, .sr-only, .ui-chips, .hubseg, .ui-seg, .copyline, .copyrow, [contenteditable]",
    loneAlways: "ol.setup > li",
    titles: "h1, h2, h3, h4, summary, label, legend, .yrow .lbl, .wdg .tx, .msel-list button, .menu :is(a, button)",
    stops: stops, rows: rows
  });

  function stops(root, out, css, wake) {
    Array.prototype.forEach.call(root.querySelectorAll("a, .ui-cap, button.tlink"), function (a) {
      var n = a.nextSibling, m = n && n.nodeType === 3 && /^[.,;:!?)\]»”’]+/.exec(n.nodeValue);
      if (!m || a.closest(SKIP) || !a.parentElement.closest(READ) || !/^inline-/.test(css(a).display) ||
          a.querySelector(":scope > .glue.stop")) return;
      out.push(function () {
        var now = a.nextSibling, s = document.createElement("span");
        if (!now || now.nodeType !== 3 || now.nodeValue.indexOf(m[0]) !== 0 || a.querySelector(":scope > .glue.stop")) return;
        s.className = "glue stop";
        s.textContent = m[0];
        var look = getComputedStyle(a);
        if (look.display === "inline-block" && look.textDecorationLine !== "none") {
          var under = document.createElement("span");
          under.className = "under";
          while (a.firstChild) under.appendChild(a.firstChild);
          a.appendChild(under);
          a.classList.add("ends");
        }
        a.appendChild(s);
        now.nodeValue = now.nodeValue.slice(m[0].length);
        wake(a.parentElement);
      });
    });
  }

  function rows(fit) {
    var LISTS = { ".nm": "ul.collgrid", ".bn-open": ".bn-rows", ".tr.row": "ul.colllist" };
    var NAMES = [["ul.collgrid .nm > .name", ".nm"], ["button.bn-open > .nm", ".bn-open"],
      [".deckview .c .ph .t > .nm", ".t"], [".stackhead h2 > .title", "h2"],
      [".ctxmenu .headrow .head > .nm", ".headrow"], [".mm-item .mm-sum > .mm-t > .nm", ".mm-item"],
      ["ul.decklist.grid .deck .info .name", ".deck"], ["ul.decklist.grid .deck .info .sub", ".deck"], ["ul.decklist.grid .deck .info .fmt", ".deck"], ["ul.colllist .tr.row .cardc .name", ".tr.row"],
      ["ul.colllist .tr.row .cardc .tagrow .t", ".tr.row"],
      ["section.profile .who > .uname", "section.profile"],
      [".ui-row > .lab > label", ".ui-row", function (r) { return !!r.querySelector(":scope > .ctl .switch"); }],
      [".cardgrid:not(.collgrid) .nm > span:first-child", ".cardgrid .nm"],
      ["ul.rows .row > .n > .name", "ul.rows .row > .n"], [".row.brew .bd > .n > .name", ".n"], [".set-row.sw > .set-text > .sl > .set-label", ".set-row"],
      [".lp-tag .lp-tagc > .t", ".tr"]];
    var KEBAB = { ".deck": [":scope > .kebab"], "h2": [":scope > .kebab"], ".mm-item": [":scope > .kebab", ".mm-when"],
      ".cardgrid:not(.collgrid) .nm": [":scope > .kebab"] };
    function stackRoom(row) {
      var ph = row.parentElement, c = fit.css(row);
      if (!row.matches(".deckview.stacks .c > .ph > .t")) return 0;
      return ph.getBoundingClientRect().width - 0.06 * fit.inner(ph.parentElement) - fit.css(ph).padR - c.padL - c.padR;
    }
    var all = [], of = new WeakMap(), names = new WeakMap(), due = [];

    function add(e, r) {
      if (!of.has(e)) of.set(e, []);
      if (of.get(e).indexOf(r) < 0) of.get(e).push(r);
      fit.watch(e);
    }
    function redo(r) { if (!r.due) { r.due = true; due.push(r); } }
    function find(root) {
      (of.get(root.parentElement) || []).forEach(redo);
      (of.get(root.closest("section.profile")) || []).forEach(redo);
      NAMES.forEach(function (p) {
        var ns = Array.prototype.slice.call(root.querySelectorAll(p[0]));
        if (root.matches(p[0])) ns.push(root);
        ns.forEach(function (n) {
          var row = n.closest(p[1]);
          if (names.has(n)) { redo(names.get(n)); return; }
          if (!row || (p[2] && !p[2](row))) return;
          var r = (of.get(row) || []).filter(function (x) { return x.row === row; })[0];
          if (!r) {
            r = { row: row, names: [], list: LISTS[p[1]] ? row.closest(LISTS[p[1]]) : null, on: false, why: "", bad: "", trail: null };
            all.push(r);
          }
          r.names.push(n);
          names.set(n, r);
          add(row, r);
          add(n, r);
          add(n.parentElement, r);
          if (row.parentElement) add(row.parentElement, r);
          Array.prototype.forEach.call(row.matches(".deck") ? row.querySelectorAll(".thumb") : row.matches("section.profile") ? row.querySelectorAll(".social, .social > *") : [], function (e) { add(e, r); });
          redo(r);
        });
      });
    }
    function broken(el, room, re) {
      var t = el.firstChild, most = 0;
      if (!t || t.nodeType !== 3) return 0;
      for (var m; !most && (m = re.exec(t.nodeValue));) {
        var g = document.createRange();
        g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
        var rs = Array.prototype.filter.call(g.getClientRects(), function (q) { return q.width > 0; });
        var w = rs.reduce(function (n, q) { return n + q.width; }, 0);
        if (rs.length < 2 || Math.abs(rs[0].top - rs[rs.length - 1].top) <= 2) continue;
        if (fit.fits(w, room) || (room > 0 && rs.length > Math.ceil(w / room + 0.35))) most = w;
      }
      return most;
    }
    function cuts(r) {
      return r.names.reduce(function (n, e) {
        var t = e.firstChild;
        if (!t || t.nodeType !== 3) return n;
        for (var re = /\S+/g, m; (m = re.exec(t.nodeValue));) {
          var g = document.createRange(), tops = {};
          g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
          Array.prototype.forEach.call(g.getClientRects(), function (q) { if (q.width > 0) tops[Math.round(q.top)] = 1; });
          n += Math.max(0, Object.keys(tops).length - 1);
        }
        return n;
      }, 0);
    }
    function torn(r, n, room) {
      if (broken(n, room, /[^\s-]+/g)) return true;
      if (!broken(n, room, /\S+/g)) return false;
      if (!r.waited) r.held = true;
      return r.waited;
    }
    function boxOf(r) {
      var e = r.row;
      while (fit.css(e).display === "contents" && e.parentElement) e = e.parentElement;
      return e;
    }
    function lines(n) {
      var lh = parseFloat(fit.css(n).s.lineHeight) || 0;
      if (!lh) return 0;
      var high = n.getBoundingClientRect().height, g = document.createRange();
      if (high > 1.5 * lh) { g.selectNodeContents(n); high = Math.min(high, g.getBoundingClientRect().height || high); }
      return Math.round(high / lh);
    }
    function overflows(row, box) {
      var q = box.getBoundingClientRect(), s = fit.css(box).s;
      var lo = q.left + parseFloat(s.borderLeftWidth), hi = q.right - parseFloat(s.borderRightWidth);
      return Array.prototype.some.call(row.children, function (c) {
        if (!c.getClientRects().length) return false;
        var k = c.getBoundingClientRect(), cs = fit.css(c).s;
        return k.right + Math.min(0, parseFloat(cs.marginRight) || 0) > hi + 1 || k.left - Math.min(0, parseFloat(cs.marginLeft) || 0) < lo - 1;
      });
    }
    function why(r, n, room) {
      if (!n.getClientRects().length) return "";
      if (torn(r, n, room)) return "word";
      if (overflows(r.row, boxOf(r))) return "over";
      if (fit.css(n).s.overflowX === "visible" && n.clientWidth > 0 && n.scrollWidth > n.clientWidth + 1 && fit.fits(n.scrollWidth, room))
        return "over";
      var k = lines(n), q = n.getBoundingClientRect();
      if (k > 1 && q.width < room - 1 && (r.row.matches(".cardgrid .nm") || n.matches("ul.decklist.grid .deck .name")) && wraps(n, room).n === 1) return "lines";
      if (k > 2 && n.matches("ul.decklist.grid .deck .name") && k - wraps(n, room).n > 1) return "lines";
      if (r.row.matches(".set-row, .ui-row")) return "";
      if (!q.width || k < 3 || q.width > room - 1 || n.textContent.trim().split(/\s+/).length / k > 2) return "";
      return Math.ceil(k * q.width / room - 0.05) < k ? "over" : "lines";
    }
    function stacked(row) {
      var pic = row.matches("ul.decklist.grid .deck") && row.querySelector(".info > .avatar"), text = pic && row.querySelector(".info > .text");
      return !!text && !!pic.getClientRects().length && text.getBoundingClientRect().top >= pic.getBoundingClientRect().bottom - 1;
    }
    function textOf(r) {
      return r.names.map(function (n) { return n.textContent.replace(/\u2011/g, "-").replace(/\u00a0/g, " "); }).join("|");
    }
    function besideOf(r) {
      if (!r.row.matches("section.profile")) return "";
      return Array.prototype.filter.call(r.row.querySelectorAll("a, button"), function (e) { return e.getClientRects().length; })
        .map(function (e) { return e.textContent.trim(); }).join("|");
    }
    function keyOf(r) {
      return textOf(r) + "|" + fit.css(r.names[0]).s.fontSize;
    }
    function judge(r) {
      var box = boxOf(r), ph = box.closest(".ph"), width = (ph && ph.parentElement || box).clientWidth, size = parseFloat(fit.css(r.names[0]).s.fontSize), key = keyOf(r), room = Math.max(fit.inner(box), stackRoom(r.row));
      r.waited = !!r.held; r.held = false;
      if (r.on) {
        if (!r.why) return;
        if (r.width === null) r.width = width;
        var worse = r.why === "word" ? cuts(r) >= r.cuts
          : r.why === "lines" && lines(r.names[r.at]) >= r.lines;
        var same = r.win === window.innerWidth && Math.abs(size - r.size) <= 0.01 && Math.abs(width - r.width) <= 1 && r.text === textOf(r);
        if (worse && moved(r)) return;
        if (worse) {
          if (same) { r.spent = r.bad === r.key ? r.spent.concat(r.at) : [r.at]; r.bad = r.key; }
          r.why = "";
        }
        else if (width > r.width + 16 || width < r.width - 1 || Math.abs(size - r.size) > 0.01 || r.text !== textOf(r) || r.beside !== besideOf(r)) r.why = "";
        return;
      }
      r.why = "";
      var spent = r.bad === key + "|" + width ? r.spent : [];
      for (var i = 0; i < r.names.length && !r.why; i++) {
        if (spent.indexOf(i) >= 0) continue;
        r.why = why(r, r.names[i], room); r.at = i;
      }
      if (!r.why && stacked(r.row)) { r.why = "stack"; r.at = 0; }
      if (!r.why) return;
      r.key = key + "|" + width; r.width = null; r.win = window.innerWidth; r.size = size; r.lines = lines(r.names[r.at]);
      r.text = textOf(r); r.beside = besideOf(r); r.cuts = cuts(r);
    }
    function moved(r) {
      var was = r.trail, now = was && !was.own && trailOf(r);
      return !!now && (now.line !== was.line || now.below !== was.below || now.last !== was.last);
    }
    function trailOf(r) {
      var spec = null, row = r.row;
      Object.keys(KEBAB).forEach(function (k) {
        if (!spec && row.matches(k) && (!KEBAB[k][2] || KEBAB[k][2](row))) spec = KEBAB[k];
      });
      var k = spec && row.querySelector(spec[0]);
      if (!k) return null;
      if (row.matches("h2")) {
        if (besideFits(r.names[0], k)) return trail(k, r.names[0], false, false);
        var end = trail(k, r.names[0], false, false);
        if (end && endFits(r.names[0], k)) { end.last = true; return end; }
      }
      if (spec[1]) return trail(k, row.querySelector(spec[1]), true, false);
      var least = null;
      for (var e = r.names[0].nextElementSibling; e; e = e.nextElementSibling) {
        if (e === k || e.contains(k) || !e.getClientRects().length || !(e.textContent.trim() || e.matches(".mana"))) continue;
        if (besideFits(e, k)) return trail(k, e, false, false);
        least = e;
      }
      var next = row.nextElementSibling;
      if (least && !(row.matches(".cardgrid .nm") && next && next.getClientRects().length && next.textContent.trim() && besideFits(next, k)))
        return trail(k, least, false, true);
      least = next;
      return trail(k, least, false, !!least && !!least.getClientRects().length && !besideFits(least, k));
    }
    function trail(k, line, own, below) {
      return line && line.getClientRects().length ? { k: k, line: line, own: own, below: below, top: "", right: "" } : null;
    }
    function wraps(e, room) {
      var runs = [], was = null, last = "", g = document.createRange(), t;
      function put(w, gap, tied) {
        if (tied && runs.length) runs[runs.length - 1].w += gap + w; else runs.push({ w: w, gap: gap });
      }
      if (e.matches(".mana")) {
        Array.prototype.forEach.call(e.children, function (c) { put(c.getBoundingClientRect().width, 2, false); });
      } else {
        var walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), space = false;
        while ((t = walk.nextNode())) {
          for (var re = /\S+|\s+/g, m; (m = re.exec(t.nodeValue));) {
            if (/^\s/.test(m[0])) { space = space || m[0]; continue; }
            g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
            var w = Array.prototype.reduce.call(g.getClientRects(), function (n, q) { return n + q.width; }, 0);
            if (!w) continue;
            var glue = t.parentElement.closest(".glue"), size = parseFloat(fit.css(t.parentElement).s.fontSize);
            put(w, space ? size * 0.25 : 0, !space || /\u00a0/.test(space) || m[0] === "\u00b7" || /^\d[\d,.]*$/.test(last) || (glue && glue === was));
            was = glue; last = m[0]; space = false;
          }
        }
      }
      var n = 1, at = 0, ok = true;
      runs.forEach(function (r, i) {
        ok = ok && fit.fits(r.w, room);
        if (i && !fit.fits(at + r.gap + r.w, room)) { n++; at = r.w; } else at += (i ? r.gap : 0) + r.w;
      });
      return { n: n, ok: ok };
    }
    function besideFits(e, k) {
      var full = fit.inner(e.parentElement), now = wraps(e, full - k.getBoundingClientRect().width - 8);
      return now.ok && now.n <= wraps(e, full).n;
    }
    function endFits(e, k) {
      var g = document.createRange(), room = fit.inner(e.parentElement) - k.getBoundingClientRect().width - 8;
      g.selectNodeContents(e);
      var rs = Array.prototype.filter.call(g.getClientRects(), function (q) { return q.width > 1; }), low = rs[rs.length - 1];
      if (!low || lines(e) < 2) return false;
      return fit.fits(rs.reduce(function (w, q) { return Math.abs(q.top - low.top) < 3 ? Math.max(w, q.right - e.getBoundingClientRect().left) : w; }, 0), room);
    }
    function sideOf(t) { return t.last ? "ww-last" : t.below ? "ww-below" : "ww-room"; }
    function clearOf(name, left, top, most) {
      var g = document.createRange();
      g.selectNodeContents(name);
      var low = Array.prototype.reduce.call(g.getClientRects(), function (n, q) { return q.width > 1 && q.right > left ? Math.max(n, q.bottom) : n; }, top);
      return Math.min(low, top + most);
    }
    function placeTrail(r, out) {
      var t = r.trail, box = (t.k.offsetParent || document.body).getBoundingClientRect(), q = t.line.getBoundingClientRect();
      var lh = parseFloat(fit.css(t.line).s.lineHeight) || q.height;
      var end = t.own || t.below || r.row.matches(".cardgrid .nm") ? r.row.getBoundingClientRect().right - parseFloat(fit.css(r.row).s.paddingRight) : q.right;
      if (r.row.matches("ul.decklist.grid .deck") && !t.own && !t.below) end = Math.max(end, r.row.getBoundingClientRect().right - 6);
      var high = t.k.getBoundingClientRect().height;
      var top = (t.below ? q.bottom - box.top - high : t.last ? q.bottom - box.top - lh / 2 - high / 2 : q.top - parseFloat(t.down || 0) - box.top + Math.min(q.height, lh) / 2 - high / 2).toFixed(1) + "px";
      var down = "0px";
      if (r.row.matches(".deck")) top = Math.max(Math.min(parseFloat(top), box.height - high), parseFloat(top) - lh / 2 + 1).toFixed(1) + "px";
      else if (r.row.matches(".cardgrid .nm") && !t.below && !t.last) {
        var clear = clearOf(r.names[0], end - t.k.getBoundingClientRect().width, parseFloat(top) + box.top, lh / 2 - 1) - box.top;
        if (t.line.matches(".mana")) down = Math.max(0, clear - parseFloat(top)).toFixed(1) + "px";
        top = clear.toFixed(1) + "px";
      }
      var right = Math.max(0, box.right - end).toFixed(1) + "px";
      if (top === t.top && right === t.right && down === (t.down || "0px")) return;
      t.top = top; t.right = right; t.down = down;
      out.push(function () { t.line.style.setProperty("--ww-d", down); t.k.style.setProperty("--ww-t", top); t.k.style.setProperty("--ww-r", right); });
    }
    function turn(r, on, out) {
      var t = on ? trailOf(r) : r.trail;
      r.on = on;
      r.trail = on ? t : null;
      out.push(function () {
        r.row.classList.toggle("wide-word", on);
        if (!t) return;
        if (!t.own) t.line.classList.toggle(sideOf(t), on);
        t.k.classList.toggle("ww-trail", on);
        if (!on) { t.line.style.removeProperty("--ww-d"); t.k.style.removeProperty("--ww-t"); t.k.style.removeProperty("--ww-r"); }
      });
    }
    function move(r, now, out) {
      var was = r.trail;
      r.trail = now;
      out.push(function () {
        was.line.classList.remove("ww-room", "ww-below", "ww-last"); was.line.style.removeProperty("--ww-d");
        now.line.classList.add(sideOf(now));
      });
    }
    function read(out) {
      if (!due.length) return;
      var them = due.filter(function (r) { return r.row.isConnected; }), lists = new Map(), turned = false;
      all = all.filter(function (r) { return r.row.isConnected; });
      due = [];
      them.forEach(function (r) { r.due = false; r.names = r.names.filter(function (n) { return n.isConnected; }); });
      them = them.filter(function (r) { return r.names.length && boxOf(r).getClientRects().length; });
      them.forEach(judge);
      them.forEach(function (r) { if (r.held) { redo(r); out.push(function () {}); } });
      them.forEach(function (r) { if (r.list) lists.set(r.list, false); });
      all.forEach(function (r) { if (r.why && lists.has(r.list)) lists.set(r.list, true); });
      all.forEach(function (r) {
        var on = r.list ? (lists.has(r.list) ? lists.get(r.list) : r.on) : !!r.why;
        if (on !== r.on) { turn(r, on, out); turned = true; redo(r); }
        else if (them.indexOf(r) < 0) return;
        else if (r.trail) {
          if (moved(r)) { move(r, trailOf(r), out); redo(r); }
          else placeTrail(r, out);
        }
        else if (on && trailOf(r)) { turn(r, on, out); redo(r); }
      });
      if (turned) out.push(function () { document.dispatchEvent(new Event("mtg:wide-word")); });
    }
    return {
      find: find, read: read,
      sized: function (e) { (of.get(e) || []).forEach(redo); },
      all: function () { all.forEach(redo); }
    };
  }
})();

(function () {
  "use strict";
  var ro = window.ResizeObserver ? new ResizeObserver(function (es) {
    var them = [];
    es.forEach(function (e) { var d = e.target.closest(".deck"); if (d && them.indexOf(d) < 0) them.push(d); });
    owners(them);
    lay(them.filter(function (d) { return d.matches("ul.decklist.list .deck"); }));
  }) : null;
  var seen = new WeakSet();
  function owners(them) {
    them.map(function (d) {
      var box = d.querySelector(".info .sub > :is(.brk, .brk-long)");
      if (!box || !box.getClientRects().length) return null;
      var g = document.createRange(), walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), t, w = 0;
      while ((t = walk.nextNode())) {
        g.selectNodeContents(t);
        if (!t.parentElement.closest(".hang")) Array.prototype.forEach.call(g.getClientRects(), function (q) { w += q.width; });
      }
      return [box, w > box.parentElement.getBoundingClientRect().width + 0.5];
    }).forEach(function (x) { if (x && x[0].classList.contains("brk") === x[1]) x[0].className = x[1] ? "brk-long" : "brk"; });
  }
  function lay(them) {
    them.map(function (d) {
      var info = d.querySelector(".info"), tags = d.querySelector(".tags"), pic = d.querySelector(".thumb");
      if (!info || !tags || !tags.getClientRects().length) return [d, 0];
      var i = info.getBoundingClientRect(), p = pic ? pic.getBoundingClientRect() : i, t = tags.getBoundingClientRect(), top = d.getBoundingClientRect().top;
      if (t.top < i.bottom - 1) return [d, 0];
      return [d, i.top >= p.bottom - 1 ? (i.top + i.bottom) / 2 - top : (Math.min(p.top, i.top) + Math.max(p.bottom, i.bottom)) / 2 - top];
    }).forEach(function (x) {
      x[0].classList.toggle("tags-below", x[1] > 0);
      if (x[1] > 0) x[0].style.setProperty("--dots", x[1].toFixed(1) + "px"); else x[0].style.removeProperty("--dots");
    });
  }
  function run() {
    var fresh = Array.prototype.filter.call(document.querySelectorAll("ul.decklist .deck"), function (d) { return !seen.has(d); });
    fresh.forEach(function (d) {
      seen.add(d);
      if (ro) Array.prototype.forEach.call(d.querySelectorAll(".info, .tags, .info .sub"), function (e) { ro.observe(e); });
    });
    owners(fresh);
    lay(fresh.filter(function (d) { return d.matches("ul.decklist.list .deck"); }));
  }
  run();
  if (window.MutationObserver) new MutationObserver(run).observe(document.body, { childList: true, subtree: true });
})();

(function () {
  "use strict";
  var seen = new WeakSet(), ro = window.ResizeObserver ? new ResizeObserver(function (es) { fit(es.map(function (e) { return e.target; })); }) : null;
  function fit(boxes) {
    var all = [];
    boxes.forEach(function (box) {
      var cs = getComputedStyle(box), room = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      Array.prototype.forEach.call(room > 0 ? box.querySelectorAll(".brk, .brk-long") : [], function (name) {
        var g = document.createRange(), w = 0;
        g.selectNodeContents(name);
        Array.prototype.forEach.call(g.getClientRects(), function (r) { w += r.width; });
        all.push([name, w > room + 0.5]);
      });
    });
    all.forEach(function (x) { if (x[0].classList.contains("brk") === x[1]) x[0].className = x[1] ? "brk-long" : "brk"; });
  }
  function run() {
    var fresh = Array.prototype.filter.call(document.querySelectorAll(".copytext"), function (e) { return !seen.has(e); });
    fresh.forEach(function (e) { seen.add(e); if (ro) ro.observe(e); });
    fit(fresh);
  }
  run();
  document.addEventListener("toggle", function () { fit(Array.prototype.slice.call(document.querySelectorAll(".copytext"))); }, true);
  if (window.MutationObserver) new MutationObserver(run).observe(document.body, { childList: true, subtree: true });
})();

(function () {
  "use strict";
  var SEL = "a.btn, a.btn-plain, a.btn-primary, button.btn, button.primary, button.btn-plain";
  var SKIP = ".ui-table, .tile, .c, .menu, .ctxmenu, .tabbar, header.topbar, .msel, nav, .ui-seg, .ui-chips, .hubseg, .segc, .even-rows, .mtgbox .acts, .wdg .go, [data-even-rows]";
  function lines(b) {
    var w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT), t, rs = [], n = 0, bottom = -Infinity;
    while ((t = w.nextNode())) {
      if (!t.nodeValue.trim() || !t.parentElement || t.parentElement.closest(".sr-only, [aria-hidden=true], svg")) continue;
      var rg = document.createRange(); rg.selectNodeContents(t);
      Array.prototype.forEach.call(rg.getClientRects(), function (r) { if (r.width > 1 && r.height > 1) rs.push(r); });
    }
    rs.sort(function (a, c) { return a.top - c.top; }).forEach(function (r) {
      if (r.top >= bottom - 1) { n++; bottom = r.bottom; } else bottom = Math.max(bottom, r.bottom);
    });
    return n;
  }
  var q = false, seen = typeof WeakSet === "function" ? new WeakSet() : null, ro = null;
  function pairs() {
    Array.prototype.forEach.call(document.querySelectorAll(".wdg .go"), function (row) {
      var them = Array.prototype.filter.call(row.querySelectorAll("a, button"), function (b) { return b.getClientRects().length; });
      if (them.length < 2) { row.classList.remove("go-stack"); return; }
      if (ro && seen && !seen.has(row)) { seen.add(row); ro.observe(row.parentElement); }
      var widest = them.reduce(function (most, b) {
        var was = b.getAttribute("style");
        b.style.cssText = (was || "") + ";flex:none!important;width:max-content!important;max-width:none!important;min-width:0!important;white-space:nowrap!important";
        var w = b.getBoundingClientRect().width;
        if (was === null) b.removeAttribute("style"); else b.setAttribute("style", was);
        return Math.max(most, w);
      }, 0);
      var gap = parseFloat(getComputedStyle(row).columnGap) || 0, box = getComputedStyle(row.parentElement);
      var room = row.parentElement.clientWidth - parseFloat(box.paddingLeft) - parseFloat(box.paddingRight);
      row.classList.toggle("go-stack", widest * them.length + gap * (them.length - 1) > room + 0.5);
    });
  }
  function fit() {
    q = false;
    pairs();
    var bs = Array.prototype.filter.call(document.querySelectorAll(SEL), function (b) {
      return /\S\s+\S/.test(b.textContent.trim()) && !b.closest(SKIP) && b.getClientRects().length;
    });
    bs.forEach(function (b) { if (b.classList.contains("btn-row")) b.classList.remove("btn-row"); });
    Array.prototype.forEach.call(document.querySelectorAll(".has-btn-row"), function (p) {
      if (!p.querySelector(":scope > .btn-row")) p.classList.remove("has-btn-row");
    });
    var own = bs.filter(function (b) {
      if (lines(b) < 2) return false;
      var p = b.parentElement, cs = getComputedStyle(p);
      if (/flex$/.test(cs.display) && /^column/.test(cs.flexDirection)) return false;
      var room = p.getBoundingClientRect().width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      return b.getBoundingClientRect().width < room - 1;
    });
    bs.forEach(function (b) {
      if (ro && seen && !seen.has(b.parentElement)) { seen.add(b.parentElement); ro.observe(b.parentElement); }
    });
    return own.length ? function () {
      own.forEach(function (b) { b.classList.add("btn-row"); b.parentElement.classList.add("has-btn-row"); });
    } : null;
  }
  function later() { if (!q) { q = true; window.MtgFrame(fit); } }
  if (window.ResizeObserver) ro = new ResizeObserver(later);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  window.addEventListener("resize", later);
  if (window.MutationObserver) new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
})();

(function () {
  "use strict";
  var SEL = ".ui-lbl, summary.fold-btn", q = false, ro = null, seen = new WeakSet(), known = new WeakMap();
  function words(b) {
    var walk = document.createTreeWalker(b, NodeFilter.SHOW_TEXT), t, box = null, tops = 0, low = -Infinity, rs = [];
    while ((t = walk.nextNode())) {
      if (!t.nodeValue.trim() || t.parentElement.closest(".sr-only")) continue;
      var g = document.createRange();
      g.selectNodeContents(t);
      Array.prototype.push.apply(rs, Array.prototype.filter.call(g.getClientRects(), function (r) { return r.width > 1; }));
    }
    rs.sort(function (a, c) { return a.top - c.top; }).forEach(function (r) {
      if (r.top >= low - 1) tops++;
      low = Math.max(low, r.bottom);
      box = box ? [Math.min(box[0], r.left), Math.max(box[1], r.right)] : [r.left, r.right];
    });
    return tops > 1 ? box : null;
  }
  function fit() {
    q = false;
    var all = Array.prototype.filter.call(document.querySelectorAll(SEL), function (b) {
      if (!/\S\s+\S/.test(b.textContent.trim()) || !b.getClientRects().length) return false;
      var wide = b.parentElement.getBoundingClientRect().width, key = window.innerWidth + "|" + getComputedStyle(b).fontSize + "|" + b.textContent.replace(/\u00a0/g, " "), was = known.get(b), turns = was && was.key === key ? was.turns : 0;
      function same(w) { return w !== null && Math.abs(w - wide) < 1; }
      if (turns && (was.words === b.textContent || turns > 2) && (same(was.free) || same(was.held))) return false;
      if (turns && b.style.width && was.held === null) { was.held = wide; return false; }
      known.set(b, { key: key, words: b.textContent, turns: turns + 1, free: null, held: null });
      return true;
    });
    all.forEach(function (b) {
      if (b.style.width) b.style.width = "";
      if (ro && !seen.has(b.parentElement)) { seen.add(b.parentElement); ro.observe(b.parentElement); }
    });
    all.forEach(function (b) { known.get(b).free = b.parentElement.getBoundingClientRect().width; });
    var tight = all.map(function (b) {
      var w = words(b), r = b.getBoundingClientRect(), cs = getComputedStyle(b), zoom = b.offsetWidth ? r.width / b.offsetWidth : 1;
      if (!w) return 0;
      var end = r.right - (parseFloat(cs.paddingRight) + parseFloat(cs.borderRightWidth)) * zoom;
      if (b.matches("summary")) { var arrow = getComputedStyle(b, "::after"); end -= (parseFloat(arrow.width) + parseFloat(arrow.borderRightWidth) + parseFloat(arrow.borderLeftWidth) + (parseFloat(cs.columnGap) || 0)) * zoom; }
      return end - w[1] > Math.max(2, r.width * 0.1) ? Math.ceil((r.width - end + w[1]) / zoom + 1) : 0;
    });
    return function () { all.forEach(function (b, i) { if (tight[i]) b.style.width = tight[i] + "px"; }); };
  }
  function later() { if (!q) { q = true; window.MtgFrame(fit); } }
  if (window.ResizeObserver) ro = new ResizeObserver(later);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  window.addEventListener("resize", later);
  document.addEventListener("toggle", later, true);
  if (window.MutationObserver) new MutationObserver(later).observe(document.body, { childList: true, characterData: true, subtree: true });
})();

(function () {
  "use strict";
  var sized = !!(window.CSS && CSS.supports && CSS.supports("field-sizing", "content"));
  function fit(t) {
    if (sized) return;
    t.style.height = "auto";
    t.style.height = t.scrollHeight + "px";
  }
  var ro = !sized && window.ResizeObserver ? new ResizeObserver(function (es) { es.forEach(function (e) { fit(e.target); }); }) : null;
  function take(t) {
    if (t.hasAttribute("data-oneline")) return;
    t.setAttribute("data-oneline", "");
    fit(t);
    if (ro) ro.observe(t);
  }
  document.addEventListener("keydown", function (ev) {
    var t = ev.target;
    if (ev.key !== "Enter" || ev.isComposing || ev.keyCode === 229 || !t.matches || !t.matches("textarea.oneline")) return;
    ev.preventDefault();
    var f = t.form, save = f && Array.prototype.filter.call(f.elements, function (b) { return b.type === "submit"; })[0];
    t.blur();
    t.focus();
    if (save && save.disabled) return;
    if (f && f.requestSubmit) { if (save) f.requestSubmit(save); else f.requestSubmit(); } else if (f) f.submit();
  });
  document.addEventListener("beforeinput", function (ev) {
    var t = ev.target;
    if (!ev.cancelable || !t.matches || !t.matches("textarea.oneline") || !/^insertFrom/.test(ev.inputType)) return;
    var text = ev.data || (ev.dataTransfer && ev.dataTransfer.getData("text/plain")) || "";
    if (!/[\r\n]/.test(text)) return;
    ev.preventDefault();
    document.execCommand("insertText", false, text.replace(/[\r\n]+/g, " "));
  });
  document.addEventListener("input", function (ev) {
    var t = ev.target;
    if (!t.matches || !t.matches("textarea.oneline")) return;
    if (/[\r\n]/.test(t.value)) {
      var at = t.selectionStart;
      t.value = t.value.replace(/[\r\n]+/g, " ");
      t.setSelectionRange(at, at);
    }
    fit(t);
  });
  Array.prototype.forEach.call(document.querySelectorAll("textarea.oneline"), take);
  if (window.MutationObserver) new MutationObserver(function () {
    Array.prototype.forEach.call(document.querySelectorAll("textarea.oneline:not([data-oneline])"), take);
  }).observe(document.body, { childList: true, subtree: true });
})();

(function () {
  "use strict";
  var SEL = ".mtgbox-scrim > .mtgbox.flow, .cardview > .box";
  var queued = false;
  function lay() {
    queued = false;
    Array.prototype.forEach.call(document.querySelectorAll(".mtgbox-scrim, .cardview"), function (p) {
      var b = null;
      Array.prototype.forEach.call(p.children, function (c) { if (!b && c.matches(SEL)) b = c; });
      var on = !!(b && b.getClientRects().length &&
        (b.classList.contains("more-start") || b.classList.contains("more-end")));
      p.classList.toggle("under", on);
      if (!on) return;
      var cs = getComputedStyle(b), st = p.style;
      st.setProperty("--ux", b.offsetLeft + "px");
      st.setProperty("--uy", b.offsetTop + "px");
      st.setProperty("--uw", b.offsetWidth + "px");
      st.setProperty("--uh", b.offsetHeight + "px");
      st.setProperty("--ur", cs.borderRadius);
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(lay); } }
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (t.nodeType === 1 && (t.matches(".mtgbox, .mtgbox-scrim, .cardview, .cardview > .box") ||
          ms[i].type === "childList" && t === document.body)) { lay(); return; }
    }
  }).observe(document.body, { attributes: true, attributeFilter: ["class", "open", "hidden"], childList: true, subtree: true });
  window.addEventListener("resize", later);
  later();
})();


(function () {
  "use strict";
  function btn(f) { return document.querySelector(".ui-fold-more[aria-controls='" + f.id + "']"); }
  function fit(f) {
    var b = btn(f);
    if (!b || b.getAttribute("aria-expanded") === "true") return;
    f.style.maxHeight = "";
    f.classList.add("folded");
    var more = f.scrollHeight > f.clientHeight + 1;
    f.classList.toggle("folded", more);
    b.hidden = !more;
    if (more) oneMore(f);
  }
  function oneMore(f) {
    var top = f.getBoundingClientRect().top, cut = f.clientHeight, last = 0, next = null, text;
    var walk = document.createTreeWalker(f, NodeFilter.SHOW_TEXT), range = document.createRange();
    while ((text = walk.nextNode())) {
      if (!text.data.trim()) continue;
      range.selectNodeContents(text);
      Array.prototype.forEach.call(range.getClientRects(), function (line) {
        if (line.bottom - top <= cut + 1) last = Math.max(last, line.bottom - top);
        else if (!next || line.top < next.top) next = line;
      });
    }
    if (next && cut - last > next.height / 2) f.style.maxHeight = (next.bottom - top).toFixed(1) + "px";
    if (!next || f.scrollHeight > f.clientHeight + next.height / 2) return;
    f.style.maxHeight = "";
    f.classList.remove("folded");
    btn(f).hidden = true;
  }
  function all() { Array.prototype.forEach.call(document.querySelectorAll(".ui-fold[data-fold][id]"), fit); }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".ui-fold-more");
    if (!b) return;
    var f = document.getElementById(b.getAttribute("aria-controls"));
    if (!f) return;
    var open = b.getAttribute("aria-expanded") !== "true";
    b.setAttribute("aria-expanded", open ? "true" : "false");
    b.textContent = open ? "Show less" : "Show more";
    f.classList.toggle("folded", !open);
    f.style.maxHeight = "";
    if (!open) fit(f);
  });
  var q = false;
  function later() { if (q) return; q = true; requestAnimationFrame(function () { q = false; all(); }); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  window.addEventListener("resize", later);
  if (window.ResizeObserver) new ResizeObserver(later).observe(document.documentElement);
})();

(function () {
  "use strict";
  var SEL = ".home .recent, .deckview.scroll .cards, .chart-scroll";
  function edges(n) {
    var over = n.scrollWidth > n.clientWidth + 0.5 && /(auto|scroll)/.test(getComputedStyle(n).overflowX);
    n.classList.toggle("strip-fade", over);
    if (n.classList.contains("chart-scroll")) {
      if (over) n.tabIndex = 0; else n.removeAttribute("tabindex");
    }
    n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
    n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
  }
  var seen = [];
  function vedges(t) {
    var p = t.parentElement;
    if (!p) return;
    var more = t.scrollHeight > t.clientHeight + 1 && t.scrollTop + t.clientHeight < t.scrollHeight - 1;
    p.classList.toggle("more-end", more);
    var side = t.scrollWidth > t.clientWidth + 1 && t.scrollLeft + t.clientWidth < t.scrollWidth - 1;
    p.classList.toggle("more-right", side);
    if (more || side) p.style.setProperty("--ta-bg", getComputedStyle(t).backgroundColor);
  }
  function dedges(d) {
    var more = d.scrollHeight > d.clientHeight + 1 && d.scrollTop + d.clientHeight < d.scrollHeight - 1;
    d.classList.toggle("more-end", more);
    var bar = d.querySelector(".apply form.guarded:not(.tall) .choice"), at = bar, was = null;
    while (at && at !== d && !was) {
      was = at.previousElementSibling;
      while (was && !was.getClientRects().length) was = was.previousElementSibling;
      at = at.parentElement;
    }
    d.classList.toggle("bar-over", !!was && was.getBoundingClientRect().bottom > bar.getBoundingClientRect().top - 1);
    var gap = bar ? d.getBoundingClientRect().bottom - bar.getBoundingClientRect().bottom : 0;
    d.classList.toggle("bar-end", more && gap > 0 && gap < 32);
    if (more && gap > 0 && gap < 32) d.style.setProperty("--bar-gap", gap.toFixed(1) + "px");
  }
  function run() {
    Array.prototype.forEach.call(document.querySelectorAll(".ui-split.with-panel .ui-drawer"), function (d) {
      if (seen.indexOf(d) < 0) {
        seen.push(d);
        d.addEventListener("scroll", function () { dedges(d); }, { passive: true });
        if (window.ResizeObserver) {
          var grown = new ResizeObserver(function () { dedges(d); });
          grown.observe(d);
          Array.prototype.forEach.call(d.children, function (k) { grown.observe(k); });
        }
      }
      dedges(d);
    });
    Array.prototype.forEach.call(document.querySelectorAll(".ui-tafade > textarea"), function (t) {
      if (seen.indexOf(t) < 0) {
        seen.push(t);
        t.addEventListener("scroll", function () { vedges(t); }, { passive: true });
        if (window.ResizeObserver) new ResizeObserver(function () { vedges(t); }).observe(t);
      }
      vedges(t);
    });
    Array.prototype.forEach.call(document.querySelectorAll(SEL), function (n) {
      if (seen.indexOf(n) < 0) {
        seen.push(n);
        n.addEventListener("scroll", function () { edges(n); }, { passive: true });
        if (window.ResizeObserver) {
          var ro = new ResizeObserver(function () { edges(n); });
          ro.observe(n);
          if (n.matches(".chart-scroll") && n.firstElementChild) ro.observe(n.firstElementChild);
        }
      }
      edges(n);
    });
  }
  run();
  if (window.MutationObserver) {
    var q = false;
    new MutationObserver(function () {
      if (q) return; q = true;
      requestAnimationFrame(function () { q = false; run(); });
    }).observe(document.body, { childList: true, subtree: true });
  }
})();

(function () {
  "use strict";
  var SHORT = [
    ["^/decks/\\d+$", "Read the thread on Archidekt", "Read on Archidekt"],
    ["^/decks/\\d+$", "Post comment", "Post"],
    ["^/proposals/[^/]+$", "Apply these changes to Archidekt", "Apply changes"],
    ["^/proposals/[^/]+$", "Reject this proposal", "Reject"],
    ["^/install\\?(.*&)?for=chatgpt(&|$)", "Download the ChatGPT plugin (ZIP)", "Download plugin (ZIP)"],
    ["^/install\\?(.*&)?for=chatgpt(&|$)", "Download the icon (PNG)", "Download icon (PNG)"],
    ["^/install\\?(.*&)?for=claude(&|$)", "Download the plugin (ZIP)", "Download plugin (ZIP)"],
    ["^/install\\?(.*&)?for=skill(&|$)", "Download the skill (ZIP)", "Download skill (ZIP)"],
    ["^/forum(/|$)", "New thread on Archidekt", "New thread"],
    ["^/admin/settings$", "Save Archidekt and Scryfall pacing", "Save pacing"],
    ["^/admin/settings$", "Save deck sync", "Save sync"],
    ["^/history/reports/[^/]+$", "Copy a request for your assistant", "Copy request"],
    ["^/history/models$", "Ask your assistant to change it", "Ask your assistant"],
    ["^/history/reports/[^/]+$", "Copy as Markdown", "Copy Markdown"],
    ["^/decks/\\d+/compare$", "Paste a deck list instead", "Paste a list"],
    ["^/collection$", "Make it public\u2026", "Make public\u2026"],
    ["^/reports$", "Test a pasted list", "Test a list"],
    ["^/decks/\\d+$", "Remove from deck", "Remove"],
    ["^/history/reports/[^/]+$", "See its card model", "Card model"],
    ["^/decks/\\d+$", "Review the cards", "Review cards"],
    ["^/history/reports/[^/]+$", "Open the deck", "Open deck"],
    ["^/history/reports/[^/]+$", "See the cards", "See cards"],
    ["^/admin/settings$", "Set in your stack", "In your stack"]
  ];
  var here = location.pathname + location.search;
  var mine = SHORT.filter(function (s) { return new RegExp(s[0]).test(s[0].indexOf("\\?") >= 0 ? here : location.pathname); });
  if (!mine.length) return;
  var HARD = "script, style, textarea, option, select, input, .sr-only, [aria-hidden=true], [contenteditable]";
  var held = [], q = false, ids = 0;
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null;
  function later() { if (!q) { q = true; requestAnimationFrame(fit); } }
  function look(root) {
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t = root.nodeType === 3 ? root : w.nextNode();
    for (; t; t = w.nextNode()) {
      var v = t.nodeValue.replace(/\u00a0/g, " ").trim();
      if (!v || !mine.some(function (m) { return m[1] === v; }) || held.some(function (h) { return h.t === t; })) continue;
      for (var i = 0; i < mine.length; i++) {
        if (v !== mine[i][1] || !t.parentElement || t.parentElement.closest(HARD)) continue;
        var lead = /^\s*/.exec(t.nodeValue)[0], trail = t.nodeValue.slice(t.nodeValue.trimEnd().length);
        held.push({ t: t, full: mine[i][1], short: mine[i][2], lead: lead, trail: trail, on: false, s: null, f: null });
        if (ro) ro.observe(t.parentElement);
        break;
      }
    }
  }
  function lines(t) {
    var rg = document.createRange();
    rg.selectNodeContents(t);
    var tops = [];
    Array.prototype.forEach.call(rg.getClientRects(), function (r) {
      if (r.width > 0 && !tops.some(function (x) { return Math.abs(x - r.top) < 2; })) tops.push(r.top);
    });
    return tops.length;
  }
  function full(h) {
    if (!h.on) return;
    h.s.parentNode.removeChild(h.s); h.f.parentNode.removeChild(h.f);
    h.t.nodeValue = h.lead + h.full + h.trail;
    h.on = false;
    h.t.parentElement.removeAttribute("data-sw");
    if (h.c) h.c.classList.remove("sw-tight");
    if (h.c && h.c.getAttribute("aria-labelledby") === h.s.id) h.c.removeAttribute("aria-labelledby");
    if (h.c && h.c.title === h.full) h.c.removeAttribute("title");
  }
  function short(h) {
    if (h.on) return;
    var p = h.t.parentElement;
    h.s = document.createElement("span"); h.s.className = "sw-s"; h.s.setAttribute("aria-hidden", "true");
    h.s.textContent = h.short;
    h.f = document.createElement("span"); h.f.className = "sr-only"; h.f.textContent = h.full;
    h.t.nodeValue = h.lead;
    p.insertBefore(h.s, h.t.nextSibling);
    p.insertBefore(h.f, h.s.nextSibling);
    if (h.trail) p.insertBefore(document.createTextNode(h.trail), h.f.nextSibling);
    h.on = true;
    h.c = p.closest("a, button, summary, label, [role=button]");
    if (!h.c || h.c.hasAttribute("aria-label") || h.c.hasAttribute("aria-labelledby")) return;
    h.s.id = "sw-" + (++ids);
    h.c.setAttribute("aria-labelledby", h.s.id);
    if (!h.c.title) h.c.title = h.full;
  }
  function fit() {
    q = false;
    held = held.filter(function (h) { return h.t.isConnected; });
    held.forEach(full);
    var even = new Map();
    held.forEach(function (h) {
      var acts = h.t.parentElement.closest(".acts"), had = acts && acts.style.getPropertyValue("--even");
      if (!had) return;
      even.set(acts, had);
      acts.style.removeProperty("--even");
    });
    document.dispatchEvent(new CustomEvent("mtg:full-words", { detail: held.map(function (h) { return h.t.parentElement; }) }));
    var wrap = held.map(function (h) {
      if (!h.t.parentElement.getClientRects().length) return 0;
      return lines(h.t);
    });
    held.forEach(function (h, i) {
      if (wrap[i] < 2) return;
      short(h);
      if (h.c && h.c.hasAttribute("data-fit-pad")) {
        h.c.style.removeProperty("padding-left"); h.c.style.removeProperty("padding-right");
        h.c.removeAttribute("data-fit-pad");
      }
      if (lines(h.s) >= wrap[i] && h.c) h.c.classList.add("sw-tight");
      if (lines(h.s) >= wrap[i]) full(h);
      else { h.t.parentElement.setAttribute("data-sw", String(wrap[i])); }
    });
    even.forEach(function (had, acts) { acts.style.setProperty("--even", had); });
    document.dispatchEvent(new CustomEvent("mtg:short-words", { detail: held.map(function (h) { return h.t.parentElement; }) }));
  }
  look(document.body);
  fit();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  if (ro) Array.prototype.forEach.call(document.querySelectorAll(".lbl-em"), function (e) { ro.observe(e); });
  var added = [];
  if (window.MutationObserver) new MutationObserver(function (recs) {
    var had = added.length;
    recs.forEach(function (r) {
      Array.prototype.forEach.call(r.addedNodes, function (n) {
        if (n.nodeType === 3 || (n.nodeType === 1 && !n.matches(".sw-s, .sr-only"))) added.push(n);
      });
    });
    if (had || !added.length) return;
    requestAnimationFrame(function () {
      var n = held.length;
      added.forEach(function (a) { if (a.isConnected) look(a); });
      added = [];
      if (held.length !== n) fit();
    });
  }).observe(document.body, { childList: true, subtree: true });
})();
