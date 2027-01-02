(function () {
  "use strict";
  if (window.MtgLayers) return;
  var app = document.body.classList.contains("app");
  var native = window.MtgNative || null;
  var mode;
  if (app && native && typeof native.backKey === "function") mode = "key";
  else if (!app && typeof window.CloseWatcher === "function" && /Android/i.test(navigator.userAgent || "")) mode = "watcher";
  else mode = "history";
  var stack = [];
  var owned = false, pending = false, landing = false, waiting = [];
  function phoneLike() {
    return app || (window.matchMedia && (window.matchMedia("(max-width: 599.98px)").matches ||
      window.matchMedia("(max-width: 1279.98px) and ((pointer: coarse) or (hover: none))").matches));
  }
  function entries() { return mode === "history" && phoneLike(); }
  function wantsEntry() { return stack.some(function (l) { return l.entry; }); }
  function top() { return stack.length ? stack[stack.length - 1] : null; }
  function tell() {
    if (native && typeof native.layer === "function") { try { native.layer(stack.length > 0); } catch (e) {  } }
    placeSoon();
  }
  function pageState() {
    var s = history.state, out = {};
    if (s && typeof s === "object") for (var k in s) if (k !== "mtglayer") out[k] = s[k];
    return out;
  }
  function push() {
    var s = pageState();
    s.mtglayer = 1;
    try { history.pushState(s, ""); owned = true; } catch (e) { owned = false; }
  }
  function flush() {
    var list = waiting;
    waiting = [];
    list.forEach(function (go) { go(); });
  }
  function settled(go) {
    if (!pending) { go(); return; }
    waiting.push(go);
    setTimeout(function () {
      var at = waiting.indexOf(go);
      if (at >= 0) { waiting.splice(at, 1); go(); }
    }, 1500);
  }
  function drop(layer) {
    var at = stack.indexOf(layer);
    if (at < 0) return false;
    stack.splice(at, 1);
    if (layer.watcher) { try { layer.watcher.destroy(); } catch (e) {  } layer.watcher = null; }
    tell();
    return true;
  }
  function open(spec) {
    var layer = { name: (spec && spec.name) || "layer", close: spec.close, entry: !(spec && spec.entry === false), watcher: null };
    stack.push(layer);
    if (mode === "watcher") {
      try {
        var w = new window.CloseWatcher();
        w.onclose = function () { layer.watcher = null; fromBack(layer); };
        layer.watcher = w;
      } catch (e) { layer.watcher = null; }
    } else if (entries() && layer.entry && !owned) {
      if (!pending) push();
    }
    tell();
    return layer;
  }
  function release(layer, then) {
    if (!layer || !drop(layer)) { if (then) then(); return; }
    if (!owned || wantsEntry()) { if (then) then(); return; }
    owned = false;
    pending = true;
    if (then) settled(then);
    try { history.back(); } catch (e) { pending = false; flush(); }
  }
  function fromBack(layer) {
    if (!drop(layer)) return;
    layer.close(true);
  }
  function backKey() {
    var t = top();
    if (!t) return false;
    if (mode === "history") t.close(false); else fromBack(t);
    return true;
  }
  window.addEventListener("popstate", function (e) {
    if (pending) {
      pending = false;
      landing = true;
      setTimeout(function () { landing = false; }, 0);
      if (wantsEntry() && !owned && entries()) push();
      flush();
      return;
    }
    if (mode !== "history") return;
    if (owned) {
      owned = false;
      var t = top();
      if (t) fromBack(t);
      if (wantsEntry() && entries()) push();
      return;
    }
    if (e.state && e.state.mtglayer) {
      pending = true;
      try { history.back(); } catch (err) { pending = false; }
    }
  });
  if (history.state && history.state.mtglayer) {
    var kept = pageState();
    try { history.replaceState(Object.keys(kept).length ? kept : null, "", location.href); } catch (e) {  }
  }
  var NOTES = ".deck-toast, .cards-toast";
  var PANELS = [".msel-list", ".pickm[open] > .pickm-pop", ".suggest-list", ".ctxmenu", ".mtgbox-scrim > .mtgbox",
    ".printpick.open .ppbox", ".addsheet.open .box", ".picker .pickbox", ".sp-filters.open", ".cardview.open .box",
    "details[open] > .menu"];
  var HOLDS = "a[href], button, input:not([type=hidden]), select, textarea, summary, [role=menuitem], [role=option]";
  var PICTURES = ", img, .ph";
  var LEAST = 72, GAP = 8, room = 0, moved = null, soon = false, late = null, held = null, nudged = [];
  function drawn(e) { return e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden"; }
  function panel() {
    for (var i = 0; i < PANELS.length; i++) {
      var all = Array.prototype.filter.call(document.querySelectorAll(PANELS[i]), drawn);
      if (all.length) return all[all.length - 1];
    }
    return null;
  }
  function says(e) {
    return Array.prototype.some.call(e.childNodes, function (n) { return n.nodeType === 3 && /\S/.test(n.data); });
  }
  function scrolls(e) {
    return e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY);
  }
  function holders(p, what) {
    var out = new Set();
    Array.prototype.forEach.call(p.querySelectorAll("*"), function (c) {
      if (!(c.matches(what) || says(c)) || !drawn(c)) return;
      var at = c;
      for (var e = c.parentElement; e; e = e.parentElement) {
        if (scrolls(e)) at = e;
        if (e === p) break;
      }
      out.add(at);
    });
    return Array.from(out).map(function (e) { return e.getBoundingClientRect(); });
  }
  function free(w, h, from, taken) {
    var bar = document.querySelector("header.topbar"), first = Math.max(GAP, (bar ? bar.getBoundingClientRect().bottom : 0) + GAP);
    var best = null, far = Infinity;
    function tryAt(x, y) {
      var d = Math.abs(x - from.left) + Math.abs(y - from.top);
      if (d >= far) return;
      for (var i = 0; i < taken.length; i++) {
        var r = taken[i];
        if (x < r.right + GAP / 2 && x + w > r.left - GAP / 2 && y < r.bottom + GAP / 2 && y + h > r.top - GAP / 2) return;
      }
      best = { left: x, top: y };
      far = d;
    }
    tryAt(from.left, from.top);
    if (best) return best;
    var lastX = Math.max(from.left, window.innerWidth - w - GAP);
    for (var y = from.top; y >= first; y -= GAP) {
      tryAt(from.left, y);
      for (var x = GAP; x <= lastX; x += GAP) tryAt(x, y);
    }
    return best;
  }
  function putBack() {
    if (room) {
      room = 0;
      document.documentElement.classList.remove("toast-room");
      document.documentElement.style.removeProperty("--toast-room");
    }
    if (moved) {
      Object.keys(moved.set).forEach(function (k) { if (moved.el.style[k] === moved.set[k]) moved.el.style[k] = moved.was[k]; });
      moved = null;
    }
  }
  function lift(p, edge) {
    if (!p.matches(".ctxmenu, details[open] > .menu, .suggest-list, .msel-list, .pickm-pop")) return;
    var r = p.getBoundingClientRect();
    if (r.bottom <= edge) return;
    moved = { el: p, was: {}, set: {} };
    var give = function (k, v) { moved.was[k] = p.style[k]; p.style[k] = v; moved.set[k] = p.style[k]; };
    var least = p.matches(".suggest-list") ? 0 : Math.min(p.scrollHeight, 240, edge - GAP);
    give("maxHeight", Math.max(edge - Math.max(GAP, r.top), least) + "px");
    give("overflowY", "auto");
    var over = p.getBoundingClientRect().bottom - edge;
    if (over > 0) give("translate", "0 " + -over + "px");
  }
  function makeRoom(p, edge) {
    room = Math.ceil(window.innerHeight - edge);
    document.documentElement.style.setProperty("--toast-room", room + "px");
    document.documentElement.classList.add("toast-room");
    lift(p, edge);
  }
  function keepSeen(on, p) {
    var was = [];
    for (var e = on.parentElement; e; e = e.parentElement) {
      was.push([e, e.scrollTop]);
      if (e === p) break;
    }
    on.scrollIntoView({ block: "nearest" });
    was.forEach(function (w) {
      if (w[0].scrollTop === w[1]) return;
      var known = nudged.filter(function (n) { return n.el === w[0] && n.to === w[1]; })[0];
      if (known) known.to = w[0].scrollTop; else nudged.push({ el: w[0], from: w[1], to: w[0].scrollTop });
    });
  }
  function at(n, spot) {
    n.style.right = "auto";
    n.style.bottom = "auto";
    n.style.left = spot.left + "px";
    n.style.top = spot.top + "px";
  }
  function plain(n) { ["left", "right", "top", "bottom", "maxHeight", "width"].forEach(function (k) { n.style[k] = ""; }); }
  function warn(n, msg) {
    if (!n.classList.contains("error") || msg.querySelector("svg")) return;
    var held = document.createElement("span");
    held.innerHTML = "<svg class='i bad' viewBox='0 0 24 24' aria-hidden='true'><circle cx='12' cy='12' r='9'/><path d='M12 7v6M12 16.5v.5'/></svg>";
    msg.insertBefore(held.firstChild, msg.firstChild);
  }
  function side() {
    var bar = document.querySelector(".tabbar"), r = bar && drawn(bar) ? bar.getBoundingClientRect() : null;
    return r && r.left <= 0 && r.height > window.innerHeight / 2 && r.width < window.innerWidth / 2 ? r.right : 0;
  }
  function shape(n) {
    var msg = n.querySelector(":scope > .msg"), acts = n.querySelector(":scope > .acts");
    if (!msg) return;
    warn(n, msg);
    n.classList.remove("flow", "lines");
    n.style.removeProperty("--rise");
    n.classList.toggle("acts-beside", !!acts);
    var line = parseFloat(getComputedStyle(msg).lineHeight) || 20;
    if (acts) n.classList.toggle("acts-beside", msg.getBoundingClientRect().height < 1.5 * line && msg.scrollWidth <= msg.clientWidth + 1);
    n.classList.toggle("lines", !n.classList.contains("acts-beside") && msg.scrollHeight > 1.5 * line);
    if (acts) {
      var short = Math.min(3 * line, msg.scrollHeight) - msg.clientHeight, whole = Math.ceil(n.offsetHeight + short) + 2;
      var most = Math.floor(Math.min(window.innerHeight * 0.8, window.innerHeight - (parseFloat(getComputedStyle(n).bottom) || 0) - GAP));
      if (short > 1) n.style.setProperty("--rise", Math.min(whole, most) + "px");
    }
  }
  function ends(n) {
    var msg = n.querySelector(":scope > .msg");
    if (!msg) return;
    var line = parseFloat(getComputedStyle(msg).lineHeight) || 20;
    if (msg.scrollHeight > msg.clientHeight + 1 && msg.clientHeight < (window.innerHeight < 480 && n.querySelectorAll(".acts > *").length === 1 ? 1.4 : 3) * line) n.classList.add("flow");
    if (!msg.mtgEnds) msg.mtgEnds = edges(msg); else msg.mtgEnds();
  }
  function place() {
    soon = false;
    var notes = Array.prototype.filter.call(document.querySelectorAll(NOTES), drawn);
    var p = notes.length ? panel() : null;
    watch(notes, p);
    if (!notes.length) {
      putBack();
      nudged.forEach(function (n) { if (n.el.scrollTop === n.to) n.el.scrollTop = n.from; });
      nudged = [];
      return;
    }
    var kept = [], read = [];
    if (p) {
      [p].concat(Array.prototype.slice.call(p.querySelectorAll("*"))).forEach(function (e) { if (e.scrollTop > 0) kept.push([e, e.scrollTop]); });
    }
    putBack();
    var box = p && p.getBoundingClientRect(), edge = window.innerHeight - GAP;
    notes.forEach(function (n) {
      [n, n.querySelector(":scope > .msg")].forEach(function (e) { if (e && e.scrollTop > 0) read.push([e, e.scrollTop]); });
    });
    notes.forEach(plain);
    notes.forEach(shape);
    var sizes = notes.map(function (n) { return n.getBoundingClientRect(); });
    function freeOf(taken, cap) {
      var done = [], spots = [];
      for (var i = 0; i < notes.length; i++) {
        var r = sizes[i], h = Math.min(r.height, cap || r.height), spot = free(r.width, h, { left: r.left, top: r.bottom - h }, done.concat(taken));
        if (!spot) return null;
        spot.max = h < r.height ? h + "px" : "";
        spots.push(spot);
        done.push({ left: spot.left, top: spot.top, right: spot.left + r.width, bottom: spot.top + h });
      }
      return spots;
    }
    var typed = document.activeElement, field = [], under = 0;
    if (typed && typed.matches("input, textarea") && drawn(typed) && !(p && p.contains(typed))) field = [typed.getBoundingClientRect()];
    var spots = freeOf(field.concat(box ? [box] : []));
    if (!spots && p) spots = freeOf(field.concat(holders(p, HOLDS + PICTURES))) || freeOf(field.concat(holders(p, HOLDS)));
    if (!spots && field.length) {
      var small = window.innerHeight / 2 / notes.length - GAP;
      var fit = function (taken) { for (var cap = small; !spots && cap >= LEAST; cap -= GAP) spots = freeOf(taken, cap); };
      fit(field.concat(box ? [box] : []));
      if (!spots && p && p.matches(".suggest-list") && box.top >= field[0].bottom - GAP) {
        under = sizes[0].bottom - box.top - 120;
        if (under < notes.length * (LEAST + GAP)) under = 0;
      }
      if (!under) fit(field);
    }
    if (p) notes.forEach(function (n, i) { n.style.width = sizes[i].width + "px"; });
    if (spots) {
      notes.forEach(function (n, i) {
        n.style.maxHeight = spots[i].max;
        if (spots[i].left !== sizes[i].left || spots[i].top !== sizes[i].top) at(n, spots[i]);
      });
    } else {
      var foot = p && !under ? edge : sizes[0].bottom;
      var share = under ? under : p ? Math.min(window.innerHeight / 2, Math.max(window.innerHeight - 248, window.innerHeight / 3)) : foot;
      var most = Math.max(LEAST, (share - GAP * notes.length) / notes.length);
      notes.forEach(function (n, i) {
        var h = Math.min(sizes[i].height, most);
        if (h < sizes[i].height) n.style.maxHeight = h + "px";
        at(n, { left: sizes[i].left, top: foot - h });
        foot -= h + GAP;
      });
      if (p) edge = foot;
    }
    notes.forEach(ends);
    read.forEach(function (r) { r[0].scrollTop = r[1]; });
    var on = document.activeElement, seen = false;
    if (p && on && on !== p && p.contains(on)) {
      kept.forEach(function (k) { if (k[0].scrollTop !== k[1]) k[0].scrollTop = k[1]; });
      var o = on.getBoundingClientRect(), b = p.getBoundingClientRect();
      seen = o.bottom <= Math.min(b.bottom, window.innerHeight) && o.top >= Math.max(b.top, 0);
    }
    if (edge < window.innerHeight - GAP) makeRoom(p, edge);
    kept.forEach(function (k) { if (k[0].scrollTop !== k[1]) k[0].scrollTop = k[1]; });
    if (room && seen) keepSeen(on, p);
  }
  function placeSoon() {
    if (!soon) { soon = true; requestAnimationFrame(place); }
    clearTimeout(late);
    late = setTimeout(place, 350);
  }
  function watch(notes, p) {
    if (!window.ResizeObserver || !window.MutationObserver) return;
    var typing = notes.length && document.activeElement && document.activeElement.closest(".suggest");
    var now = notes.length ? notes.concat(p ? [p] : [], typing ? [typing] : []) : [];
    if (held && held.list.length === now.length && held.list.every(function (e, i) { return e === now[i]; })) return;
    if (held) { held.seen.disconnect(); held.grown.disconnect(); }
    held = null;
    if (!now.length) return;
    var first = true, high = now.map(function (e) { return e.offsetHeight; });
    held = {
      list: now,
      seen: new ResizeObserver(function () { 
        var same = first && now.every(function (e, i) { return e.offsetHeight === high[i]; });
        first = false;
        if (!same) placeSoon();
      }),
      grown: new MutationObserver(placeSoon)
    };
    now.forEach(function (e) { held.seen.observe(e); });
    if (p) held.grown.observe(p, { childList: true, subtree: true });
    if (typing) held.grown.observe(typing, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "class"] });
  }
  if (window.MutationObserver) new MutationObserver(function (list) {
    if (document.querySelector(NOTES) || room || list.some(function (m) { return Array.prototype.some.call(m.removedNodes, function (n) { return n.matches && n.matches(NOTES); }); })) place();
  }).observe(document.body, { childList: true });
  document.addEventListener("focusin", function () { if (document.querySelector(NOTES)) placeSoon(); });
  window.addEventListener("scroll", function () {
    var on = document.activeElement;
    if (!on || !on.matches("input, textarea") || !document.querySelector(NOTES)) return;
    clearTimeout(late);
    late = setTimeout(place, 150);
  }, { passive: true });
  window.addEventListener("resize", function () { if (document.querySelector(NOTES)) placeSoon(); });
  var ROWS = "a, button, label, [role^=menuitem], [role=option]";
  function clip(list) {
    if (list.mtgClip && list.style.maxHeight === list.mtgClip.set) list.style.maxHeight = list.mtgClip.was;
    list.mtgClip = null;
    if (!list.matches(".ctxmenu, .msel-list, .suggest-list, .pickm-pop") || list.scrollHeight <= list.clientHeight + 1) return;
    var top = list.getBoundingClientRect().top, end = top + list.clientTop + list.clientHeight, last = null;
    Array.prototype.forEach.call(list.querySelectorAll(ROWS), function (r) {
      var q = r.getBoundingClientRect(), at = q.top + list.scrollTop, cutAt = at + q.height * 0.75;
      if (q.height && cutAt <= end && (!last || cutAt > last)) last = cutAt;
    });
    if (!last || last - top < list.clientHeight / 2) return;
    var was = list.style.maxHeight, cs = getComputedStyle(list);
    list.style.maxHeight = Math.round(last - top - (cs.boxSizing === "border-box" ? 0 : px(cs.paddingTop) + px(cs.paddingBottom) + 2 * list.clientTop)) + "px";
    list.mtgClip = { was: was, set: list.style.maxHeight };
  }
  function px(v) { return parseFloat(v) || 0; }
  function edges(list) {
    clip(list);
    function mark() {
      list.classList.toggle("more-start", list.scrollTop > 1);
      list.classList.toggle("more-end", list.scrollTop + list.clientHeight < list.scrollHeight - 1);
    }
    list.addEventListener("scroll", mark, { passive: true });
    if (window.ResizeObserver) new ResizeObserver(mark).observe(list);
    mark();
    return function () { clip(list); mark(); };
  }
  function cut(s) {
    var hold = s.querySelector && s.querySelector(":scope > .bxhold, :scope > .shut > .hold, :scope > .xhold");
    if (!hold) return;
    var by = s.scrollTop, x = hold.firstElementChild, h = s.querySelector("h2, h3");
    if (by > 0 && x && h && !hold.matches(".hold")) {
      var top = s.getBoundingClientRect().top, g = document.createRange();
      var low = x.getBoundingClientRect().bottom - top + 0.25 * parseFloat(getComputedStyle(document.documentElement).fontSize);
      g.selectNodeContents(h);
      Array.prototype.forEach.call(g.getClientRects(), function (r) {
        var from = r.top - top + s.scrollTop, to = r.bottom - top + s.scrollTop;
        if (from < low && to > low && r.right <= x.getBoundingClientRect().left + 1) by = Math.min(by, s.scrollTop - (to - low));
      });
    }
    hold.style.setProperty("--roll", Math.max(0, s.scrollTop) + "px");
    hold.style.setProperty("--cut", Math.max(0, by) + "px");
  }
  document.addEventListener("scroll", function (e) { cut(e.target); }, { capture: true, passive: true });
  window.MtgLayers = {
    edges: edges, cut: cut, side: side,
    room: function () { return room; },
    open: open, release: release, settled: settled, top: top, mode: mode,
    backPending: function () { return pending || landing; },
    inFlight: function () { return pending; },
    landing: function () { return landing; },
    isOpen: function (except) { return stack.some(function (l) { return l.name !== except; }); },
    backKey: backKey
  };
  window.MtgBackKey = backKey;
})();
