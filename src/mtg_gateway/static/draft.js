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
  function note(root, key, own) {
    var old = root.querySelector(":scope > .draft-note");
    if (old) old.remove();
    var p = document.createElement("p");
    p.className = "notice info draft-note";
    p.setAttribute("role", "status");
    var text = document.createElement("span");
    text.textContent = "Your unsent draft is back.";
    var btn = document.createElement("button");
    btn.type = "button"; btn.className = "btn small"; btn.textContent = "Discard";
    p.appendChild(text); p.appendChild(btn);
    var gone = function () { if (p.parentNode) p.remove(); root.removeEventListener("input", onInput); };
    var onInput = function (e) { if (e.target !== root) gone(); };
    btn.addEventListener("click", function () {
      drop(key);
      root.removeEventListener("input", onInput);
      restore(root, own);
      drop(key);
      gone();
      var first = fields(root)[0];
      if (first) first.focus();
    });
    root.addEventListener("input", onInput);
    root.insertBefore(p, root.firstChild);
  }
  function stored(root) {
    var f = root.querySelector("input[type=hidden][name=seen]");
    try { return (f && JSON.parse(f.value)) || null; } catch (e) { return null; }
  }
  function keep(root, key, filled) {
    if (!root || !key) return null;
    var h = root.__draft;
    if (h && h.key === key) return h;
    var d = read(key), restored = false, base = filled ? values(root) : stored(root);
    if (h) {
      h.key = key;
      h.base = base;
      var said = root.querySelector(":scope > .draft-note");
      if (said) said.remove();
    }
    if (d) {
      if (d.sent && !cameBack) drop(key);
      else {
        var own = values(root);
        restored = restore(root, d.v, d.base);
        if (restored) note(root, key, own);
      }
    }
    if (h) { h.restored = restored; return h; }
    h = { key: key, base: base, restored: restored, clear: function () { drop(h.key); } };
    var save = function () {
      var v = values(root);
      if (hasText(v)) write(h.key, { at: Date.now(), v: v, base: h.base });
      else drop(h.key);
    };
    root.addEventListener("input", save);
    root.addEventListener("change", save);
    if (root.tagName === "FORM") root.addEventListener("submit", function (e) {
      setTimeout(function () {
        if (e.defaultPrevented) return;
        var cur = read(h.key);
        if (cur) { cur.sent = Date.now(); write(h.key, cur); }
      }, 0);
    });
    root.__draft = h;
    return h;
  }
  function all() {
    var marked = document.querySelectorAll("[data-draft]");
    for (var i = 0; i < marked.length; i++) keep(marked[i], marked[i].getAttribute("data-draft"));
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  window.MtgDraft = { keep: keep, clear: drop, read: read, cameBack: cameBack };
})();
