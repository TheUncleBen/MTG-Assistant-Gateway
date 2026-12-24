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
  var GAP = 8, room = 0, moved = null, soon = false, late = null, held = null;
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
  function holders(p) {
    var out = new Set();
    Array.prototype.forEach.call(p.querySelectorAll("*"), function (c) {
      if (!(c.matches(HOLDS) || says(c)) || !drawn(c)) return;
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
      if (moved.el.style.top === moved.setTop) moved.el.style.top = moved.top;
      if (moved.el.style.maxHeight === moved.setMax) moved.el.style.maxHeight = moved.max;
      moved = null;
    }
  }
  function makeRoom(p, edge) {
    room = Math.ceil(window.innerHeight - edge);
    document.documentElement.style.setProperty("--toast-room", room + "px");
    document.documentElement.classList.add("toast-room");
    if (!p.classList.contains("ctxmenu")) return;
    var r = p.getBoundingClientRect();
    if (r.bottom <= edge) return;
    moved = { el: p, top: p.style.top, max: p.style.maxHeight };
    p.style.top = Math.max(GAP, Math.min(r.top, edge - Math.min(p.scrollHeight, 240))) + "px";
    p.style.maxHeight = (edge - parseFloat(p.style.top)) + "px";
    moved.setTop = p.style.top;
    moved.setMax = p.style.maxHeight;
  }
  function at(n, spot) {
    n.style.right = "auto";
    n.style.bottom = "auto";
    n.style.left = spot.left + "px";
    n.style.top = spot.top + "px";
  }
  function plain(n) { ["left", "right", "top", "bottom", "maxHeight", "width"].forEach(function (k) { n.style[k] = ""; }); }
  function place() {
    soon = false;
    var notes = Array.prototype.filter.call(document.querySelectorAll(NOTES), drawn);
    var p = notes.length ? panel() : null;
    watch(notes, p);
    if (!notes.length) { putBack(); return; }
    var kept = [];
    if (p) {
      [p].concat(Array.prototype.slice.call(p.querySelectorAll("*"))).forEach(function (e) { if (e.scrollTop > 0) kept.push([e, e.scrollTop]); });
    }
    putBack();
    var done = [], box = p && p.getBoundingClientRect(), controls = null, edge = window.innerHeight - GAP;
    notes.forEach(function (n) {
      plain(n);
      var r = n.getBoundingClientRect();
      if (p && r.width) n.style.width = r.width + "px";
      var spot = free(r.width, r.height, r, done.concat(box ? [box] : []));
      if (!spot && p) {
        controls = controls || holders(p);
        spot = free(r.width, r.height, r, done.concat(controls));
      }
      if (spot) {
        if (spot.left !== r.left || spot.top !== r.top) at(n, spot);
        done.push(n.getBoundingClientRect());
        return;
      }
      if (!p) return;
      var h = Math.min(r.height, window.innerHeight / 2 - GAP);
      if (h < r.height) n.style.maxHeight = h + "px";
      at(n, { left: r.left, top: edge - h });
      edge -= h + GAP;
      done.push(n.getBoundingClientRect());
    });
    var on = document.activeElement, seen = false;
    if (p && on && on !== p && p.contains(on)) {
      kept.forEach(function (k) { if (k[0].scrollTop !== k[1]) k[0].scrollTop = k[1]; });
      var o = on.getBoundingClientRect(), b = p.getBoundingClientRect();
      seen = o.bottom <= Math.min(b.bottom, window.innerHeight) && o.top >= Math.max(b.top, 0);
    }
    if (edge < window.innerHeight - GAP) makeRoom(p, edge);
    kept.forEach(function (k) { if (k[0].scrollTop !== k[1]) k[0].scrollTop = k[1]; });
    if (room && seen) on.scrollIntoView({ block: "nearest" });
  }
  function placeSoon() {
    if (!soon) { soon = true; requestAnimationFrame(place); }
    clearTimeout(late);
    late = setTimeout(place, 350);
  }
  function watch(notes, p) {
    if (!window.ResizeObserver || !window.MutationObserver) return;
    var now = notes.length ? notes.concat(p ? [p] : []) : [];
    if (held && held.list.length === now.length && held.list.every(function (e, i) { return e === now[i]; })) return;
    if (held) { held.seen.disconnect(); held.grown.disconnect(); }
    held = null;
    if (!now.length) return;
    var first = true;
    held = {
      list: now,
      seen: new ResizeObserver(function () { if (first) { first = false; return; } placeSoon(); }),
      grown: new MutationObserver(placeSoon)
    };
    now.forEach(function (e) { held.seen.observe(e); });
    if (p) held.grown.observe(p, { childList: true, subtree: true });
  }
  if (window.MutationObserver) new MutationObserver(function (list) {
    if (document.querySelector(NOTES) || room || list.some(function (m) { return Array.prototype.some.call(m.removedNodes, function (n) { return n.matches && n.matches(NOTES); }); })) place();
  }).observe(document.body, { childList: true });
  window.addEventListener("resize", function () { if (document.querySelector(NOTES)) placeSoon(); });
  window.MtgLayers = {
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
