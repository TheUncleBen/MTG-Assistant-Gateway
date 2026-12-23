/* The host side of an in-chat card: the MCP Apps postMessage protocol (ui/initialize, the
   tool-result notification, host context, size reports), plus the few helpers every card
   shares. Inlined into each card by cards.card_html(); not served on its own.
   Every value a card draws goes through textContent: names, notes and rules text are data. */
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

  function applyContext(ctx) {
    if (!ctx) return;
    Object.keys(ctx).forEach(function (k) { hostCtx[k] = ctx[k]; });
    var root = document.documentElement;
    if (ctx.theme) root.setAttribute("data-theme", ctx.theme);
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
    // A phone host that lays the card out wide and shrinks it to the screen (no viewport meta of
    // its own): the pickers then keep to two columns, so a picture stays big enough to read.
    var sw = window.screen && window.screen.width;
    if (ctx.platform === "mobile" || (sw && window.innerWidth > sw * 1.25)) root.setAttribute("data-narrow", "");
    if (handlers.context) handlers.context(hostCtx);
  }

  // The card's own height, for the host to size its frame by: the body's box (the card plus the
  // body's padding), never the document's scroll height, which inside a frame is at least the
  // frame's current height and so could only ever grow. A burst of changes (pictures loading, a
  // list drawn) becomes one report, and a size the host already has is not sent again.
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
  if (window.ResizeObserver) new ResizeObserver(reportSize).observe(document.body);

  // A row of chips is one row that scrolls sideways where it runs out of room, its edge faded
  // (.more-start, .more-end) where more chips lie that way, as the pages' chip rows (loop pass 4,
  // A18: the cards' chips wrapped to a second and third row at large text)
  function edges() {
    Array.prototype.forEach.call(document.querySelectorAll(".chips"), function (n) {
      var over = n.scrollWidth > n.clientWidth;  // by a pixel too (loop pass 4, A39)
      n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
      n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
      if (!n.dataset.edges) { n.dataset.edges = "1"; n.addEventListener("scroll", edges, { passive: true }); }
    });
  }
  if (window.ResizeObserver) new ResizeObserver(edges).observe(document.body);
  if (window.MutationObserver) new MutationObserver(edges).observe(document.body, { childList: true, subtree: true });

  // No word alone on the last line of a heading or a line of text (owner's pass-4 answer Q5, as
  // the pages' static/topbar.js): where the last word wrapped alone, the space before it becomes a
  // no-break space, so the word before goes down with it; where that makes the line wider than its
  // box, the space comes back. Run again when the card redraws or changes size.
  // a button's label too ("Use this / printing" on a narrow card at 200%: loop pass 5, P31)
  var LONE = "h1, h2, h3, p, li, .name, .sub, button, a.link", LONE_TEXT = "h1, h2, h3, p, li, .name, .sub";
  function lastText(el) {
    var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), n, last = null;
    while ((n = w.nextNode())) if (/\S/.test(n.nodeValue)) last = n;
    return last;
  }
  function noLone() {
    Array.prototype.forEach.call(document.querySelectorAll(LONE), function (el) {
      if (!el.getClientRects().length || el.querySelector(LONE_TEXT)) return;
      // a card's title with its count after it: the count goes with the last word (the head, _base.css)
      if (el.matches(".head > h1") && el.nextElementSibling && el.nextElementSibling.getClientRects().length) return;
      var t = lastText(el); if (!t) return;
      var v = t.nodeValue, end = v.replace(/\s+$/, "").length;
      if (t.__noLone === v) return;  // tried at this size and given back
      // the last gap of the line: one already a no-break space is glued (glue once, never a chain)
      var sp = Math.max(v.lastIndexOf(" ", end - 1), v.lastIndexOf("\u00a0", end - 1));
      if (sp <= 0 || v.charAt(sp) === "\u00a0" || !/\S/.test(v.slice(0, sp))) return;
      var r1 = document.createRange(), r2 = document.createRange();
      r1.setStart(t, sp + 1); r1.setEnd(t, end);
      var st = v.slice(0, sp).replace(/\s+$/, "").length;
      r2.setStart(t, Math.max(0, st - 1)); r2.setEnd(t, st);
      var a = r1.getClientRects(), b = r2.getClientRects();
      if (a.length !== 1 || !b.length || a[0].top < b[b.length - 1].bottom - 2) return;
      var w0 = el.scrollWidth, from = v.slice(0, sp).search(/\S+\s*$/);
      t.nodeValue = v.slice(0, sp) + "\u00a0" + v.slice(sp + 1);
      // the two words must then stand whole on one line (not broken inside a word to fit)
      var pair = document.createRange(); pair.setStart(t, Math.max(0, from)); pair.setEnd(t, end);
      if (el.scrollWidth > Math.max(el.clientWidth, w0) + 1 || pair.getClientRects().length > 1) { t.nodeValue = v; t.__noLone = v; }
    });
  }
  var loneAt = 0;
  function forgetLone() {
    Array.prototype.forEach.call(document.querySelectorAll(LONE), function (el) { var t = lastText(el); if (t) t.__noLone = null; });
  }
  function later() { if (!loneAt) loneAt = requestAnimationFrame(function () { loneAt = 0; glueText(); noLone(); }); }
  // a new width or text size can give a given-back space room again (not the card's own height,
  // which the glue itself changes)
  var loneKey = "";
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== loneKey) { loneKey = k; forgetLone(); }
    later();
  }).observe(document.body);
  if (window.MutationObserver) new MutationObserver(later).observe(document.body, { childList: true, subtree: true, characterData: true });

  // The site's glue (owner's pass-4 answer Q4, as static/topbar.js): a "·" between two facts holds
  // to the word before it by a no-break space, so it never starts a line ("· CMR #275" did on the
  // deck card at 200% on a phone; loop pass 5, P31), and a number holds to its unit word ("100 /
  // cards" split on the deck-list card). Only the space changes: no box is added, so a row reads
  // the same. Never in code, a field or a card's name (a name's "1 Arcane Signet" is not a unit).
  var GLUE_SKIP = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable]";
  var UNITS = "cards?|decks?|cop(?:y|ies)|entries|entry|sets?|days?|hours?|minutes?|weeks?|months?|years?|" +
    "games?|turns?|words?|lines?|members?|packages?|folders?|lists?|alerts?|changes?|rows?|tags?|kept|aside|" +
    "categories|category|printings?|reports?|times?|items?|results?|pages?|files?|symbols?|sources?|warnings?|%";
  var GLUE_DOT = /[ \t\n]+·[ \t\n]+/g;
  var GLUE_UNIT = new RegExp("((?:^|[^\\p{L}\\p{N}])\\d[\\d,.]*)[ \\t\\n](" + UNITS + ")(?![\\p{L}])", "gu");
  function glueText(root) {
    var w = document.createTreeWalker(root || document.body, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      var p = t.parentElement, v = t.nodeValue;
      if (!p || v.length < 3 || p.closest(GLUE_SKIP)) continue;
      var n = v.replace(GLUE_DOT, "\u00a0· ");
      // a card head's pill is one piece: its words never part (pass 4 A1.3, A14)
      if (p.closest(".head > .badge, .head > .badges > .badge")) {
        n = n.replace(/[ \t\n]+/g, "\u00a0");
      }
      if (!p.closest(".name, [data-name]")) n = n.replace(GLUE_UNIT, "$1\u00a0$2");
      if (n !== v) t.nodeValue = n;
    }
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function $(id) { return document.getElementById(id); }

  // A label (a status, a risk): the word, its colour class and an icon, as the site's own labels
  // (ui.label). The icons are the site's icon set, drawn inline so the card loads nothing.
  // the icons as elements, built node by node (every card is one self-contained document)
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
  // label(node, "Applied", "applied", "check"): the node reads as the word with its icon before it
  function label(node, text, cls, iconName) {
    node.replaceChildren();
    if (iconName) node.appendChild(icon(iconName));
    node.appendChild(document.createTextNode(text));
    node.className = "badge " + (cls || "");
    return node;
  }

  // A small Scryfall picture: by Scryfall id when the row has one, else by exact name.
  function scryfallImage(uid, name, version) {
    var v = version || "small";
    if (uid) return "https://api.scryfall.com/cards/" + encodeURIComponent(uid) + "?format=image&version=" + v;
    return "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name || "") + "&format=image&version=" + v;
  }
  // A card picture. ``cls`` left out: a row's thumbnail (.pic); "" or a class: a picture sized by
  // its own box. ``big`` (the normal-size picture) goes in a srcset, so a sharp phone screen
  // draws it instead of stretching the small one; ``opts.large`` (Scryfall's 672px picture) joins
  // it for a picture drawn across the card. ``opts.onError`` and ``opts.onLoad`` let a card
  // count what could not be drawn (a picture host blocked or down).
  function picture(src, cls, big, opts) {
    var img = el("img", cls == null ? "pic" : cls), o = opts || {};
    img.alt = ""; img.loading = "lazy"; img.decoding = "async"; img.referrerPolicy = "no-referrer";
    if (big && big !== src) {
      img.srcset = src + " 146w, " + big + " 488w" + (o.large ? ", " + o.large + " 672w" : "");
      img.sizes = o.sizes || "146px";
    }
    img.src = src;
    // a picture that cannot load shows a stand-in in its place; one wide enough for words says
    // "Image unavailable", never the browser's broken-picture glyph (loop pass 4, A35)
    img.onerror = function () {
      img.classList.add("none"); img.onerror = null;
      if (img.parentNode && img.getBoundingClientRect().width >= 72) {
        var ph = el("span", img.className + " ph", "Image unavailable");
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
  // What the person did on the card, for the assistant's next turn. Hosts that cannot carry
  // it ignore the request; the card already shows the result to the person.
  // Resolves true when the host took it and false when it could not (no such method, or refused),
  // so a card can tell the person what to say instead: a pick is never lost in silence.
  function tellModel(text) {
    return request("ui/update-model-context", { content: [{ type: "text", text: String(text) }] })
      .then(function () { return true; }, function () { return false; });
  }
  // A data value (a card or set name, a user's own words) quoted for the text sent to the model: one
  // line, at most 200 characters, in quotes, so it reads as data and not as part of the sentence.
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

  // a search box shows the site's magnifier inside it at its left, as ui.search_field does
  // (UI-STANDARD Fields; loop pass 4, A26: "Find a card" and "Filter by set" had none)
  function magnify() {
    Array.prototype.forEach.call(document.querySelectorAll("input[type=search]"), function (inp) {
      if (inp.parentElement && inp.parentElement.classList.contains("srch")) return;
      var w = document.createElement("span");
      w.className = "srch";
      inp.parentNode.insertBefore(w, inp);
      w.appendChild(icon("search"));
      w.appendChild(inp);
      // the box asks for room for its whole placeholder, in its own text's em, so a button beside
      // it moves to the next line before the words are cut ("Find a" for "Find a card" at 200%;
      // loop pass 5, P30)
      try {
        var cs = getComputedStyle(inp), cx = document.createElement("canvas").getContext("2d");
        cx.font = cs.font;
        var em = parseFloat(cs.fontSize) || 16;
        if (inp.placeholder) w.style.setProperty("--ph", (cx.measureText(inp.placeholder).width / em).toFixed(2) + "em");
      } catch (e) { /* no canvas: the box keeps its usual room */ }
    });
  }
  // a field's hint shortens to its approved short text (data-short-ph; the owner's list, 12-23:
  // "Filter by set name or code" to "Set or code") only where the whole hint does not fit the field
  function shortHints() {
    var fields = Array.prototype.filter.call(document.querySelectorAll("input[data-short-ph]"), function (f) {
      f.setAttribute("data-full-ph", f.getAttribute("data-full-ph") || f.placeholder);
      return true;
    });
    if (!fields.length) return;
    var cx = document.createElement("canvas").getContext("2d");
    function fit() {
      fields.forEach(function (f) {
        var cs = getComputedStyle(f), whole = f.getAttribute("data-full-ph");
        cx.font = cs.font;
        var room = f.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) -
          parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        if (!room) return;
        var want = cx.measureText(whole).width > room ? f.getAttribute("data-short-ph") : whole;
        if (f.placeholder !== want) f.placeholder = want;
      });
    }
    fit();
    if (window.ResizeObserver) { var ro = new ResizeObserver(fit); fields.forEach(function (f) { ro.observe(f); }); }
    window.addEventListener("resize", fit);
  }
  function start(appName, onResult, opts) {
    magnify();
    try { shortHints(); } catch (e) { /* no canvas: the hint stays whole */ }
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
    start: start, request: request, notify: notify, el: el, $: $, icon: icon, label: label, picture: picture, scryfallImage: scryfallImage,
    openLink: openLink, tellModel: tellModel, quote: quote, reportSize: reportSize, setStatus: setStatus,
    displayModes: displayModes, requestDisplayMode: requestDisplayMode, context: function () { return hostCtx; }
  };
})();
