(function () {
  "use strict";
  (function () {
    var root = document.documentElement, link = document.querySelector("link[href^='/static/site.css']");
    function lift() {
      void document.body.offsetWidth;
      root.classList.remove("preload");
    }
    if (!link || link.sheet) lift();
    else {
      link.addEventListener("load", lift);
      link.addEventListener("error", lift);
    }
  })();
  (function () {
    var HEAD = "h1, h2, h3, h4, legend, summary, dt, th, label, .lab, .ui-group";
    var HY = /[0-9A-Za-zÀ-ɏ]+(?:-[0-9A-Za-zÀ-ɏ]+)+(?:\.[0-9A-Za-z]+)*/g;
    var PARTS = /([\/_.:?&=|])(?=[0-9A-Za-z])/;
    function texts(el, test) {
      var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), out = [];
      for (var t = w.nextNode(); t; t = w.nextNode()) {
        var p = t.parentElement;
        if (p && test.test(t.nodeValue) && !p.closest(".hyw, .brk, textarea, input, select, option, script, style, pre" +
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
      if (root.nodeType !== 1) return;
      texts(root, /\w-\w/).filter(function (t) {
        var p = t.parentElement;
        return !(p.closest(HEAD) || p.closest(".glue, .name, .nm, .title, [data-name], [data-card], .ui-seg, .msel-btn, [data-noglue]"));
      }).map(function (t) {
        return [t, /flex|grid/.test(getComputedStyle(t.parentElement).display)];
      }).forEach(function (tf) {
        var t = tf[0], v = t.nodeValue, frag = document.createDocumentFragment(), last = 0, m;
        HY.lastIndex = 0;
        while ((m = HY.exec(v))) {
          frag.appendChild(document.createTextNode(v.slice(last, m.index)));
          var s = document.createElement("span");
          s.className = "glue";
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
      all.map(function (t) {
        return [t, /flex|grid/.test(getComputedStyle(t.parentNode).display)];
      }).forEach(function (tf) {
        var t = tf[0], v = t.nodeValue, frag = document.createDocumentFragment(), last = 0, m;
        HY.lastIndex = 0;
        while ((m = HY.exec(v))) {
          frag.appendChild(document.createTextNode(v.slice(last, m.index)));
          var s = document.createElement("span");
          s.className = "hyw";
          s.textContent = m[0];
          frag.appendChild(s);
          last = m.index + m[0].length;
        }
        frag.appendChild(document.createTextNode(v.slice(last)));
        if (tf[1]) { var run = document.createElement("span"); run.appendChild(frag); frag = run; }
        t.parentNode.replaceChild(frag, t);
      });
    }
    function codes(root) {
      each(root, "code:not(.copyval)", function (c) {
        if (c.querySelector(".brk")) return;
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
    function mend(root) { heads(root); codes(root); prose(root); }
    mend(document.body);
    if (window.MutationObserver) new MutationObserver(function (recs) {
      for (var i = 0; i < recs.length; i++)
        for (var j = 0; j < recs[i].addedNodes.length; j++) {
          var n = recs[i].addedNodes[j];
          if (n.nodeType === 1 && !n.classList.contains("hyw")) mend(n);
          else if (n.nodeType === 3 && n.parentElement && !n.parentElement.closest(".hyw")) mend(n.parentElement);
        }
    }).observe(document.body, {childList: true, subtree: true});
  })();
  var bar = document.querySelector(".topbar");
  if (!bar) return;
  var root = document.documentElement;
  var feet = document.querySelectorAll(".tabbar, .wbar:not(.inline), .gtop");
  function footRoom() {
    var room = 0;
    for (var i = 0; i < feet.length; i++) {
      var el = feet[i], hidden = el.classList.contains("gtop") && el.classList.contains("hide");
      if (hidden) el.classList.remove("hide");
      var style = getComputedStyle(el), box = el.getBoundingClientRect();
      if (style.display !== "none" && box.height) {
        if (style.position === "fixed" && box.top > window.innerHeight / 2)
          room = Math.max(room, window.innerHeight - box.top);
        else if (style.position === "sticky")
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
    put("--bar-room", high);
    put("--tab-room", tabRoom);
    put("--foot-room", room ? Math.ceil(room) + 10 + "px" : null);
  }
  if (window.ResizeObserver) {
    var watch = new ResizeObserver(fit);
    watch.observe(bar);
    for (var i = 0; i < feet.length; i++) watch.observe(feet[i]);
  } else if (window.requestAnimationFrame) requestAnimationFrame(fit); else fit();
  window.addEventListener("resize", fit);
})();
(function () {
  "use strict";
  var bar = document.querySelector(".tabbar");
  if (!bar) return;
  var tabs = Array.prototype.filter.call(bar.querySelectorAll(":scope > a, :scope > details.more > summary"),
    function (t) { return t.querySelector(".lbl"); });
  if (!tabs.length) return;
  var ctx = document.createElement("canvas").getContext("2d");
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
    var em = document.createElement("span");
    em.className = "lbl-em";
    em.setAttribute("aria-hidden", "true");
    bar.appendChild(em);
    ro.observe(em);
  } else fit();
  window.addEventListener("resize", fit);
})();

(function () {
  "use strict";
  var seg = document.querySelector(".hubseg"), cur = seg && seg.querySelector("[aria-current=page]");
  if (!cur || seg.scrollWidth <= seg.clientWidth) return;
  var a = seg.getBoundingClientRect(), b = cur.getBoundingClientRect();
  seg.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
})();

(function () {
  "use strict";
  var SEL = ".hubseg, .ui-chips, .ui-seg, .sizeseg, .spanel .segc, .budget";
  var navs = [];
  function edges(n) {
    var over = n.scrollWidth > n.clientWidth;
    n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
    n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
  }
  function balance(n) {
    if (!n.matches(".hubseg") || !n.getClientRects().length) return;
    var kids = Array.prototype.filter.call(n.children, function (k) {
      return k.getClientRects().length && getComputedStyle(k).position !== "absolute";
    });
    if (kids.length < 2) return;
    var cs = getComputedStyle(n), ps = getComputedStyle(n.parentElement), gap = parseFloat(cs.columnGap) || 0;
    var room = Math.min(n.parentElement.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight),
      document.documentElement.clientWidth) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) -
      parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth), w = 0;
    n.classList.remove("seg-row", "seg-eq", "seg-scroll");
    n.classList.add("seg-measure");
    var sum = 0;
    kids.forEach(function (k) {
      var kw = k.getBoundingClientRect().width;
      w = Math.max(w, kw);
      sum += kw;
    });
    n.classList.remove("seg-measure");
    var len = kids.length;
    n.style.setProperty("--seg-part", w + "px");
    if (len * w + (len - 1) * gap <= room + 0.5) n.classList.add("seg-row", "seg-eq");
    else if (sum + (len - 1) * gap <= room + 0.5) n.classList.add("seg-row");
    else n.classList.add("seg-scroll");
  }
  var COMPACT = ".ui-seg, .sizeseg, .spanel .segc, .budget, .hubseg.segc[role=tablist]";
  function stack(n) {
    if (!n.matches(COMPACT) || !n.getClientRects().length || !n.parentElement) return;
    var was = n.classList.contains("seg-col");
    n.classList.remove("seg-col");
    var ps = getComputedStyle(n.parentElement);
    var room = Math.min(n.parentElement.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight),
      document.documentElement.clientWidth);
    var keep = n.getAttribute("style");
    n.style.setProperty("flex", "none", "important");
    n.style.setProperty("width", "max-content", "important");
    n.style.setProperty("max-width", "none", "important");
    var need = n.scrollWidth;
    if (keep === null) n.removeAttribute("style"); else n.setAttribute("style", keep);
    var on = need > room + (was ? -8 : 0.5) || n.scrollWidth > n.clientWidth + 1;
    n.classList.toggle("seg-col", on);
    if (on) n.classList.remove("seg-scroll", "more-start", "more-end");
    if (n.matches("[role=tablist]")) n.setAttribute("aria-orientation", on ? "vertical" : "horizontal");
  }
  function show(n) {
    balance(n);
    stack(n);
    var cur = n.querySelector("[aria-current=page], [aria-selected=true], [aria-pressed=true]") ||
      n.querySelector("input:checked");
    if (cur && cur.matches("input")) cur = cur.closest("label") || cur;
    if (cur && n.scrollWidth > n.clientWidth + 1) {
      var r = n.getBoundingClientRect(), c = cur.getBoundingClientRect();
      var f = 2.5 * (parseFloat(getComputedStyle(document.documentElement).fontSize) || 14);
      if (c.right > r.right - f) n.scrollLeft += c.right - (r.right - f);
      else if (c.left < r.left + f) n.scrollLeft -= (r.left + f) - c.left;
    }
    edges(n);
  }
  function watch(n) {
    if (navs.indexOf(n) >= 0) return;
    navs.push(n);
    n.addEventListener("scroll", function () { edges(n); }, { passive: true });
    show(n);
    if (window.ResizeObserver) {
      var queued = false;
      var ro = new ResizeObserver(function () {
        if (queued) return;
        queued = true;
        requestAnimationFrame(function () { queued = false; show(n); });
      });
      ro.observe(n);
      Array.prototype.forEach.call(n.children, function (k) { ro.observe(k); });
      if (n.parentElement) ro.observe(n.parentElement);
    }
  }
  function watchIn(root) {
    if (!root || root.nodeType !== 1) return;
    if (root.matches(SEL)) watch(root);
    Array.prototype.forEach.call(root.querySelectorAll(SEL), watch);
  }
  watchIn(document.body);
  if (window.MutationObserver && document.body) {
    new MutationObserver(function (muts) {
      muts.forEach(function (m) { Array.prototype.forEach.call(m.addedNodes, watchIn); });
    }).observe(document.body, { childList: true, subtree: true });
  }
  window.addEventListener("resize", function () { navs.forEach(show); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { navs.forEach(show); });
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
    if (oneLine(pieces(b))) return;
    var sort = b.querySelector(":scope > .g.sort");
    var sw = function () { return pieces(b).filter(function (k) { return k.matches(".segc, .size, .cardsize, .view"); }); };
    var lead = function () { return pieces(b).filter(function (k) { return k.matches(".cnt, .more, .cnt + .btn"); }); };
    b.classList.replace("rb-one", "rb-two");
    if (!sort || oneLine([sort].concat(sw()))) return;
    b.classList.replace("rb-two", "rb-three");
    if (oneLine(lead().concat(sw()))) return;
    b.classList.replace("rb-three", "rb-four");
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
  if (window.ResizeObserver) {
    var queued = false;
    var ro = new ResizeObserver(function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; all(); });
    });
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
    var w = 0, tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), n, m, re = /\S+/g;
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
  function fitHeading(h) {
    if (h.style.zoom) h.style.removeProperty("zoom");
    if (!h.getClientRects().length || h.querySelector("button, summary, a, input, select")) return;
    var cs = getComputedStyle(h);
    var room = h.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    var beside = getComputedStyle(h.parentElement, "::before");
    if (beside.cssFloat === "right") room -= parseFloat(beside.width) || 0;
    var w = widestWord(h);
    if (room > 1 && w > room - 1) h.style.zoom = String(Math.floor((room - 1) / w * 1000) / 1000);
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
  function fitHint(el) {
    if (!el.hasAttribute("data-ph-full")) el.setAttribute("data-ph-full", el.getAttribute("placeholder") || "");
    var hints = [el.getAttribute("data-ph-full")].concat(el.getAttribute("data-ph").split("|"));
    if (!el.getClientRects().length) return;
    var cs = getComputedStyle(el);
    ctx.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
    var room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), pick = hints[hints.length - 1];
    for (var i = 0; i < hints.length; i++) if (ctx.measureText(hints[i]).width <= room) { pick = hints[i]; break; }
    if (el.getAttribute("placeholder") !== pick) el.setAttribute("placeholder", pick);
  }
  function fitIn(root) {
    var ph = root.querySelectorAll("input[data-ph]"), k;
    for (k = 0; k < ph.length; k++) {
      fitHint(ph[k]);
      if (hintRO) hintRO.observe(ph[k]);
    }
    var cs2 = root.querySelectorAll(".chart svg");
    for (k = 0; k < cs2.length; k++) { fitChart(cs2[k]); seen(cs2[k]); }
    var hs = root.querySelectorAll("h1, h2, h3"), i;
    for (i = 0; i < hs.length; i++) fitHeading(hs[i]);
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
    requestAnimationFrame(function () {
      var them = whole ? [document.body] : roots;
      queued = false; roots = []; whole = false;
      for (var i = 0; i < them.length; i++) if (them[i].isConnected) fitIn(them[i]);
    });
  }
  fitIn(document.body);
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
    var em = document.createElement("span");
    em.setAttribute("aria-hidden", "true");
    em.style.cssText = "position:absolute;left:-9999px;top:0;width:1em;height:1em;visibility:hidden";
    document.body.appendChild(em);
    var first = true;
    new ResizeObserver(function () { if (first) { first = false; return; } later(); }).observe(em);
  }
  if (window.MutationObserver) {
    new MutationObserver(function (muts) {
      var FIT = "h1, h2, h3, button, .btn, input[data-ph], .chart", fitNow = [];
      for (var i = 0; i < muts.length; i++) {
        for (var j = 0; j < muts[i].addedNodes.length; j++) {
          var n = muts[i].addedNodes[j];
          if (n.nodeType !== 1 || !(n.matches(FIT) || n.querySelector(FIT))) continue;
          var at = n.parentElement && n.parentElement !== document.body ? n.parentElement : n;
          if (fitNow.indexOf(at) < 0) fitNow.push(at);
          var ph = n.matches("input[data-ph]") ? [n] : n.querySelectorAll("input[data-ph]");
          for (var k = 0; k < ph.length; k++) { fitHint(ph[k]); if (hintRO) hintRO.observe(ph[k]); }
        }
      }
      for (i = 0; i < fitNow.length; i++) if (fitNow[i].isConnected) fitIn(fitNow[i]);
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
    if (had) body.classList.remove("navrail");
    var on = wraps();
    if (on !== had || on) body.classList.toggle("navrail", on);
  }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(fit);
    var wrap = document.querySelector(".topbar .wrap");
    var em = document.createElement("span");
    em.className = "lbl-em";
    em.setAttribute("aria-hidden", "true");
    (wrap || nav.parentNode).appendChild(em);
    ro.observe(em);
  }
  window.addEventListener("resize", fit);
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
    while (prev && prev.matches(".ui-sub, p.muted")) { subs.unshift(prev); prev = prev.previousElementSibling; }
    if (!prev || !prev.matches("h2, h3, .gh")) return;
    var line = document.createElement("div");
    line.className = "save-head";
    f.insertBefore(line, f.firstChild);
    line.appendChild(prev);
    line.appendChild(row);
    var at = line.nextSibling;
    subs.forEach(function (s) { f.insertBefore(s, at); });
  });
})();

(function () {
  "use strict";
  var heads = [].slice.call(document.querySelectorAll(".ui-head.phead, .home .hero"));
  if (!heads.length) return;
  var queued = false;
  function fit() {
    queued = false;
    heads.forEach(function (h) {
      var t = h.querySelector(":scope > h1"), a = h.querySelector(":scope > .acts, :scope > .al-acts, .hero > .btn");
      if (!t || !a) return;
      h.classList.remove("acts-under");
      if (!a.getClientRects().length) return;
      var under = a.getBoundingClientRect().top >= t.getBoundingClientRect().bottom - 2;
      if (!under) {
        var tcs = getComputedStyle(t), lh = parseFloat(tcs.lineHeight) || parseFloat(tcs.fontSize) * 1.2;
        var lines = Math.round(t.getBoundingClientRect().height / lh);
        var words = (t.textContent || "").trim().split(/\s+/).length;
        under = lines >= 3 && words / lines <= 2;
      }
      h.classList.toggle("acts-under", under);
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(fit); } }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(later);
    heads.forEach(function (h) { ro.observe(h.querySelector(":scope > h1") || h); });
  }
  window.addEventListener("resize", later);
})();

(function () {
  "use strict";
  var LISTS = { ".nm": "ul.collgrid", ".bn-open": ".bn-rows", ".deck": "ul.decklist", ".tr.row": "ul.colllist", "a": "ul.folderlist", ".cardgrid .nm": ".cardgrid" };
  var NAMES = [["ul.collgrid .nm > .name", ".nm"], ["button.bn-open > .nm", ".bn-open"],
    [".deckview .c .ph .t > .nm", ".t"], [".stackhead h2 > .title", "h2"],
    [".ctxmenu .headrow .head > .nm", ".headrow"], [".mm-item .mm-sum > .mm-t > .nm", ".mm-item"],
    ["ul.decklist.grid .deck .info .name", ".deck"], ["ul.colllist .tr.row .cardc .name", ".tr.row"],
    ["ul.colllist .tr.row .cardc .tagrow .t", ".tr.row"],
    ["ul.folderlist .folder > a .text > .name", "a"], ["section.profile .who > .uname", "section.profile"],
    [".ui-row > .lab > label", ".ui-row", function (r) { return !!r.querySelector(":scope > .ctl > .switch"); }], [".cardgrid:not(.collgrid) .nm > span:first-child", ".cardgrid .nm"],
    ["ul.rows .row:not(.brew) > .n > .name", "ul.rows .row > .n"], [".set-row.sw > .set-text > .sl > .set-label", ".set-row"]];
  var found = [];
  var queued = false;
  function broken(el) {
    var t = el.firstChild, re = el.matches(".tagrow .t") ? /\S+/g : /[^\s-]+/g, m, most = 0;
    if (!t || t.nodeType !== 3) return 0;
    while ((m = re.exec(t.nodeValue))) {
      var rg = document.createRange();
      rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
      var rs = Array.prototype.filter.call(rg.getClientRects(), function (q) { return q.width > 0; });
      if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2)
        most = Math.max(most, rs.reduce(function (w, q) { return w + q.width; }, 0));
    }
    return most;
  }
  function squeezed(n, row, box) {
    var lh = parseFloat(getComputedStyle(n).lineHeight) || 0, r = n.getBoundingClientRect();
    if (!lh || !r.width) return false;
    var lines = Math.round(r.height / lh), words = n.textContent.trim().split(/\s+/).length;
    if (!(lines >= 3 && words / lines <= 2)) return false;
    if (Math.ceil(lines * r.width / row - 0.05) < lines) return true;
    if (!box || box.classList.contains("wide-word")) return false;
    return { lh: lh, lines: lines };
  }
  function overflows(row) {
    var rr = row.getBoundingClientRect(), cs = getComputedStyle(row);
    var lo = rr.left + parseFloat(cs.borderLeftWidth), hi = rr.right - parseFloat(cs.borderRightWidth);
    return Array.prototype.some.call(row.children, function (c) {
      if (!c.getClientRects().length) return false;
      var q = c.getBoundingClientRect(), ccs = getComputedStyle(c);
      var ml = Math.min(0, parseFloat(ccs.marginLeft) || 0), mr = Math.min(0, parseFloat(ccs.marginRight) || 0);
      return q.right + mr > hi + 1 || q.left - ml < lo - 1;
    });
  }
  var KEBAB = { ".deck": [":scope > .kebab"], "h2": [":scope > .kebab"], ".mm-item": [":scope > .kebab", ".mm-when"],
    ".cardgrid:not(.collgrid) .nm": [":scope > .kebab", null, function (r) { return !r.querySelector(":scope > .mana"); }] };
  function trail(f) {
    var row = f[1], spec = null;
    Object.keys(KEBAB).forEach(function (k) {
      if (!spec && row.matches(k) && (!KEBAB[k][2] || KEBAB[k][2](row))) spec = KEBAB[k];
    });
    var k = spec && row.querySelector(spec[0]);
    if (!k) return;
    var line = spec[1] ? row.querySelector(spec[1]) : f[0].nextElementSibling;
    if (!spec[1] && (!line || line === k || line.contains(k))) line = row.nextElementSibling;
    if (!row.classList.contains("wide-word") || !line || !line.getClientRects().length) return;
    if (!spec[1]) line.classList.add("ww-room");
    k.classList.add("ww-trail");
    return [k, line, spec, row];
  }
  function place(t) {
    var k = t[0], line = t[1], spec = t[2], row = t[3];
    var op = k.offsetParent || document.body, pr = op.getBoundingClientRect();
    var lr = line.getBoundingClientRect(), kh = k.getBoundingClientRect().height;
    var lh = parseFloat(getComputedStyle(line).lineHeight) || lr.height;
    var end = spec[1] ? row.getBoundingClientRect().right - parseFloat(getComputedStyle(row).paddingRight) : lr.right;
    return [(lr.top - pr.top + Math.min(lr.height, lh) / 2 - kh / 2).toFixed(1) + "px",
      Math.max(0, pr.right - end).toFixed(1) + "px"];
  }
  function untrail() {
    Array.prototype.forEach.call(document.querySelectorAll(".ww-trail"), function (k) {
      k.classList.remove("ww-trail"); k.style.removeProperty("--ww-t"); k.style.removeProperty("--ww-r");
    });
    Array.prototype.forEach.call(document.querySelectorAll(".ww-room"), function (r) { r.classList.remove("ww-room"); });
  }
  function fit() {
    queued = false;
    untrail();
    var was = found.map(function (f) { return f[1].classList.contains("wide-word"); });
    var keep = found.map(function (f) {
      return f[1].classList.contains("wide-word") && f[3] && f[1].clientWidth <= f[3] + 16;
    });
    var kept = found.filter(function (f, i) { return keep[i]; }).map(function (f) { return f[1]; });
    found.forEach(function (f, i) { if (!keep[i] && kept.indexOf(f[1]) < 0) f[1].classList.remove("wide-word"); });
    var wide = found.map(function (f, i) {
      if (keep[i] || !f[0].getClientRects().length) return false;
      var w = broken(f[0]), cs = getComputedStyle(f[1]);
      var row = f[1].clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      var over = overflows(f[1]);
      var spill = getComputedStyle(f[0]).overflowX === "visible" && f[0].clientWidth > 0 &&
        f[0].scrollWidth > f[0].clientWidth + 1 && f[0].scrollWidth <= row;
      return (w && w <= row) || over || spill || squeezed(f[0], row, f[1]);
    });
    var tried = found.filter(function (f, i) { return wide[i] && wide[i] !== true; });
    tried.forEach(function (f) { f[1].classList.add("wide-word"); });
    var moved = tried.map(function (f) { return f[0].getBoundingClientRect().height; });
    tried.forEach(function (f) { f[1].classList.remove("wide-word"); });
    found.forEach(function (f, i) {
      var t = wide[i];
      if (t && t !== true) t = Math.round(moved[tried.indexOf(f)] / t.lh) < t.lines;
      wide[i] = !!t;
    });
    found.forEach(function (f, i) { if (wide[i]) f[1].classList.add("wide-word"); });
    var grown = found.filter(function (f, i) { return wide[i]; });
    if (grown.length) requestAnimationFrame(function () { grown.forEach(function (f) { f[3] = f[1].clientWidth; }); });
    var lists = [];
    found.forEach(function (f) {
      var l = f[2] && f[1].classList.contains("wide-word") && f[1].closest(f[2]);
      if (l && lists.indexOf(l) < 0) lists.push(l);
    });
    found.forEach(function (f) {
      var l = f[2] && f[1].closest(f[2]);
      if (l && lists.indexOf(l) >= 0) f[1].classList.add("wide-word");
    });
    found.map(trail).filter(Boolean).map(function (t) { return [t[0], place(t)]; }).forEach(function (p) {
      p[0].style.setProperty("--ww-t", p[1][0]);
      p[0].style.setProperty("--ww-r", p[1][1]);
    });
    if (found.some(function (f, i) { return f[1].classList.contains("wide-word") !== was[i]; }))
      document.dispatchEvent(new Event("mtg:wide-word"));
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(fit); } }
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null, seen = [];
  function look() {
    NAMES.forEach(function (p) {
      Array.prototype.forEach.call(document.querySelectorAll(p[0]), function (n) {
        if (found.some(function (f) { return f[0] === n; })) return;
        var row = n.closest(p[1]);
        if (!row || (p[2] && !p[2](row))) return;
        found.push([n, row, LISTS[p[1]] || "", 0]);
        var b = row.parentElement;
        if (ro && b && seen.indexOf(b) < 0) { seen.push(b); ro.observe(b); }
        if (ro) ro.observe(row);
        if (ro) ro.observe(n);
      });
    });
    found = found.filter(function (f) { return f[0].isConnected; });
  }
  look();
  fit();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  if (ro) Array.prototype.forEach.call(document.querySelectorAll(".lbl-em"), function (e) { ro.observe(e); });
  var mq = false;
  if (window.MutationObserver) new MutationObserver(function () {
    if (mq) return; mq = true;
    requestAnimationFrame(function () { mq = false; var n = found.length; look(); if (found.length !== n) fit(); });
  }).observe(document.body, { childList: true, subtree: true });
})();

(function () {
  "use strict";
  var parts = [], q = false;
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null;
  function fade(s) {
    var cs = getComputedStyle(s), on = /(auto|scroll)/.test(cs.overflowY) && s.scrollHeight > s.clientHeight + 1;
    s.classList.toggle("more-start", on && s.scrollTop > 1);
    s.classList.toggle("more-end", on && s.scrollTop + s.clientHeight < s.scrollHeight - 1);
  }
  function bind() {
    Array.prototype.forEach.call(document.querySelectorAll(".cardview .box, .cardview .info, .qtyscroll, .spanel .sp-filters, .tabbar"), function (s) {
      if (parts.indexOf(s) >= 0) return;
      parts.push(s);
      s.addEventListener("scroll", function () { fade(s); }, { passive: true });
      if (ro) ro.observe(s);
    });
  }
  function later() {
    if (q) return; q = true;
    requestAnimationFrame(function () { q = false; bind(); parts.forEach(fade); });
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
  var SEL = "p, li, dd, dt, figcaption, blockquote, .ui-sub, .hint, h1, h2, h3, h4, label, summary, td, th, legend";
  var SKIP = "pre, code, textarea, .sr-only, .ui-chips, .hubseg, .ui-seg, .copyline, .copyrow, [contenteditable]";
  var glued = [], q = false, lastW = 0;
  function texts(el) {
    var out = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      if (t.parentElement && !t.parentElement.closest(".sr-only") && t.nodeValue) out.push(t);
    }
    return out;
  }
  function blockKid(el) {
    for (var c = el.firstElementChild; c; c = c.nextElementSibling) {
      if (c.namespaceURI === "http://www.w3.org/2000/svg" || !c.textContent.trim()) continue;
      if (/^(block|flex|grid|table|list-item|flow-root)$/.test(getComputedStyle(c).display)) return true;
    }
    return false;
  }
  function rectOf(t, a, b) {
    var r = document.createRange(); r.setStart(t, a); r.setEnd(t, b);
    var rs = r.getClientRects();
    return rs.length ? rs[rs.length - 1] : null;
  }
  function tail(el) {
    var ts = texts(el), i, t, v, m, end = null;
    for (i = ts.length - 1; i >= 0 && !end; i--) {
      v = ts[i].nodeValue; m = /(\S+)\s*$/.exec(v);
      if (m) end = { t: ts[i], a: m.index, b: m.index + m[1].length, i: i };
    }
    if (!end) return null;
    var t0 = end.t, before = t0.nodeValue.slice(0, end.a);
    if (before && !/\S/.test(before)) {
      for (i = end.i - 1; i >= 0 && !/\S/.test(ts[i].nodeValue); i--);
      if (i < 0 || /\s$/.test(ts[i].nodeValue)) return null;
      m = /\S+$/.exec(ts[i].nodeValue);
      return { t: t0, at: 0, len: before.length, word: rectOf(end.t, end.a, end.b), wordNode: end.t,
               prevNode: ts[i], prev: rectOf(ts[i], m.index, m.index + m[0].length) };
    }
    if (!/\s$/.test(before)) {
      if (before) return null;
      for (i = end.i - 1; i >= 0 && !/\S/.test(ts[i].nodeValue) && !/\s/.test(ts[i].nodeValue); i--);
      if (i < 0) return null;
      t0 = ts[i]; before = t0.nodeValue;
      if (!/\s$/.test(before)) return null;
    }
    m = /(\S+)(\s+)$/.exec(before);
    if (!m) return null;
    var sp = m.index + m[1].length;
    return { t: t0, at: sp, len: m[2].length, word: rectOf(end.t, end.a, end.b), wordNode: end.t,
             prevNode: t0, prev: rectOf(t0, m.index, sp) };
  }
  function run() {
    q = false;
    glued.forEach(function (g) {
      if (g.moved) {
        if (g.moved.parentNode) g.moved.parentNode.removeChild(g.moved);
        g.t.nodeValue = g.was;
      } else if (g.t.nodeValue === g.now) g.t.nodeValue = g.was;
    });
    glued = [];
    var found = [];
    Array.prototype.forEach.call(document.querySelectorAll(SEL), function (el) {
      if (!el.offsetParent || el.closest(SKIP) || blockKid(el)) return;
      var tl = tail(el);
      if (!tl || !tl.word || !tl.prev || tl.word.top < tl.prev.bottom - 2) return;
      var cs = getComputedStyle(el), r = el.getBoundingClientRect();
      var room = r.width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (tl.prev.width + tl.word.width + parseFloat(cs.fontSize) * 0.3 > room) return;
      var sc = el.parentElement;
      while (sc && sc !== document.body && !/(auto|scroll|hidden|clip)/.test(getComputedStyle(sc).overflowX)) sc = sc.parentElement;
      if (!sc || sc === document.body) sc = document.documentElement;
      found.push({ el: el, tl: tl, sc: sc, scw: sc.scrollWidth, elw: el.scrollWidth });
    });
    found.forEach(function (f) {
      var t = f.tl.t, v = t.nodeValue;
      var pn = f.tl.prevNode, wt = f.tl.wordNode;
      var hw = pn && pn.parentElement && pn.parentElement.closest(".hyw");
      var hl = wt && wt.parentElement && wt.parentElement.closest(".hyw");
      if (hl && !hw && f.tl.at + f.tl.len === v.length) {
        var m = /(\S+)(\s+)$/.exec(v);
        if (!m) return;
        var moved = document.createTextNode(m[1] + "\u00a0");
        hl.insertBefore(moved, hl.firstChild);
        t.nodeValue = v.slice(0, m.index);
        glued.push({ t: t, was: v, moved: moved, el: f.el, sc: f.sc, scw: f.scw, elw: f.elw });
        return;
      }
      if (hw && wt && !hl) {
        var w = wt.nodeValue, mm = /^(\s+)(\S+)/.exec(w);
        if (!mm) return;
        var moved2 = document.createTextNode("\u00a0" + mm[2]);
        hw.appendChild(moved2);
        wt.nodeValue = w.slice(mm[0].length);
        glued.push({ t: wt, was: w, moved: moved2, el: f.el, sc: f.sc, scw: f.scw, elw: f.elw });
        return;
      }
      var now = v.slice(0, f.tl.at) + " " + v.slice(f.tl.at + f.tl.len);
      t.nodeValue = now;
      glued.push({ t: t, was: v, now: now, el: f.el, sc: f.sc, scw: f.scw, elw: f.elw });
    });
    function undo(g) {
      if (g.moved && g.moved.parentNode) g.moved.parentNode.removeChild(g.moved);
      g.t.nodeValue = g.was;
      g.gone = true;
    }
    glued.forEach(function (g) {
      if (g.el.scrollWidth > Math.max(g.el.clientWidth, g.elw) + 1 && g.el.clientWidth) undo(g);
    });
    glued.forEach(function (g) {
      if (g.gone || g.moved || !g.t.parentNode) return;
      var v = g.t.nodeValue, re = /\S+/g, m;
      while ((m = re.exec(v))) {
        var rg = document.createRange(); rg.setStart(g.t, m.index); rg.setEnd(g.t, m.index + m[0].length);
        var rs = Array.prototype.filter.call(rg.getClientRects(), function (q) { return q.width > 0; });
        if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2) { undo(g); return; }
      }
    });
    glued.forEach(function (g) {
      if (g.gone || !g.moved) return;
      var p = g.el.parentElement;
      if (!p) return;
      var ps = getComputedStyle(p), pr = p.getBoundingClientRect();
      var right = Math.min(pr.right - parseFloat(ps.paddingRight) - parseFloat(ps.borderRightWidth),
        document.documentElement.clientWidth);
      if (g.el.getBoundingClientRect().right > right + 0.5) undo(g);
    });
    glued.forEach(function (g) {
      if (g.gone || g.sc.scrollWidth <= g.scw + 0.5) return;
      var sr = g.sc === document.documentElement ? document.documentElement.clientWidth : g.sc.getBoundingClientRect().right;
      if (g.el.getBoundingClientRect().right > sr + 0.5) undo(g);
    });
    for (var i = glued.length - 1; i >= 0; i--) {
      var g = glued[i];
      if (!g.gone && g.sc.scrollWidth > g.scw + 0.5) undo(g);
    }
    glued = glued.filter(function (g) { return !g.gone; });
  }
  function later() { if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", function () {
    if (window.innerWidth !== lastW) { lastW = window.innerWidth; later(); }
  });
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      if (ms[i].type === "childList" && ms[i].target.classList && ms[i].target.classList.contains("hyw")) continue;
      if (ms[i].type === "attributes" || ms[i].addedNodes.length) { later(); return; }
    }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "open"] });
  document.addEventListener("toggle", later, true);
  var key = "";
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== key) { key = k; later(); }
  }).observe(document.body);
  document.addEventListener("transitionend", later, true);
})();

(function () {
  "use strict";
  var q = false, drawn = false;
  function run() {
    q = false;
    var todo = [];
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks .c > .ph"), function (ph) {
      var c = ph.parentElement, next = c.nextElementSibling, t = ph.querySelector(".t");
      if (!next || !t) return;
      var need = Math.ceil(t.getBoundingClientRect().bottom - c.getBoundingClientRect().top + 4) + "px";
      if (next.style.getPropertyValue("--above") !== need) todo.push([next, need]);
    });
    todo.forEach(function (x) { x[0].style.setProperty("--above", x[1]); });
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks"), function (d) {
      var w = 0;
      Array.prototype.forEach.call(d.querySelectorAll(".stackhead .title"), function (t) {
        if (!t.getClientRects().length) return;
        var tw = document.createTreeWalker(t, NodeFilter.SHOW_TEXT), n, m, re = /\S+/g;
        while ((n = tw.nextNode())) {
          re.lastIndex = 0;
          while ((m = re.exec(n.nodeValue))) {
            var r = document.createRange(), sum = 0, rs;
            r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
            rs = r.getClientRects();
            for (var i = 0; i < rs.length; i++) sum += rs[i].width;
            if (sum > w) w = sum;
          }
        }
      });
      var sw = parseFloat(getComputedStyle(d).getPropertyValue("--stack-w")) || 170;
      var scale = parseFloat(getComputedStyle(document.documentElement).fontSize) / 14;
      w = Math.min(w, sw * 1.1 * Math.max(1, scale));
      var want = w > sw * 1.1 ? Math.ceil(w + 1) + "px" : "";
      if (d.style.getPropertyValue("--head-w") !== want) {
        if (want) d.style.setProperty("--head-w", want); else d.style.removeProperty("--head-w");
      }
    });
    var key = window.innerWidth + "|" + getComputedStyle(document.body).fontSize + "|" +
      document.documentElement.getAttribute("data-card-size");
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks"), function (d) {
      var was = d.style.getPropertyValue("column-count") + "|" + d.style.getPropertyValue("max-width");
      if (d._fillKey !== key || drawn) { d._fillKey = key; d._flips = 0; }
      if (d._flips >= 3) return;
      d.style.removeProperty("column-count");
      d.style.removeProperty("max-width");
      fill(d);
      if (d.style.getPropertyValue("column-count") + "|" + d.style.getPropertyValue("max-width") !== was) d._flips++;
    });
    drawn = false;
  }
  function fill(d) {
    var kids = Array.prototype.filter.call(d.children, function (k) { return k.getClientRects().length; });
    if (kids.length < 2) return;
    var cs = getComputedStyle(d), gap = parseFloat(cs.columnGap) || 0, w = kids[0].getBoundingClientRect().width;
    var room = Math.max(1, Math.floor((d.clientWidth + gap) / (w + gap) + 0.01));
    var lefts = {};
    kids.forEach(function (k) { lefts[Math.round(k.getBoundingClientRect().left)] = 1; });
    var used = Object.keys(lefts).length;
    if (used >= room) return;
    d.style.setProperty("column-count", String(used));
    var cap = (parseFloat(cs.columnWidth) || w) * 1.35;
    if ((d.clientWidth - (used - 1) * gap) / used > cap) d.style.setProperty("max-width", Math.ceil(used * cap + (used - 1) * gap) + "px");
  }
  function later() { if (q) return; q = true; requestAnimationFrame(run); }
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
  if (window.MutationObserver) new MutationObserver(later).observe(document.documentElement,
    { attributes: true, attributeFilter: ["data-card-size"] });
})();

(function () {
  "use strict";
  var READ = "p, li, dd, dt, td, th, h1, h2, h3, h4, label, summary, figcaption, blockquote, .ui-sub, .hint, .meta, .det, .sub, .ty";
  var SKIP = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable], " +
    ".glue, .name, .nm, .title, [data-name], .msel-btn, .ui-dots, [data-noglue]";
  var UNITS = "cards?|decks?|cop(?:y|ies)|entries|entry|sets?|days?|hours?|minutes?|weeks?|months?|years?|" +
    "games?|turns?|words?|lines?|members?|packages?|folders?|lists?|alerts?|changes?|rows?|tags?|" +
    "categories|category|printings?|reports?|times?|items?|results?|pages?|files?|px|MB|KB|GB|%";
  var RE = new RegExp("(?<![\\p{L}\\p{N}])\\d[\\d,.]*\\s(?:" + UNITS + ")(?![\\p{L}])|\\S+\\s\\(\\S{1,6}\\)", "gu");
  var q = false, pending = [document.body];
  function glue(text) {
    var s = document.createElement("span"); s.className = "glue"; s.textContent = text; return s;
  }
  function textNodes(root) {
    var out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      var p = t.parentElement;
      if (p && t.nodeValue.length > 2 && p.closest(READ) && !p.closest(SKIP) &&
          !/(flex|grid)$/.test(getComputedStyle(p).display)) out.push(t);
    }
    return out;
  }
  var DOT = /[ \t\n]+·[ \t\n]+/g;
  var dotted = [];
  function dot(t) {
    if (DOT.test(t.nodeValue)) {
      DOT.lastIndex = 0;
      dotted.push([t, t.nodeValue]);
      t.nodeValue = t.nodeValue.replace(DOT, "\u00a0· ");
    }
    DOT.lastIndex = 0;
    return t;
  }
  var HARD = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable]";
  function dotsInNames(root) {
    if (root.nodeType !== 1) return;
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t, todo = [];
    while ((t = w.nextNode())) {
      var p = t.parentElement;
      if (p && t.nodeValue.indexOf("·") >= 0 && /[ \t\n]·/.test(t.nodeValue) && p.closest(READ) && !p.closest(HARD))
        todo.push(t);
    }
    todo.forEach(dot);
  }
  function dotStarts(t, i) {
    var rg = document.createRange();
    rg.setStart(t, i - 1); rg.setEnd(t, i);
    var before = rg.getClientRects();
    rg.setStart(t, i + 1); rg.setEnd(t, i + 2);
    var dotR = rg.getClientRects();
    return before.length && dotR.length && dotR[0].top > before[before.length - 1].bottom - 2;
  }
  function tailDots(root) {
    if (root.nodeType !== 1) return;
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t, todo = [];
    while ((t = w.nextNode())) {
      var m = /\S{12,}\u00a0· /.exec(t.nodeValue);
      if (m && t.parentElement && !t.parentElement.closest(HARD) && !t.parentElement.closest("[data-name]")) todo.push(t);
    }
    todo.forEach(function (t) {
      var re = /\S(?=\u00a0· )/g, m;
      while ((m = re.exec(t.nodeValue))) {
        if (!/\S{12,}$/.test(t.nodeValue.slice(0, m.index + 1)) || !dotStarts(t, m.index + 1)) continue;
        var rest = t.splitText(m.index);
        var after = rest.splitText(3);
        var g = glue(rest.nodeValue);
        rest.parentNode.replaceChild(g, rest);
        dotted = dotted.filter(function (d) { return d[0] !== t; });
        t = after; re.lastIndex = 0;
      }
    });
  }
  function split(t) {
    var v = t.nodeValue, m, last = 0, parts = [];
    RE.lastIndex = 0;
    while ((m = RE.exec(v))) {
      if (m.index > last) parts.push(dot(document.createTextNode(v.slice(last, m.index))));
      parts.push(glue(m[0]));
      last = m.index + m[0].length;
    }
    if (!parts.length) { dot(t); return; }
    if (last < v.length) parts.push(dot(document.createTextNode(v.slice(last))));
    var f = document.createDocumentFragment();
    parts.forEach(function (p) { f.appendChild(p); });
    t.parentNode.replaceChild(f, t);
  }
  function punct(root) {
    Array.prototype.forEach.call(root.querySelectorAll ? root.querySelectorAll("a, .ui-cap, button.tlink") : [], function (a) {
      var n = a.nextSibling;
      if (!n || n.nodeType !== 3 || !/^[.,;:!?)\]»”’]/.test(n.nodeValue) || a.closest(SKIP) || !a.parentElement.closest(READ) ||
          !/^inline-/.test(getComputedStyle(a).display) ||
          a.querySelector(":scope > .glue.stop")) return;
      var m = /^[.,;:!?)\]»”’]+/.exec(n.nodeValue)[0];
      var stop = document.createElement("span"); stop.className = "glue stop"; stop.textContent = m;
      a.appendChild(stop);
      n.nodeValue = n.nodeValue.slice(m.length);
    });
  }
  function unglue(s) {
    var p = s.parentNode;
    if (!p) return;
    if (p.setAttribute) p.setAttribute("data-noglue", "");
    while (s.firstChild) p.insertBefore(s.firstChild, s);
    p.removeChild(s);
    p.normalize();
  }
  function blockOf(s) {
    var b = s.parentElement;
    while (b && /^(inline|contents)$/.test(getComputedStyle(b).display)) b = b.parentElement;
    return b;
  }
  var watched = new WeakSet(), boxes = window.ResizeObserver ? new ResizeObserver(function () {
    if (!q) { q = true; requestAnimationFrame(run); }
  }) : null;
  function watch(s) {
    var b = blockOf(s);
    if (boxes && b && !watched.has(b)) { watched.add(b); boxes.observe(b); }
  }
  function fits(s) {
    var b = blockOf(s);
    if (!b) return true;
    var right = Infinity;
    for (var a = b, i = 0; a && a !== document.body && i < 4; a = a.parentElement, i++) {
      var cs = getComputedStyle(a), r = a.getBoundingClientRect();
      right = Math.min(right, r.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth));
    }
    return s.getBoundingClientRect().right <= right + 0.5;
  }
  function run() {
    q = false;
    var roots = pending; pending = [];
    roots.forEach(function (r) {
      if (!r.isConnected) return;
      textNodes(r).forEach(split);
      dotsInNames(r);
      punct(r);
    });
    Array.prototype.forEach.call(document.querySelectorAll(".glue"), function (s) {
      if (s.getClientRects().length && !fits(s)) unglue(s);
      else if (s.parentNode) watch(s);
    });
    roots.forEach(function (r) { if (r.isConnected) tailDots(r); });
    dotted = dotted.filter(function (d) {
      var t = d[0];
      if (!t.parentNode || !t.parentElement) return false;
      var rg = document.createRange(); rg.selectNodeContents(t);
      var rs = rg.getClientRects();
      if (!rs.length) return true;
      var b = t.parentElement;
      while (b && /^(inline|contents)$/.test(getComputedStyle(b).display)) b = b.parentElement;
      if (!b) return false;
      var cs = getComputedStyle(b), br = b.getBoundingClientRect();
      var right = br.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth);
      var over = Array.prototype.some.call(rs, function (r) { return r.right > right + 0.5; });
      if (!over) return true;
      t.nodeValue = d[1];
      t.parentElement.setAttribute("data-noglue", "");
      return false;
    });
    Array.prototype.forEach.call(document.querySelectorAll(":is(h1, h2) > .cn"), function (c) {
      var t = c.previousSibling;
      if (t && t.nodeType === 3 && / $/.test(t.nodeValue) && /\S $/.test(t.nodeValue)) t.nodeValue = t.nodeValue.replace(/ $/, "\u00a0");
    });
    Array.prototype.forEach.call(document.querySelectorAll(":is(h1, h2) > :is(.cn, .ui-sub)"), function (c) {
      var t = c.previousSibling;
      if (!t || t.nodeType !== 3 || !/\u00a0$/.test(t.nodeValue) || !c.getClientRects().length) return;
      var box = c.parentElement.parentElement, cs = getComputedStyle(box), br = box.getBoundingClientRect();
      var right = Math.min(br.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth),
        document.documentElement.clientWidth);
      if (c.getBoundingClientRect().right > right + 0.5) t.nodeValue = t.nodeValue.replace(/\u00a0$/, " ");
    });
  }
  function later(root) { pending.push(root); if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { later(document.body); });
  else later(document.body);
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) for (var j = 0; j < ms[i].addedNodes.length; j++) {
      var n = ms[i].addedNodes[j];
      if (n.nodeType === 1 && !n.classList.contains("glue")) later(n);
      else if (n.nodeType === 3 && n.parentElement && !n.parentElement.classList.contains("glue")) later(n.parentElement);
    }
  }).observe(document.body, { childList: true, subtree: true });
  var key = "";
  function again() { later(document.body); }
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== key) { key = k; again(); }
  }).observe(document.body);
  window.addEventListener("resize", again);
  document.addEventListener("toggle", again, true);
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
  var HY = /(\S)-(?=\S)/g;
  function nb(s) { return String(s).replace(HY, "$1‑"); }
  window.MtgNbName = nb;
  var TAGS = ".tagrow .t";
  function swap(root) {
    var holders = [];
    if (root.nodeType === 1 && (root.hasAttribute("data-card") || root.matches(TAGS))) holders.push(root);
    if (root.querySelectorAll) holders = holders.concat(Array.prototype.slice.call(root.querySelectorAll("[data-card], " + TAGS)));
    holders.forEach(function (h) {
      var name = h.getAttribute("data-card") || (h.matches(TAGS) ? (h.textContent || "").trim() : "");
      if (name.indexOf("-") < 0) return;
      var drawn = nb(name);
      if (drawn === name) return;
      var w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT), t;
      while ((t = w.nextNode())) {
        var p = t.parentNode;
        if (p && p.closest && p.closest("script, style, textarea, input, option")) continue;
        if (t.nodeValue.indexOf(name) >= 0) {
          t.nodeValue = t.nodeValue.split(name).join(drawn);
          joined.push(t);
          if (ro && p) ro.observe(p);
        }
      }
    });
    queue();
  }
  var joined = [], queued = false;
  var ro = window.ResizeObserver ? new ResizeObserver(function () { queue(); }) : null;
  function queue() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () { queued = false; settle(); });
  }
  function settle() {
    joined = joined.filter(function (t) { return t.isConnected; });
    joined.forEach(function (t) {
      var v = t.nodeValue.replace(/\u00ad/g, "");
      var plain = v.replace(/(\S)-(?=\S)/g, "$1\u2011");
      if (plain !== t.nodeValue) t.nodeValue = plain;
      var re = /\S*\u2011\S*/g, m, back = [];
      while ((m = re.exec(t.nodeValue))) {
        var r = document.createRange();
        r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
        var rs = Array.prototype.filter.call(r.getClientRects(), function (q) { return q.width > 0; });
        if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2) back.push([m.index, m[0].length]);
      }
      if (!back.length) return;
      var s = t.nodeValue;
      back.reverse().forEach(function (b) {
        s = s.slice(0, b[0]) + s.slice(b[0], b[0] + b[1]).replace(/\u2011/g, "-") + s.slice(b[0] + b[1]);
      });
      t.nodeValue = s;
    });
  }
  window.addEventListener("resize", queue);
  function start() {
    swap(document.body);
    if (window.MutationObserver) new MutationObserver(function (ms) {
      ms.forEach(function (m) {
        Array.prototype.forEach.call(m.addedNodes, function (n) { if (n.nodeType === 1) swap(n); });
      });
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();

(function () {
  "use strict";
  var items = [].slice.call(document.querySelectorAll("ol.setup > li"));
  if (!items.length) return;
  var glued = [];
  function texts(li) {
    var out = [], tw = document.createTreeWalker(li, NodeFilter.SHOW_TEXT), t;
    while ((t = tw.nextNode())) {
      if (t.parentElement.closest("pre, code, button, .btn, [role=button], .actions, .copyfield, .notice, .ui-actions") !== null) continue;
      out.push(t);
    }
    return out;
  }
  function lastSpace(ts, before) {
    for (var k = before[0]; k >= 0; k--) {
      var v = ts[k].nodeValue, end = k === before[0] ? before[1] : v.length;
      for (var i = end - 1; i >= 0; i--) if (/\s/.test(v.charAt(i))) return [k, i];
    }
    return null;
  }
  function fit() {
    glued.forEach(function (g) { if (g[0].nodeValue.charAt(g[1]) === "\u00a0") g[0].nodeValue = g[0].nodeValue.slice(0, g[1]) + " " + g[0].nodeValue.slice(g[1] + 1); });
    glued = [];
    items.forEach(function (li) {
      if (!li.getClientRects().length) return;
      var ts = texts(li);
      if (!ts.length) return;
      var last = ts.length - 1, endAt = [last, ts[last].nodeValue.replace(/\s+$/, "").length];
      var sp = lastSpace(ts, endAt);
      if (!sp) return;
      var prev = lastSpace(ts, sp);
      var width = function (a, b) {
        var s = 0;
        for (var k = a[0]; k <= b[0]; k++) {
          var r = document.createRange();
          r.setStart(ts[k], k === a[0] ? a[1] : 0);
          r.setEnd(ts[k], k === b[0] ? b[1] : ts[k].nodeValue.length);
          [].forEach.call(r.getClientRects(), function (q) { s += q.width; });
        }
        return s;
      };
      var w = width(prev ? [prev[0], prev[1] + 1] : [0, 0], sp) + width([sp[0], sp[1] + 1], endAt) +
        0.3 * parseFloat(getComputedStyle(ts[sp[0]].parentElement).fontSize);
      var cs = getComputedStyle(li);
      var room = li.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (w > 0 && w <= room - 1) {
        var t = ts[sp[0]];
        t.nodeValue = t.nodeValue.slice(0, sp[1]) + "\u00a0" + t.nodeValue.slice(sp[1] + 1);
        glued.push([t, sp[1]]);
      }
    });
  }
  var queued = false;
  function later() { if (!queued) { queued = true; requestAnimationFrame(function () { queued = false; fit(); }); } }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(later);
    items.forEach(function (li) { ro.observe(li); });
  }
  window.addEventListener("resize", later);
})();

(function () {
  "use strict";
  var SEL = "a.btn, a.btn-plain, a.btn-primary, button.btn, button.primary, button.btn-plain";
  var SKIP = ".ui-table, .tile, .c, .menu, .ctxmenu, .tabbar, header.topbar, .msel, nav, .ui-seg, .ui-chips, .hubseg, .segc, .even-rows";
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
  function fit() {
    q = false;
    var bs = document.querySelectorAll(SEL);
    for (var i = 0; i < bs.length; i++) {
      var b = bs[i];
      if (!b.getClientRects().length || b.closest(SKIP) || !/\S\s+\S/.test(b.textContent.trim())) continue;
      var had = b.classList.contains("btn-row");
      if (had) b.classList.remove("btn-row");
      var own = lines(b) > 1;
      if (own) {
        var p = b.parentElement, pr = p.getBoundingClientRect(), cs = getComputedStyle(p);
        var room = pr.width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        var column = /flex$/.test(cs.display) && /^column/.test(cs.flexDirection);
        own = !column && b.getBoundingClientRect().width < room - 1;
      }
      if (own) b.classList.add("btn-row");
      if (own && b.parentElement) b.parentElement.classList.add("has-btn-row");
      if (ro && seen && !seen.has(b.parentElement)) { seen.add(b.parentElement); ro.observe(b.parentElement); }
    }
  }
  function later() { if (!q) { q = true; requestAnimationFrame(fit); } }
  if (window.ResizeObserver) ro = new ResizeObserver(later);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  window.addEventListener("resize", later);
  if (window.MutationObserver) new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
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
    if (ev.key !== "Enter" || ev.isComposing || !t.matches || !t.matches("textarea.oneline")) return;
    ev.preventDefault();
    var f = t.form;
    if (f && f.requestSubmit) f.requestSubmit(); else if (f) f.submit();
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
      st.setProperty("--ubg", cs.backgroundColor);
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(lay); } }
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (t.nodeType === 1 && (t.matches(".mtgbox, .mtgbox-scrim, .cardview, .cardview > .box") ||
          ms[i].type === "childList" && t === document.body)) { later(); return; }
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
    f.classList.add("folded");
    var more = f.scrollHeight > f.clientHeight + 1;
    f.classList.toggle("folded", more);
    b.hidden = !more;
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
  var SEL = ".home .recent, .deckview.scroll .cards";
  function edges(n) {
    var over = n.scrollWidth > n.clientWidth + 0.5 && /(auto|scroll)/.test(getComputedStyle(n).overflowX);
    n.classList.toggle("strip-fade", over);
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
  }
  function run() {
    Array.prototype.forEach.call(document.querySelectorAll(".ui-split.with-panel .ui-drawer"), function (d) {
      if (seen.indexOf(d) < 0) {
        seen.push(d);
        d.addEventListener("scroll", function () { dedges(d); }, { passive: true });
        if (window.ResizeObserver) new ResizeObserver(function () { dedges(d); }).observe(d);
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
        if (window.ResizeObserver) new ResizeObserver(function () { edges(n); }).observe(n);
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
    ["^/install\\?(.*&)?for=skill(&|$)", "Download the skill (ZIP)", "Download skill (ZIP)"],
    ["^/forum(/|$)", "New thread on Archidekt", "New thread"],
    ["^/admin/settings$", "Save Archidekt and Scryfall pacing", "Save pacing"],
    ["^/admin/settings$", "Save deck sync", "Save sync"],
    ["^/history/reports/[^/]+$", "Copy a request for your assistant", "Copy request"],
    ["^/history/models$", "Ask your assistant to change it", "Ask your assistant"],
    ["^/history/reports/[^/]+$", "Copy as Markdown", "Copy Markdown"],
    ["^/decks/\\d+/compare$", "Paste a decklist instead", "Paste a list"],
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
  var held = [], q = false;
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null;
  function later() { if (!q) { q = true; requestAnimationFrame(fit); } }
  function look() {
    var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      var v = t.nodeValue.trim();
      if (!v || held.some(function (h) { return h.t === t; })) continue;
      for (var i = 0; i < mine.length; i++) {
        if (v !== mine[i][1] || !t.parentElement || t.parentElement.closest(HARD)) continue;
        var lead = /^\s*/.exec(t.nodeValue)[0], trail = /\s*$/.exec(t.nodeValue)[0];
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
  }
  function fit() {
    q = false;
    held = held.filter(function (h) { return h.t.isConnected; });
    held.forEach(full);
    var wrap = held.map(function (h) {
      if (!h.t.parentElement.getClientRects().length) return 0;
      return lines(h.t);
    });
    held.forEach(function (h, i) {
      if (wrap[i] > 1) { short(h); h.t.parentElement.setAttribute("data-sw", String(wrap[i])); }
    });
    document.dispatchEvent(new CustomEvent("mtg:short-words", { detail: held.map(function (h) { return h.t.parentElement; }) }));
  }
  look();
  fit();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  if (ro) Array.prototype.forEach.call(document.querySelectorAll(".lbl-em"), function (e) { ro.observe(e); });
  var mq = false;
  if (window.MutationObserver) new MutationObserver(function (recs) {
    if (mq || recs.every(function (r) { return Array.prototype.every.call(r.addedNodes, function (n) { return n.nodeType === 1 && /\bsw-s\b|\bsr-only\b/.test(n.className); }); })) return;
    mq = true;
    requestAnimationFrame(function () { mq = false; var n = held.length; look(); if (held.length !== n) fit(); });
  }).observe(document.body, { childList: true, subtree: true });
})();
