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
  var SENT = "mtg_draft_sent";
  function arrived() {
    try {
      var s = JSON.parse(sessionStorage.getItem(SENT) || "null");
      if (!s || !who() || !session() || document.querySelector("a[href*='draft=1']")) return;
      sessionStorage.removeItem(SENT);
      if (s.by === session() && !cameBack) localStorage.removeItem(s.key);
    } catch (e) {  }
  }
  var NEWER = " The saved version was changed in another place after you typed this: Discard shows it.";
  var MAYBE = " The saved version may be newer: Discard shows it.";
  function note(root, key, own, more, discarded) {
    var old = root.querySelector(":scope > .draft-note");
    if (old) old.remove();
    var p = document.createElement("p");
    p.className = "notice info draft-note";
    p.setAttribute("role", "status");
    var text = document.createElement("span");
    text.textContent = "Your unsent draft is back." + more;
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
  function keep(root, key, filled) {
    if (!root || !key) return null;
    var h = root.__draft;
    if (h && h.key === key) return h;
    var d = read(key), restored = false, base = filled ? values(root) : stored(root), shown = base;
    var hidden = seenIn(root), seen = hidden ? hidden.value : "", now = seen;
    if (h) {
      h.key = key;
      h.base = base;
      h.seen = seen;
      var said = root.querySelector(":scope > .draft-note");
      if (said) said.remove();
    }
    if (d) {
      var ended = !!d.sent && !!d.by && !!session() && d.by !== session() && Date.now() - d.sent < KEEP;
      if (d.sent && !cameBack && !ended) drop(key);
      else {
        var own = values(root), old = base && d.base ? newer(d.v, d.base, base, own) : [];
        if (old.length) {
          base = Object.assign({}, base);
          old.forEach(function (k) { base[k] = d.base[k]; });
          if (hidden && d.seen) hidden.value = seen = d.seen;
          if (h) { h.base = base; h.seen = seen; }
        }
        restored = restore(root, d.v, d.base);
        if (restored) note(root, key, own, old.length ? NEWER : base && !d.base ? MAYBE : "", function () {
          root.__draft.base = shown;
          root.__draft.seen = now;
          if (hidden) hidden.value = now;
        });
      }
    }
    if (h) { h.restored = restored; return h; }
    h = { key: key, base: base, seen: seen, restored: restored, clear: function () { drop(h.key); } };
    var save = function () {
      var v = values(root);
      if (hasText(v)) write(h.key, { at: Date.now(), v: v, base: h.base, seen: h.seen });
      else drop(h.key);
    };
    root.addEventListener("input", save);
    root.addEventListener("change", save);
    if (root.tagName === "FORM") root.addEventListener("submit", function (e) {
      setTimeout(function () {
        if (e.defaultPrevented) return;
        var cur = read(h.key);
        if (cur) { cur.sent = Date.now(); cur.by = session(); write(h.key, cur); sentOut(h.key, cur.by); }
      }, 0);
    });
    root.__draft = h;
    return h;
  }
  function sentOut(key, by) {
    try { sessionStorage.setItem(SENT, JSON.stringify({ key: keyOf(key), by: by })); } catch (e) {  }
  }
  function all() {
    arrived();
    var marked = document.querySelectorAll("[data-draft]");
    for (var i = 0; i < marked.length; i++) keep(marked[i], marked[i].getAttribute("data-draft"));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  window.MtgDraft = { keep: keep, clear: drop, read: read, cameBack: cameBack };
})();
