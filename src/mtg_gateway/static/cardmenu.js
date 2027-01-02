(function () {
  "use strict";
  if (window.MtgCardMenu) return;
  var enc = encodeURIComponent;
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  var PATHS = {
    plus: "<path d='M12 5v14M5 12h14'/>",
    minus: "<path d='M5 12h14'/>",
    x: "<path d='M6 6l12 12M18 6L6 18'/>",
    external: "<path d='M14 4h6v6M20 4l-9 9'/><path d='M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5'/>",
    bookmark: "<path d='M6 3h12v18l-6-4-6 4z'/>",
    check: "<path d='M5 12l4 4L19 6'/>",
    eye: "<path d='M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z'/><circle cx='12' cy='12' r='3'/>",
    "eye-off": "<path d='M3 3l18 18'/><path d='M10.6 6.2A10 10 0 0 1 12 6c6.5 0 10 6 10 6a16 16 0 0 1-3.1 3.7"
      + "M6.6 6.6A16 16 0 0 0 2 12s3.5 6 10 6a9.7 9.7 0 0 0 4-.8'/>",
    image: "<path d='M4 5h16v14H4z'/><circle cx='9' cy='10' r='1.5'/><path d='M4 17l5-5 4 4 3-3 4 4'/>",
    "vote-up": "<path d='M6 15l6-6 6 6'/>",
    chev: "<path d='M6 9l6 6 6-6'/>",
    "image-off": "<path d='M4 5h16v14H4z'/><path d='M4 17l5-5 4 4 3-3 4 4'/><path d='M3 3l18 18'/>",
    send: "<path d='M4 12l16-8-6 16-2-7z'/>",
    more: "<circle cx='12' cy='5' r='1.5' fill='currentColor'/><circle cx='12' cy='12' r='1.5' fill='currentColor'/><circle cx='12' cy='19' r='1.5' fill='currentColor'/>",
    edit: "<path d='M4 20h4l11-11-4-4L4 16z'/><path d='M13 7l4 4'/>",
    clone: "<path d='M9 9h11v11H9z'/><path d='M4 15V4h11'/>",
    copy: "<path d='M9 9h11v11H9z'/><path d='M4 15V4h11'/>",
    play: "<circle cx='12' cy='12' r='9'/><path d='M10 8l6 4-6 4z' fill='currentColor'/>",
    stats: "<path d='M4 20V10M10 20V4M16 20v-7M22 20H2'/>",
    report: "<path d='M6 3h9l5 5v13H6z'/><path d='M14 3v6h6M9 14h6M9 17h6'/>",
    folder: "<path d='M3 6h6l2 2h10v11H3z'/>",
    download: "<path d='M12 4v11M7 10l5 5 5-5'/><path d='M4 20h16'/>",
    layers: "<path d='M12 3l9 5-9 5-9-5z'/><path d='M3 13l9 5 9-5'/>",
    settings: "<circle cx='12' cy='12' r='3'/><path d='M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1'/>",
    link: "<path d='M10 14a4 4 0 0 1 0-5.7l3-3a4 4 0 0 1 5.7 5.7l-1.5 1.5'/><path d='M14 10a4 4 0 0 1 0 5.7l-3 3a4 4 0 0 1-5.7-5.7L6.8 11.5'/>",
    trash: "<path d='M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13'/><path d='M10 11v6M14 11v6'/>",
    collection: "<path d='M4 6h12v14H4z'/><path d='M8 6V3h12v14h-3'/><path d='M7 11h6M7 15h6'/>",
    swap: "<path d='M4 7h13l-3-3M20 17H7l3 3'/>",
    bell: "<path d='M6 16V11a6 6 0 0 1 12 0v5l2 2H4z'/><path d='M10 21h4'/>",
    undo: "<path d='M9 14L4 9l5-5'/><path d='M4 9h10a6 6 0 0 1 0 12h-3'/>",
    history: "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3 2'/>",
    decks: "<path d='M4 7h16v13H4z'/><path d='M7 4h13v13'/>",
    proposals: "<path d='M9 11l3 3 8-8'/><path d='M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9'/>",
    hand: "<path d='M8 13V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v7'/><path d='M17 13v3a6 6 0 0 1-6 6h-1a6 6 0 0 1-5-2.7L3 15a1.5 1.5 0 0 1 2.4-1.8L8 15v-2'/>",
    flag: "<path d='M5 21V4h12l-2 4 2 4H5'/>",
    lock: "<rect x='5' y='11' width='14' height='10' rx='2'/><path d='M8 11V8a4 4 0 0 1 8 0v3'/>",
    scan: "<path d='M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3"
      + "M8 20H5a1 1 0 0 1-1-1v-3'/><path d='M4 12h16'/>",
    package: "<path d='M12 3l8 4.5v9L12 21l-8-4.5v-9z'/><path d='M4 7.5l8 4.5 8-4.5M12 12v9'/>",
    trophy: "<path d='M7 4h10v5a5 5 0 0 1-10 0z'/><path d='M7 6H4a3 3 0 0 0 3 3M17 6h3a3 3 0 0 1-3 3M12 14v4M8 21h8'/>",
    pdf: "<path d='M6 3h8l4 4v14H6z'/><path d='M14 3v4h4'/><path d='M9 13h6M9 17h6'/>",
    comment: "<path d='M4 5h16v11H9l-5 4z'/>",
    tag: "<path d='M3 12V4h8l9 9-8 8z'/><circle cx='7' cy='8' r='1.2' fill='currentColor'/>",
    activity: "<path d='M3 12h4l3-7 4 14 3-7h4'/>",
    list: "<path d='M8 6h12M8 12h12M8 18h12'/><circle cx='4' cy='6' r='1' fill='currentColor'/>"
      + "<circle cx='4' cy='12' r='1' fill='currentColor'/><circle cx='4' cy='18' r='1' fill='currentColor'/>",
    user: "<circle cx='12' cy='8' r='4'/><path d='M4 21a8 8 0 0 1 16 0'/>",
    search: "<circle cx='11' cy='11' r='7'/><path d='M20 20l-4-4'/>",
    card: "<rect x='5' y='2.5' width='14' height='19' rx='2'/><path d='M8.5 6h7v6h-7zM8.5 15.5h7M8.5 18h4'/>",
    newtab: "<path d='M3 5h18v15H3zM3 9h18M12 11.5v6M9 14.5h6'/>",
    moveto: "<path d='M3 5h6l2 2.5h10V20H3z'/><path d='M7.5 13.8h8.5M12.8 10.5l3.3 3.3-3.3 3.3'/>",
    up: "<path d='M12 20V5M6 11l6-6 6 6'/>",
    down: "<path d='M12 4v15M6 13l6 6 6-6'/>",
    next: "<path d='M5 12h14M13 6l6 6-6 6'/>",
    pin: "<path d='M9 3h6l-1 6 4 4H6l4-4z'/><path d='M12 13v8'/>"
  };
  function icon(name) {
    var span = el("span");
    span.innerHTML = "<svg class='i' viewBox='0 0 24 24' aria-hidden='true'>" + (PATHS[name] || "") + "</svg>";
    return span.firstChild;
  }
  function csrf() {
    var i = document.querySelector("input[name=csrf]");
    return i ? i.value : "";
  }
  function shownName(name) {
    var p = String(name || "").split(" // ");
    return p.length === 2 && p[0] === p[1] ? p[0] : name;
  }
  function post(path, body) {
    return window.MtgFetch.answer(path, { method: "POST", body: JSON.stringify(body), csrf: csrf() });
  }
  function getJSON(path) {
    return window.MtgFetch.answer(path);
  }
  function fail(d, fallback, extra, doing) {
    var pr = window.MtgFetch.problem(d, null);
    var unsure = !!d && (d.signedOut || d.noConnection || d.server);
    var text = d && (d.signedOut || d.noConnection) ? pr.text : ((d && d.message) || fallback);
    if (d && d.error === "saved_before") text = d.message;
    else if (doing && unsure) text = doing + ": " + text;
    else if (doing && text !== fallback) text = fallback.replace(/\.$/, "") + ": " + text;
    toast(text, { error: true, actions: pr.actions.concat(extra || []) });
  }
  var OWED = "mtg_reject_owed";
  var signingOut = false;
  function memberKey(what) {
    var name = "";
    try {
      var who = document.querySelector("header.topbar [data-who]");
      name = (who && who.getAttribute("data-who")) || "";
    } catch (e) { name = ""; }
    if (!name) return "";
    var h = 5381;
    for (var i = 0; i < name.length; i++) h = ((h * 33) ^ name.charCodeAt(i)) >>> 0;
    return what + ":" + h.toString(36);
  }
  function owedKey() { return memberKey(OWED); }
  function owed(key) {
    try { var v = JSON.parse(localStorage.getItem(key) || "[]"); return Array.isArray(v) ? v : []; } catch (e) { return []; }
  }
  function oweReject(pid) {
    var key = owedKey();
    if (!pid || !key || signingOut) return;
    try {
      var v = owed(key);
      if (v.indexOf(pid) < 0) v.push(pid);
      localStorage.setItem(key, JSON.stringify(v.slice(-20)));
    } catch (e) {  }
  }
  function forgetOwed() {
    var key = owedKey();
    signingOut = true;
    try { if (key) localStorage.removeItem(key); } catch (e) {  }
  }
  function settled(d) {
    return !!d && (d.status === 200 || d.error === "not_pending" || d.error === "not_found");
  }
  function settleOwed() {
    var key = owedKey();
    if (!csrf() || !key) return;
    owed(key).forEach(function (pid) {
      post("/api/v1/proposals/" + enc(pid) + "/reject", {}).then(function (d) {
        if (!settled(d)) return;
        try { localStorage.setItem(key, JSON.stringify(owed(key).filter(function (x) { return x !== pid; }))); } catch (e) {  }
        document.dispatchEvent(new CustomEvent("mtg:rejected", { detail: { proposal_id: pid } }));
      }, function () {  });
    });
  }
  var norm = function (n) { return String(n || "").toLowerCase().replace(/\s+/g, " ").trim(); };
  function enabled() { return document.body.hasAttribute("data-watchlist"); }
  function phone() { return window.matchMedia && window.matchMedia("(max-width: 599.98px)").matches; }

  var toastEl = null, toastTimer = null;
  function dismissToast() { if (toastEl) toastEl.remove(); toastEl = null; clearTimeout(toastTimer); }
  function toast(text, opts) {
    opts = opts || {};
    dismissToast();
    toastEl = el("div", "toast cards-toast" + (opts.error ? " error" : opts.ok ? " ok" : ""));
    toastEl.setAttribute("role", opts.error ? "alert" : "status");
    var msg = el("span", "msg");
    if (opts.ok) { var ok = icon("check"); ok.setAttribute("class", "i ok"); msg.appendChild(ok); }
    msg.appendChild(document.createTextNode(text));
    toastEl.appendChild(msg);
    if (opts.actions && opts.actions.length) {
      var acts = el("span", "acts");
      opts.actions.forEach(function (a) { acts.appendChild(a); });
      toastEl.appendChild(acts);
    }
    var x = el("button", "close icon-only", "×");
    x.type = "button";
    x.setAttribute("aria-label", "Dismiss");
    x.addEventListener("click", dismissToast);
    toastEl.appendChild(x);
    document.body.appendChild(toastEl);
    if (!opts.error) toastTimer = setTimeout(dismissToast, opts.ms || 9000);
  }
  function copyText(text) {
    var temp = el("textarea");
    temp.value = text;
    temp.setAttribute("readonly", "");
    temp.style.position = "fixed";
    temp.style.top = "-1000px";
    document.body.appendChild(temp);
    temp.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
    temp.remove();
    if (ok) return Promise.resolve(true);
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return false; });
    return Promise.resolve(false);
  }
  document.addEventListener("click", function (e) {
    var b = e.target && e.target.closest ? e.target.closest("button[data-copy-text], button[data-copy-from]") : null;
    if (!b) return;
    var from = document.getElementById(b.getAttribute("data-copy-from") || ""), dd = b.closest("details.dd[open]");
    if (dd) dd.removeAttribute("open");
    copyAndSay(from ? from.value : b.getAttribute("data-copy-text"), b.getAttribute("data-copy-said") || "Copied.");
    if (dd) dd.querySelector("summary").focus();
  });
  function copyAndSay(text, said) {
    return copyText(text).then(function (ok) {
      if (ok) toast(said, { ok: true, ms: 4000 });
      else toast("The browser refused to copy. Select the text or the address and copy it yourself.", { error: true });
    });
  }
  function inDoubt(d, text, where, href) {
    if (!d || !d.lost || d.signedOut) return false;
    var a = el("a", "btn", where);
    a.href = href;
    toast(text, { error: true, actions: [a] });
    return true;
  }
  function collect(name) {
    return post("/collection/api/add", { items: [{ name: name, quantity: 1 }], source: "manual" }).then(function (d) {
      if (d.ok && d.added && d.added.length) {
        var a = el("a", "btn", "Open binder");
        a.href = "/collection?q=" + enc(name);
        toast(d.message || "“" + shownName(name) + "” added to your binder.", { ok: true, actions: [a] });
        return true;
      }
      if (inDoubt(d, "It is not known whether “" + shownName(name) + "” was added to your binder.",
        "Open binder", "/collection?q=" + enc(name))) return false;
      fail(d, "“" + shownName(name) + "” could not be added to your binder.", null, "Adding “" + shownName(name) + "” to your binder");
      return false;
    });
  }

  function pin(name) {
    var body = "csrf=" + enc(csrf()) + "&action=pin&card=" + enc(name);
    return window.MtgFetch.answer("/lists/pins", { form: true, body: body }).then(function (d) {
      if (d.ok) {
        var a = el("a", "btn", "Open Wants");
        a.href = "/collection/wants";
        toast(d.notice || "Pinned on Archidekt.", { ok: true, actions: [a] });
        return true;
      }
      if (inDoubt(d, "It is not known whether “" + shownName(name) + "” was pinned.",
        "Open Wants", "/collection/wants")) return false;
      fail(d, "“" + shownName(name) + "” could not be pinned.", null, "Pinning “" + shownName(name) + "”");
      return false;
    });
  }

  function drawButton(b, whole, on) {
    var name = shownName(whole);
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on ? "true" : "false");
    b.setAttribute("aria-label", on ? name + " is on your watchlist" : "Watch " + name);
    b.title = on ? "On your watchlist" : "Watch " + name;
    b.textContent = "";
    b.appendChild(icon(on ? "check" : "eye"));
    b.appendChild(el("span", null, on ? "On your watchlist" : "Watch"));
  }
  var watchedNames = null, watchedAsked = false;
  var WATCHED_KEY = "mtg-watched", KEEP_MS = 60000;
  function keptWatched() {
    try {
      var kept = JSON.parse(sessionStorage.getItem(memberKey(WATCHED_KEY)) || "null");
      return kept && Date.now() - kept.at < KEEP_MS && kept.names ? kept.names : null;
    } catch (e) { return null; }
  }
  function keepWatched() {
    var key = memberKey(WATCHED_KEY);
    if (!key) return;
    try { sessionStorage.setItem(key, JSON.stringify({ at: Date.now(), names: Object.keys(watchedNames || {}) })); } catch (e) {  }
  }
  function loadWatched() {
    if (watchedAsked || !enabled() || !window.fetch) return;
    watchedAsked = true;
    var kept = keptWatched();
    if (kept) {
      watchedNames = watchedNames || Object.create(null);
      kept.forEach(function (n) { watchedNames[n] = true; });
      return;
    }
    fetch("/watchlist/api/names", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.ok || !d.names) return;
        watchedNames = watchedNames || Object.create(null);
        d.names.forEach(function (n) { watchedNames[norm(n)] = true; });
        keepWatched();
      })
      .catch(function () {  });
  }
  function isWatched(name) { return !!(watchedNames && watchedNames[norm(name)]); }
  function markWatched(name, on) {
    watchedNames = watchedNames || Object.create(null);
    if (on) watchedNames[norm(name)] = true; else delete watchedNames[norm(name)];
    if (keptWatched()) keepWatched();
  }
  function listLink(name) {
    var a = el("a", "btn", "Open the watchlist");
    a.href = "/watchlist?q=" + enc(name);
    return a;
  }
  function watch(what, o) {
    o = o || {};
    var btn = o.btn;
    if (btn) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); }
    var done = function () { if (btn) { btn.disabled = false; btn.removeAttribute("aria-busy"); } };
    var state = function (on) { if (o.onState) o.onState(on); };
    var body = { name: what.name, finish: what.finish || "nonfoil" };
    if (what.set_code && what.collector_number) { body.set_code = what.set_code; body.collector_number = what.collector_number; }
    return post("/watchlist/api/watch", body).then(function (d) {
      done();
      if (!d.ok) {
        fail(d, "“" + shownName(what.name) + "” could not be watched.", null, "Adding “" + shownName(what.name) + "” to your watchlist");
        throw new Error("refused");
      }
      var w = d.watch || {};
      var name = w.name || what.name;
      markWatched(name, true);
      state(true);
      if (!w.created) { toast(d.message || "“" + shownName(name) + "” is on your watchlist.", { ok: true, actions: [listLink(name)] }); return w; }
      var undo = el("button", "btn-plain", "Undo");
      undo.type = "button";
      undo.addEventListener("click", function () {
        undo.disabled = true;
        post("/watchlist/api/unwatch", { watch_id: w.watch_id }).then(function (u) {
          if (!u.ok && u.status !== 404) { fail(u, "The watch could not be undone.", null, "Taking “" + shownName(name) + "” off your watchlist"); return; }
          if (!o.was) { state(false); markWatched(name, false); }
          toast("“" + shownName(name) + "” is no longer on your watchlist.");
        });
      });
      toast(d.message || "“" + shownName(name) + "” added to your watchlist.", { ok: true, actions: [listLink(name), undo] });
      return w;
    });
  }
  function artVariants(name, o) {
    var Pick = window.MtgPrintPick;
    if (!Pick) return;
    o = o || {};
    var opts = {
      name: name,
      current: o.current || null,
      finish: "nonfoil",
      returnFocus: o.returnFocus || null,
      onWatch: function (p, finish) {
        var what = { name: p.name || name, set_code: p.set, collector_number: p.collector_number, finish: finish };
        return watch(what, { onState: o.onState, was: o.was ? o.was() : false });
      }
    };
    if (o.onPick) { opts.onPick = o.onPick; if (o.pickLabel) opts.pickLabel = o.pickLabel; }
    Pick.open(opts);
  }

  var menu = null, menuBack = null, scrim = null, menuScroll = [0, 0];
  var Layers = window.MtgLayers, menuLayer = null;
  var scrimGuardUntil = 0;
  function close(focusBack, fromBack) {
    if (!menu) return;
    menu.remove();
    if (scrim) scrim.remove();
    menu = null; scrim = null;
    var layer = menuLayer;
    menuLayer = null;
    if (layer && !fromBack && Layers) Layers.release(layer);
    if (focusBack && menuBack && menuBack.isConnected) menuBack.focus();
    menuBack = null;
  }
  function item(text, ic, onClick, o) {
    o = o || {};
    var b = el("button", o.cls || "", "");
    b.type = "button";
    b.setAttribute("role", "menuitem");
    if (o.danger) b.classList.add("danger");
    if (ic) b.appendChild(icon(ic));
    b.appendChild(document.createTextNode(text));
    if (o.disabled) { b.disabled = true; if (o.title) b.title = o.title; }
    b.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (!o.keepOpen) close(!!o.focusBack);
      if (onClick) onClick(e);
    });
    return b;
  }
  function link(text, ic, href, o) {
    o = o || {};
    var a = el("a", o.cls || "", "");
    a.setAttribute("role", "menuitem");
    a.href = href;
    if (o.danger) a.classList.add("danger");
    if (o.ext) { a.target = "_blank"; a.rel = "noreferrer noopener"; }
    if (ic) a.appendChild(icon(ic));
    a.appendChild(document.createTextNode(text));
    a.addEventListener("click", function (e) {
      close(false);
      if (!backPending() || o.ext || a.hasAttribute("download") || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (window.MtgNavStart && a.origin === location.origin &&
          a.pathname + a.search !== location.pathname + location.search && !/\.[A-Za-z0-9]{2,8}$/.test(a.pathname))
        window.MtgNavStart();
      whenClosed(function () { location.assign(a.href); });
    });
    return a;
  }
  function sep() { return el("div", "sep"); }
  function ground(m, y) {
    var box = m.getBoundingClientRect(), e = document.elementFromPoint(box.left + box.width / 2, y);
    for (; e && e !== m && m.contains(e); e = e.parentElement) {
      var c = getComputedStyle(e).backgroundColor;
      if (e.matches(".sub, .grp, .finsub") && c !== "transparent" && !/, 0\)$/.test(c)) return c;
    }
    return "";
  }
  function fadeInto(m) {
    var asked = false;
    function set() {
      asked = false;
      if (!m.isConnected) return;
      var box = m.getBoundingClientRect(), above = ground(m, box.top + 4), below = ground(m, box.bottom - 4);
      if (above) m.style.setProperty("--fade-top", above); else m.style.removeProperty("--fade-top");
      if (below) m.style.setProperty("--fade-end", below); else m.style.removeProperty("--fade-end");
    }
    function ask() { if (!asked) { asked = true; requestAnimationFrame(set); } }
    m.addEventListener("scroll", ask, { passive: true });
    m.addEventListener("click", ask);
    if (window.ResizeObserver) {
      var watch = new ResizeObserver(ask);
      watch.observe(m);
      $$(".sub, .grp, .finsub", m).forEach(function (x) { watch.observe(x); });
    }
    ask();
  }
  var anchor = null, SHORT_MENU = 6, FEW_ROWS = 5;
  function hasWords(b) { return !!b && !!b.textContent && !!b.textContent.trim(); }
  function openMenu(s, x, y) {
    close(false);
    var m = el("div", "menu ctxmenu cs-menu" + (s.cls ? " " + s.cls : ""));
    m.setAttribute("role", "menu");
    m.setAttribute("aria-label", s.label || ("Menu: " + (s.head || "")));
    if (s.head) m.appendChild(el("div", "head", s.head));
    (s.items || []).forEach(function (n) { if (n) m.appendChild(n); });
    m.addEventListener("keydown", function (e) {
      var items = $$("[role=menuitem]:not([disabled])", m);
      var i = items.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
      else if (e.key === "ArrowDown") { e.preventDefault(); (items[i + 1] || items[0]).focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); (items[i - 1] || items[items.length - 1]).focus(); }
      else if (e.key === "Home") { e.preventDefault(); items[0].focus(); }
      else if (e.key === "End") { e.preventDefault(); items[items.length - 1].focus(); }
      else if (e.key === "Tab") { close(false); }
    });
    m.addEventListener("contextmenu", function (e) { e.preventDefault(); });
    var under = phone() && hasWords(s.anchor) && $$("[role=menuitem]", m).length <= SHORT_MENU;
    if (under) m.classList.add("under");
    scrim = el("div", "cs-scrim");
    scrim.hidden = under;
    scrim.addEventListener("click", function () { if (Date.now() < scrimGuardUntil) return; close(true); });
    document.body.appendChild(scrim);
    m.style.visibility = "hidden";
    m.style.left = "8px";
    document.body.appendChild(m);
    var at = anchor || (s.anchor && s.anchor.getBoundingClientRect ? s.anchor.getBoundingClientRect() : null);
    var pad = 8, gap = 4, w = m.offsetWidth, h = m.offsetHeight, x0 = x, up = false, over = false, bottom = 0, top = pad;
    function across() {
      var xx = x0, from = (Layers && Layers.side && !phone() ? Layers.side() : 0) + pad;
      if (window.innerWidth - pad - from < w) from = pad;
      if (at && at.right - w >= from) xx = at.right - w;
      m.style.left = Math.max(from, Math.min(xx, window.innerWidth - w - pad)) + "px";
    }
    function fit() {
      if (Math.abs(m.offsetWidth - w) >= 0.5) { w = m.offsetWidth; across(); }
      h = m.offsetHeight;
      if (up) m.style.top = (at.top - gap - h) + "px";
      if (over) m.style.top = Math.max(top, bottom - m.scrollHeight - (h - m.clientHeight)) + "px";
    }
    across();
    fit();
    fadeInto(m);
    if (window.ResizeObserver) new ResizeObserver(function () { if (menu === m) fit(); }).observe(m);
    var bar = document.querySelector("header.topbar"), barEnd = bar ? bar.getBoundingClientRect().bottom : 0;
    top = Math.max(pad, barEnd + pad);
    if (top > window.innerHeight / 2) top = pad;
    var end = window.innerHeight;
    if (under) {
      var tabs = document.querySelector(".tabbar"), low = tabs ? tabs.getBoundingClientRect() : null;
      if (low && low.height && low.top > window.innerHeight / 2) end = low.top;
      if (h > Math.max(end - pad - (at.bottom + gap), at.top - gap - top)) {
        under = scrim.hidden = false;
        m.classList.remove("under");
      }
    }
    var sheet = phone() && !under;
    if (at && !sheet) {
      var below = end - pad - (at.bottom + gap), above = at.top - gap - top;
      var room = end - pad - top, side = Math.max(below, above), fifth = $$("[role=menuitem]", m).filter(function (x, i, all) {
        return !i || x.offsetTop + x.offsetHeight > all[i - 1].offsetTop + all[i - 1].offsetHeight;
      })[FEW_ROWS - 1];
      if (h > side && (h <= room || (fifth && fifth.offsetTop + fifth.offsetHeight > side))) {
        over = true;
        bottom = end - pad;
        m.style.top = Math.max(top, bottom - h) + "px";
        m.style.maxHeight = room + "px";
      } else if (h <= below || below >= above) {
        m.style.top = (at.bottom + gap) + "px";
        m.style.maxHeight = Math.max(below, 0) + "px";
      } else {
        var hh = Math.min(h, above);
        up = true;
        m.style.top = (at.top - gap - hh) + "px";
        m.style.maxHeight = above + "px";
      }
    } else if (!sheet) {
      m.style.top = Math.max(top, Math.min(y, window.innerHeight - h - pad)) + "px";
      m.style.maxHeight = (window.innerHeight - parseFloat(m.style.top) - pad) + "px";
    }
    m.style.visibility = "";
    if (Layers) Layers.edges(m);
    menu = m;
    menuBack = s.focusBack || null;
    menuScroll = [window.scrollX, window.scrollY];
    var first = m.querySelector("[role=menuitem]:not([disabled])");
    if (first) first.focus({ preventScroll: true });
    if (Layers) menuLayer = Layers.open({ name: "menu", close: function () { if (menu === m) close(true, true); } });
    return m;
  }
  document.addEventListener("pointerdown", function (e) { if (menu && !menu.contains(e.target) && e.target !== scrim) close(false); }, true);
  document.addEventListener("keydown", function (e) { if (menu && e.key === "Escape" && !menu.contains(e.target)) close(true); });
  window.addEventListener("resize", function () { close(false); });
  window.addEventListener("scroll", function (e) {
    if (!menu || (e.target instanceof Element && menu.contains(e.target))) return;
    if (Math.abs(window.scrollX - menuScroll[0]) > 4 || Math.abs(window.scrollY - menuScroll[1]) > 4) close(false);
  }, { capture: true, passive: true });
  function backPending() { return !!(Layers && Layers.backPending()); }
  function whenClosed(go) {
    if (Layers) Layers.settled(go); else go();
  }

  function kebab(label) {
    var b = el("button", "kebab");
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.setAttribute("aria-haspopup", "menu");
    b.title = "Menu";
    b.appendChild(icon("more"));
    return b;
  }

  function bind(root, o) {
    var hold = null, opened = false, swallow = 0, lift = false, startX = 0, startY = 0, touchPress = false;
    root.addEventListener("click", function (e) {
      var b = o.button && e.target.closest ? e.target.closest(o.button) : null;
      if (b && o.itemOf(b)) {
        e.preventDefault();
        e.stopPropagation();
        var r = b.getBoundingClientRect();
        anchor = r;
        try { o.open(o.itemOf(b), r.left, r.bottom, "button"); } finally { anchor = null; }
        return;
      }
      if (!swallow) return;
      if (menu && menu.contains(e.target) && !lift) return;
      lift = false;
      e.preventDefault();
      e.stopPropagation();
    }, true);
    if (root !== document && root !== document.body) {
      document.addEventListener("pointerdown", function (e) { if (menu && menu.contains(e.target)) lift = false; }, true);
      document.addEventListener("click", function (e) {
        if (!swallow || !lift || !menu || !menu.contains(e.target) || root.contains(e.target)) return;
        lift = false;
        e.preventDefault();
        e.stopPropagation();
      }, true);
    }
    root.addEventListener("pointerdown", function (e) {
      opened = false;
      lift = false;
      touchPress = e.pointerType !== "mouse";
      if (!touchPress) return;
      var it = o.itemOf(e.target);
      if (!it || (o.skip && e.target.closest(o.skip)) || (o.button && e.target.closest(o.button))) return;
      var x = e.clientX, y = e.clientY;
      startX = x; startY = y;
      clearTimeout(hold);
      hold = setTimeout(function () {
        hold = null; opened = true;
        if (navigator.vibrate) { try { navigator.vibrate(20); } catch (err) {  } }
        o.open(it, x, y, "hold");
      }, 450);
    });
    ["pointerup", "pointercancel", "pointermove"].forEach(function (t) {
      root.addEventListener(t, function (e) {
        if (t === "pointerup" && opened) {
          opened = false;
          lift = true;
          scrimGuardUntil = Date.now() + 400;
          clearTimeout(swallow);
          swallow = setTimeout(function () { swallow = 0; lift = false; }, 400);
        }
        if (t === "pointercancel") opened = false;
        if (hold === null) return;
        if (t !== "pointermove" || Math.abs(e.clientX - startX) > 8 || Math.abs(e.clientY - startY) > 8) {
          clearTimeout(hold); hold = null;
        }
      });
    });
    root.addEventListener("dragstart", function (e) {
      if (touchPress && o.itemOf(e.target)) e.preventDefault();
    });
    root.addEventListener("contextmenu", function (e) {
      var it = o.itemOf(e.target);
      if (!it) return;
      e.preventDefault();
      if (menu) return;
      clearTimeout(hold); hold = null;
      o.open(it, e.clientX, e.clientY, "context");
    });
    root.addEventListener("keydown", function (e) {
      if (!(e.key === "ContextMenu" || (e.shiftKey && e.key === "F10"))) return;
      var it = o.keyItem ? o.keyItem(e) : o.itemOf(e.target);
      if (!it) return;
      e.preventDefault();
      var r = it.getBoundingClientRect();
      o.open(it, r.left + Math.min(r.width / 2, 40), r.top + Math.min(r.height / 2, 40), "key");
    });
  }

  window.MtgMenu = {
    open: openMenu, close: close, isOpen: function () { return !!menu; }, bind: bind,
    item: item, link: link, sep: sep, kebab: kebab, icon: icon, el: el,
    toast: toast, dismissToast: dismissToast, post: post, getJSON: getJSON, fail: fail, csrf: csrf, oweReject: oweReject,
    copyText: copyText, copyAndSay: copyAndSay, collect: collect, pin: pin, enabled: enabled, phone: phone, norm: norm,
    backLanding: function () { return !!(Layers && Layers.landing()); },
    whenClosed: whenClosed, memberKey: memberKey
  };
  if (document.readyState === "complete") settleOwed();
  else document.addEventListener("DOMContentLoaded", settleOwed);
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (f && f.getAttribute && f.getAttribute("action") === "/logout") forgetOwed();
  });

  function open(s, x, y) {
    var name = s.name || "";
    var items = [item("Open card", "card", s.onOpen)];
    if (s.onAdd) {
      items.push(item("Add to deck…", "plus", s.onAdd, { disabled: !!s.addDisabled, title: s.addDisabled }));
    } else if (s.addHref) {
      items.push(link("Add to deck…", "plus", s.addHref));
    }
    if (s.collect) items.push(item("Add to binder", "collection", function () { collect(name); }));
    if (s.watch) {
      if (s.watch.watched || isWatched(name)) items.push(link("On your watchlist", "check", "/watchlist?q=" + enc(name)));
      else items.push(item("Watch this card", "eye", s.watch.onWatch, { focusBack: true }));
      if (s.watch.onArt && window.MtgPrintPick) items.push(item("Printings…", "image", s.watch.onArt));
    }
    if (s.collect) items.push(item("Pin card", "pin", function () { pin(name); }));
    (s.before || []).forEach(function (n) { items.push(n); });
    if (s.copyName !== false) items.push(item("Copy name", "copy", function () { copyAndSay(name, "Name copied."); }));
    items.push(sep());
    var scry = s.scry || "https://scryfall.com/search?q=" + enc("!\"" + name + "\"");
    items.push(link("Open on Scryfall", "external", scry, { ext: true }));
    (s.after || []).forEach(function (n) { items.push(n); });
    return openMenu({ head: shownName(name), label: "Card: " + shownName(name), items: items, focusBack: s.focusBack }, x, y);
  }

  function boxOf(node) {
    var wrap = node && node.closest ? node.closest(".suggest") : null;
    var input = wrap ? wrap.querySelector("input[data-suggest-menu], input[data-suggest-watch]") : null;
    return input;
  }
  var watchedSets = typeof WeakMap === "function" ? new WeakMap() : null;
  function watchedOf(input) {
    if (!watchedSets || !input.hasAttribute("data-suggest-watch")) return null;
    var s = watchedSets.get(input);
    if (!s) {
      s = {};
      try { (JSON.parse(input.getAttribute("data-suggest-watch") || "[]") || []).forEach(function (n) { s[norm(n)] = true; }); }
      catch (e) {  }
      watchedSets.set(input, s);
    }
    return s;
  }
  function setWatched(input, name, on) {
    var s = watchedOf(input);
    if (s) { if (on) s[norm(name)] = true; else delete s[norm(name)]; }
    var list = input.closest(".suggest") && input.closest(".suggest").querySelector(".suggest-list");
    if (list) $$(".wbtn[data-watch]", list).forEach(function (b) {
      if (norm(b.getAttribute("data-watch")) === norm(name)) drawButton(b, b.getAttribute("data-watch"), on);
    });
  }
  function cardRow(target) {
    var li = target && target.closest ? target.closest(".suggest-list li[role=option]") : null;
    return li && !li.hasAttribute("data-href") && li.getAttribute("data-name") && boxOf(li) ? li : null;
  }
  function detailsOf(li) {
    var img = li.querySelector("img.thumb"), ty = li.querySelector(".ty");
    return { name: li.getAttribute("data-name"), img: img ? img.src : "", type: ty ? ty.textContent : "" };
  }
  function openCard(input, li) {
    var name = li.getAttribute("data-name");
    var own = input.mtgCardMenu;
    if (own && own.open) { own.open(name); return; }
    var View = window.MtgCardView;
    if (View && View.open) {
      View.openRead(detailsOf(li), []);
      return;
    }
    location.href = (input.getAttribute("data-suggest-site") || "/cards?q=") + enc(name);
  }
  function rowMenu(li, x, y) {
    var input = boxOf(li);
    if (!input) return;
    var name = li.getAttribute("data-name");
    var watched = watchedOf(input);
    var onState = function (on) { setWatched(input, name, on); };
    var own = input.mtgCardMenu || {};
    open({
      name: name,
      onOpen: function () { openCard(input, li); },
      watch: enabled() ? {
        watched: !!(watched && watched[norm(name)]),
        onWatch: function () { watch({ name: name }, { was: false, onState: onState }).catch(function () {}); },
        onArt: function () {
          artVariants(name, {
            returnFocus: input, onState: onState,
            was: function () { var s = watchedOf(input); return !!(s && s[norm(name)]); },
            onPick: own.pick ? function (p) { own.pick(name, { set_code: p.set, collector_number: String(p.collector_number) }); } : null,
            pickLabel: "Add this printing"
          });
        }
      } : null,
      onAdd: null,
      copyName: false,
      focusBack: input
    }, x, y);
  }
  bind(document, {
    itemOf: cardRow,
    keyItem: function (e) {
      var t = e.target;
      if (!t || !t.matches || !t.matches("input[data-suggest-menu], input[data-suggest-watch]")) return cardRow(t);
      var id = t.getAttribute("aria-activedescendant");
      return id ? cardRow(document.getElementById(id)) : null;
    },
    skip: ".wbtn",
    open: rowMenu
  });
  document.addEventListener("suggest:rows", function (e) {
    var input = e.target;
    if (!enabled() || !input.hasAttribute || !input.hasAttribute("data-suggest-watch")) return;
    var watched = watchedOf(input) || {};
    $$("li[role=option]", input.closest(".suggest")).forEach(function (li) {
      if (li.hasAttribute("data-href") || li.querySelector(".wbtn")) return;
      var name = li.getAttribute("data-name");
      var b = el("button", "wbtn icon");
      b.type = "button";
      b.tabIndex = -1;
      b.setAttribute("data-watch", name);
      drawButton(b, name, !!watched[norm(name)]);
      b.addEventListener("mousedown", function (ev) { ev.preventDefault(); });
      b.addEventListener("click", function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        if (b.disabled) return;
        if (b.classList.contains("on")) { toast("“" + shownName(name) + "” is on your watchlist.", { ok: true, actions: [listLink(name)] }); return; }
        watch({ name: name }, { btn: b, was: false, onState: function (on) { setWatched(input, name, on); } }).catch(function () {});
      });
      li.classList.add("watchable");
      li.appendChild(b);
    });
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", loadWatched);
  else loadWatched();

  window.MtgCardMenu = {
    enabled: enabled, icon: icon, toast: toast, dismissToast: dismissToast, norm: norm,
    shownName: shownName, drawButton: drawButton, listLink: listLink, watch: watch, artVariants: artVariants, collect: collect,
    isWatched: isWatched, markWatched: markWatched, fadeInto: fadeInto,
    open: open, close: close, isOpen: function () { return !!menu; }, bind: bind
  };
})();
