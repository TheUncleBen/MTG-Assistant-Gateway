(function () {
  "use strict";
  if (window.MtgBox) return;
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  var PATHS = {
    x: "<path d='M6 6l12 12M18 6L6 18'/>",
    plus: "<path d='M12 5v14M5 12h14'/>",
    send: "<path d='M4 12l16-8-6 16-2-7z'/>",
    trash: "<path d='M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13'/><path d='M10 11v6M14 11v6'/>",
    check: "<path d='M5 12l4 4L19 6'/>",
    eye: "<path d='M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z'/><circle cx='12' cy='12' r='3'/>",
    flag: "<path d='M5 21V4h12l-2 4 2 4H5'/>",
    undo: "<path d='M9 14L4 9l5-5'/><path d='M4 9h10a6 6 0 0 1 0 12h-3'/>",
    bookmark: "<path d='M6 3h12v18l-6-4-6 4z'/>",
    clone: "<path d='M9 9h11v11H9z'/><path d='M4 15V4h11'/>",
    copy: "<path d='M9 9h11v11H9z'/><path d='M4 15V4h11'/>",
    download: "<path d='M12 4v11M7 10l5 5 5-5'/><path d='M4 20h16'/>",
    lock: "<rect x='5' y='11' width='14' height='10' rx='2'/><path d='M8 11V8a4 4 0 0 1 8 0v3'/>",
    pin: "<path d='M9 3h6l-1 6 4 4H6l4-4z'/><path d='M12 13v8'/>",
    swap: "<path d='M4 7h13l-3-3M20 17H7l3 3'/>",
    next: "<path d='M5 12h14M13 6l6 6-6 6'/>"
  };
  var VERBS = {
    add: "plus", create: "plus", make: "plus", "new": "plus", "import": "plus",
    apply: "check", save: "check", set: "check", use: "check", rename: "check", allow: "check", change: "check",
    ok: "check", done: "check", yes: "check",
    move: "moveto", swap: "swap", replace: "swap", compare: "swap",
    "delete": "trash", remove: "trash", clear: "trash", forget: "trash",
    stop: "x", "stop watching": "eye-off", withdraw: "x", delist: "x", reject: "x", disconnect: "x", unlink: "x", revoke: "lock", disable: "x", leave: "x",
    review: "proposals", open: "next", show: "next", check: "check", watch: "eye", "make it public": "user",
    post: "send", send: "send", report: "flag", next: "next", undo: "undo", put: "undo",
    bookmark: "bookmark", clone: "clone", copy: "copy", download: "download", "make the pdf": "download",
    lock: "lock", pin: "pin"
  };
  function verbIcon(text) {
    var words = String(text || "").toLowerCase().trim();
    var said = Object.keys(VERBS).filter(function (v) { return words.indexOf(v) === 0 && !/^[a-z]/.test(words.slice(v.length)); });
    return said.length ? VERBS[said.sort(function (a, b) { return b.length - a.length; })[0]] : "";
  }
  var MAIN = ".primary, .danger, .btn-primary, .btn-danger, .btn-outline-danger";
  function dress(button) {
    if (!button || !button.matches || !button.matches(MAIN)) return;
    var svg = button.querySelector("svg"), name = verbIcon(button.textContent) || (svg ? "" : "check");
    if (!name || (svg && name === "swap") || button.getAttribute("data-pic") === name) return;
    var fresh = icon(name);
    if (!fresh && !svg) fresh = icon(name = "check");
    if (!fresh) return;
    if (svg) button.replaceChild(fresh, svg);
    else {
      button.insertBefore(fresh, button.firstChild);
    }
    button.setAttribute("data-pic", name);
  }
  function dressAll(acts) { $$("button, a", acts).forEach(dress); }
  function icon(name) {
    var other = window.MtgCardMenu && window.MtgCardMenu.icon;
    if (!PATHS[name]) {
      var drawn = other && other(name);
      return drawn && drawn.childElementCount ? drawn : null;
    }
    var span = el("span");
    span.innerHTML = "<svg class='i' viewBox='0 0 24 24' aria-hidden='true'>" + (PATHS[name] || "") + "</svg>";
    return span.firstChild;
  }
  var MOTION = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  function reduced() { return !!(MOTION && MOTION.matches); }
  var Layers = window.MtgLayers;
  var FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex='0']";
  var FIRST = "input:not([type=hidden]):not([type=radio]):not([type=checkbox]):not([disabled]), textarea:not([disabled]):not([readonly]), select:not([disabled]), input[type=radio]:checked, .acts button:not([disabled]), .acts a[href]";

  var box = null, leaving = null;

  function finish(b) {
    if (b.done) return;
    b.done = true;
    if (leaving === b) leaving = null;
    clearTimeout(b.timer);
    if (b.adopted) {
      var node = b.panel;
      node.classList.remove("in-scrim");
      if (b.home.parent) b.home.parent.insertBefore(node, b.home.next && b.home.next.parentNode === b.home.parent ? b.home.next : null);
      node.hidden = true;
      node.removeAttribute("data-open");
      node.removeAttribute("aria-busy");
      if (b.addressed && b.closeHref && b.closeHref !== "#") {
        try { history.replaceState(history.state, "", b.closeHref); } catch (e) {  }
      }
    }
    if (b.unfit) b.unfit();
    if (b.ears) b.ears.abort();
    b.panel.classList.remove("flow", "pins", "one-scroll", "more-start", "more-end");
    b.panel.style.removeProperty("--pin");
    uncut(b);
    b.panel.querySelectorAll(".field-err").forEach(function (n) { n.hidden = true; });
    b.panel.querySelectorAll("[aria-invalid]").forEach(function (n) { n.removeAttribute("aria-invalid"); });
    b.scrim.inert = false;
    b.scrim.remove();
    if (!box && !leaving) document.documentElement.classList.remove("mtgbox-open");
    if (b.onClose) b.onClose();
    var held = document.activeElement;
    if (b.back && b.back.isConnected && b.back.focus && (!held || held === document.body)) b.back.focus({ preventScroll: true });
  }
  function closeBox(force, fromBack) {
    if (!box || (box.locked && !force)) return;
    var b = box;
    box = null;
    if (b.layer && !fromBack && Layers) Layers.release(b.layer);
    b.layer = null;
    b.scrim.classList.remove("in");
    b.scrim.classList.add("out");
    if (reduced() || !b.scrim.isConnected) { finish(b); return; }
    leaving = b;
    b.scrim.inert = true;
    b.scrim.addEventListener("transitionend", function (e) { if (e.target === b.scrim) finish(b); });
    b.timer = setTimeout(function () { finish(b); }, 320);
  }

  function scroller(b) { return b.panel.classList.contains("flow") ? b.panel : b.panel.querySelector(".body"); }
  function fade(b) {
    [b.panel, b.panel.querySelector(".body")].forEach(function (s) {
      if (!s) return;
      var on = s === scroller(b);
      s.classList.toggle("more-start", on && s.scrollTop > 1);
      s.classList.toggle("more-end", on && s.scrollTop + s.clientHeight < s.scrollHeight - 1);
    });
    if (Layers) Layers.cut(b.panel);
  }
  function even(b) {
    $$(".acts", b.panel).forEach(function (acts) {
      var all = Array.prototype.filter.call(acts.children, function (x) { return x.matches("button, .btn") && x.offsetParent !== null; });
      acts.style.removeProperty("--even");
      acts.classList.remove("lone");
      if (all.length < 2) return;
      acts.classList.add("measure");
      var most = Math.max.apply(null, all.map(function (x) {
        var kept = x.hasAttribute("data-fit-pad") ? x.getAttribute("style") : null;
        if (kept !== null) x.style.padding = "";
        var w = parseFloat(getComputedStyle(x).width);
        if (kept !== null) x.setAttribute("style", kept);
        return w;
      }));
      acts.classList.remove("measure");
      acts.style.setProperty("--even", Math.ceil(most) + "px");
      var gap = parseFloat(getComputedStyle(acts).columnGap) || 0, line = Math.floor((acts.clientWidth + gap) / (Math.ceil(most) + gap));
      acts.classList.toggle("lone", all.length > line && (line < 2 || all.length % line === 1));
    });
  }
  function shown(row) {
    return Array.prototype.filter.call(row.children, function (x) { return x.getClientRects().length; });
  }
  function places(row) {
    var from = row.getBoundingClientRect();
    return shown(row).map(function (x) {
      var at = x.getBoundingClientRect();
      return { at: x, top: at.top - from.top, left: at.left - from.left, mid: (at.top + at.bottom) / 2 - from.top };
    });
  }
  function seenOrder(all) {
    return all.slice().sort(function (a, b) {
      if (a.at === b.at) return 0;
      if (a.top < b.mid && b.top < a.mid) return a.left - b.left;
      return a.top - b.top;
    }).map(function (p) { return p.at; });
  }
  function putIn(row, order) {
    var held = row.contains(document.activeElement) ? document.activeElement : null;
    order.forEach(function (x) { row.appendChild(x); });
    if (held && document.activeElement !== held) held.focus({ preventScroll: true });
  }
  function firstOrder(row) {
    return Array.prototype.slice.call(row.children).sort(function (a, b) { return a.__place - b.__place; });
  }
  function names(x) {
    return Array.prototype.filter.call(x.classList, function (c) { return c !== "turned"; }).sort().join(".");
  }
  var sorting = false;
  function turn(row) {
    if (!row || sorting || !row.getClientRects().length) return;
    var kids = Array.prototype.slice.call(row.children), turned = row.classList.contains("turned");
    if (kids.some(function (x) { return x.__place === undefined; })) {
      if (turned) kids = kids.filter(function (x) { return x.__place !== undefined; }).sort(function (a, b) { return a.__place - b.__place; })
        .concat(kids.filter(function (x) { return x.__place === undefined; }));
      kids.forEach(function (x, i) { x.__place = i; });
    }
    var is = [row.clientWidth, row.style.cssText, names(row), names(row.parentNode), getComputedStyle(row).fontSize].concat(shown(row).map(function (x) {
      return x.__place + ":" + x.textContent + ":" + names(x);
    }).sort()).join("|");
    if (row.__seen === is) return;
    sorting = true;
    if (turned) { row.classList.remove("turned"); putIn(row, firstOrder(row)); }
    var was = places(row), order = seenOrder(was), dom = was.map(function (p) { return p.at; });
    if (!row.matches(".rb") && order.some(function (x, i) { return x !== dom[i]; })) {
      row.classList.add("turned");
      putIn(row, order);
      var same = was.every(function (p) {
        var at = p.at.getBoundingClientRect(), from = row.getBoundingClientRect();
        return Math.abs(at.top - from.top - p.top) < 2 && Math.abs(at.left - from.left - p.left) < 2;
      });
      if (!same) { row.classList.remove("turned"); putIn(row, firstOrder(row)); }
    }
    row.__seen = is;
    sorting = false;
  }
  var turnSize = window.ResizeObserver ? new ResizeObserver(function (list) { list.forEach(function (e) { turn(e.target); }); }) : null;
  function keepOrder(row) {
    if (!row || row.__kept) return;
    row.__kept = true;
    new MutationObserver(function () { turn(row); }).observe(row, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["hidden", "class"] });
    if (turnSize) turnSize.observe(row);
    turn(row);
  }
  function uncut(b) {
    b.panel.style.maxHeight = b.body.style.maxHeight = "";
    if (b.under === undefined) return;
    b.body.style.marginBottom = b.under;
    b.under = undefined;
  }
  function pin(b) {
    b.panel.style.removeProperty("--pin");
    var acts = b.panel.querySelector(".acts"), long = $$("textarea", b.body).some(function (x) { return x.offsetParent !== null; });
    if (!acts || !long || !acts.offsetHeight || !b.panel.classList.contains("flow")) return;
    b.panel.classList.add("pins");
    if (acts.offsetHeight > b.panel.clientHeight / 2) b.panel.classList.remove("pins");
    else b.panel.style.setProperty("--pin", acts.offsetHeight + "px");
  }
  var LINES = 5;
  function line(body) {
    var s = getComputedStyle(body);
    return parseFloat(s.lineHeight) || parseFloat(s.fontSize) * 1.45;
  }
  function reveal(node, b) {
    var s = scroller(b), row = node && node.closest("label, .field") || node;
    if (!s || !row || !b.body.contains(row)) return;
    var room = s.getBoundingClientRect(), at = row.getBoundingClientRect(), edge = 28;
    var foot = parseFloat(b.panel.style.getPropertyValue("--pin")) || 0;
    if (at.height > room.height - foot - 2 * edge) at = node.getBoundingClientRect();
    var over = at.bottom - (room.bottom - foot - edge);
    if (over > 0) s.scrollTop += Math.min(over, Math.max(0, at.top - room.top - edge));
  }
  function show(b) {
    var s = scroller(b);
    if (s === b.panel) s.scrollTop = 0;
    else bring(b);
    b.at = s ? s.scrollTop : 0;
  }
  function inSight(b) {
    var held = document.activeElement, s = scroller(b);
    if (!s || !held || held === b.panel || !s.contains(held) || s.scrollHeight <= s.clientHeight + 1) return;
    var foot = parseFloat(b.panel.style.getPropertyValue("--pin")) || 0, at = held.getBoundingClientRect();
    if (foot && held.closest(".acts")) return;
    if ((at.top + at.bottom) / 2 <= s.getBoundingClientRect().bottom - foot) return;
    if (!b.panel.hasAttribute("tabindex")) b.panel.tabIndex = -1;
    b.panel.focus({ preventScroll: true });
  }
  function moved(b) {
    var s = scroller(b);
    if (s && b.at !== undefined && Math.abs(s.scrollTop - b.at) > 2) b.used = true;
    fade(b);
  }
  function seenPart(field) {
    if (field.offsetParent !== null && field.getClientRects().length) return field.type === "checkbox" && field.checked ? null : field;
    var drawn = field.nextElementSibling;
    return !field.value && drawn && drawn.matches(".msel-btn") && drawn.offsetParent !== null ? drawn : null;
  }
  function bring(b) {
    var held = document.activeElement;
    if (b.body.contains(held)) { reveal(held, b); return; }
    var waits = $$("input[type=checkbox][required], select[required]", b.body).map(seenPart).filter(Boolean)[0];
    if (waits) reveal(waits, b);
  }
  var PARTS = "input:not([type=hidden]), select, textarea, .msel-btn, .pickm-btn, summary, button, .btn, p, li, label, h3";
  var WAITS = "input[type=checkbox][required]";
  function overRow(body, end) {
    var last = null, goesOn = false;
    $$(PARTS, body).forEach(function (x) {
      var q = x.getBoundingClientRect();
      if (q.height < 8 || x.offsetParent === null) return;
      if (q.top < end - 16 && q.bottom > end + 2) goesOn = true;
      if (q.bottom <= end + 2 && (!last || q.bottom > last.bottom)) last = { at: x, top: q.top, bottom: q.bottom };
    });
    if (goesOn || !last || last.at === document.activeElement || last.at.matches(WAITS) || last.at.querySelector(WAITS)) return 0;
    return end - (last.top + (last.bottom - last.top) * 0.6);
  }
  function endInRow(b) {
    var s = scroller(b);
    if (!s) return;
    if (s.scrollHeight <= s.scrollTop + s.clientHeight + 1) return;
    var end = s.getBoundingClientRect().bottom, acts = s === b.panel && b.panel.querySelector(".acts");
    if (acts && acts.getBoundingClientRect().top < end - 16) return;
    var less = overRow(b.body, end);
    if (!less || s.clientHeight - less < LINES * line(b.body)) return;
    var tall = b.panel.getBoundingClientRect().height;
    s.style.maxHeight = Math.floor(s.getBoundingClientRect().height - less) + "px";
    if (less <= 1 || b.panel.getBoundingClientRect().height <= tall - less / 2) return;
    if (s === b.body && b.under === undefined) b.under = s.style.marginBottom;
    if (s === b.body) s.style.marginBottom = Math.ceil(parseFloat(getComputedStyle(s).marginBottom) + less) + "px";
    else s.style.maxHeight = "";
  }
  function fit(b) {
    var panel = b.panel;
    if (!panel.isConnected) return;
    var size = window.innerWidth + "x" + window.innerHeight;
    if (!b.used || b.size !== size) uncut(b);
    b.size = size;
    even(b);
    $$(".acts", panel).forEach(turn);
    panel.classList.remove("flow", "pins");
    var body = panel.querySelector(".body");
    if (body && body.scrollHeight > body.clientHeight + 1 && body.clientHeight < LINES * line(body)) panel.classList.add("flow");
    pin(b);
    var list = body && !panel.classList.contains("one-scroll") && body.querySelector(".pickm[open] .pickm-pop");
    if (list && list.scrollHeight > list.clientHeight + 1 && body.scrollHeight > body.clientHeight + 1) panel.classList.add("one-scroll");
    if (!b.used) {
      var top = scroller(b);
      if (top) top.scrollTop = 0;
      show(b); endInRow(b); show(b);
      if (b.fresh) inSight(b);
      b.fresh = false;
    }
    fade(b);
  }
  function watchFit(b) {
    var queued = false;
    var again = function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; fit(b); });
    };
    var body = b.panel.querySelector(".body"), signal = b.ears.signal;
    b.panel.addEventListener("scroll", function () { moved(b); }, { passive: true, signal: signal });
    if (body) body.addEventListener("scroll", function () { moved(b); }, { passive: true, signal: signal });
    ["wheel", "touchstart", "pointerdown", "keydown"].forEach(function (k) {
      b.panel.addEventListener(k, function () { b.used = true; }, { passive: true, capture: true, signal: signal });
    });
    b.panel.addEventListener("toggle", again, { capture: true, signal: signal });
    window.addEventListener("resize", again, { signal: signal });
    document.addEventListener("mtg:short-words", again, { signal: signal });
    var ro = window.ResizeObserver ? new ResizeObserver(again) : null;
    var kids = function () { if (ro && body) Array.prototype.forEach.call(body.children, function (x) { ro.observe(x); }); };
    if (ro) { ro.observe(b.panel); if (body) ro.observe(body); }
    kids();
    var mo = new MutationObserver(function () { b.fresh = true; kids(); again(); });
    $$(".acts, .body", b.panel).forEach(function (x) { mo.observe(x, { childList: true, subtree: true, characterData: true }); });
    b.unfit = function () { mo.disconnect(); if (ro) ro.disconnect(); };
    fit(b);
  }

  var WRITES = "input:not([type]), input[type=text], input[type=url], input[type=email], input[type=number], input[type=password], input[type=search], textarea";
  function pressMain(panel, e) {
    var at = e.target;
    if (e.defaultPrevented || e.isComposing || e.repeat || e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!at.matches(WRITES) || at.matches("textarea, [type=search], [role=combobox]") || at.form) return;
    if ($$(WRITES, panel).filter(function (x) { return x.getClientRects().length; }).length !== 1) return;
    var main = $$(".acts .primary", panel).filter(function (x) { return x.getClientRects().length && !x.disabled; });
    if (main.length !== 1) return;
    e.preventDefault();
    main[0].click();
  }
  function mount(b, o) {
    closeBox(true, false);
    if (leaving) finish(leaving);
    if (window.MtgMenu && window.MtgMenu.close) window.MtgMenu.close(false);
    var sc = b.scrim, panel = b.panel;
    b.ears = new AbortController();
    sc.addEventListener("click", function (e) {
      if (e.target === sc) { closeBox(); return; }
      var c = e.target.closest ? e.target.closest("[data-cancel], .bx") : null;
      if (c && panel.contains(c)) { e.preventDefault(); closeBox(); }
    });
    panel.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeBox(); return; }
      if (e.key === "Enter") pressMain(panel, e);
      if (e.key !== "Tab") return;
      var f = $$(FOCUSABLE, panel).filter(function (x) { return x.offsetParent !== null && !x.closest("[hidden]"); });
      if (!f.length) { e.preventDefault(); return; }
      if (e.shiftKey && (document.activeElement === f[0] || document.activeElement === panel)) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }, { signal: b.ears.signal });
    document.documentElement.classList.add("mtgbox-open");
    document.body.appendChild(sc);
    box = b;
    if (reduced()) sc.classList.add("in");
    else requestAnimationFrame(function () { sc.classList.add("in"); });
    watchFit(b);
    b.focusFirst();
    show(b);
    inSight(b);
    if (Layers) b.layer = Layers.open({ name: "box", entry: !o.fromAddress, close: function () { if (box === b) closeBox(true, true); } });
    return b;
  }
  function methods(b, parts) {
    var panel = b.panel, h = parts.title, body = parts.body, note = parts.note, acts = parts.acts;
    b.body = body;
    b.acts = acts;
    b.locked = false;
    b.isOpen = function () { return box === b; };
    b.close = function () { if (box === b) closeBox(true); };
    b.lock = function (on) { b.locked = !!on; panel.setAttribute("data-locked", on ? "true" : "false"); };
    b.note = function (text, error, actions) {
      note.hidden = !text;
      note.textContent = text || "";
      (actions || []).forEach(function (a) { a.className = "btn small"; note.appendChild(document.createTextNode(" ")); note.appendChild(a); });
      note.className = "notice boxnote" + (error ? " error" : " ok");
    };
    b.fieldError = function (field, text) {
      var line = field.parentNode.querySelector(".field-err");
      if (!line) {
        line = el("p", "field-err");
        line.id = (field.id || "f") + "-err";
        line.setAttribute("role", "alert");
        var at = field.closest(".suggest") || field, pick = at.nextElementSibling;
        (pick && pick.matches(".msel-btn") ? pick : at).insertAdjacentElement("afterend", line);
        field.addEventListener("input", function () { line.hidden = true; field.removeAttribute("aria-invalid"); field.removeAttribute("aria-describedby"); });
      }
      line.textContent = text;
      line.hidden = false;
      field.setAttribute("aria-invalid", "true");
      field.setAttribute("aria-describedby", line.id);
      field.focus();
    };
    b.busy = function (on) {
      $$("button", acts).forEach(function (x) { x.disabled = !!on || x.hasAttribute("data-gate-off"); });
      panel.setAttribute("aria-busy", on ? "true" : "false");
    };
    b.setTitle = function (t) { h.textContent = t; };
    b.setBody = function (node) { body.textContent = ""; body.appendChild(node); };
    b.setActions = function (nodes) {
      acts.textContent = "";
      nodes.forEach(function (n) { if (n) acts.appendChild(n); });
      dressAll(acts);
    };
    b.focusFirst = function () {
      var f = $$(FIRST, panel).filter(function (x) { return x.offsetParent !== null && !x.closest("[hidden]"); });
      var row = f[0] && f[0].closest(".acts.turned");
      f = row ? f.filter(function (x) { return row.contains(x); }).sort(function (a, b) { return a.__place - b.__place; })[0] : f[0];
      if (!f) f = panel.querySelector(".bx");
      if (f) f.focus({ preventScroll: true });
    };
    return b;
  }
  function closeButton() {
    var x = el("button", "bx");
    x.type = "button";
    x.setAttribute("aria-label", "Close");
    x.title = "Close";
    x.appendChild(icon("x"));
    return x;
  }
  function keepClose(panel, x) {
    if (x.parentNode && x.parentNode.classList.contains("bxhold")) return;
    var hold = el("div", "bxhold");
    hold.appendChild(x);
    panel.insertBefore(hold, panel.firstChild);
  }
  var titles = 0;
  function openBox(o) {
    o = o || {};
    var sc = el("div", "mtgbox-scrim");
    var panel = el("div", "mtgbox" + (o.wide ? " wide" : ""));
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    var head = el("div", "bh");
    var h = el("h2", null, o.title || "");
    h.id = "mtgbox-title" + (titles++ ? "-" + titles : "");
    panel.setAttribute("aria-labelledby", h.id);
    if (o.label) panel.setAttribute("aria-label", o.label);
    head.appendChild(h);
    panel.appendChild(head);
    keepClose(panel, closeButton());
    var body = el("div", "body");
    panel.appendChild(body);
    var note = el("p", "notice error boxnote");
    note.setAttribute("role", "alert");
    note.hidden = true;
    panel.appendChild(note);
    var acts = el("div", "acts");
    panel.appendChild(acts);
    sc.appendChild(panel);
    var b = methods({ scrim: sc, panel: panel, back: o.returnFocus || document.activeElement, onClose: o.onClose },
      { title: h, body: body, note: note, acts: acts });
    b.setBody(typeof o.body === "function" ? o.body(b) : (o.body || el("div")));
    b.setActions(o.actions || []);
    return mount(b, o);
  }
  function openElement(which, o) {
    o = o || {};
    var node = typeof which === "string" ? document.getElementById(which) : which;
    if (!node) return null;
    if (box && box.panel === node) return box;
    if (leaving && leaving.panel === node) finish(leaving);
    var sc = el("div", "mtgbox-scrim");
    var home = { parent: node.parentNode, next: node.nextSibling };
    var h = node.querySelector(".bh h2") || node.querySelector("h2");
    var bx = node.querySelector(".bx");
    var closeHref = bx && bx.getAttribute ? bx.getAttribute("href") : null;
    if (!bx) {
      var head = node.querySelector(".bh");
      if (!head) { head = el("div", "bh"); if (h) head.appendChild(h); node.insertBefore(head, node.firstChild); }
      bx = closeButton();
    }
    keepClose(node, bx);
    var body = node.querySelector(".body"), acts = node.querySelector(".acts");
    if (!acts) { acts = el("div", "acts"); node.appendChild(acts); }
    var note = node.querySelector(".boxnote");
    if (!note) {
      note = el("p", "notice error boxnote");
      note.setAttribute("role", "alert");
      note.hidden = true;
      node.insertBefore(note, acts);
    }
    dressAll(acts);
    node.classList.add("mtgbox", "in-scrim");
    node.setAttribute("role", "dialog");
    node.setAttribute("aria-modal", "true");
    node.hidden = false;
    sc.appendChild(node);
    var b = methods({
      scrim: sc, panel: node, adopted: true, home: home, closeHref: closeHref, addressed: !!o.fromAddress,
      back: o.returnFocus || document.activeElement, onClose: o.onClose
    }, { title: h || el("h2"), body: body || node, note: note, acts: acts });
    return mount(b, o);
  }
  function boxButton(text, cls, onClick, o) {
    o = o || {};
    var b = el("button", cls || "", "");
    b.type = "button";
    var drawn = o.icon && icon(o.icon);
    if (drawn) b.appendChild(drawn);
    b.appendChild(document.createTextNode((o.icon ? " " : "") + text));
    if (o.cancel) b.setAttribute("data-cancel", "");
    if (onClick) b.addEventListener("click", onClick);
    return b;
  }
  function setText(node, text) {
    if (!node) return;
    Array.prototype.slice.call(node.childNodes).forEach(function (n) {
      if (n.nodeType !== 1 || !n.matches("svg, img, [aria-hidden]")) node.removeChild(n);
    });
    node.appendChild(document.createTextNode((node.firstChild ? " " : "") + text));
    if (node.closest && node.closest(".mtgbox .acts")) dress(node);
  }
  function confirm(o) {
    o = o || {};
    var okBtn = boxButton(o.ok || "OK", o.danger ? "danger" : "primary", function () {
      var out = o.onOk ? o.onOk(b) : null;
      if (out && typeof out.then === "function") {
        b.busy(true);
        out.then(function (keep) { if (keep !== true) b.close(); else b.busy(false); }, function () { b.busy(false); });
        return;
      }
      if (out !== true) b.close();
    }, { icon: o.icon });
    var cancelBtn = boxButton(o.cancel || "Cancel", "btn", null, { cancel: true });
    var b = openBox({
      title: o.title || "", wide: o.wide,
      body: o.body || el("p", null, o.text || ""),
      actions: [cancelBtn, okBtn],
      returnFocus: o.returnFocus, onClose: o.onClose
    });
    if (o.focus === "cancel") cancelBtn.focus({ preventScroll: true });
    return b;
  }

  function focusFor(opener) {
    var menu = opener && opener.closest("details.dd");
    return (menu && menu.querySelector("summary")) || opener;
  }
  document.addEventListener("keydown", function (e) {
    var form = e.key === "Enter" && !e.isComposing && !e.defaultPrevented && e.target.matches("input") && e.target.form;
    if (!form) return;
    var inside = !!box && box.panel.contains(e.target);
    var first = [].filter.call(form.elements, function (x) { return x.type === "submit"; })[0];
    if (!first || first.formMethod !== "dialog" && !(inside && first.hasAttribute("data-box-open"))) return;
    e.preventDefault();
    if (!inside) return;
    var main = $$(".primary, .btn-primary", box.panel).filter(function (x) { return x.form === form && x.offsetParent; })[0];
    if (main) main.click();
  });
  var pressed = null;
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter") return;
    if (e.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
    if (!e.repeat) pressed = e.target;
    else if (e.target !== pressed && !e.target.matches("textarea") && !e.target.isContentEditable) { e.preventDefault(); e.stopPropagation(); }
  }, true);
  document.addEventListener("keydown", function (e) {
    var form = e.key === "Enter" && !e.isComposing && e.target.matches("input:not([type=button]):not([type=submit]):not([type=reset]):not([type=file])") && e.target.form;
    var first = form && Array.prototype.filter.call(form.elements, function (x) { return x.type === "submit"; })[0];
    if (first && first.matches(".danger, .btn-danger, .btn-outline-danger")) e.preventDefault();
  });
  document.addEventListener("keydown", function (e) { if (box && e.key === "Escape" && !box.panel.contains(e.target)) closeBox(); });
  document.addEventListener("click", function (e) {
    var opener = e.target && e.target.closest ? e.target.closest("[data-box-open]") : null;
    if (!opener || e.defaultPrevented) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    var node = document.getElementById(opener.getAttribute("data-box-open"));
    if (!node) return;
    e.preventDefault();
    var menu = opener.closest("details.dd[open]");
    if (menu) {
      if (window.MtgDropdowns && window.MtgDropdowns.close) window.MtgDropdowns.close(menu);
      else menu.removeAttribute("open");
    }
    openElement(node, { returnFocus: focusFor(opener) });
  });
  var ROWS = ".ui-head > .acts, .rbar, .sp-sheet-foot, .gf-controls, [data-keep-order]";
  function keepRows() { $$(ROWS).forEach(keepOrder); }
  keepRows();
  document.addEventListener("DOMContentLoaded", keepRows);
  window.addEventListener("load", keepRows);
  function openAddressed() {
    var first = document.querySelector(".ui-box[data-open]");
    if (first) openElement(first, { fromAddress: true, returnFocus: focusFor(document.querySelector("[data-box-open='" + first.id + "']")) });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", openAddressed);
  else openAddressed();

  function reload(said) {
    if (!box) { location.reload(); return; }
    var again = boxButton("Reload", "btn", function () { location.reload(); });
    window.MtgMenu.toast(said, { ok: true, actions: [again], ms: 120000 });
  }
  window.MtgBox = {
    open: openBox, openElement: openElement, confirm: confirm, button: boxButton, setText: setText,
    close: function () { closeBox(true); }, isOpen: function () { return !!box; },
    current: function () { return box; }, dress: dress, reload: reload, keepOrder: keepOrder, overRow: overRow
  };
})();
