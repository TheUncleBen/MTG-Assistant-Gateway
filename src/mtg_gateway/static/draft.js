(function () {
  "use strict";
  var DAYS = 14 * 24 * 3600 * 1000;
  function who() {
    var w = document.querySelector("header.topbar [data-who]");
    return (w && w.getAttribute("data-who")) || "";
  }
  function keyOf(key) { return "mtg_draft:" + who() + ":" + key; }
  function read(key) {
    try {
      var raw = localStorage.getItem(keyOf(key));
      if (!raw) return null;
      var d = JSON.parse(raw);
      if (!d || typeof d !== "object" || !d.at || Date.now() - d.at > DAYS) { drop(key); return null; }
      return d;
    } catch (e) { return null; }
  }
  function write(key, d) {
    try { localStorage.setItem(keyOf(key), JSON.stringify(d)); } catch (e) {  }
  }
  function drop(key) {
    try { localStorage.removeItem(keyOf(key)); } catch (e) {  }
  }
  var KEEP = 30 * 60 * 1000;
  function session() {
    var i = document.querySelector("input[name=csrf]"), v = i ? i.value : "", n = 5381, half = v.length / 2;
    for (var k = 0; k < half; k++) n = (n * 33 + (parseInt(v[k], 16) ^ parseInt(v[k + half], 16))) % 2147483647;
    return v ? n : 0;
  }
  function fields(root) {
    var out = [];
    var all = root.querySelectorAll("input[name], textarea[name], select[name]");
    for (var i = 0; i < all.length; i++) {
      var f = all[i], t = (f.type || "").toLowerCase();
      if (t === "password" || t === "file" || t === "hidden" || t === "submit" || t === "button") continue;
      if (f.name === "csrf") continue;
      out.push(f);
    }
    return out;
  }
  function values(root) {
    var v = {};
    fields(root).forEach(function (f) {
      var t = (f.type || "").toLowerCase();
      if (t === "checkbox") v[f.name] = f.checked ? "1" : "";
      else if (t === "radio") { if (f.checked) v[f.name] = f.value; }
      else v[f.name] = f.value;
    });
    return v;
  }
  function hasText(v) {
    return Object.keys(v).some(function (k) { return typeof v[k] === "string" && v[k].trim() && !/^(0|1)$/.test(v[k]) && v[k].length > 1; });
  }
  function restore(root, v, base) {
    var touched = false;
    fields(root).forEach(function (f) {
      if (!(f.name in v) || (base && f.type !== "radio" && v[f.name] === base[f.name])) return;
      var t = (f.type || "").toLowerCase();
      if (t === "checkbox") { if (f.checked !== (v[f.name] === "1")) { f.checked = v[f.name] === "1"; touched = true; } }
      else if (t === "radio") { if (f.value === v[f.name] && !f.checked) { f.checked = true; touched = true; } }
      else if (f.tagName === "SELECT") {
        if (f.value !== v[f.name] && Array.prototype.some.call(f.options, function (o) { return o.value === v[f.name]; })) {
          f.value = v[f.name]; touched = true;
          if (window.MtgSelect && window.MtgSelect.refresh) window.MtgSelect.refresh(f);
        }
      } else if (f.value !== v[f.name]) { f.value = v[f.name]; touched = true; }
    });
    if (touched) root.dispatchEvent(new Event("input", { bubbles: true }));
    return touched;
  }
  var BACK = "mtg_draft_back";
  function sentBack() {
    var at = 0;
    try { at = Number(sessionStorage.getItem(BACK)) || 0; sessionStorage.removeItem(BACK); } catch (e) { at = 0; }
    return at > 0 && Date.now() - at < 2 * 60 * 1000;
  }
  var cameBack = /[?&]draft=1(&|$)/.test(location.search) || sentBack();
  window.addEventListener("pageshow", function (e) {
    if (e.persisted) { try { sessionStorage.removeItem(BACK); } catch (err) {  } }
  });
  var SENT = "mtg_draft_sent", NEAR = 1000;
  function markOf(v) {
    var text = JSON.stringify(Object.keys(v).sort().map(function (k) { return [k, plain(v[k])]; })), n = 5381;
    for (var i = 0; i < text.length; i++) n = ((n * 33) ^ text.charCodeAt(i)) >>> 0;
    return text.length + ":" + n.toString(36);
  }
  function without(u) { return String(u || "").split("#")[0]; }
  function answerTo(s) {
    return !!s.at && !!window.performance && Math.abs(Date.now() - performance.now() - s.at) < NEAR;
  }
  function taken(s) {
    var nav = performance.getEntriesByType ? performance.getEntriesByType("navigation")[0] : null;
    var asked = s.get || (nav && nav.redirectCount > 0) || without(location.href) !== without(s.to);
    return asked && !(nav && nav.responseStatus >= 400) && !/[?&]err=/.test(location.search);
  }
  function arrived() {
    try {
      var s = JSON.parse(sessionStorage.getItem(SENT) || "null");
      if (!s || !who() || !session() || offers()) return;
      sessionStorage.removeItem(SENT);
      if (s.by !== session() || cameBack || !answerTo(s)) return;
      var d = JSON.parse(localStorage.getItem(s.key) || "null");
      if (!d || !d.v || markOf(d.v) !== s.mark) return;
      if (taken(s)) { localStorage.removeItem(s.key); return; }
      delete d.sent; delete d.by;
      localStorage.setItem(s.key, JSON.stringify(d));
    } catch (e) {  }
  }
  function offers() { return !!document.querySelector("a[href*='draft=1']"); }
  var NEWER = " The saved version was changed in another place after you typed this: Discard shows it.";
  var MAYBE = " The saved version may be newer: Discard shows it.";
  var UNSENT = "Your unsent draft is back.";
  var UNKNOWN = "Your draft is back. It was sent, but no answer came, so look first whether it arrived.";
  function note(root, key, own, said, discarded) {
    var old = root.querySelector(":scope > .draft-note");
    if (old) old.remove();
    var p = document.createElement("p");
    p.className = "notice info draft-note";
    p.setAttribute("role", "status");
    var text = document.createElement("span");
    text.textContent = said;
    var btn = document.createElement("button");
    btn.type = "button"; btn.className = "btn small"; btn.textContent = "Discard";
    p.appendChild(text); p.appendChild(btn);
    var gone = function () { if (p.parentNode) p.remove(); root.removeEventListener("input", onInput); };
    var onInput = function (e) { if (e.target !== root) gone(); };
    btn.addEventListener("click", function () {
      drop(key);
      root.removeEventListener("input", onInput);
      discarded();
      restore(root, own);
      drop(key);
      gone();
      var first = fields(root)[0];
      if (first) first.focus();
    });
    root.addEventListener("input", onInput);
    root.insertBefore(p, root.firstChild);
  }
  function seenIn(root) { return root.querySelector("input[type=hidden][name=seen]"); }
  function stored(root) {
    var f = seenIn(root), was = {};
    if (f) { try { return JSON.parse(f.value) || null; } catch (e) { return null; } }
    fields(root).forEach(function (x) {
      var h = root.querySelector("input[type=hidden][name='was_" + x.name + "']");
      if (h) was[x.name] = x.type === "checkbox" && h.value === "0" ? "" : h.value;
    });
    return Object.keys(was).length ? was : null;
  }
  function plain(x) { return x === null || x === undefined ? "" : (typeof x === "object" ? JSON.stringify(x) : String(x)).replace(/\r\n/g, "\n").trim(); }
  function newer(v, was, now, own) {
    return Object.keys(v).filter(function (k) {
      return k in own && k in was && k in now && plain(v[k]) !== plain(was[k]) && plain(now[k]) !== plain(was[k]) && plain(v[k]) !== plain(own[k]);
    });
  }
  function unfold(root, own) {
    Object.keys(own).forEach(function (k) {
      var f = root.querySelector("[name='" + k.replace(/['\\]/g, "\\$&") + "']");
      if (!f || plain(values(root)[k]) === plain(own[k])) return;
      for (var d = f.closest("details"); d && root.contains(d); d = d.parentElement && d.parentElement.closest("details")) d.open = true;
    });
  }
  function keep(root, key, filled) {
    if (!root || !key) return null;
    var h = root.__draft;
    var d = read(key);
    if (h && h.key === key && (!d || markOf(d.v || {}) === markOf(values(root)))) return h;
    var restored = false, more = null, base = filled ? values(root) : stored(root), shown = base;
    var hidden = seenIn(root), seen = hidden ? hidden.value : "", now = seen;
    if (h) {
      h.key = key;
      h.more = null;
      h.wrote = "";
      h.base = base;
      h.seen = seen;
      var shownNote = root.querySelector(":scope > .draft-note");
      if (shownNote) shownNote.remove();
    }
    if (d) {
      var ended = !!d.sent && !!d.by && !!session() && d.by !== session() && Date.now() - d.sent < KEEP;
      var lost = !!d.sent && !cameBack && !ended;
      more = d.more || null;
      var own = values(root), old = base && d.base ? newer(d.v, d.base, base, own) : [];
      if (old.length) {
        base = Object.assign({}, base);
        old.forEach(function (k) { base[k] = d.base[k]; });
        if (hidden && d.seen) hidden.value = seen = d.seen;
        if (h) { h.base = base; h.seen = seen; }
      }
      if (h) { h.more = more; h.wrote = markOf(d.v || {}); }
      restored = restore(root, d.v, d.base);
      var said = (lost ? UNKNOWN : UNSENT) + (old.length ? NEWER : base && !d.base ? MAYBE : "");
      if (restored) unfold(root, own);
      if (restored) note(root, key, own, said, function () {
        root.__draft.base = shown;
        root.__draft.seen = now;
        root.__draft.more = null;
        if (hidden) hidden.value = now;
        told(root);
      });
    }
    if (h) { h.restored = restored; if (restored) told(root); return h; }
    var save = function () {
      var v = values(root);
      if (!hasText(v)) { drop(h.key); return; }
      var d = { at: Date.now(), v: v, base: h.base, seen: h.seen };
      if (h.more) d.more = h.more;
      h.wrote = markOf(v);
      write(h.key, d);
    };
    h = {
      key: key, base: base, seen: seen, restored: restored, more: restored ? more : null, wrote: restored ? markOf(d.v || {}) : "", save: save,
      clear: function () { drop(h.key); },
      mark: function () { return h.wrote || markOf(values(root)); },
      accepted: function (mark) { dropSent(h.key, mark); }
    };
    root.addEventListener("input", save);
    root.addEventListener("change", save);
    if (root.tagName === "FORM") root.addEventListener("submit", function (e) {
      setTimeout(function () {
        if (e.defaultPrevented) return;
        var cur = read(h.key), mark = h.mark();
        if (!cur || markOf(cur.v || {}) !== mark) return;
        cur.sent = Date.now();
        cur.by = session();
        write(h.key, cur);
        sentOut({ key: keyOf(h.key), by: cur.by, at: cur.sent, mark: mark, to: goes(root), get: /^(get)?$/i.test(root.getAttribute("method") || "") });
      }, 0);
    });
    root.__draft = h;
    return h;
  }
  function goes(form) { return new URL(form.getAttribute("action") || "", location.href).href; }
  function sentOut(s) {
    try { sessionStorage.setItem(SENT, JSON.stringify(s)); } catch (e) {  }
  }
  function dropSent(key, mark) {
    var d = read(key);
    if (d && markOf(d.v || {}) === mark) drop(key);
  }
  function told(root) { root.dispatchEvent(new CustomEvent("mtg:draft-back", { bubbles: true })); }
  document.addEventListener("submit", function (e) {
    if (!offers() || e.target.hasAttribute("data-draft")) return;
    setTimeout(function () {
      if (e.defaultPrevented) return;
      try {
        var s = JSON.parse(sessionStorage.getItem(SENT) || "null");
        if (s) { s.at = Date.now(); s.to = goes(e.target); sentOut(s); }
      } catch (err) {  }
    }, 0);
  });
  function all() {
    arrived();
    var marked = document.querySelectorAll("[data-draft]");
    for (var i = 0; i < marked.length; i++) keep(marked[i], marked[i].getAttribute("data-draft"));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  window.MtgDraft = { keep: keep, clear: drop, accepted: dropSent, read: read, cameBack: cameBack };
})();
