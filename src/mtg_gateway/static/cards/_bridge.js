var Bridge = (function () {
  "use strict";
  var PROTOCOL = "2026-01-26";
  var host = window.parent;
  var pending = {}, nextId = 1, hostCaps = {}, hostCtx = {}, handlers = {};

  function post(msg) { host.postMessage(msg, "*"); }
  function request(method, params) {
    return new Promise(function (resolve, reject) {
      var id = nextId++;
      pending[id] = { resolve: resolve, reject: reject };
      post({ jsonrpc: "2.0", id: id, method: method, params: params || {} });
    });
  }
  function notify(method, params) { post({ jsonrpc: "2.0", method: method, params: params || {} }); }
  function reply(id, result) { post({ jsonrpc: "2.0", id: id, result: result }); }
  function replyError(id, code, message) { post({ jsonrpc: "2.0", id: id, error: { code: code, message: message } }); }

  window.addEventListener("message", function (ev) {
    if (ev.source !== host) return;
    var m = ev.data;
    if (!m || m.jsonrpc !== "2.0") return;
    if (m.id !== undefined && m.method === undefined) {
      var p = pending[m.id];
      if (!p) return;
      delete pending[m.id];
      if (m.error) p.reject(m.error); else p.resolve(m.result);
      return;
    }
    switch (m.method) {
      case "ui/notifications/tool-result": if (handlers.result) handlers.result(m.params || {}); break;
      case "ui/notifications/host-context-changed": applyContext(m.params || {}); break;
      case "ui/notifications/tool-input": case "ui/notifications/tool-input-partial":
      case "ui/notifications/tool-cancelled": case "ui/notifications/request-teardown": break;
      case "ui/resource-teardown": if (m.id !== undefined) reply(m.id, {}); break;
      case "ping": if (m.id !== undefined) reply(m.id, {}); break;
      default: if (m.id !== undefined) replyError(m.id, -32601, "Method not found");
    }
  });

  var dark = window.matchMedia("(prefers-color-scheme:dark)");
  function themed() {
    document.documentElement.setAttribute("data-theme", hostCtx.theme || (dark.matches ? "dark" : "light"));
  }
  dark.addEventListener("change", themed);
  themed();

  function applyContext(ctx) {
    if (!ctx) return;
    Object.keys(ctx).forEach(function (k) { hostCtx[k] = ctx[k]; });
    var root = document.documentElement;
    themed();
    var vars = ctx.styles && ctx.styles.variables;
    if (vars) Object.keys(vars).forEach(function (k) {
      root.style.setProperty(k.indexOf("--") === 0 ? k : "--" + k, String(vars[k]));
    });
    var fonts = ctx.styles && ctx.styles.css && ctx.styles.css.fonts;
    if (fonts && !document.getElementById("hostfonts")) {
      var st = document.createElement("style"); st.id = "hostfonts"; st.textContent = String(fonts);
      document.head.appendChild(st);
    }
    var ins = ctx.safeAreaInsets;
    if (ins) ["top", "right", "bottom", "left"].forEach(function (side) {
      if (typeof ins[side] === "number") root.style.setProperty("--inset-" + side, ins[side] + "px");
    });
    if (ctx.displayMode) root.setAttribute("data-display", String(ctx.displayMode));
    var sw = window.screen && window.screen.width;
    if (ctx.platform === "mobile" || (sw && window.innerWidth > sw * 1.25)) root.setAttribute("data-narrow", "");
    if (handlers.context) handlers.context(hostCtx);
  }

  var pen = document.createElement("canvas").getContext("2d"), inch = document.createElement("i");
  inch.style.cssText = "position:absolute;top:0;left:0;width:1em;height:1em;visibility:hidden";
  inch.setAttribute("aria-hidden", "true");
  document.body.appendChild(inch);
  function watch(f) {
    if (!window.ResizeObserver) return;
    var o = new ResizeObserver(f);
    o.observe(document.body); o.observe(inch);
  }
  var sizeTimer = null, lastSize = "";
  function reportSize() {
    clearTimeout(sizeTimer);
    sizeTimer = setTimeout(function () {
      var b = document.body.getBoundingClientRect(), w = Math.ceil(b.width), h = Math.ceil(b.height);
      if (w + "x" + h === lastSize) return;
      lastSize = w + "x" + h;
      notify("ui/notifications/size-changed", { width: w, height: h });
    }, 80);
  }
  watch(reportSize);

  function widest(name, room) {
    var most = 0, t, m, g = document.createRange(), nodes = document.createTreeWalker(name, 4), word = /[^\s]+/g;
    function fits(w) { if (w <= room) most = Math.max(most, w); }
    while ((t = nodes.nextNode())) if (getComputedStyle(m = t.parentElement).whiteSpace === "nowrap") fits(m.getBoundingClientRect().width + sum(m, "marginLeft"));
    else while ((m = word.exec(t.nodeValue))) {
      g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
      rects(g).forEach(function (q) { fits(q.width); });
    }
    return most;
  }
  function wordy() {
    var root = document.documentElement, names = document.querySelectorAll(".row > * > .name, li > .txt > .name");
    if (!names.length) return;
    document.querySelectorAll(".wordy").forEach(function (row) { row.classList.remove("wordy"); });
    root.classList.add("wordlong");
    var rows = Array.prototype.map.call(names, function (name) {
      var row = name.parentElement.parentElement, room = row.clientWidth - sum(row, "paddingLeft paddingRight");
      return [row, widest(name, room) > name.getBoundingClientRect().width + 0.1];
    });
    root.classList.remove("wordlong");
    rows.forEach(function (r) {
      if (r[1]) rows.forEach(function (o) { if (o === r || o[0].parentElement === r[0].parentElement) o[0].classList.add("wordy"); });
    });
  }
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", wordy);
  watch(wordy);
  if (window.MutationObserver) new MutationObserver(wordy).observe(document.body, { childList: true, subtree: true });

  function edges() {
    Array.prototype.forEach.call(document.querySelectorAll(".chips"), function (n) {
      var over = n.scrollWidth > n.clientWidth;
      n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
      n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
      if (!n.dataset.edges) { n.dataset.edges = "1"; n.addEventListener("scroll", edges, { passive: true }); }
    });
  }
  function peek() {
    [].forEach.call(document.querySelectorAll(".chips"), function (n) {
      var steps = ["", "tight", "tighter"];
      function part() {
        var end = n.getBoundingClientRect().left + n.clientWidth, first = n.firstElementChild;
        if (!first || n.scrollWidth <= n.clientWidth) return true;
        var cut = [].filter.call(n.children, function (b) { return b.getBoundingClientRect().right + n.scrollLeft > end + 0.5; })[0];
        return end - cut.getBoundingClientRect().left - n.scrollLeft >= 30;
      }
      function wear(k) { n.classList.toggle("tight", k > 0); n.classList.toggle("tighter", k > 1); }
      for (var k = 0; k < steps.length; k++) { wear(k); if (part()) return; }
      wear(0);
    });
    edges();
  }
  var places = new WeakMap();
  function inOrder(box, seen) {
    var now = [].filter.call(box.children, function (b) { return seen.indexOf(b) >= 0; });
    if (seen.every(function (b, k) { return now[k] === b; })) return;
    var stay = seen.indexOf(document.activeElement);
    seen.forEach(function (b, k) { if (k !== stay) { if (k < stay) box.insertBefore(b, seen[stay]); else box.appendChild(b); } });
  }
  function buttons() {
    [].forEach.call(document.querySelectorAll(".actions, .btns"), function (a) {
      var inRow = a.matches(".btns"), box = inRow ? a.parentElement : a, narrow = innerWidth < (inRow ? 481 : 600);
      var room = box.clientWidth - sum(box, "paddingLeft paddingRight"), gap = sum(a, "columnGap");
      var all = [].slice.call(a.children), rows = [[]];
      all.forEach(function (b, k) { if (!places.has(b)) places.set(b, k); });
      all.sort(function (x, y) { return places.get(x) - places.get(y); });
      all.forEach(function (b) { b.style.flex = ""; });
      a.classList.remove("wrapped");
      all = all.filter(function (b) { return b.getClientRects().length; });
      function below() {
        var b = inRow && all.length && a.previousElementSibling;
        return !!b && a.getBoundingClientRect().top >= b.getBoundingClientRect().bottom - 1;
      }
      var under = below();
      if (under && all.length === 1 && all[0].matches("button, a")) { a.classList.add("wrapped"); all[0].style.flex = "1 1 auto"; }
      if (room <= 0 || all.length < 2 || all.some(function (b) { return !b.matches("button, a"); })) return;
      all.sort(function (x, y) { return x.matches(".primary") - y.matches(".primary"); });
      all.forEach(function (b) { b.style.flex = "none"; });
      var wide = all.map(function (b) { return Math.ceil(b.getBoundingClientRect().width); });
      function most(ks) { return Math.max.apply(null, ks.map(function (k) { return wide[k]; })); }
      for (var i = all.length - 1; i >= 0; i--) {
        var ks = [i].concat(rows[0]);
        if (rows[0].length && most(ks) * ks.length + gap * (ks.length - 1) > room) rows.unshift([i]); else rows[0] = ks;
      }
      var seen = [];
      rows.reverse();
      function share() {
        a.classList.toggle("wrapped", under || rows.length > 1);
        rows.forEach(function (row) {
          var each = narrow || under || rows.length > 1 ? "calc((100% - " + gap * (row.length - 1) + "px) / " + row.length + ")" : most(row) + "px";
          row.forEach(function (k) { all[k].style.flex = "0 0 " + each; });
        });
      }
      share();
      if (!under && (under = below())) share();
      rows.forEach(function (row) { row.forEach(function (k) { seen.push(all[k]); }); });
      inOrder(a, seen);
    });
  }
  function titles() {
    var least = sum(document.body, "fontSize");
    if (pen) [].forEach.call(document.querySelectorAll("h1"), function (h) {
      h.style.zoom = ""; h.style.removeProperty("--zoom");
      var s = getComputedStyle(h), size = parseFloat(s.fontSize), box = h;
      while (/^(inline|contents)$/.test(getComputedStyle(box).display)) box = box.parentElement;
      var room = box.clientWidth - sum(box, "paddingLeft paddingRight") - 1;
      if (room <= 0) return;
      pen.font = s.fontWeight + " " + s.fontSize + " " + s.fontFamily;
      var most = Math.max.apply(null, h.textContent.split(/\s+/).map(function (w) { return pen.measureText(w).width; }));
      if (most > room && size > least) h.style.setProperty("--zoom", h.style.zoom = Math.max(least / size, Math.floor(1000 * room / most) / 1000));
    });
  }
  function shapes() { titles(); buttons(); }
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", shapes);
  watch(shapes);
  if (window.MutationObserver) new MutationObserver(shapes).observe(document.body, { childList: true, subtree: true });
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", peek);
  watch(peek);
  if (window.MutationObserver) new MutationObserver(peek).observe(document.body, { childList: true, subtree: true });

  var LINES = "h1, h2, h3, p, li, .name, .sub, .text", NB = "\u00a0";
  var GLUE_SKIP = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .pill, .sr-only, [contenteditable]";
  var UNIT = new RegExp("^(?:min|h|d|(?:card|deck|set|day|hour|minute|week|month|year|game|turn|word|line|member|package|folder|list|alert|" +
    "change|row|tag|printing|report|time|item|result|page|file|symbol|source|warning)s?|cop(?:y|ies)|entr(?:y|ies)|" +
    "categor(?:y|ies)|kept|aside|not|%)(?!\\p{L})", "u");
  var kept = new WeakMap(), rooms, fitAt, seen, look;
  function fits(run, room) { return run <= room - 0.5; }
  function sum(e, ks) {
    return ks.split(" ").reduce(function (n, k) { return n + (parseFloat(getComputedStyle(e)[k]) || 0); }, 0);
  }
  function wide(qs) { return qs.reduce(function (n, q) { return n + q.width; }, 0); }
  function rects(x) { return [].slice.call(x.getClientRects()); }
  function roomOf(e) {
    while (/^(inline|contents)$/.test(getComputedStyle(e).display)) e = e.parentElement;
    if (!rooms.has(e)) rooms.set(e, wide(rects(e)) - sum(e, "paddingLeft paddingRight borderLeftWidth borderRightWidth"));
    return rooms.get(e);
  }
  function plan(t, el, out) {
    var v = t.nodeValue, r = kept.get(t), p = t.parentElement, s = getComputedStyle(p), on = {}, at = 0, gap = 5, i;
    if (!r || r.now !== v) kept.set(t, r = { now: v, src: v.split(/([ \t\n]+)/), on: {}, bad: {} });
    var src = r.src, end = src.length - (src[src.length - 1] ? 1 : 3), room = roomOf(p);
    if (pen) { pen.font = s.fontWeight + " " + s.fontSize + " " + s.fontFamily; gap = pen.measureText(NB).width; }
    var words = src.map(function (x, k) {
      var g = document.createRange();
      g.setStart(t, at); g.setEnd(t, at += r.on[k] ? 1 : x.length);
      return k % 2 ? [] : rects(g);
    });
    function join(i) {
      var a = i - 1, z = i + 1, k = [i, Math.round(room), s.fontSize], drawn = true, qs = [];
      on[i] = 1;
      while (on[a - 1]) a -= 2;
      while (on[z + 1]) z += 2;
      var w = gap * (z - a) / 2;
      for (; a <= z; a++) { qs = qs.concat(words[a]); if (a % 2) drawn = drawn && r.on[a]; }
      var split = qs.some(function (q) { return q.top > qs[0].bottom - 2; });
      if (split && drawn) r.bad[k] = 1;
      if (r.bad[k] || split && !fits(w + wide(qs), room)) delete on[i];
    }
    var tag = el && el.matches(".head > h1") && el.parentElement.querySelector("h1 + .badge, h1 + .badges > .badge");
    var tail = tag && words[end] && wide(rects(tag));
    if (tail) {
      tail += sum(tag, "fontSize") / 2;
      var last = words[end].slice(-1)[0], start = Math.min.apply(null, rects(el).filter(function (q) { return q.bottom > last.top + 2; }).map(function (q) { return q.left; }));
      var apart = !fits(last.right - start + tail, room);
      if (apart !== tag.classList.contains("apart")) out.push(function () { tag.classList.toggle("apart"); });
    }
    var facts = {}, from = 0;
    if (src.indexOf("·") >= 0 && !p.closest(".name, [data-name]")) for (i = 0; i <= src.length + 1; i += 2)
      if (i >= src.length || src[i] === "·") { if (i - from <= 10) for (var f = from + 1; f < i - 1; f += 2) facts[f] = src[f - 1] && src[f + 1]; from = i + 2; }
    for (i = 1; i < end; i += 2) if (src[i + 1] === "·") join(i);
    for (i = 1; i < end; i += 2)
      if (on[i]) continue;
      else if (facts[i] || /^#\d/.test(src[i + 1]) || !p.closest(".name, [data-name]") && /^\d[\d,.]*$/.test(src[i - 1].split(/[^\p{L}\p{N},.]/u).pop()) && UNIT.test(src[i + 1])) join(i);
    for (i = end - 1 - (tail && fits(wide(words[end]) + tail, room) ? 2 : 0); el && i > 0; i -= 2)
      if ((i === end - 1 || /\n/.test(src[i + 2])) && !on[i] && !/\n/.test(src[i]) && words[i + 1][0] && words[i - 1][0] && src[i + 1].indexOf(NB) < 0 &&
          (r.on[i] || words[i + 1][0].top > words[i - 1].slice(-1)[0].bottom - 2)) join(i);
    var now = src.map(function (x, k) { return on[k] ? NB : x; }).join("");
    if (now !== v) out.push(function () { t.nodeValue = r.now = now; r.on = on; });
  }
  function fit() {
    var todo = new Map(), out = [], now = [innerWidth, sum(document.documentElement, "fontSize"), sum(document.body, "fontSize")].join();
    function each(e, f) { var t, w = document.createTreeWalker(e, 4); while ((t = w.nextNode())) f(t); }
    fitAt = 0; rooms = new Map();
    if (now !== look) each(document.body, function (t) {
      var r = kept.get(t);
      if (r && r.now === t.nodeValue) { r.on = {}; r.bad = {}; r.now = r.src.join(""); if (r.now !== t.nodeValue) t.nodeValue = r.now; }
    });
    look = now;
    each(document.body, function (t) { if (/·|\d|\u00a0/.test(t.nodeValue)) todo.set(t); });
    document.querySelectorAll(LINES + ", button, a.link").forEach(function (el) {
      var last;
      if (el.querySelector(LINES)) return;
      each(el, function (t) { if (/\S/.test(t.nodeValue)) last = t; });
      if (last) todo.set(last, el);
    });
    todo.forEach(function (el, t) { if (rects(t.parentElement)[0] && !t.parentElement.closest(GLUE_SKIP)) plan(t, el, out); });
    if (!out[0]) return;
    out.forEach(function (f) { f(); });
    if (seen) seen.takeRecords();
    later();
  }
  function later() { if (!fitAt) fitAt = requestAnimationFrame(fit); }
  watch(later);
  if (window.MutationObserver) new MutationObserver(function () { look = ""; shapes(); later(); }).observe(document.documentElement, { attributes: true });
  if (window.MutationObserver) (seen = new MutationObserver(later)).observe(document.body, { childList: true, subtree: true, characterData: true });
  var STOPS = "button, a[href], input, select, textarea, [tabindex]", held = null, opener = null, VIEW = ".detail, .backrow";
  function plain(e) { return (e.getAttribute("aria-label") || e.textContent).replace(/\u00a0/g, " ").replace(/^[▾▸] /, ""); }
  function drawn(e) { return !!e.getClientRects().length; }
  function stops(box) { return [].filter.call(box.querySelectorAll(STOPS), function (e) { return e.tabIndex >= 0 && drawn(e); }); }
  function placeOf(e) {
    var boxes = [];
    for (var b = e.parentElement; b && b !== document.body; b = b.parentElement) if (b.id) boxes.push([b.id, stops(b).indexOf(e)]);
    return { node: e, id: e.id, tag: e.tagName, name: plain(e), boxes: boxes, view: !!e.closest(VIEW), act: !!e.closest(".actions, .btns") };
  }
  function again(p) {
    var i, box, all, same, said = $("status");
    if (p.node.isConnected && drawn(p.node)) return p.node;
    if (p.id && $(p.id) && drawn($(p.id))) return $(p.id);
    for (i = 0; i < p.boxes.length; i++) if ((box = $(p.boxes[i][0]))) {
      same = stops(box).filter(function (e) { return e.tagName === p.tag && plain(e) === p.name; });
      if (same.length) return same[Math.min(same.length - 1, stops(box).slice(0, p.boxes[i][1]).filter(function (e) { return same.indexOf(e) >= 0; }).length)];
    }
    if (p.act && said && drawn(said)) { said.tabIndex = -1; return said; }
    for (i = 0; i < p.boxes.length; i++) if ((box = $(p.boxes[i][0])) && (all = stops(box)).length) return all[Math.max(0, Math.min(p.boxes[i][1], all.length - 1))];
    return null;
  }
  function keepFocus() {
    var on = document.activeElement, view, to;
    if (!held || !document.hasFocus() || on && on !== document.body && drawn(on)) return;
    view = [].filter.call(document.querySelectorAll(VIEW), drawn)[0];
    if (view && !held.view) to = stops(view)[0];
    else to = again(!view && held.view && opener || held);
    if (to && to.disabled) held.node = to; else if (to) to.focus({ preventScroll: true });
  }
  document.addEventListener("focusin", function (e) {
    var now = placeOf(e.target);
    if (now.view && held && !held.view) opener = held;
    held = now;
  });
  document.addEventListener("pointerdown", function (e) { if (e.target.closest(STOPS) !== document.activeElement) held = null; });
  if (window.MutationObserver) new MutationObserver(function () { requestAnimationFrame(keepFocus); })
    .observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "disabled"] });
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function number(n) { return Number(n).toLocaleString("en-US"); }
  function count(n, word) { return number(n) + " " + word + (Number(n) === 1 ? "" : "s"); }
  function money(n) { return "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function creator(label) {
    var s = String(label || ""), end = s.slice(-1) === ")" ? s.lastIndexOf(" (") : 0;
    if (s.indexOf("app: ") === 0) return end > 5 ? s.slice(5, end) : "an assistant";
    return s === "browser" ? "you, in your browser" : s === "admin" ? "the administrator" : s;
  }
  function day(when, time) {
    var d = new Date(when), o = { month: "short", day: "numeric" };
    if (isNaN(d)) return String(when);
    if (d.getFullYear() !== new Date().getFullYear()) o.year = "numeric";
    return d.toLocaleDateString([], o).replace(/ /g, NB) + (time ? ", " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
  }
  function $(id) { return document.getElementById(id); }

  var ICONS = {
    clock: [["circle", {cx: "12", cy: "12", r: "9"}], ["path", {d: "M12 7v5l3 2"}]],
    check: [["path", {d: "M5 12l4 4L19 6"}]],
    alert: [["circle", {cx: "12", cy: "12", r: "9"}], ["path", {d: "M12 7v6M12 16.5v.5"}]],
    pause: [["path", {d: "M9 6v12M15 6v12"}]],
    refresh: [["path", {d: "M20 12a8 8 0 1 1-2.3-5.7"}], ["path", {d: "M20 4v5h-5"}]],
    spinner: [["path", {d: "M12 3a9 9 0 1 0 9 9"}]],
    x: [["path", {d: "M6 6l12 12M18 6L6 18"}]],
    back: [["path", {d: "M9 14L4 9l5-5"}], ["path", {d: "M4 9h10a6 6 0 0 1 0 12h-3"}]],
    arrows: [["path", {d: "M4 8h13l-3-3M20 16H7l3 3"}]],
    hourglass: [["path", {d: "M7 3h10M7 21h10M8 3c0 5 8 6 8 9s-8 4-8 9M16 3c0 5-8 6-8 9"}]],
    shield: [["path", {d: "M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z"}]],
    triangle: [["path", {d: "M12 4l9 16H3z"}], ["path", {d: "M12 10v4M12 17v.5"}]],
    hand: [["path", {d: "M8 13V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v7c0 4-2.5 7-6 7-2.5 0-4-1.5-5.5-3.5L4 13.5a1.5 1.5 0 0 1 2.3-1.9L8 13"}]],
    trash: [["path", {d: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"}], ["path", {d: "M10 11v6M14 11v6"}]],
    link: [["path", {d: "M10 14a4 4 0 0 1 0-5.7l3-3a4 4 0 0 1 5.7 5.7l-1.5 1.5"}], ["path", {d: "M14 10a4 4 0 0 1 0 5.7l-3 3a4 4 0 0 1-5.7-5.7l1.5-1.5"}]],
    camera: [["path", {d: "M4 8h4l2-3h4l2 3h4v11H4z"}], ["circle", {cx: "12", cy: "13", r: "3"}]],
    stats: [["path", {d: "M4 20V10M10 20V4M16 20v-7M22 20H2"}]],
    search: [["circle", {cx: "11", cy: "11", r: "7"}], ["path", {d: "M20 20l-4-4"}]]
  };
  function icon(name) {
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "i"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
    (ICONS[name] || ICONS.check).forEach(function (part) {
      var node = document.createElementNS(ns, part[0]);
      Object.keys(part[1]).forEach(function (k) { node.setAttribute(k, part[1][k]); });
      svg.appendChild(node);
    });
    return svg;
  }
  function label(node, text, cls, iconName) {
    node.replaceChildren();
    if (iconName) node.appendChild(icon(iconName));
    node.appendChild(document.createTextNode(text));
    node.className = "badge " + (cls || "");
    return node;
  }

  function scryfallImage(uid, name, version) {
    var v = version || "small";
    if (uid) return "https://api.scryfall.com/cards/" + encodeURIComponent(uid) + "?format=image&version=" + v;
    return "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name || "") + "&format=image&version=" + v;
  }
  function picture(src, cls, big, opts) {
    var img = el("img", cls == null ? "pic" : cls), o = opts || {};
    img.alt = ""; img.loading = "lazy"; img.decoding = "async"; img.referrerPolicy = "no-referrer";
    if (big && big !== src) {
      img.srcset = src + " 146w, " + big + " 488w" + (o.large ? ", " + o.large + " 672w" : "");
      img.sizes = o.sizes || "146px";
    }
    img.src = src;
    img.onerror = function () {
      img.classList.add("none"); img.onerror = null;
      if (img.parentNode && img.getBoundingClientRect().width >= 72) {
        var ph = el("span", img.className + " ph");
        ph.appendChild(el("span", "", "Image unavailable"));
        ph.setAttribute("role", "img"); ph.setAttribute("aria-label", "Image unavailable");
        img.parentNode.insertBefore(ph, img); img.style.display = "none";
      }
      if (o.onError) o.onError(img);
    };
    if (o.onLoad) img.onload = function () { o.onLoad(img); };
    return img;
  }

  function openLink(url, fallback) {
    if (!url) return;
    request("ui/open-link", { url: String(url) }).catch(function () {
      if (fallback) fallback("Open this link in your browser: " + url);
    });
  }
  function tellModel(text) {
    return request("ui/update-model-context", { content: [{ type: "text", text: String(text).replace(/\u00a0/g, " ") }] })
      .then(function () { return true; }, function () { return false; });
  }
  function quote(v) {
    var s = String(v == null ? "" : v).replace(/[\r\n\t]+/g, " ").replace(/"/g, "'").trim();
    if (s.length > 200) s = s.slice(0, 200) + "…";
    return '"' + s + '"';
  }
  function displayModes() {
    var modes = hostCaps.availableDisplayModes || (hostCtx.availableDisplayModes) || [];
    return Array.isArray(modes) ? modes : [];
  }
  function requestDisplayMode(mode) {
    return request("ui/request-display-mode", { mode: mode }).catch(function () {});
  }
  function setStatus(text, kind) {
    var s = $("status");
    if (!s) return;
    s.textContent = text || "";
    s.className = "status" + (kind ? " " + kind : "") + (text ? "" : " hidden");
    reportSize();
  }

  function oneName(name) {
    var said = name == null ? "" : String(name), faces = said.split(" // ");
    return faces.length === 2 && faces[0] === faces[1] ? faces[0] : said;
  }
  function start(appName, onResult, opts) {
    handlers.result = onResult;
    handlers.context = opts && opts.onContext;
    request("ui/initialize", {
      appInfo: { name: appName, version: "1" },
      appCapabilities: { availableDisplayModes: (opts && opts.displayModes) || ["inline"] },
      protocolVersion: PROTOCOL
    }).then(function (res) {
      hostCaps = (res && res.hostCapabilities) || {};
      applyContext(res && res.hostContext);
      notify("ui/notifications/initialized", {});
      reportSize();
    }).catch(function () {
      setStatus((opts && opts.connectError) ||
        "This card could not connect to the chat. The same information is in the assistant's message.", "err");
    });
  }

  return {
    start: start, oneName: oneName, day: day, number: number, count: count, money: money, creator: creator, request: request, notify: notify, el: el, $: $, icon: icon, label: label, picture: picture, scryfallImage: scryfallImage,
    openLink: openLink, tellModel: tellModel, quote: quote, reportSize: reportSize, setStatus: setStatus,
    watch: watch, displayModes: displayModes, requestDisplayMode: requestDisplayMode, context: function () { return hostCtx; }
  };
})();
