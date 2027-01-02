(function () {
  "use strict";
  var values = {};
  var blob = document.getElementById("mtg-prefs");
  try { values = (blob && JSON.parse(blob.textContent)) || {}; } catch (e) { values = {}; }

  function csrf() {
    var input = document.querySelector("input[name=csrf]");
    return input ? input.value : "";
  }
  var SAVE_WAIT_MS = 15000;
  var PAGE = (function () {
    try {
      var a = new Uint32Array(2);
      window.crypto.getRandomValues(a);
      return a[0].toString(36) + a[1].toString(36);
    } catch (e) {
      return Date.now().toString(36) + Math.floor(Math.random() * 1e9).toString(36);
    }
  })();
  var seq = 0;
  var queue = Promise.resolve();
  var waiting = [];
  function send(body, n) {
    var stop = window.AbortController ? new AbortController() : null;
    var timer = stop ? setTimeout(function () { stop.abort(); }, SAVE_WAIT_MS) : null;
    var out = { page: PAGE, seq: n };
    Object.keys(body).forEach(function (part) { out[part] = body[part]; });
    return fetch("/api/v1/prefs", {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf() },
      body: JSON.stringify(out),
      signal: stop ? stop.signal : undefined
    })
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; })
      .then(function (answer) { if (timer) clearTimeout(timer); return answer; });
  }
  function post(body) {
    if (!window.fetch) return Promise.resolve(null);
    var item = { body: body, seq: ++seq, sent: false };
    waiting.push(item);
    queue = queue.then(function () {
      var at = waiting.indexOf(item);
      if (at >= 0) waiting.splice(at, 1);
      if (item.sent) return null;
      item.sent = true;
      return send(body, item.seq);
    });
    return queue;
  }
  function flush() {
    var items = waiting.filter(function (item) { return !item.sent; });
    waiting = [];
    if (!items.length) return;
    var merged = {};
    items.forEach(function (item) {
      item.sent = true;
      Object.keys(item.body).forEach(function (part) {
        if (!merged[part]) merged[part] = {};
        Object.keys(item.body[part]).forEach(function (name) { merged[part][name] = item.body[part][name]; });
      });
    });
    var going = send(merged, items[items.length - 1].seq);
    queue = Promise.all([queue, going]).then(function () { return null; });
  }
  window.addEventListener("beforeunload", flush);
  window.addEventListener("pagehide", flush);
  document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") flush(); });
  function has(name) { return Object.prototype.hasOwnProperty.call(values, name); }

  window.MtgPrefs = {
    get: function (name) { return has(name) ? values[name] : undefined; },
    set: function (name, value) {
      if (value === null || value === undefined) delete values[name];
      else values[name] = value;
      var body = { set: {} };
      body.set[name] = value === undefined ? null : value;
      return post(body);
    }
  };

  var root = document.documentElement;
  var SIZES = { s: 1, m: 1, l: 1 };
  var member = document.querySelector("header.topbar [data-who]");
  var who = (member && member.getAttribute("data-who")) || "";
  function marked(page) { return "mtg.card.size." + page + ":" + who; }
  (function () {
    if (!who) return;
    try {
      var shelf = window.localStorage, old = [];
      for (var i = 0; i < shelf.length; i++) {
        var key = shelf.key(i);
        if (/^mtg\.card\.size\.[a-z]+$/.test(key || "")) old.push(key);
      }
      old.forEach(function (key) {
        if (!shelf.getItem(key + ":" + who)) shelf.setItem(key + ":" + who, shelf.getItem(key));
        shelf.removeItem(key);
      });
    } catch (e) {  }
  })();
  function local(page, size) {
    if (!who) return null;
    try {
      var shelf = window.localStorage;
      if (size === undefined) return shelf.getItem(marked(page));
      shelf.setItem(marked(page), size);
    } catch (e) {  }
    return null;
  }
  function showSize(page, size, picker) {
    var mine = page === "printings";
    if (mine) {
      root.setAttribute("data-card-size-printings", size);
      if (picker) picker.setAttribute("data-card-size", size);
    } else {
      root.setAttribute("data-card-size", size);
    }
    Array.prototype.forEach.call(document.querySelectorAll("[data-card-size-set]"), function (b) {
      var own = b.closest("[data-card-size-page]");
      if (((own && own.getAttribute("data-card-size-page")) === "printings") !== mine) return;
      b.setAttribute("aria-pressed", b.getAttribute("data-card-size-set") === size ? "true" : "false");
    });
  }
  document.addEventListener("click", function (e) {
    var btn = e.target && e.target.closest ? e.target.closest("[data-card-size-set]") : null;
    if (!btn) return;
    var size = btn.getAttribute("data-card-size-set");
    if (!SIZES[size]) return;
    var own = btn.closest("[data-card-size-page]");
    var page = (own && own.getAttribute("data-card-size-page")) || root.getAttribute("data-card-size-page") || "deck";
    showSize(page, size, btn.closest(".printpick"));
    local(page, size);
    window.MtgPrefs.set("card.size." + page, size);
  });
  (function () {
    var page = root.getAttribute("data-card-size-page");
    if (!page || !root.hasAttribute("data-card-size-unset")) return;
    var size = local(page);
    if (!SIZES[size]) return;
    var copy = {};
    copy["card.size." + page] = size;
    var apply = function () { showSize(page, size, null); };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", apply);
    else apply();
    post({ copy: copy }).then(function (answer) {
      if (!answer || !answer.ok) return;
      local(page, size);
    });
  })();

  var store;
  try { store = window.localStorage; } catch (e) { return; }
  if (!store) return;
  var copy = {}, keys = [];
  function take(key, name, value) {
    if (value === undefined || value === null) return;
    keys.push(key);
    copy[name] = value;
    if (!has(name) && values["prefs.forgotten"] !== true) values[name] = value;
  }
  try {
    for (var i = 0; i < store.length; i++) {
      var key = store.key(i);
      if (key && key.indexOf("mtg-stack-order:") === 0) keys.push(key);
    }
    if (store.getItem("mtg.edhplay.steps") === "1") take("mtg.edhplay.steps", "edhplay.steps", true);
    if (store.getItem("mtg-scan-intro-seen") === "1") take("mtg-scan-intro-seen", "scan.intro", true);
    var stats = store.getItem("mtg.deckstats");
    if (stats) {
      var parsed = JSON.parse(stats);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) take("mtg.deckstats", "deckstats", parsed);
      else keys.push("mtg.deckstats");
    }
  } catch (e) {  }
  if (!keys.length) return;
  post({ copy: copy }).then(function (answer) {
    if (!answer || !answer.ok) return;
    keys.forEach(function (k) { try { store.removeItem(k); } catch (e) {  } });
  });
})();

(function () {
  "use strict";
  var NAMES = [[".set-row.sw", ".set-label"], [".acc .ui-row.sw", ".lab"], [".adm .tr.model", ".title > .t"]];
  var narrow = window.matchMedia ? window.matchMedia("(max-width:599.98px)") : null;
  function lines(el) {
    var range = document.createRange(), tops = [];
    range.selectNodeContents(el);
    Array.prototype.forEach.call(range.getClientRects(), function (r) {
      if (r.width > 1 && !tops.some(function (t) { return Math.abs(t - r.top) < r.height / 2; })) tops.push(r.top);
    });
    return tops.length;
  }
  function even(name) {
    var n = lines(name), low = 0, high = Math.ceil(name.getBoundingClientRect().width);
    if (n < 2) return;
    while (high - low > 1) {
      var mid = (low + high) >> 1;
      name.style.maxWidth = mid + "px";
      if (lines(name) > n || name.scrollWidth > mid) low = mid; else high = mid;
    }
    name.style.maxWidth = high + "px";
  }
  function under(r) {
    var ctl = r.row.matches(".set-row") && r.row.querySelector(".set-ctl"), range = document.createRange();
    if (!ctl) return false;
    range.selectNodeContents(r.name);
    var first = range.getClientRects()[0];
    if (!first) return false;
    var at = ctl.getBoundingClientRect();
    return at.top >= first.bottom || at.bottom <= first.top + 1 || (at.top + at.bottom) / 2 < first.top;
  }
  function lay() {
    var rows = [];
    NAMES.forEach(function (n) {
      Array.prototype.forEach.call(document.querySelectorAll(n[0]), function (row) {
        row.classList.remove("name-over");
        var name = row.querySelector(n[1]);
        if (name) { name.classList.remove("even"); name.style.removeProperty("max-width"); }
        if (narrow && narrow.matches && name && name.getClientRects().length) rows.push({ row: row, name: name });
      });
    });
    rows.forEach(function (r) { r.was = lines(r.name); r.under = under(r); });
    var short = rows.filter(function (r) { return r.was === 2 && !r.under && r.row.matches(".set-row:not(.wide-word)"); });
    rows = rows.filter(function (r) { return (r.was > 2 || r.under) && !r.row.classList.contains("wide-word"); });
    rows.forEach(function (r) { r.row.classList.add("name-over"); });
    rows.forEach(function (r) { r.now = under(r) ? 99 : lines(r.name); });
    rows.forEach(function (r) { if (r.now > r.was || (r.now === r.was && !r.row.matches(".set-row"))) r.row.classList.remove("name-over"); });
    short.forEach(function (r) {
      r.name.style.maxWidth = Math.ceil(r.name.getBoundingClientRect().width) + "px";
      r.name.classList.add("even");
      if (lines(r.name) === 2) even(r.name);
      if (lines(r.name) !== 2) { r.name.classList.remove("even"); r.name.style.removeProperty("max-width"); }
    });
  }
  function ready() {
    lay();
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(lay);
    if (window.ResizeObserver) new ResizeObserver(lay).observe(document.body);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready);
  else ready();
})();
