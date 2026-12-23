/* The room kept above a focused or jumped-to element is the top bar's real height. The bar is
   sticky and is 50 px tall, but with large text and a mouse its links move to a second row
   (theme.py, the container queries on .topbar) and it grows; a fixed 60 px of scroll room would
   then leave a control that Tab or Shift+Tab reaches hidden under the bar (WCAG 2.4.11). The
   stylesheet keeps 60 px, or 9.5rem where the links wrap, when this script doesn't run. Loaded on every page.
   The room kept below works the same way: what stays at the foot of the window (the phone's tab
   bar, the waiting changes' Apply bar, the Guide's Back to top) grows with the text, so a fixed
   room hid a control under them at 200% text. The Guide's Back to top is counted even while it is
   hidden, since it shows as soon as the page scrolls. --tab-room is the phone's tab bar's height,
   which the Apply bar sits on. */
(function () {
  "use strict";
  // The page's transitions may run once the shared stylesheet is in and has been applied with
  // them off (theme.py html.preload): a deferred script can run before a late stylesheet lands.
  (function () {
    var root = document.documentElement, link = document.querySelector("link[href^='/static/site.css']");
    function lift() {
      void document.body.offsetWidth; // the page's style with the stylesheet, transitions still off
      root.classList.remove("preload");
    }
    if (!link || link.sheet) lift();
    else {
      link.addEventListener("load", lift);
      link.addEventListener("error", lift);
    }
  })();
  // Words break only at spaces and real hyphens (loop pass 4, A1): a heading or a label keeps a
  // hyphenated word whole on its line ("Newest before- / upgrade copy", "Hi Alexandria Winterbourne-
  // / Castellanos" broke at the hyphen while the space before it was free), breaking at the hyphen
  // only when the word alone is wider than the line; and a technical value in code breaks at its
  // parts (/ _ . : ? & =), never inside a run of letters or digits ("127.0.0.1:47 / 361").
  (function () {
    var HEAD = "h1, h2, h3, h4, legend, summary, dt, th, label, .lab, .ui-group";
    // (with a file name's extension: "IDP-AUTHENTIK.md" broke before ".md" at 320 px and 200%,
    // loop pass 5)
    var HY = /[0-9A-Za-zÀ-ɏ]+(?:-[0-9A-Za-zÀ-ɏ]+)+(?:\.[0-9A-Za-z]+)*/g;
    var PARTS = /([\/_.:?&=|])(?=[0-9A-Za-z])/;
    function texts(el, test) {
      var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), out = [];
      for (var t = w.nextNode(); t; t = w.nextNode()) {
        var p = t.parentElement;
        if (p && test.test(t.nodeValue) && !p.closest(".hyw, .brk, textarea, input, select, option, script, style, pre" +
            (test === PARTS ? "" : ", code, kbd, samp, .sr-only"))) out.push(t);
      }
      return out;
    }
    function each(root, sel, fn) {
      if (root.nodeType !== 1) return;
      if (root.matches(sel)) fn(root);
      var all = root.querySelectorAll(sel);
      for (var i = 0; i < all.length; i++) fn(all[i]);
    }
    // ... and in every other reading text a hyphenated word is held to one line too (loop pass 5,
    // P4: "two-card" in a deck's note and "mtg-gateway" in a setup step broke at the hyphen though
    // they fit the next line): as targeted glue (.glue, the Q4 glue below), an inline run that does
    // not wrap, so text-wrap:pretty still sees the line, and that goes back to wrapping where the
    // word is longer than its whole line
    function prose(root) {
      if (root.nodeType !== 1) return;
      texts(root, /\w-\w/).forEach(function (t) {
        var p = t.parentElement;
        // (nor a text unglued already because the pair was wider than its line: [data-noglue])
        // (a card's name, [data-card], holds its hyphens with U+2011 below)
        if (p.closest(HEAD) || p.closest(".glue, .name, .nm, .title, [data-name], [data-card], .ui-seg, .msel-btn, [data-noglue]")) return;
        var v = t.nodeValue, frag = document.createDocumentFragment(), last = 0, m;
        HY.lastIndex = 0;
        while ((m = HY.exec(v))) {
          frag.appendChild(document.createTextNode(v.slice(last, m.index)));
          var s = document.createElement("span");
          s.className = "glue";
          s.textContent = m[0];
          frag.appendChild(s);
          last = m.index + m[0].length;
        }
        frag.appendChild(document.createTextNode(v.slice(last)));
        if (/flex|grid/.test(getComputedStyle(p).display)) { var run = document.createElement("span"); run.appendChild(frag); frag = run; }
        t.parentNode.replaceChild(frag, t);
      });
    }
    function heads(root) {
      each(root, HEAD, function (h) {
        texts(h, /\w-\w/).forEach(function (t) {
          var v = t.nodeValue, frag = document.createDocumentFragment(), last = 0, m;
          HY.lastIndex = 0;
          while ((m = HY.exec(v))) {
            frag.appendChild(document.createTextNode(v.slice(last, m.index)));
            var s = document.createElement("span");
            s.className = "hyw";
            s.textContent = m[0];
            frag.appendChild(s);
            last = m.index + m[0].length;
          }
          frag.appendChild(document.createTextNode(v.slice(last)));
          // in a flex or grid box (a radio's label) the pieces would be items of their own, the
          // kept word squeezed and broken at its hyphen beside free room: they stay one run of text
          var d = getComputedStyle(t.parentNode).display;
          if (/flex|grid/.test(d)) { var run = document.createElement("span"); run.appendChild(frag); frag = run; }
          t.parentNode.replaceChild(frag, t);
        });
      });
    }
    // a technical value's word is a box of its own (.brk) with its break chances inside: it moves to
    // the next line whole where it fits there, and breaks at its parts only where it is longer than
    // its whole line (loop pass 5, P4: "claude." / "ai", "/mcp" after "http://…:37287" though the
    // address fit the next line; ui.whole_tokens draws the same on the server)
    function codes(root) {
      each(root, "code:not(.copyval)", function (c) {
        if (c.querySelector(".brk")) return;
        texts(c, PARTS).forEach(function (t) {
          var frag = document.createDocumentFragment();
          t.nodeValue.split(/(\s+)/).forEach(function (w) {
            if (!w) return;
            if (/^\s+$/.test(w) || !PARTS.test(w)) { frag.appendChild(document.createTextNode(w)); return; }
            var box = document.createElement("span");
            box.className = "brk";
            w.replace(/([\/_.:?&=|-])(?=[0-9A-Za-z])/g, "$1\u0000").split("\u0000").forEach(function (p, i) {
              if (i) box.appendChild(document.createElement("wbr"));
              box.appendChild(document.createTextNode(p));
            });
            frag.appendChild(box);
          });
          t.parentNode.replaceChild(frag, t);
        });
      });
    }
    function mend(root) { heads(root); codes(root); prose(root); }
    mend(document.body);
    // what a page's scripts draw later (a dialog's title, a list read in) is mended as it comes
    if (window.MutationObserver) new MutationObserver(function (recs) {
      for (var i = 0; i < recs.length; i++)
        for (var j = 0; j < recs[i].addedNodes.length; j++) {
          var n = recs[i].addedNodes[j];
          if (n.nodeType === 1 && !n.classList.contains("hyw")) mend(n);
          else if (n.nodeType === 3 && n.parentElement && !n.parentElement.closest(".hyw")) mend(n.parentElement);
        }
    }).observe(document.body, {childList: true, subtree: true});
  })();
  var bar = document.querySelector(".topbar");
  if (!bar) return;
  var root = document.documentElement;
  var feet = document.querySelectorAll(".tabbar, .wbar:not(.inline), .gtop");
  function footRoom() {
    var room = 0;
    for (var i = 0; i < feet.length; i++) {
      var el = feet[i], hidden = el.classList.contains("gtop") && el.classList.contains("hide");
      if (hidden) el.classList.remove("hide");
      var style = getComputedStyle(el), box = el.getBoundingClientRect();
      if (style.display !== "none" && box.height) {
        // only what is pinned to the foot: the tab bar is a rail down the side on an open Fold
        if (style.position === "fixed" && box.top > window.innerHeight / 2)
          room = Math.max(room, window.innerHeight - box.top);
        else if (style.position === "sticky")
          room = Math.max(room, box.height + (parseFloat(style.bottom) || 0));
      }
      if (hidden) el.classList.add("hide");
    }
    return room;
  }
  var tabs = document.querySelector(".tabbar");
  // A property set on <html> restyles the whole page, so every measure is read first, and a
  // property is written only when its value changes: a write between two reads made the second
  // read restyle and lay out the whole page again (a 100-card deck page on a phone paid three
  // times per fit, and once more for the ResizeObserver's first call with nothing changed).
  var last = {};
  function put(name, value) {
    if (last[name] === value) return;
    last[name] = value;
    if (value === null) root.style.removeProperty(name);
    else root.style.setProperty(name, value);
  }
  function fit() {
    var high = Math.ceil(bar.getBoundingClientRect().height) + 10 + "px";
    // the waiting changes' Apply bar sits on the phone's tab bar, which grows with large text
    var tab = tabs && tabs.getBoundingClientRect();
    var tabRoom = tab && tab.height && tab.top > window.innerHeight / 2
      ? Math.floor(window.innerHeight - tab.top) + "px" : null;
    var room = footRoom();
    put("--bar-room", high);
    put("--tab-room", tabRoom);
    put("--foot-room", room ? Math.ceil(room) + 10 + "px" : null);
  }
  // The first measure waits for the first frame: read right away, while the other deferred
  // scripts are still changing the page, it would force a layout of the whole page that the
  // frame then does again (a 100-card deck page paid twice). The room is only scroll padding,
  // so a frame's wait shows nothing. Where there is a ResizeObserver its first call is that
  // measure: it comes after the frame's own layout, so it reads what is there; a measure of its
  // own at the start of the frame laid out the page once more (the deck editor's first frame
  // paid about 70 ms of its 290 at 4x for it).
  if (window.ResizeObserver) {
    var watch = new ResizeObserver(fit);
    watch.observe(bar);
    for (var i = 0; i < feet.length; i++) watch.observe(feet[i]);
  } else if (window.requestAnimationFrame) requestAnimationFrame(fit); else fit();
  window.addEventListener("resize", fit);
})();
/* The tab bar and the rail always show their labels (loop pass 5, P1: at 200% they were hidden
   and the bars showed icons alone; the agreed fix text is "labels stay ... never dropped"). A
   label is one or two words and never breaks inside a word (the owner's Q4), so:
   - the rail (a column) grows to its longest word plus 8 px each side: --rail-fit on the body,
     which theme.py takes as the rail's least width;
   - the phone's bar gives every tab the same width, so the icons are evenly spaced (the owner, 12-23),
     and where the longest label no longer fits its tab with 2 px each side (a 360 or 320 px phone
     at large text), the labels stop growing at the size where it fits: each label is zoomed down by the
     same ratio (CSS zoom, which a text setting and the font scale leave alone, so the label's
     own font size still tells the measure). Each word is measured in its own font. */
(function () {
  "use strict";
  var bar = document.querySelector(".tabbar");
  if (!bar) return;
  var tabs = Array.prototype.filter.call(bar.querySelectorAll(":scope > a, :scope > details.more > summary"),
    function (t) { return t.querySelector(".lbl"); });
  if (!tabs.length) return;
  var ctx = document.createElement("canvas").getContext("2d");
  var last = "";
  function shown(t) { return t.getClientRects().length > 0; }
  function widest(lbl, cs, px) {
    ctx.font = cs.fontStyle + " " + cs.fontWeight + " " + px + "px " + cs.fontFamily;
    var words = lbl.textContent.trim().split(/\s+/), w = 0;
    for (var j = 0; j < words.length; j++) w = Math.max(w, ctx.measureText(words[j]).width);
    return w;
  }
  function fit() {
    var body = document.body, rail = getComputedStyle(bar).flexDirection === "column";
    var lbls = [];
    var need = 0, most = 0, n = 0;
    for (var i = 0; i < tabs.length; i++) {
      if (!shown(tabs[i])) continue;
      var lbl = tabs[i].querySelector(".lbl"), cs = getComputedStyle(lbl);
      if (cs.display === "none") continue;
      lbls.push(lbl);
      var pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
      var w = Math.ceil(widest(lbl, cs, parseFloat(cs.fontSize)) + pad);
      most = Math.max(most, w); need += w; n++;
    }
    if (!n) return;
    var key;
    if (rail) {
      key = "r" + most;
      if (key !== last) body.style.setProperty("--rail-fit", (most + 16) + "px");
      for (var r = 0; r < lbls.length; r++) lbls[r].style.zoom = "";
    } else {
      body.style.removeProperty("--rail-fit");
      var room = Math.floor(bar.clientWidth / n) - 4;
      var z = most > room ? String(Math.floor(room / most * 1000) / 1000) : "";
      key = "b" + z;
      for (var k = 0; k < lbls.length; k++) if (lbls[k].style.zoom !== z) lbls[k].style.zoom = z;
    }
    last = key;
    counts(rail);
  }
  /* a tab's count grows with the text like its icon (loop pass 5, P2) and sits right of the icon's
     middle, never over its centre (NA5): where its digits are wider than the half tab beside the
     middle ("99+" on a 360 or 320 px phone at large text), it stops growing at the size that fits,
     as the labels do */
  function counts(rail) {
    var nbs = bar.querySelectorAll(":scope > a .nb");
    for (var i = 0; i < nbs.length; i++) {
      var nb = nbs[i];
      if (nb.style.fontSize) nb.style.removeProperty("font-size");
      if (rail || !shown(nb)) continue;
      var t = nb.closest("a").getBoundingClientRect(), b = nb.getBoundingClientRect();
      var room = t.right - 2 - (t.left + t.width / 2 + 5);
      if (b.width > room && room > 0) {
        nb.style.fontSize = (parseFloat(getComputedStyle(nb).fontSize) * room / b.width).toFixed(2) + "px";
      }
    }
  }
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(fit);
    ro.observe(bar);
    // a text size changed in place (a browser's text setting, no reload and no resize) changes
    // the 1em box in the labels' font (confirmation NA3)
    var em = document.createElement("span");
    em.className = "lbl-em";
    em.setAttribute("aria-hidden", "true");
    bar.appendChild(em);
    ro.observe(em);
  } else fit();
  window.addEventListener("resize", fit);
})();

/* A place's switch (theme.hub_switch) scrolls sideways on a narrow phone at large text: it opens
   scrolled to the page's own part. */
(function () {
  "use strict";
  var seg = document.querySelector(".hubseg"), cur = seg && seg.querySelector("[aria-current=page]");
  if (!cur || seg.scrollWidth <= seg.clientWidth) return;
  var a = seg.getBoundingClientRect(), b = cur.getBoundingClientRect();
  seg.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
})();

/* A place's switch (theme.hub_switch: Binder, Assistant) wider than the screen, as with large text
   on a phone, scrolls inside. The part naming this page is scrolled into full view, and a faded
   edge (.more-start, .more-end) shows that more parts lie that way. */
(function () {
  "use strict";
  // the quick-filter chip rows (ui.chips) scroll the same way, with the same faded edges (N12)
  // and the compact switches (.ui-seg: a chart's range, Grid / List, S / M / L, Budget), which
  // never wrap either (C16) and scroll where their parts do not fit
  var SEL = ".hubseg, .ui-chips, .ui-seg, .sizeseg, .spanel .segc, .budget";
  var navs = [];
  // any part out of sight, by a pixel too, shows the fade: a row 1 px short cut "Category"'s
  // edge flat with no fade (loop pass 4, A39, Deck stats at 200% on a desktop)
  function edges(n) {
    var over = n.scrollWidth > n.clientWidth;
    n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
    n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
  }
  // A switch never wraps (C16 of the 0.7.48 round-2 review, HIG segmented controls and M3
  // segmented buttons and tabs): its parts keep one row and every part's words one line. Parts
  // that fit side by side all as wide as the widest are equal (seg-row seg-eq); parts that fit
  // only at their own widths share the row's room (seg-row); parts that do not fit at all (seven
  // admin tabs on a phone, large text) are scrollable tabs (seg-scroll): the row scrolls sideways
  // with its edge faded, the chosen part scrolled into view.
  function balance(n) {
    if (!n.matches(".hubseg") || !n.getClientRects().length) return;
    var kids = Array.prototype.filter.call(n.children, function (k) {
      return k.getClientRects().length && getComputedStyle(k).position !== "absolute";
    });
    if (kids.length < 2) return;
    // the room: the line the switch sits on (its parent's width, less its own padding)
    var cs = getComputedStyle(n), ps = getComputedStyle(n.parentElement), gap = parseFloat(cs.columnGap) || 0;
    var room = Math.min(n.parentElement.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight),
      document.documentElement.clientWidth) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) -
      parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth), w = 0;
    n.classList.remove("seg-row", "seg-eq", "seg-scroll");
    n.classList.add("seg-measure");
    var sum = 0;
    kids.forEach(function (k) {
      var kw = k.getBoundingClientRect().width;
      w = Math.max(w, kw);
      sum += kw;
    });
    n.classList.remove("seg-measure");
    var len = kids.length;
    // equal parts: each at least the widest one's width (a switch that is as wide as its parts,
    // as on a computer, otherwise keeps each part at its own width)
    n.style.setProperty("--seg-part", w + "px");
    if (len * w + (len - 1) * gap <= room + 0.5) n.classList.add("seg-row", "seg-eq");
    else if (sum + (len - 1) * gap <= room + 0.5) n.classList.add("seg-row");
    else n.classList.add("seg-scroll");
  }
  // A compact switch, or the tabs in a box (role=tablist), wider than its own line even at its own
  // width shows its parts one under another, each on one line at the text's full size: none hidden
  // under a fade (loop pass 5, P7/P16: "where even its own line is too narrow, its parts are all in
  // view: the choice is never hidden"; a place switch still scrolls, A40, and so do the scanner's
  // own tabs, which stacked took the camera's room, the scanner's UI kept minimal). The row is
  // measured with the stack taken off, against the line it sits on.
  var COMPACT = ".ui-seg, .sizeseg, .spanel .segc, .budget, .hubseg.segc[role=tablist]";
  function stack(n) {
    if (!n.matches(COMPACT) || !n.getClientRects().length || !n.parentElement) return;
    var was = n.classList.contains("seg-col");
    n.classList.remove("seg-col");
    var ps = getComputedStyle(n.parentElement);
    var room = Math.min(n.parentElement.clientWidth - parseFloat(ps.paddingLeft) - parseFloat(ps.paddingRight),
      document.documentElement.clientWidth);
    // its own width, its parts side by side: measured as itself, not as a row grown it to fill a
    // line (a chart's Bar / Pie in a row whose controls each take a line, static/feedback.js: its
    // stretched width equalled the room, and it stacked though its two parts fit side by side)
    var keep = n.getAttribute("style");
    n.style.setProperty("flex", "none", "important");
    n.style.setProperty("width", "max-content", "important");
    n.style.setProperty("max-width", "none", "important");
    var need = n.scrollWidth;
    if (keep === null) n.removeAttribute("style"); else n.setAttribute("style", keep);
    // 8 px of give once stacked, so a switch at the edge does not flip back and forth
    var on = need > room + (was ? -8 : 0.5) || n.scrollWidth > n.clientWidth + 1;
    n.classList.toggle("seg-col", on);
    if (on) n.classList.remove("seg-scroll", "more-start", "more-end");
    if (n.matches("[role=tablist]")) n.setAttribute("aria-orientation", on ? "vertical" : "horizontal");
  }
  function show(n) {
    balance(n);
    stack(n);
    var cur = n.querySelector("[aria-current=page], [aria-selected=true], [aria-pressed=true]") ||
      n.querySelector("input:checked");
    if (cur && cur.matches("input")) cur = cur.closest("label") || cur;
    if (cur && n.scrollWidth > n.clientWidth + 1) {
      // the chosen part scrolls clear of the faded edge (2.5rem), not only into the box (loop pass
      // 4, A40: "Activity" chosen but dimmed under the fade)
      var r = n.getBoundingClientRect(), c = cur.getBoundingClientRect();
      var f = 2.5 * (parseFloat(getComputedStyle(document.documentElement).fontSize) || 14);
      if (c.right > r.right - f) n.scrollLeft += c.right - (r.right - f);
      else if (c.left < r.left + f) n.scrollLeft -= (r.left + f) - c.left;
    }
    edges(n);
  }
  function watch(n) {
    if (navs.indexOf(n) >= 0) return;
    navs.push(n);
    n.addEventListener("scroll", function () { edges(n); }, { passive: true });
    show(n);
    // the phone's text size can change after this runs: follow the parts' own size
    if (window.ResizeObserver) {
      // in the next frame: the switch laid out again by show() is not measured in this one
      var queued = false;
      var ro = new ResizeObserver(function () {
        if (queued) return;
        queued = true;
        requestAnimationFrame(function () { queued = false; show(n); });
      });
      ro.observe(n);
      Array.prototype.forEach.call(n.children, function (k) { ro.observe(k); });
      // and the room it has: the line it sits on can widen with no change to its own size (New
      // deck's Empty, Paste a list and From a file stayed one a row at 900 px and 200% text)
      if (n.parentElement) ro.observe(n.parentElement);
    }
  }
  function watchIn(root) {
    if (!root || root.nodeType !== 1) return;
    if (root.matches(SEL)) watch(root);
    Array.prototype.forEach.call(root.querySelectorAll(SEL), watch);
  }
  watchIn(document.body);
  // a switch drawn by a page's own script after this ran (the Scan page's tabs, a box's tabs)
  // gets the same edges: watch what is added later
  if (window.MutationObserver && document.body) {
    new MutationObserver(function (muts) {
      muts.forEach(function (m) { Array.prototype.forEach.call(m.addedNodes, watchIn); });
    }).observe(document.body, { childList: true, subtree: true });
  }
  window.addEventListener("resize", function () { navs.forEach(show); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { navs.forEach(show); });
})();

/* The results bar at a search panel's foot (theme.py .spanel .rbar), from 600 px: one row when the
   count, Select, Sort and the view and card size switches fit side by side at their own widths
   (rb-one); otherwise two rows (rb-two), the count and Select on the first, Sort on the second
   grown to fill what the switches leave, the switches ending it. So the switches are never alone
   on a line that is mostly empty, and the bar never breaks while there is room (loop pass 1, P1).
   A phone keeps its own layout (theme.py). */
(function () {
  "use strict";
  var wide = window.matchMedia ? window.matchMedia("(min-width:600px)") : null;
  var bars = [];
  // the pieces of a bar that are drawn (the breaks left out)
  function pieces(b) {
    return Array.prototype.filter.call(b.children, function (k) {
      return !k.matches(".brk, .brka") && k.getBoundingClientRect().width > 0;
    });
  }
  // one line: every piece's box crosses one line (they are centred on it)
  function oneLine(ks) {
    if (ks.length < 2) return true;
    var top = -Infinity, bottom = Infinity;
    ks.forEach(function (k) {
      var r = k.getBoundingClientRect();
      top = Math.max(top, r.top);
      bottom = Math.min(bottom, r.bottom);
    });
    return top < bottom - 0.5;
  }
  // the switches on a line that holds nothing else (a bar with no Select: Preconstructed decks at
  // 200% text on a 673 px Fold) fill it, as a phone's do, rather than sit at its end with the rest
  // of the line empty (UI-STD Rows of controls; loop pass 2, Q1)
  function fill(b) {
    var ks = pieces(b);
    var sws = ks.filter(function (k) { return k.matches(".segc, .size, .cardsize, .view"); });
    if (!sws.length) return;
    var others = ks.filter(function (k) { return sws.indexOf(k) < 0; });
    var alone = !others.some(function (o) {
      return sws.some(function (w) { return oneLine([o, w]); });
    });
    if (alone && others.length) b.classList.add("rb-fill");
  }
  function lay(b) {
    b.classList.remove("rb-fill");
    layout(b);
    if (b.classList.contains("rb") && !b.classList.contains("rb-one")) fill(b);
  }
  function layout(b) {
    b.classList.remove("rb-one", "rb-two", "rb-three", "rb-four", "rb-five");
    if (!wide || !wide.matches || !b.getClientRects().length) { b.classList.remove("rb"); return; }
    b.classList.add("rb", "rb-one");
    if (oneLine(pieces(b))) return;
    var sort = b.querySelector(":scope > .g.sort");
    var sw = function () { return pieces(b).filter(function (k) { return k.matches(".segc, .size, .cardsize, .view"); }); };
    var lead = function () { return pieces(b).filter(function (k) { return k.matches(".cnt, .more, .cnt + .btn"); }); };
    // two rows: the count (and Select) on the first; Sort, grown, and the switches on the second
    b.classList.replace("rb-one", "rb-two");
    if (!sort || oneLine([sort].concat(sw()))) return;
    // Sort and the switches do not share a line: the switches join the count's line instead, and
    // Sort takes the next line whole (with Clear filters), so they are never alone on one
    b.classList.replace("rb-two", "rb-three");
    if (oneLine(lead().concat(sw()))) return;
    // not beside the count and Select either: Select goes down beside Sort, the count keeps the
    // switches (200% text on a tablet: S / M / L was alone on a third line)
    b.classList.replace("rb-three", "rb-four");
    var cnt = pieces(b).filter(function (k) { return k.matches(".cnt, .more"); });
    var sel = pieces(b).filter(function (k) { return k.matches(".cnt + .btn"); });
    if (oneLine(cnt.concat(sw())) && oneLine(sel.concat([sort]))) return;
    // nor that: the count on its own line, Select and the switches the next (Select filling it),
    // Sort the last (200% text on a 673 px Fold: S / M / L alone on a line)
    b.classList.replace("rb-four", "rb-five");
    if (oneLine(sel.concat(sw()))) return;
    // nor that (the switches keep their own widths since loop pass 4, A19): the count and Select on
    // the first line, Sort the next whole, the two switches together on the last
    b.classList.replace("rb-five", "rb-six");
  }
  function all() { bars.forEach(lay); }
  Array.prototype.forEach.call(document.querySelectorAll(".spanel .rbar"), function (b) { bars.push(b); });
  if (!bars.length) return;
  all();
  if (window.ResizeObserver) {
    // in the next frame, once: the bar's width, and its pieces' (a count that changes its words)
    var queued = false;
    var ro = new ResizeObserver(function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; all(); });
    });
    bars.forEach(function (b) {
      ro.observe(b);
      Array.prototype.forEach.call(b.children, function (k) { ro.observe(k); });
    });
  }
  window.addEventListener("resize", all);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(all);
})();

/* A settings row (account_hub .ygrp .yrow) stacks its value under its label only where the two do
   not fit one line: on a narrow phone or at large text the rows stack (the container rule), but
   rows whose labels stay one line beside their whole values keep them side by side (.fits), as at
   a wider width (UI-STD Settings row; loop pass 1, P9.1: "All cards" over a lone "2" at 360 px).
   Decided for the whole page (loop pass 2, Q3: decided row by row, one list showed some values
   trailing and others stacked; loop pass 5, P37: group by group, one group under another did):
   every row trails when every one fits, otherwise every row stacks;
   a count (a number alone) trails in any case, as it always fits beside its label */
(function () {
  "use strict";
  var groups = document.querySelectorAll(".ygrp .rows");
  if (!groups.length) return;
  function valueOf(r) {
    var row = r.matches("details") ? r.querySelector(":scope > summary") : r;
    var v = row && row.querySelector(":scope > .val"), l = row && row.querySelector(":scope > .lbl");
    // a row with no one-line value (Compare's deck list: a name and its line under it) keeps the
    // stacked layout
    if (!v || !l || !v.textContent.trim()) return null;
    return { r: r, row: row, v: v, l: l, count: /^\d[\d,]*$/.test(v.textContent.trim()) };
  }
  function fitRow(x) {
    var r = x.r, row = x.row, v = x.v, l = x.l;
    r.classList.add("fits");
    // the label's own words on one line (a sub-line under it, <small>, is not counted: it is a
    // second line by design and sits under the label beside the value too)
    var tops = [];
    Array.prototype.forEach.call(l.childNodes, function (n) {
      if (n.nodeType !== 3 || !n.textContent.trim()) return;
      var rg = document.createRange();
      rg.selectNodeContents(n);
      Array.prototype.forEach.call(rg.getClientRects(), function (q) {
        if (q.width > 1 && !tops.some(function (t) { return Math.abs(t - q.top) < q.height / 2; })) tops.push(q.top);
      });
    });
    // ... and whole: a long label (a deck's name in Compare's list) kept on one line by the wide
    // layout ran past the row; it stacks instead
    var whole = v.scrollWidth <= v.clientWidth + 1 && l.scrollWidth <= l.clientWidth + 1 &&
        row.scrollWidth <= row.clientWidth + 1 && r.scrollWidth <= r.clientWidth + 1;
    return whole && tops.length <= 1;
  }
  // (the page's groups decide together: Account details' Assistant rows stacked while This
  // gateway's, one group down, kept their values beside: one look per page; loop pass 5, P37)
  function group(gs) {
    var rows = [];
    Array.prototype.forEach.call(gs, function (g) { Array.prototype.forEach.call(g.querySelectorAll(":scope > .yrow"), function (r) {
      r.classList.remove("fits");
      var x = valueOf(r);
      if (x) rows.push(x);
    }); });
    // each measured on its own (the others stacked), then the group's answer for all of them
    var ok = rows.map(fitRow);
    rows.forEach(function (x) { x.r.classList.remove("fits"); });
    var all = ok.every(Boolean);
    rows.forEach(function (x) { if (all || x.count) x.r.classList.add("fits"); });
  }
  function all() { group(groups); }
  all();
  if (window.ResizeObserver) {
    var queued = false, ro = new ResizeObserver(function () {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; all(); });
    });
    Array.prototype.forEach.call(groups, function (g) { ro.observe(g); });
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(all);
})();

/* Fitting to the text (confirmation P-1, P-13), again whenever the window, the text size or the
   page changes:
   - a heading word wider than the heading's whole line (a phone's font scale: "Preconstructed"
     424 px in a 288 px line) broke bare; the heading is zoomed down until its widest word fits;
   - a button with an icon whose label wraps kept its lines against the icon but sat left of
     centre (the label's lines take the whole width left): the room its lines leave is split
     between the button's two sides. */
(function () {
  "use strict";
  // text cut on purpose (an ellipsis, a clipped box) is already held in its place
  function clipped(e, top) {
    for (; e && e !== top; e = e.parentElement) {
      var c = getComputedStyle(e);
      if (c.textOverflow === "ellipsis" || c.overflowX !== "visible") return true;
    }
    return false;
  }
  function widestWord(el) {
    var w = 0, tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), n, m, re = /\S+/g;
    while ((n = tw.nextNode())) {
      if (clipped(n.parentElement, el)) continue;
      re.lastIndex = 0;
      while ((m = re.exec(n.textContent))) {
        var r = document.createRange(), sum = 0, rs;
        r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        rs = r.getClientRects();
        for (var i = 0; i < rs.length; i++) sum += rs[i].width;
        if (sum > w) w = sum;
      }
    }
    return w;
  }
  function fitHeading(h) {
    if (h.style.zoom) h.style.removeProperty("zoom");
    // a heading that holds its own controls keeps them at their full size
    if (!h.getClientRects().length || h.querySelector("button, summary, a, input, select")) return;
    var cs = getComputedStyle(h);
    var room = h.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    var w = widestWord(h);
    // a word within a pixel of the room breaks all the same (its measured parts round down): it
    // is fitted with a pixel to spare
    if (room > 1 && w > room - 1) h.style.zoom = String(Math.floor((room - 1) / w * 1000) / 1000);
  }
  function lineRights(b) {
    var tops = {}, right = -Infinity, left = Infinity, lines = 0;
    for (var c = b.firstChild; c; c = c.nextSibling) {
      if (c.nodeType === 1 && (c.tagName !== "SPAN" || c.classList.contains("sr-only"))) continue;
      if (c.nodeType !== 1 && c.nodeType !== 3) continue;
      // the drawn words only: a label's visually hidden full text (a short word shown) draws none
      var texts = [c];
      if (c.nodeType === 1) {
        texts = [];
        var tw = document.createTreeWalker(c, NodeFilter.SHOW_TEXT), tn;
        while ((tn = tw.nextNode())) if (!tn.parentElement.closest(".sr-only")) texts.push(tn);
      }
      for (var j = 0; j < texts.length; j++) {
        var r = document.createRange();
        r.selectNodeContents(texts[j]);
        var rs = r.getClientRects();
        for (var i = 0; i < rs.length; i++) {
          if (!rs[i].width) continue;
          var t = Math.round(rs[i].top);
          if (!tops[t]) { tops[t] = 1; lines++; }
          if (rs[i].right > right) right = rs[i].right;
          if (rs[i].left < left) left = rs[i].left;
        }
      }
    }
    return { lines: lines, right: right, left: left };
  }
  function centre(b) {
    if (b.hasAttribute("data-fit-pad")) {
      b.style.removeProperty("padding-left");
      b.style.removeProperty("padding-right");
      b.removeAttribute("data-fit-pad");
    }
    var svg = b.querySelector(":scope > svg");
    if (!svg || !b.getClientRects().length || !svg.getBoundingClientRect().width ||
      getComputedStyle(svg).position === "absolute") return;
    var cs = getComputedStyle(b);
    // a button laid out from its start (a menu's rows) keeps its content there
    if (!/center/.test(cs.display.indexOf("flex") >= 0 ? cs.justifyContent : cs.textAlign)) return;
    var got = lineRights(b);
    if (got.lines < 2) return;
    var pl = parseFloat(cs.paddingLeft), pr = parseFloat(cs.paddingRight), bl = parseFloat(cs.borderLeftWidth);
    var brw = parseFloat(cs.borderRightWidth);
    // the room left of the icon and label less the room right of them (the icon before the label
    // or after it)
    function off(at) {
      var br = b.getBoundingClientRect(), sr = svg.getBoundingClientRect();
      return br.right - brw - Math.max(at.right, sr.right) - (Math.min(at.left, sr.left) - br.left - bl);
    }
    // the padding on both sides grows by half the difference at a time, in a few rounds: how far
    // the label moves with it depends on how its lines sit in their room (centred, they stay put
    // and the icon alone moves; P-13: "Upload a picture…" kept 58 px left and 90 px right when the
    // padding took the whole difference in one step, computed as if the lines moved with it).
    // A step that changes how the label wraps is taken back, and the rounds end there
    // (a step that leaves them no nearer the middle is taken back too), and a smaller one tried
    // instead ("HTML page" at 320 px and 200% text: half the difference wrapped it on 3 lines)
    var add = 0, d = Math.abs(off(got)), step = Math.max(1, Math.floor(d / 2));
    for (var round = 0; round < 12 && d > 2 && step >= 1; round++) {
      b.setAttribute("data-fit-pad", "");
      b.style.paddingLeft = pl + add + step + "px";
      b.style.paddingRight = pr + add + step + "px";
      var now = lineRights(b), nd = Math.abs(off(now));
      if (now.lines !== got.lines || nd >= d) { step = Math.floor(step / 2); continue; }
      add += step;
      d = nd;
      step = Math.max(1, Math.floor(d / 2));
    }
    if (add) {
      b.style.paddingLeft = pl + add + "px";
      b.style.paddingRight = pr + add + "px";
    } else {
      b.style.removeProperty("padding-left");
      b.style.removeProperty("padding-right");
      b.removeAttribute("data-fit-pad");
    }
  }
  // a chart's labels along its axis (and the values over its columns) that run into each other at
  // a large text size: every other one is left out, the first and last kept (AD1). Neighbours keep
  // 8 px between them (loop pass 4, A33: "T1T2" touched, T9 crowded T10 at 100%)
  var CHART_GAP = 8;
  function thin(svg, sel) {
    var ts = svg.querySelectorAll(sel), i;
    for (i = 0; i < ts.length; i++) ts[i].removeAttribute("display");
    var near = function (a, b) { return b.left < a.right + CHART_GAP; };
    // every 1st, 2nd, 3rd … label and the last one; the one before the last is left out when it is
    // too near the last (T9 beside T10)
    for (var step = 2; step <= ts.length; step++) {
      var shown = [], hit = false;
      for (i = 0; i < ts.length; i++) {
        if (i % (step - 1) && i !== ts.length - 1) ts[i].setAttribute("display", "none");
        else { ts[i].removeAttribute("display"); shown.push([ts[i], ts[i].getBoundingClientRect()]); }
      }
      var n = shown.length;
      if (n > 2 && near(shown[n - 2][1], shown[n - 1][1])) {
        shown[n - 2][0].setAttribute("display", "none");
        shown.splice(n - 2, 1);
      }
      for (i = 1; i < shown.length; i++) if (near(shown[i - 1][1], shown[i][1])) { hit = true; break; }
      if (!hit) return;
    }
    // no room for even the first and the last side by side: the first alone
    for (i = 1; i < ts.length; i++) ts[i].setAttribute("display", "none");
  }
  // a chart's labels at the size of the words around it (the chart's own font size), not the
  // chart's: the chart is drawn in its own units and
  // scaled to its width, so at 200% text its labels were 36 px beside 32 px words, ran out of its
  // left edge ("00%") and into each other ("0%" over "25%" and "T1") (NC2). The chart's box is
  // widened to hold its labels whole (the plot gives way), a y label is left out where the next
  // gridline's is too near, and the turn labels and values are thinned as before (AD1)
  function fitChart(svg) {
    if (!svg.getClientRects().length) return;
    if (!svg.hasAttribute("data-vb")) svg.setAttribute("data-vb", svg.getAttribute("viewBox") || "");
    var o = svg.getAttribute("data-vb").split(/[\s,]+/).map(Number);
    if (o.length !== 4 || !(o[2] > 0)) return;
    // the labels at the size of the chart's words, at every width (AF2: 11.8 px beside 14 px words
    // at 900 px, from .chart svg's .786rem)
    var want = parseFloat(getComputedStyle(svg.closest(".chart") || svg.parentNode).fontSize);
    var wrap = svg.parentNode.classList.contains("chart-x") ? svg.parentNode : null;
    var props = ["width", "max-width", "max-height"], j;
    if (wrap) for (j = 0; j < props.length; j++) svg.style.removeProperty(props[j]);
    sizeChart(svg, o, want);
    // a column chart fits its box at every width: where its values and turns have no room side by
    // side they thin out (sizeChart: every other one, the first and last kept) and the columns
    // narrow; it is never drawn wider than its box to scroll sideways (loop pass 4 A3: at 200% the
    // last turns' columns and values were out of sight, with nothing saying the chart scrolled).
    // A wrapper an older fit left is taken away.
    if (wrap) { wrap.parentNode.insertBefore(svg, wrap); wrap.remove(); }
  }
  function sizeChart(svg, o, want) {
    var ts = svg.querySelectorAll("text"), ys = svg.querySelectorAll("text.y"), i, k;
    for (i = 0; i < ts.length; i++) ts[i].removeAttribute("display");
    // the gridlines' spacing in the chart's units (the y labels sit on them)
    var gap = ys.length > 1 ? Math.abs(ys[1].getAttribute("y") - ys[0].getAttribute("y")) : Infinity;
    var vb = o.slice();
    svg.setAttribute("viewBox", vb.join(" "));
    // the size in the chart's units depends on its box, and its box on the labels' size: a few
    // rounds settle it (each one widens the box less)
    for (var round = 0; round < 6; round++) {
      // the chart's real drawn scale: a capped height can make it smaller than its width says
      var sc = svg.getScreenCTM();
      if (!sc || !(sc.a > 0)) return;
      var f = want / sc.a;
      for (i = 0; i < ts.length; i++) ts[i].style.setProperty("font-size", f + "px", "important");
      // every 1st, 2nd or 4th y label, as many as have a line's room between them
      var every = 1;
      while (every < 4 && every * gap < f * 1.2 + CHART_GAP / sc.a) every *= 2;
      for (i = 0; i < ys.length; i++) {
        if (i % every && i !== ys.length - 1) ys[i].setAttribute("display", "none");
        else ys[i].removeAttribute("display");
      }
      if (every === 4 && ys.length === 5) ys[2].setAttribute("display", "none");
      stagger(svg, f);
      var b = svg.getBBox(), pad = 1;
      var x0 = Math.min(o[0], b.x - pad), y0 = Math.min(o[1], b.y - pad);
      var x1 = Math.max(o[0] + o[2], b.x + b.width + pad), y1 = Math.max(o[1] + o[3], b.y + b.height + pad);
      var nb = [x0, y0, x1 - x0, y1 - y0];
      for (k = 0; k < 4 && Math.abs(nb[k] - vb[k]) < 0.25; k++);
      vb = nb;
      svg.setAttribute("viewBox", vb.map(function (v) { return Math.round(v * 100) / 100; }).join(" "));
      if (k === 4) break;
    }
    // the last box's own scale, should the rounds have run out before the box stopped moving
    sc = svg.getScreenCTM();
    if (k !== 4 && sc && sc.a > 0)
      for (i = 0; i < ts.length; i++) ts[i].style.setProperty("font-size", want / sc.a + "px", "important");
    thin(svg, "text.x");
  }
  // a column chart's values over its columns, every one shown (loop pass 4 A3: no value is left
  // out): where neighbours have no room side by side they stand in two or more rows, each a line
  // above the last (``f``: the labels' size in the chart's units)
  function stagger(svg, f) {
    var vs = Array.prototype.slice.call(svg.querySelectorAll("text.v")), i, r;
    for (i = 0; i < vs.length; i++) vs[i].removeAttribute("dy");
    var sc = svg.getScreenCTM();
    if (vs.length < 2 || !sc || !(sc.a > 0)) return;
    var line = f * 1.2 + CHART_GAP / sc.a, up = line * sc.a, placed = [];
    var meet = function (a, b) {
      return a.left < b.right + CHART_GAP && b.left < a.right + CHART_GAP &&
        a.top < b.bottom + CHART_GAP && b.top < a.bottom + CHART_GAP;
    };
    // each value, left to right, on the lowest row where it meets no value already placed
    for (i = 0; i < vs.length; i++) {
      var q = vs[i].getBoundingClientRect();
      for (r = 0; r < vs.length; r++) {
        var at = { left: q.left, right: q.right, top: q.top - r * up, bottom: q.bottom - r * up };
        if (!placed.some(function (p) { return meet(p, at); })) { placed.push(at); break; }
      }
      if (r) vs[i].setAttribute("dy", String(-r * line));
    }
  }

  // a text box's hint: the longest of its hints (ui.hint_attrs: data-ph lists the shorter ones)
  // that fits the box at its size, the shortest where none does (P-5, P-19)
  var ctx = document.createElement("canvas").getContext("2d");
  var hintRO = window.ResizeObserver ? new ResizeObserver(function (es) {
    for (var i = 0; i < es.length; i++) fitHint(es[i].target);
  }) : null;
  function fitHint(el) {
    if (!el.hasAttribute("data-ph-full")) el.setAttribute("data-ph-full", el.getAttribute("placeholder") || "");
    var hints = [el.getAttribute("data-ph-full")].concat(el.getAttribute("data-ph").split("|"));
    if (!el.getClientRects().length) return;
    var cs = getComputedStyle(el);
    ctx.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
    var room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), pick = hints[hints.length - 1];
    for (var i = 0; i < hints.length; i++) if (ctx.measureText(hints[i]).width <= room) { pick = hints[i]; break; }
    if (el.getAttribute("placeholder") !== pick) el.setAttribute("placeholder", pick);
  }
  function fitIn(root) {
    var ph = root.querySelectorAll("input[data-ph]"), k;
    for (k = 0; k < ph.length; k++) {
      fitHint(ph[k]);
      // shown later (a sheet, a box) or resized: its own size tells
      if (hintRO) hintRO.observe(ph[k]);
    }
    var cs2 = root.querySelectorAll(".chart svg");
    for (k = 0; k < cs2.length; k++) { fitChart(cs2[k]); seen(cs2[k]); }
    var hs = root.querySelectorAll("h1, h2, h3"), i;
    for (i = 0; i < hs.length; i++) fitHeading(hs[i]);
    var bs = root.querySelectorAll("button, .btn");
    for (i = 0; i < bs.length; i++) if (bs[i].querySelector(":scope > svg")) { centre(bs[i]); seen(bs[i]); }
  }
  // a chart or an icon button whose width changed since the page was fitted is fitted again: one
  // hidden then (a box or a sheet already in the page and shown later, a folded section opened),
  // or narrowed by the page's scroll bar coming in after it (the crawl's P-13 check: "Search all
  // decks" in the filter sheet, 28 px left and 58 px right; "HTML page" fitted on one line and
  // wrapped on two once the report's charts had grown). Its own padding, set by the fit, leaves
  // its width as the fit before left it, so a fit does not start another
  var widths = new WeakMap();
  var widthRO = window.ResizeObserver ? new ResizeObserver(function (es) {
    for (var i = 0; i < es.length; i++) {
      var el = es[i].target, bb = es[i].borderBoxSize, before = widths.get(el);
      var w = bb && bb[0] ? bb[0].inlineSize : el.getBoundingClientRect().width;
      widths.set(el, w);
      if (w > 0 && Math.abs(w - before) > 0.5) later(el.parentElement || el);
    }
  }) : null;
  function seen(el) {
    if (!widthRO || widths.has(el)) return;
    widths.set(el, el.getBoundingClientRect().width);
    widthRO.observe(el, { box: "border-box" });
  }
  // the next frame fits the whole page (a resize, a text size) or only what was drawn since (a
  // box, a sheet, a list's next rows), so opening a box does not measure the page under it again
  var queued = false, roots = [], whole = false;
  function later(root) {
    if (root && !whole) { if (roots.indexOf(root) < 0) roots.push(root); } else whole = true;
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () {
      var them = whole ? [document.body] : roots;
      queued = false; roots = []; whole = false;
      for (var i = 0; i < them.length; i++) if (them[i].isConnected) fitIn(them[i]);
    });
  }
  fitIn(document.body);
  document.addEventListener("mtg:short-words", function (e) {
    var els = e.detail || [];
    for (var i = 0; i < els.length; i++) {
      var b = els[i].closest("button, .btn");
      if (b && b.parentElement && b.isConnected) fitIn(b.parentElement);
    }
  });
  window.addEventListener("resize", function () { later(); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { later(); });
  if (window.ResizeObserver) {
    // a text size changed in place (no reload, no resize): a box 1em square tells it
    var em = document.createElement("span");
    em.setAttribute("aria-hidden", "true");
    em.style.cssText = "position:absolute;left:-9999px;top:0;width:1em;height:1em;visibility:hidden";
    document.body.appendChild(em);
    var first = true;
    new ResizeObserver(function () { if (first) { first = false; return; } later(); }).observe(em);
  }
  // a box, a sheet or a list drawn after this ran
  if (window.MutationObserver) {
    new MutationObserver(function (muts) {
      var FIT = "h1, h2, h3, button, .btn, input[data-ph], .chart", fitNow = [];
      for (var i = 0; i < muts.length; i++) {
        for (var j = 0; j < muts[i].addedNodes.length; j++) {
          var n = muts[i].addedNodes[j];
          if (n.nodeType !== 1 || !(n.matches(FIT) || n.querySelector(FIT))) continue;
          // the added part with what holds it (a button fits within its own box), in this task:
          // a box's content fetched and put in was shown a frame off centre (the crawl's P-13 check
          // measured "Delete this deck" as it came in, 28 px left and 77 px right)
          // (a menu, a sheet or a box put on the page's body is fitted by itself: fitting the
          // whole page under it measured the page's headings again, which moved the page for a
          // frame, and a menu closes when the page moves: the home page's deck ⋮ at 200% text)
          var at = n.parentElement && n.parentElement !== document.body ? n.parentElement : n;
          if (fitNow.indexOf(at) < 0) fitNow.push(at);
          // a hint fits from its first frame (a box's field drawn after its answer came)
          var ph = n.matches("input[data-ph]") ? [n] : n.querySelectorAll("input[data-ph]");
          for (var k = 0; k < ph.length; k++) { fitHint(ph[k]); if (hintRO) hintRO.observe(ph[k]); }
        }
      }
      for (i = 0; i < fitNow.length; i++) if (fitNow[i].isConnected) fitIn(fitNow[i]);
    }).observe(document.body, { childList: true, subtree: true });
  }
})();

/* Pull to refresh in the Android app (0.7.46, screen 9; every page since 0.7.47). The app's pull
   layer knows nothing of the page's layout, so the page says, at each touch, whether that touch may
   start a pull: not while the page is scrolled, not while a box, sheet, viewer or menu is open, not
   from a part of the page that scrolls on its own (the deck editor's panes, a printings sheet, a
   strip of chips) or can be dragged (the editor's cards), not from a text field, not while a box
   or drop-down on the page holds something the member changed and has not sent (a pull loads the
   page again, which would throw it away), and never on a page that holds state of its own and says
   so with data-no-pull on its root or body (a goldfish game). The app keeps the answer only until
   the next touch. */
(function () {
  "use strict";
  var app = window.MtgNative;
  if (!app || typeof app.pullAllowed !== "function") return;
  function scrollsItself(el) {
    for (; el && el !== document.body && el !== document.documentElement; el = el.parentElement) {
      var s = getComputedStyle(el), y = s.overflowY, x = s.overflowX;
      if ((y === "auto" || y === "scroll") && el.scrollHeight > el.clientHeight) return true;
      if ((x === "auto" || x === "scroll") && el.scrollWidth > el.clientWidth) return true;
    }
    return false;
  }
  function boxOpen() {
    // every box, sheet, viewer and picker locks the page's scrolling while it is open
    if (getComputedStyle(document.documentElement).overflow === "hidden") return true;
    if (getComputedStyle(document.body).overflow === "hidden") return true;
    return !!document.querySelector(
      "dialog[open], .ctxmenu, details.dd[open], .msel-list:not([hidden]), .suggest-list:not([hidden])");
  }
  // Boxes the member typed in: only typing marks one (a page script that fills a box fires no
  // input event), and sending its form, or typing it back to what the page came with, clears it.
  var typed = [];
  function track(e) {
    var el = e.target;
    if (el && /^(TEXTAREA|INPUT|SELECT)$/.test(el.tagName) && typed.indexOf(el) < 0) typed.push(el);
  }
  document.addEventListener("input", track, true);
  document.addEventListener("change", track, true);
  function changedChoice(sel) {
    for (var i = 0; i < sel.options.length; i++) if (sel.options[i].selected !== sel.options[i].defaultSelected) return true;
    return false;
  }
  document.addEventListener("submit", function (e) {
    typed = typed.filter(function (el) { return el.form !== e.target; });
  }, true);
  function unsent() {
    typed = typed.filter(function (el) { return el.isConnected; });
    return typed.some(function (el) {
      if (el.tagName === "SELECT") return changedChoice(el);
      if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
      return el.value !== el.defaultValue;
    });
  }
  // Work a page script holds that a pull would lose (the deck editor's staged changes, a save on
  // its way): each such script adds a function to window.mtgHolds that says true while it does.
  function holding() {
    var holds = window.mtgHolds || [];
    for (var i = 0; i < holds.length; i++) {
      try { if (holds[i]()) return true; } catch (err) { return true; }
    }
    return false;
  }
  function mayPull(target) {
    if (window.scrollY > 0 || boxOpen() || unsent()) return false;
    if (document.documentElement.hasAttribute("data-no-pull") || document.body.hasAttribute("data-no-pull")) return false;
    if (holding()) return false;
    var el = target && target.nodeType === 1 ? target : null;
    if (el && el.closest("input, textarea, select, [contenteditable=''], [contenteditable=true], [draggable=true]")) return false;
    return !scrollsItself(el);
  }
  window.mtgMayPull = mayPull; // the tests ask it directly
  document.addEventListener("touchstart", function (e) {
    var ok = mayPull(e.target);
    try { app.pullAllowed(ok); } catch (err) { /* an older app without the hook */ }
  }, { capture: true, passive: true });
})();

/* A computer's top bar keeps its links on one row (C18 of the 0.7.48 round 2): with text too
   large for that (200% text, a raised font size, a text-only zoom) the links would wrap into rows
   under the brand, so the page switches to the rail instead, as a tablet's does (.navrail,
   theme.py). Measured with the bar's own links shown, in one frame (nothing is painted between the
   class changes), again when the bar, the window or the text size changes. */
(function () {
  "use strict";
  var body = document.body, nav = document.querySelector(".topbar nav.site");
  if (!nav || body.classList.contains("app")) return;
  // the bar's pieces (the brand, each link, the search and account side) are on more than one row:
  // their middles differ by more than a third of a row (they are centred on one row)
  function wraps() {
    if (getComputedStyle(nav).display === "none") return false;
    // on a laptop or desktop window (1280 px and wider), where every place fits at the default
    // text size, places folded into More ▾ mean the text is too large for the row: the rail takes
    // them, on a desktop as on a laptop (loop pass 4, A11: desktop at 200% kept More ▾). A
    // narrower window keeps its top bar with More ▾ (0.7.46 redesign)
    var more = nav.querySelector(".navmore");
    if (window.innerWidth >= 1280 && more && getComputedStyle(more).display !== "none"
        && more.getClientRects().length) return true;
    var ks = Array.prototype.filter.call(nav.children, function (k) { return k.getClientRects().length; });
    if (!ks.length) return false;
    var brand = document.querySelector(".topbar .brand"), right = document.querySelector(".topbar .right");
    [brand, right].forEach(function (e) { if (e && e.getClientRects().length) ks.push(e); });
    var mid = function (k) { var r = k.getBoundingClientRect(); return (r.top + r.bottom) / 2; };
    var first = mid(ks[0]), row = ks[0].getBoundingClientRect().height;
    return ks.some(function (k) { return Math.abs(mid(k) - first) > row / 3; });
  }
  function fit() {
    var had = body.classList.contains("navrail");
    if (had) body.classList.remove("navrail");
    var on = wraps();
    if (on !== had || on) body.classList.toggle("navrail", on);
  }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(fit);
    var wrap = document.querySelector(".topbar .wrap");
    // a text size changed in place changes the size of a box 1em square in the bar's font
    var em = document.createElement("span");
    em.className = "lbl-em";
    em.setAttribute("aria-hidden", "true");
    (wrap || nav.parentNode).appendChild(em);
    ro.observe(em);
  }
  window.addEventListener("resize", fit);
})();

/* In the Android app a form's Save sits at the top right (owner's pass-4 answer Q14). It rides on
   its heading's row, as a top app bar's trailing action, not alone on a line of its own under the
   heading (loop pass 5, P32: Price alert defaults' Save, each Settings group's Save; UI-STANDARD
   Rows of controls): a form right under the page's head gives its Save to the head as the head's
   one action; a form under a group's heading (and its purpose line) takes the heading in, on one
   row with its Save row. Runs before the head fitting below. */
(function () {
  "use strict";
  if (!document.body.classList.contains("app")) return;
  var n = 0;
  [].forEach.call(document.querySelectorAll("form"), function (f) {
    var row = f.querySelector(":scope > :is(.form-save,.set-save,.bn-save,.ds-save)");
    if (!row || !row.querySelector(":scope > button")) return;
    var prev = f.previousElementSibling, subs = [];
    if (prev && prev.matches(".ui-head") && prev.querySelector(":scope > h1")) {
      var b = row.firstElementChild;
      if (row.children.length !== 1 || !b.matches("button") || prev.querySelector(":scope > .acts")) return;
      if (!f.id) f.id = "page-form-" + (++n);
      b.setAttribute("form", f.id);
      var acts = document.createElement("div");
      acts.className = "acts";
      acts.appendChild(b);
      prev.appendChild(acts);
      prev.classList.add("phead");
      row.remove();
      return;
    }
    while (prev && prev.matches(".ui-sub, p.muted")) { subs.unshift(prev); prev = prev.previousElementSibling; }
    if (!prev || !prev.matches("h2, h3, .gh")) return;
    var line = document.createElement("div");
    line.className = "save-head";
    f.insertBefore(line, f.firstChild);
    line.appendChild(prev);
    line.appendChild(row);
    var at = line.nextSibling;
    subs.forEach(function (s) { f.insertBefore(s, at); });
  });
})();

/* A page head's purpose line sits right under the title (UI-STANDARD Type). From 600 px the
   actions sit beside the title and the line under both; where the actions do not fit beside the
   title and take a line of their own, the line comes first, right under the title, and the
   actions after it (loop pass 4, A22: Collection's purpose line under its buttons). Measured with
   the mark off, so the head can return to one row when the window widens. */
(function () {
  "use strict";
  // (Home's greeting and its New deck the same: "Hi Alexandria / Winterbourne- / Castellanos"
  // beside it at 125% in the app, loop pass 5)
  var heads = [].slice.call(document.querySelectorAll(".ui-head.phead, .home .hero"));
  if (!heads.length) return;
  var queued = false;
  function fit() {
    queued = false;
    heads.forEach(function (h) {
      // (Alerts' head holds its tools in .al-acts: the same order, loop pass 5, P33)
      var t = h.querySelector(":scope > h1"), a = h.querySelector(":scope > .acts, :scope > .al-acts, .hero > .btn");
      if (!t || !a) return;
      h.classList.remove("acts-under");
      if (!a.getClientRects().length) return;
      var under = a.getBoundingClientRect().top >= t.getBoundingClientRect().bottom - 2;
      // ... or where the title beside them is squeezed to two words or fewer a line over three
      // lines or more: the actions take the line under it and the title its whole row (loop
      // pass 5, P32: "Price / alert / defaults" beside the app's Save at 200%; UI-STANDARD Text)
      if (!under) {
        var tcs = getComputedStyle(t), lh = parseFloat(tcs.lineHeight) || parseFloat(tcs.fontSize) * 1.2;
        var lines = Math.round(t.getBoundingClientRect().height / lh);
        var words = (t.textContent || "").trim().split(/\s+/).length;
        under = lines >= 3 && words / lines <= 2;
      }
      h.classList.toggle("acts-under", under);
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(fit); } }
  fit();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(later);
    heads.forEach(function (h) { ro.observe(h.querySelector(":scope > h1") || h); });
  }
  window.addEventListener("resize", later);
})();

/* A name whose longest word is wider than the room it has beside its row's other pieces marks its
   row "wide-word", and the row gives the name a line of its own (the Collection grid tile: the tick
   box and the ⋮ under the name; a Binder row: the price under it; a deck tile: the mana cost under
   it; a category heading: its own line under the grip and the ⋮; a card model's row: its fold's
   chevron and its ⋮ under it), so a long card name
   ("Asmoranomardicadaistinaculdacar": a 184 px cell in a 240 px tile, 176 px in a 305 px row) is
   not broken inside its word while the row has the room (loop pass 4, A1 and A6). */
(function () {
  "use strict";
  // a third part names the list whose rows all follow one row that moves its name: a list never
  // mixes the two layouts (a Binder list with one price beside its name and one under it; loop
  // pass 4, settled item 41)
  var LISTS = { ".nm": "ul.collgrid", ".bn-open": ".bn-rows", ".deck": "ul.decklist", ".tr.row": "ul.colllist", "a": "ul.folderlist", ".cardgrid .nm": ".cardgrid" };
  var NAMES = [["ul.collgrid .nm > .name", ".nm"], ["button.bn-open > .nm", ".bn-open"],
    [".deckview .c .ph .t > .nm", ".t"], [".stackhead h2 > .title", "h2"],
    [".ctxmenu .headrow .head > .nm", ".headrow"], [".mm-item .mm-sum > .mm-t > .nm", ".mm-item"],
    ["ul.decklist.grid .deck .info .name", ".deck"], ["ul.colllist .tr.row .cardc .name", ".tr.row"],
    ["ul.colllist .tr.row .cardc .tagrow .t", ".tr.row"],
    ["ul.folderlist .folder > a .text > .name", "a"], ["section.profile .who > .uname", "section.profile"],
    [".ui-row:has(> .ctl > .switch) > .lab > label", ".ui-row"], [".cardgrid:not(.collgrid) .nm > span:first-child", ".cardgrid .nm"],
    ["ul.rows .row:not(.brew) > .n > .name", "ul.rows .row > .n"], [".set-row.sw > .set-text > .sl > .set-label", ".set-row"]];
  var found = [];
  var queued = false;
  // the width of the name's widest word drawn across two lines (0: none is), its pieces summed
  function broken(el) {
    // (a tag's name is one word hyphens and all: it breaks only where it is longer than its line)
    var t = el.firstChild, re = el.matches(".tagrow .t") ? /\S+/g : /[^\s-]+/g, m, most = 0;
    if (!t || t.nodeType !== 3) return 0;
    while ((m = re.exec(t.nodeValue))) {
      var rg = document.createRange();
      rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
      var rs = Array.prototype.filter.call(rg.getClientRects(), function (q) { return q.width > 0; });
      if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2)
        most = Math.max(most, rs.reduce(function (w, q) { return w + q.width; }, 0));
    }
    return most;
  }
  // a piece of the row reaching past the row's edge: by its box, less a negative margin it is
  // drawn with on purpose (the ⋮ set 6 px into a category heading's edge is not a piece that does
  // not fit; its scrollWidth counted it, and every category heading moved its name under the ⋮)
  // ... or a name squeezed to two words or fewer a line, three lines or more, by the pieces that
  // keep their width beside it, where the row's whole width would take a line off it (a card
  // model's "Okiri, / Belligerent / Bannerkeeper of / the Greatest / Grand Army" beside its chevron
  // and ⋮ at 200% on a phone; loop pass 5, P20, pass 4 A6)
  // (measured with the row's name moved, where an estimate from the widths says it gains nothing:
  // a deck table's name beside its owned dot and "F" at 200% took 3 lines in 168 px and 2 in its
  // whole 226 px cell, loop pass 5)
  function squeezed(n, row, box) {
    var lh = parseFloat(getComputedStyle(n).lineHeight) || 0, r = n.getBoundingClientRect();
    if (!lh || !r.width) return false;
    var lines = Math.round(r.height / lh), words = n.textContent.trim().split(/\s+/).length;
    if (!(lines >= 3 && words / lines <= 2)) return false;
    if (Math.ceil(lines * r.width / row - 0.05) < lines) return true;
    if (!box || box.classList.contains("wide-word")) return false;
    box.classList.add("wide-word");
    var moved = Math.round(n.getBoundingClientRect().height / lh);
    box.classList.remove("wide-word");
    return moved < lines;
  }
  function overflows(row) {
    var rr = row.getBoundingClientRect(), cs = getComputedStyle(row);
    var lo = rr.left + parseFloat(cs.borderLeftWidth), hi = rr.right - parseFloat(cs.borderRightWidth);
    return Array.prototype.some.call(row.children, function (c) {
      if (!c.getClientRects().length) return false;
      var q = c.getBoundingClientRect(), ccs = getComputedStyle(c);
      var ml = Math.min(0, parseFloat(ccs.marginLeft) || 0), mr = Math.min(0, parseFloat(ccs.marginRight) || 0);
      return q.right + mr > hi + 1 || q.left - ml < lo - 1;
    });
  }
  // A row whose name took a line of its own keeps its ⋮ at the end of the line under the name (a
  // deck tile's format, a category's count), never on a
  // line of its own with nothing beside it (loop pass 5, P19; pass 4 A24 "A row's trailing control
  // (kebab, chevron) wraps alone"): placed over that line's end (.ww-trail), the line keeping
  // the ⋮'s room at its end (.ww-room)
  // (the Collection tile does it with its own grid, collection.py)
  // (row: its ⋮, and the line it ends when that is not the one after the name; a card model's ⋮
  // ends its date's line at the row's own end, the chevron before it, card_models_view.py)
  var KEBAB = { ".deck": [":scope > .kebab"], "h2": [":scope > .kebab"], ".mm-item": [":scope > .kebab", ".mm-when"],
    ".cardgrid:not(.collgrid) .nm:not(:has(> .mana))": [":scope > .kebab"] };
  function trail(f) {
    var row = f[1], spec = null;
    Object.keys(KEBAB).forEach(function (k) { if (!spec && row.matches(k)) spec = KEBAB[k]; });
    var k = spec && row.querySelector(spec[0]);
    if (!k) return;
    // the line under the name: the name's next part, else the row's (a category's count line)
    var line = spec[1] ? row.querySelector(spec[1]) : f[0].nextElementSibling;
    if (!spec[1] && (!line || line === k || line.contains(k))) line = row.nextElementSibling;
    if (!row.classList.contains("wide-word") || !line || !line.getClientRects().length) return;
    if (!spec[1]) line.classList.add("ww-room");
    k.classList.add("ww-trail");
    var op = k.offsetParent || document.body, pr = op.getBoundingClientRect();
    var lr = line.getBoundingClientRect(), kh = k.getBoundingClientRect().height;
    var lh = parseFloat(getComputedStyle(line).lineHeight) || lr.height;
    var end = spec[1] ? row.getBoundingClientRect().right - parseFloat(getComputedStyle(row).paddingRight) : lr.right;
    k.style.setProperty("--ww-t", (lr.top - pr.top + Math.min(lr.height, lh) / 2 - kh / 2).toFixed(1) + "px");
    k.style.setProperty("--ww-r", Math.max(0, pr.right - end).toFixed(1) + "px");
  }
  // (taken off before the rows are measured again: the ⋮ back in its row's line)
  function untrail() {
    Array.prototype.forEach.call(document.querySelectorAll(".ww-trail"), function (k) {
      k.classList.remove("ww-trail"); k.style.removeProperty("--ww-t"); k.style.removeProperty("--ww-r");
    });
    Array.prototype.forEach.call(document.querySelectorAll(".ww-room"), function (r) { r.classList.remove("ww-room"); });
  }
  function fit() {
    queued = false;
    untrail();
    // a row that moved its name keeps it moved until the row widens by more than 16 px: moving a
    // name can change the row's own width (a Stacks column holds a taller card and the columns are
    // counted again: 181 px, then 185 px, where the name fits beside its cost), and measuring again
    // at each width flips the row between the two layouts for ever
    var was = found.map(function (f) { return f[1].classList.contains("wide-word"); });
    var keep = found.map(function (f) {
      return f[1].classList.contains("wide-word") && f[3] && f[1].clientWidth <= f[3] + 16;
    });
    // (a row with two names watched, a card's name and its tag, keeps its layout when either keeps
    // it: the tag's look took off what the name had just kept, and each look flipped the row)
    var kept = found.filter(function (f, i) { return keep[i]; }).map(function (f) { return f[1]; });
    found.forEach(function (f, i) { if (!keep[i] && kept.indexOf(f[1]) < 0) f[1].classList.remove("wide-word"); });
    found.forEach(function (f, i) {
      if (keep[i] || !f[0].getClientRects().length) return;
      // only where the row's whole width holds the word, or moving it gains nothing (a test name
      // longer than any line)
      var w = broken(f[0]), cs = getComputedStyle(f[1]);
      var row = f[1].clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      // ... or where the row's pieces do not fit beside each other at all (a stand-in's mana cost
      // beside the quantity corner in a 130 px Stacks column at 200%: loop pass 5, P3)
      var over = overflows(f[1]);
      // ... or a word that cannot break runs out of the name's box (a setting's name beside its
      // switch: "Theorycrafted" at 320 px and 200% text)
      var spill = getComputedStyle(f[0]).overflowX === "visible" && f[0].clientWidth > 0 &&
        f[0].scrollWidth > f[0].clientWidth + 1 && f[0].scrollWidth <= row;
      if ((w && w <= row) || over || spill || squeezed(f[0], row, f[1])) { f[1].classList.add("wide-word"); f[3] = f[1].clientWidth; }
    });
    var lists = [];
    found.forEach(function (f) {
      var l = f[2] && f[1].classList.contains("wide-word") && f[1].closest(f[2]);
      if (l && lists.indexOf(l) < 0) lists.push(l);
    });
    found.forEach(function (f) {
      var l = f[2] && f[1].closest(f[2]);
      if (l && lists.indexOf(l) >= 0) f[1].classList.add("wide-word");
    });
    found.forEach(trail);
    // only a row that changed tells the page (the Stacks gaps below a name): a class taken off to
    // measure and put back is no change, and answering it laid the columns out again for ever
    if (found.some(function (f, i) { return f[1].classList.contains("wide-word") !== was[i]; }))
      document.dispatchEvent(new Event("mtg:wide-word"));
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(fit); } }
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null, seen = [];
  function look() {
    NAMES.forEach(function (p) {
      Array.prototype.forEach.call(document.querySelectorAll(p[0]), function (n) {
        if (found.some(function (f) { return f[0] === n; })) return;
        var row = n.closest(p[1]);
        if (!row) return;
        found.push([n, row, LISTS[p[1]] || "", 0]);
        var b = row.parentElement;
        if (ro && b && seen.indexOf(b) < 0) { seen.push(b); ro.observe(b); }
        // ... and the row itself: a column that narrows (Stacks laid out again) changes the
        // name's room while its tile keeps its card's height
        if (ro) ro.observe(row);
        // ... and the name: a text size changed in place grows it inside a row that keeps its size
        if (ro) ro.observe(n);
      });
    });
    found = found.filter(function (f) { return f[0].isConnected; });
  }
  look();
  fit();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  // a text size changed in place grows the names but not always their boxes (a Stacks tile keeps
  // its card's height): the bars' 1em boxes (above) tell it
  if (ro) Array.prototype.forEach.call(document.querySelectorAll(".lbl-em"), function (e) { ro.observe(e); });
  // a name drawn later (the card menu's head when it opens, a list's next page)
  var mq = false;
  if (window.MutationObserver) new MutationObserver(function () {
    if (mq) return; mq = true;
    requestAnimationFrame(function () { mq = false; var n = found.length; look(); if (found.length !== n) fit(); });
  }).observe(document.body, { childList: true, subtree: true });
})();

/* The card viewer's scrolling part (its sheet on a phone, its details beside the picture on a
   computer) fades at an end with more beyond it, as a box's body does (static/box.js; theme.py
   .cardview .more-end; loop pass 4, A4: Remove from deck cut flat at the sheet's edge). The viewer
   is drawn by static/deck.js when first opened, so it is looked for as the page changes. */
(function () {
  "use strict";
  var parts = [], q = false;
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null;
  function fade(s) {
    var cs = getComputedStyle(s), on = /(auto|scroll)/.test(cs.overflowY) && s.scrollHeight > s.clientHeight + 1;
    s.classList.toggle("more-start", on && s.scrollTop > 1);
    s.classList.toggle("more-end", on && s.scrollTop + s.clientHeight < s.scrollHeight - 1);
  }
  function bind() {
    // and the deck page's short lists that scroll inside (Draw odds, Quantity by subtype / keyword:
    // .qtyscroll, 16rem) and a phone's Filters sheet: the same fade at an end with more (loop pass
    // 5, P10, pass 4 A4.2; the sheet's fade is drawn over its pinned foot's top edge, theme.py),
    // and the rail where its tabs scroll (200% text on a short window, P1: an overlay, theme.py)
    Array.prototype.forEach.call(document.querySelectorAll(".cardview .box, .cardview .info, .qtyscroll, .spanel .sp-filters, .tabbar"), function (s) {
      if (parts.indexOf(s) >= 0) return;
      parts.push(s);
      s.addEventListener("scroll", function () { fade(s); }, { passive: true });
      if (ro) ro.observe(s);
    });
  }
  function later() {
    if (q) return; q = true;
    requestAnimationFrame(function () { q = false; bind(); parts.forEach(fade); });
  }
  later();
  window.addEventListener("resize", later);
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (t === document.body || (t.closest && t.closest(".cardview, .sp-filters")) ||
          (t.querySelector && ms[i].type === "childList" && t.querySelector(".qtyscroll"))) { later(); return; }
    }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
})();

/* No word alone on a text's last line (owner's pass-4 answer Q5). The stylesheet's
   text-wrap:pretty moves a short last word only when it is short enough by the browser's own
   measure ("Quantity by / keyword" at 200% stayed). Where a block's last word is still alone on its
   line and the word before it could share that line, the space between them becomes a no-break
   space; undone first at every relayout (the window's width, text added), and undone when the
   pair would widen the block past its edge (WCAG 1.4.10 Reflow: no sideways scroll). */
(function () {
  "use strict";
  var SEL = "p, li, dd, dt, figcaption, blockquote, .ui-sub, .hint, h1, h2, h3, h4, label, summary, td, th, legend";
  var SKIP = "pre, code, textarea, .sr-only, .ui-chips, .hubseg, .ui-seg, .copyline, .copyrow, [contenteditable]";
  var glued = [], q = false, lastW = 0;
  function texts(el) {
    var out = [], w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      if (t.parentElement && !t.parentElement.closest(".sr-only") && t.nodeValue) out.push(t);
    }
    return out;
  }
  function blockKid(el) {
    for (var c = el.firstElementChild; c; c = c.nextElementSibling) {
      // an icon, a switch's track or its hidden input beside the words: no words of their own
      if (c.namespaceURI === "http://www.w3.org/2000/svg" || !c.textContent.trim()) continue;
      if (/^(block|flex|grid|table|list-item|flow-root)$/.test(getComputedStyle(c).display)) return true;
    }
    return false;
  }
  function rectOf(t, a, b) {
    var r = document.createRange(); r.setStart(t, a); r.setEnd(t, b);
    var rs = r.getClientRects();
    return rs.length ? rs[rs.length - 1] : null;
  }
  // the last word and the space before it: {t: its text node, at: the space's index, word, prev}
  function tail(el) {
    var ts = texts(el), i, t, v, m, end = null;
    for (i = ts.length - 1; i >= 0 && !end; i--) {
      v = ts[i].nodeValue; m = /(\S+)\s*$/.exec(v);
      if (m) end = { t: ts[i], a: m.index, b: m.index + m[1].length, i: i };
    }
    if (!end) return null;
    // the whitespace right before it: at the end of its node's text before it, else at the end of
    // the nearest earlier node with text (a word in its own element: "Core <span>(2)</span>")
    var t0 = end.t, before = t0.nodeValue.slice(0, end.a);
    if (before && !/\S/.test(before)) {
      // only the space is in the word's node: the word before ends the nearest earlier text
      for (i = end.i - 1; i >= 0 && !/\S/.test(ts[i].nodeValue); i--);
      if (i < 0 || /\s$/.test(ts[i].nodeValue)) return null;
      m = /\S+$/.exec(ts[i].nodeValue);
      return { t: t0, at: 0, len: before.length, word: rectOf(end.t, end.a, end.b), wordNode: end.t,
               prevNode: ts[i], prev: rectOf(ts[i], m.index, m.index + m[0].length) };
    }
    if (!/\s$/.test(before)) {
      if (before) return null;  // the word goes on from the text before it
      for (i = end.i - 1; i >= 0 && !/\S/.test(ts[i].nodeValue) && !/\s/.test(ts[i].nodeValue); i--);
      if (i < 0) return null;
      t0 = ts[i]; before = t0.nodeValue;
      if (!/\s$/.test(before)) return null;
    }
    m = /(\S+)(\s+)$/.exec(before);
    if (!m) return null;
    var sp = m.index + m[1].length;
    return { t: t0, at: sp, len: m[2].length, word: rectOf(end.t, end.a, end.b), wordNode: end.t,
             prevNode: t0, prev: rectOf(t0, m.index, sp) };
  }
  function run() {
    q = false;
    glued.forEach(function (g) {
      if (g.moved) {  // a word taken into a kept hyphenated word's box: it goes back
        if (g.moved.parentNode) g.moved.parentNode.removeChild(g.moved);
        g.t.nodeValue = g.was;
      } else if (g.t.nodeValue === g.now) g.t.nodeValue = g.was;
    });
    glued = [];
    var found = [];
    Array.prototype.forEach.call(document.querySelectorAll(SEL), function (el) {
      if (!el.offsetParent || el.closest(SKIP) || blockKid(el)) return;
      var tl = tail(el);
      // alone: the last word starts a line below the word before it
      if (!tl || !tl.word || !tl.prev || tl.word.top < tl.prev.bottom - 2) return;
      // and the two fit one line of the block: else the pair would only stick out
      var cs = getComputedStyle(el), r = el.getBoundingClientRect();
      var room = r.width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (tl.prev.width + tl.word.width + parseFloat(cs.fontSize) * 0.3 > room) return;
      // the box that would scroll if the pair stuck out: the nearest scroller, or the page
      var sc = el.parentElement;
      while (sc && sc !== document.body && !/(auto|scroll|hidden|clip)/.test(getComputedStyle(sc).overflowX)) sc = sc.parentElement;
      if (!sc || sc === document.body) sc = document.documentElement;
      found.push({ el: el, tl: tl, sc: sc, scw: sc.scrollWidth, elw: el.scrollWidth });
    });
    found.forEach(function (f) {
      var t = f.tl.t, v = t.nodeValue;
      // beside a kept hyphenated word's box (.hyw) a no-break space keeps nothing: the line may break
      // at the box's edge, so the word on the other side goes into the box with it
      var pn = f.tl.prevNode, wt = f.tl.wordNode;
      var hw = pn && pn.parentElement && pn.parentElement.closest(".hyw");
      var hl = wt && wt.parentElement && wt.parentElement.closest(".hyw");
      if (hl && !hw && f.tl.at + f.tl.len === v.length) {
        // the last word is the box: the word before it (the end of this text) goes in at its start
        var m = /(\S+)(\s+)$/.exec(v);
        if (!m) return;
        var moved = document.createTextNode(m[1] + "\u00a0");
        hl.insertBefore(moved, hl.firstChild);
        t.nodeValue = v.slice(0, m.index);
        glued.push({ t: t, was: v, moved: moved, el: f.el, sc: f.sc, scw: f.scw, elw: f.elw });
        return;
      }
      if (hw && wt && !hl) {
        // the word before is the box: the last word (with the space before it) goes in at its end
        var w = wt.nodeValue, mm = /^(\s+)(\S+)/.exec(w);
        if (!mm) return;
        var moved2 = document.createTextNode("\u00a0" + mm[2]);
        hw.appendChild(moved2);
        wt.nodeValue = w.slice(mm[0].length);
        glued.push({ t: wt, was: w, moved: moved2, el: f.el, sc: f.sc, scw: f.scw, elw: f.elw });
        return;
      }
      var now = v.slice(0, f.tl.at) + " " + v.slice(f.tl.at + f.tl.len);
      t.nodeValue = now;
      glued.push({ t: t, was: v, now: now, el: f.el, sc: f.sc, scw: f.scw, elw: f.elw });
    });
    // a pair wider than its block's line scrolls sideways: give its space back (a box that grows
    // instead, a flex item, is let be unless its scroller or the page got wider)
    function undo(g) {
      if (g.moved && g.moved.parentNode) g.moved.parentNode.removeChild(g.moved);
      g.t.nodeValue = g.was;
      g.gone = true;
    }
    // (a box already wider than its words' line, a pill that does not wrap, is not the pair's doing)
    glued.forEach(function (g) {
      if (g.el.scrollWidth > Math.max(g.el.clientWidth, g.elw) + 1 && g.el.clientWidth) undo(g);
    });
    // a pair that fits the block's width but not the line it starts on (a float beside the first
    // line: a box title beside its ×) is broken inside a word by overflow-wrap: its space comes
    // back (loop pass 4: "Rename “Comm / ander”" at 200% text)
    glued.forEach(function (g) {
      if (g.gone || g.moved || !g.t.parentNode) return;
      var v = g.t.nodeValue, re = /\S+/g, m;
      while ((m = re.exec(v))) {
        var rg = document.createRange(); rg.setStart(g.t, m.index); rg.setEnd(g.t, m.index + m[0].length);
        var rs = Array.prototype.filter.call(rg.getClientRects(), function (q) { return q.width > 0; });
        if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2) { undo(g); return; }
      }
    });
    // a word taken into a hyphenated word's box makes the box one piece up to its hyphen: where that
    // piece is wider than the line, the block (a flex item: a page's greeting) grows past its parent
    // instead of the page scrolling at once; the word goes back (loop pass 4: "Hi Alexandria
    // Winterbourne-Castellanos" 2 px past a 412 px phone with its text doubled)
    glued.forEach(function (g) {
      if (g.gone || !g.moved) return;
      var p = g.el.parentElement;
      if (!p) return;
      var ps = getComputedStyle(p), pr = p.getBoundingClientRect();
      var right = Math.min(pr.right - parseFloat(ps.paddingRight) - parseFloat(ps.borderRightWidth),
        document.documentElement.clientWidth);
      if (g.el.getBoundingClientRect().right > right + 0.5) undo(g);
    });
    // a scroller (or the page) that grew: its pairs go back one at a time, the last first, until it
    // is its own width again, so one pair that sticks out does not undo the others beside it
    glued.forEach(function (g) {  // first the pairs whose own box now reaches past the scroller
      if (g.gone || g.sc.scrollWidth <= g.scw + 0.5) return;
      var sr = g.sc === document.documentElement ? document.documentElement.clientWidth : g.sc.getBoundingClientRect().right;
      if (g.el.getBoundingClientRect().right > sr + 0.5) undo(g);
    });
    for (var i = glued.length - 1; i >= 0; i--) {
      var g = glued[i];
      if (!g.gone && g.sc.scrollWidth > g.scw + 0.5) undo(g);
    }
    glued = glued.filter(function (g) { return !g.gone; });
  }
  function later() { if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", function () {
    if (window.innerWidth !== lastW) { lastW = window.innerWidth; later(); }
  });
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      // (a word this script moves in or out of a hyphenated word's box is not new text)
      if (ms[i].type === "childList" && ms[i].target.classList && ms[i].target.classList.contains("hyw")) continue;
      if (ms[i].type === "attributes" || ms[i].addedNodes.length) { later(); return; }
    }
  // (a panel, a fold or a sheet shown: its text is laid out only then)
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "open"] });
  document.addEventListener("toggle", later, true);
  // the text's size changed (a zoom, the system's text size): the lines are laid out again
  var key = "";
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== key) { key = k; later(); }
  }).observe(document.body);
  document.addEventListener("transitionend", later, true);
})();

/* A stack's card without a picture shows its whole name, on as many lines as it takes (owner's
   pass-4 answer Q3); the card under it starts below that name: --above on the next card is how far
   down the name's line ends (deckpage.py .deckview.stacks). */
(function () {
  "use strict";
  var q = false, drawn = false;
  function run() {
    q = false;
    // every name measured first, then every gap set: one layout, not one for each card
    var todo = [];
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks .c > .ph"), function (ph) {
      var c = ph.parentElement, next = c.nextElementSibling, t = ph.querySelector(".t");
      if (!next || !t) return;
      var need = Math.ceil(t.getBoundingClientRect().bottom - c.getBoundingClientRect().top + 4) + "px";
      if (next.style.getPropertyValue("--above") !== need) todo.push([next, need]);
    });
    todo.forEach(function (x) { x[0].style.setProperty("--above", x[1]); });
    // a stack's heading holds its widest word whole: the stack and its column are at least that wide
    // (owner's pass-4 answer Q4), while its pictures keep their width (Q10 B)
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks"), function (d) {
      var w = 0;
      Array.prototype.forEach.call(d.querySelectorAll(".stackhead .title"), function (t) {
        if (!t.getClientRects().length) return;
        var tw = document.createTreeWalker(t, NodeFilter.SHOW_TEXT), n, m, re = /\S+/g;
        while ((n = tw.nextNode())) {
          re.lastIndex = 0;
          while ((m = re.exec(n.nodeValue))) {
            var r = document.createRange(), sum = 0, rs;
            r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
            rs = r.getClientRects();
            for (var i = 0; i < rs.length; i++) sum += rs[i].width;
            if (sum > w) w = sum;
          }
        }
      });
      // as far as the text has grown: a stack's width at the normal size times the text scale, so
      // an unbroken custom name wider than that still breaks, as at the normal size
      var sw = parseFloat(getComputedStyle(d).getPropertyValue("--stack-w")) || 170;
      var scale = parseFloat(getComputedStyle(document.documentElement).fontSize) / 14;
      w = Math.min(w, sw * 1.1 * Math.max(1, scale));
      var want = w > sw * 1.1 ? Math.ceil(w + 1) + "px" : "";
      if (d.style.getPropertyValue("--head-w") !== want) {
        if (want) d.style.setProperty("--head-w", want); else d.style.removeProperty("--head-w");
      }
    });
    // the stacks fill the columns they use: a long stack that cannot break (Creature) can leave
    // the last column empty, a band of the panel's width (pass 4, item 25: ~200 px beside
    // Sorcery on a laptop): the count drops to the columns in use, which widens each one
    var key = window.innerWidth + "|" + getComputedStyle(document.body).fontSize + "|" +
      document.documentElement.getAttribute("data-card-size");
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.stacks"), function (d) {
      // the count changes how tall the cards are (a name on one line or two, moved under its
      // corner or not), which can change the count back: for one width, text size, card size and
      // set of cards it may change three times (set, back, set), then it stays as it is (loop
      // pass 4: Stacks at 175 % text flipped between 4 columns and 5 for ever)
      var was = d.style.getPropertyValue("column-count") + "|" + d.style.getPropertyValue("max-width");
      if (d._fillKey !== key || drawn) { d._fillKey = key; d._flips = 0; }
      if (d._flips >= 3) return;
      d.style.removeProperty("column-count");
      d.style.removeProperty("max-width");
      fill(d);
      if (d.style.getPropertyValue("column-count") + "|" + d.style.getPropertyValue("max-width") !== was) d._flips++;
    });
    drawn = false;
  }
  function fill(d) {
    var kids = Array.prototype.filter.call(d.children, function (k) { return k.getClientRects().length; });
    if (kids.length < 2) return;
    var cs = getComputedStyle(d), gap = parseFloat(cs.columnGap) || 0, w = kids[0].getBoundingClientRect().width;
    var room = Math.max(1, Math.floor((d.clientWidth + gap) / (w + gap) + 0.01));
    var lefts = {};
    kids.forEach(function (k) { lefts[Math.round(k.getBoundingClientRect().left)] = 1; });
    var used = Object.keys(lefts).length;
    if (used >= room) return;
    d.style.setProperty("column-count", String(used));
    // a column grows to 1.35 times the card size's width at most, so S, M and L stay apart; past
    // that the stacks keep to the start of the row
    var cap = (parseFloat(cs.columnWidth) || w) * 1.35;
    if ((d.clientWidth - (used - 1) * gap) / used > cap) d.style.setProperty("max-width", Math.ceil(used * cap + (used - 1) * gap) + "px");
  }
  function later() { if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  var key = "";
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== key) { key = k; later(); }
  }).observe(document.body);
  if (window.MutationObserver) new MutationObserver(function (ms) {
    // a class taken off to measure and put back is no change (a name's row: wide-word; the Add a
    // category button: whole-span): answering it laid the columns out again, which measured those
    // again, for ever (loop pass 4: Stacks at 175 % text on a desktop flipped between 4 columns
    // and 5): only a class that differs from the one it had before the batch counts
    var first = [];
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (ms[i].type === "attributes") {
        if (first.some(function (x) { return x[0] === t; })) continue;
        first.push([t, ms[i].oldValue]);
        if ((ms[i].oldValue || "") === (t.getAttribute("class") || "")) continue;
      }
      if (t.closest && t.closest(".deckview")) {
        if (ms[i].type === "childList") drawn = true;
        later(); return;
      }
      for (var j = 0; j < ms[i].addedNodes.length; j++) {
        var n = ms[i].addedNodes[j];
        if (n.nodeType === 1 && (n.matches(".deckview") || n.querySelector(".deckview"))) {
          drawn = true; later(); return;
        }
      }
    }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"],
    attributeOldValue: true });
  document.addEventListener("mtg:wide-word", later);
  // a new card size (S / M / L) changes the columns' width: counted again
  if (window.MutationObserver) new MutationObserver(later).observe(document.documentElement,
    { attributes: true, attributeFilter: ["data-card-size"] });
})();

/* Targeted glue (owner's pass-4 answer Q4): text wraps normally, only these pairs are kept on one
   line, each in a span that does not wrap (the words themselves are untouched, so what a script or a
   screen reader reads is the same): a number with the word after it ("60 cards", "4 copies"), a
   word with a short count in brackets after it ("Core (2)", "(v3)"), a "·" with the words on both
   sides of it (no-break spaces: with the word after it only, it was left to start a line, loop
   pass 4), and a link or a capsule with the punctuation right after it ("… address."). Never a whole phrase:
   at 320 px and 200% text that would scroll sideways (WCAG 1.4.10). */
(function () {
  "use strict";
  // reading text only; never a card's or a deck's name (scripts read those from their first text)
  // (and a tile's set and condition line, .ty: "PLST 1 / · Near Mint" at 200% on a phone)
  var READ = "p, li, dd, dt, td, th, h1, h2, h3, h4, label, summary, figcaption, blockquote, .ui-sub, .hint, .meta, .det, .sub, .ty";
  var SKIP = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable], " +
    ".glue, .name, .nm, .title, [data-name], .msel-btn, .ui-dots, [data-noglue]";
  // a number joins only a unit word after it, never the start of a name ("1 Arcane Signet")
  var UNITS = "cards?|decks?|cop(?:y|ies)|entries|entry|sets?|days?|hours?|minutes?|weeks?|months?|years?|" +
    "games?|turns?|words?|lines?|members?|packages?|folders?|lists?|alerts?|changes?|rows?|tags?|" +
    "categories|category|printings?|reports?|times?|items?|results?|pages?|files?|px|MB|KB|GB|%";
  var RE = new RegExp("(?<![\\p{L}\\p{N}])\\d[\\d,.]*\\s(?:" + UNITS + ")(?![\\p{L}])|\\S+\\s\\(\\S{1,6}\\)", "gu");
  var q = false, pending = [document.body];
  function glue(text) {
    var s = document.createElement("span"); s.className = "glue"; s.textContent = text; return s;
  }
  function textNodes(root) {
    var out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      var p = t.parentElement;
      // never a text that is a flex or grid box's own item: a span there would be an item of its own
      if (p && t.nodeValue.length > 2 && p.closest(READ) && !p.closest(SKIP) &&
          !/(flex|grid)$/.test(getComputedStyle(p).display)) out.push(t);
    }
    return out;
  }
  // a "·" between two facts holds to the word before it by a no-break space: never at the start of
  // a line (it may end one), also where the fact after it is a box of its own ("shop · <time>")
  // or a word too long for any line (that word still breaks where it must: the line is not kept
  // whole, as a span would keep it)
  var DOT = /[ \t\n]+·[ \t\n]+/g;
  var dotted = [];
  function dot(t) {
    if (DOT.test(t.nodeValue)) {
      DOT.lastIndex = 0;
      dotted.push([t, t.nodeValue]);
      // held to the word before it only: a line may break after a "·", never before one (owner's
      // pass-4 answer Q4: "a '·' starting a line" is the error; loop pass 5, P21/P31: "· $19.99"
      // started a line once a pair held on both sides was too wide and let go of both)
      t.nodeValue = t.nodeValue.replace(DOT, "\u00a0· ");
    }
    DOT.lastIndex = 0;
    return t;
  }
  // a "·" in a row whose name scripts read (a [data-name] row: the Collection tile's "PLST 1 · Near
  // Mint" started its second line with the dot at 200% on a phone): only the dot's space is
  // changed, no span is added, so the row's name reads the same (loop pass 5, P21/P31)
  var HARD = "pre, code, kbd, samp, textarea, script, style, input, select, option, svg, .sr-only, [contenteditable]";
  function dotsInNames(root) {
    if (root.nodeType !== 1) return;
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t, todo = [];
    while ((t = w.nextNode())) {
      var p = t.parentElement;
      if (p && t.nodeValue.indexOf("·") >= 0 && /[ \t\n]·/.test(t.nodeValue) && p.closest(READ) && !p.closest(HARD))
        todo.push(t);
    }
    todo.forEach(dot);
  }
  // a word too long for any line breaks where it must, and that break can fall just before its
  // "·" (a member's long name on a deck tile at 175%: "by Planeswalker_Archivist_of_the_Multiverse
  // · Jan 1" put the dot at the start of a line): where a dot after a long word starts a line, the
  // word's last letter, the no-break space and the dot go to a line together
  function dotStarts(t, i) {
    var rg = document.createRange();
    rg.setStart(t, i - 1); rg.setEnd(t, i);
    var before = rg.getClientRects();
    rg.setStart(t, i + 1); rg.setEnd(t, i + 2);
    var dotR = rg.getClientRects();
    return before.length && dotR.length && dotR[0].top > before[before.length - 1].bottom - 2;
  }
  function tailDots(root) {
    if (root.nodeType !== 1) return;
    var w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), t, todo = [];
    while ((t = w.nextNode())) {
      var m = /\S{12,}\u00a0· /.exec(t.nodeValue);
      if (m && t.parentElement && !t.parentElement.closest(HARD) && !t.parentElement.closest("[data-name]")) todo.push(t);
    }
    todo.forEach(function (t) {
      var re = /\S(?=\u00a0· )/g, m;
      while ((m = re.exec(t.nodeValue))) {
        if (!/\S{12,}$/.test(t.nodeValue.slice(0, m.index + 1)) || !dotStarts(t, m.index + 1)) continue;
        var rest = t.splitText(m.index);
        var after = rest.splitText(3);
        var g = glue(rest.nodeValue);
        rest.parentNode.replaceChild(g, rest);
        dotted = dotted.filter(function (d) { return d[0] !== t; });
        t = after; re.lastIndex = 0;
      }
    });
  }
  function split(t) {
    var v = t.nodeValue, m, last = 0, parts = [];
    RE.lastIndex = 0;
    // the pairs first, then the dots in the text left between them: a dot held to the text node it
    // was found in lost track of it when the pairs split that node, and its words never went back
    // to wrapping (loop pass 5, P3: "30 cards · $41.08" 187 px in a 154 px Stacks column at 200%)
    while ((m = RE.exec(v))) {
      if (m.index > last) parts.push(dot(document.createTextNode(v.slice(last, m.index))));
      parts.push(glue(m[0]));
      last = m.index + m[0].length;
    }
    if (!parts.length) { dot(t); return; }
    if (last < v.length) parts.push(dot(document.createTextNode(v.slice(last))));
    var f = document.createDocumentFragment();
    parts.forEach(function (p) { f.appendChild(p); });
    t.parentNode.replaceChild(f, t);
  }
  // a link, a capsule or an inline box followed straight by punctuation ("address."; a text-link
  // button: "How scanning works."): the two go to a line together
  function punct(root) {
    Array.prototype.forEach.call(root.querySelectorAll ? root.querySelectorAll("a, .ui-cap, button.tlink") : [], function (a) {
      var n = a.nextSibling;
      if (!n || n.nodeType !== 3 || !/^[.,;:!?)\]»”’]/.test(n.nodeValue) || a.closest(SKIP) || !a.parentElement.closest(READ) ||
          // only a box drawn whole (a capsule, a 44 px link): a plain link already keeps its stop
          !/^inline-/.test(getComputedStyle(a).display) ||
          a.querySelector(":scope > .glue.stop")) return;
      // the stop goes inside the box, after its last word: a box of several lines would not fit one
      // line in a span that keeps it whole, and the stop alone on a line is what this prevents
      var m = /^[.,;:!?)\]»”’]+/.exec(n.nodeValue)[0];
      var stop = document.createElement("span"); stop.className = "glue stop"; stop.textContent = m;
      a.appendChild(stop);
      n.nodeValue = n.nodeValue.slice(m.length);
    });
  }
  // a pair wider than the room left on its block's line sticks out: its words go back to wrapping
  function unglue(s) {
    var p = s.parentNode;
    if (!p) return;
    if (p.setAttribute) p.setAttribute("data-noglue", "");  // not glued again when its text comes back
    while (s.firstChild) p.insertBefore(s.firstChild, s);
    p.removeChild(s);
    p.normalize();
  }
  // the box the pair's line is in: an inline-flex button or a capsule is its own box (loop pass 4:
  // "icon (PNG)" kept whole stuck out of a 184 px button)
  function blockOf(s) {
    var b = s.parentElement;
    while (b && /^(inline|contents)$/.test(getComputedStyle(b).display)) b = b.parentElement;
    return b;
  }
  // a box that narrows later (a row that lays itself out again: a long name's row, a column count)
  // looks at its pairs again, so a pair that fitted the wider box does not stick out of it
  var watched = new WeakSet(), boxes = window.ResizeObserver ? new ResizeObserver(function () {
    if (!q) { q = true; requestAnimationFrame(run); }
  }) : null;
  function watch(s) {
    var b = blockOf(s);
    if (boxes && b && !watched.has(b)) { watched.add(b); boxes.observe(b); }
  }
  function fits(s) {
    var b = blockOf(s);
    if (!b) return true;
    // the box and the boxes it sits in: a flex item (a tag pill) is never narrower than its glued
    // pair, so its own edge moved out with it (loop pass 5: a long hyphenated tag ran past a deck
    // tile's edge, cut)
    var right = Infinity;
    for (var a = b, i = 0; a && a !== document.body && i < 4; a = a.parentElement, i++) {
      var cs = getComputedStyle(a), r = a.getBoundingClientRect();
      right = Math.min(right, r.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth));
    }
    return s.getBoundingClientRect().right <= right + 0.5;
  }
  function run() {
    q = false;
    var roots = pending; pending = [];
    roots.forEach(function (r) {
      if (!r.isConnected) return;
      textNodes(r).forEach(split);
      dotsInNames(r);
      punct(r);
    });
    Array.prototype.forEach.call(document.querySelectorAll(".glue"), function (s) {
      if (s.getClientRects().length && !fits(s)) unglue(s);
      else if (s.parentNode) watch(s);
    });
    roots.forEach(function (r) { if (r.isConnected) tailDots(r); });
    // a dot's words held together wider than their whole line run past it (overflow-wrap does not
    // break inside them): they wrap at their spaces again (loop pass 4: "Soldier · Commander" in
    // a 164 px column, the page 36 px wider)
    dotted = dotted.filter(function (d) {
      var t = d[0];
      if (!t.parentNode || !t.parentElement) return false;
      var rg = document.createRange(); rg.selectNodeContents(t);
      var rs = rg.getClientRects();
      if (!rs.length) return true;
      var b = t.parentElement;
      while (b && /^(inline|contents)$/.test(getComputedStyle(b).display)) b = b.parentElement;
      if (!b) return false;
      var cs = getComputedStyle(b), br = b.getBoundingClientRect();
      var right = br.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth);
      var over = Array.prototype.some.call(rs, function (r) { return r.right > right + 0.5; });
      if (!over) return true;
      t.nodeValue = d[1];
      t.parentElement.setAttribute("data-noglue", "");
      return false;
    });
    // a heading's count kept to its last word by a no-break space (ui.py page_head, list_head):
    // where the pair is wider than the heading's line the space goes back to a plain one, so the
    // count takes the next line rather than run past the window (loop pass 4: "templates 0" at
    // 200% on a 320 px phone)
    // ui.py writes a plain space (a no-break one there broke "1/0" at 320 px); it is joined here
    // first, then measured: the count never stands alone under the title's last word where the two
    // fit one line (loop pass 5, P11/P33: "0 / 150" alone under "Pinned cards", app 412 at 200%)
    Array.prototype.forEach.call(document.querySelectorAll(":is(h1, h2) > .cn"), function (c) {
      var t = c.previousSibling;
      if (t && t.nodeType === 3 && / $/.test(t.nodeValue) && /\S $/.test(t.nodeValue)) t.nodeValue = t.nodeValue.replace(/ $/, "\u00a0");
    });
    Array.prototype.forEach.call(document.querySelectorAll(":is(h1, h2) > :is(.cn, .ui-sub)"), function (c) {
      var t = c.previousSibling;
      if (!t || t.nodeType !== 3 || !/\u00a0$/.test(t.nodeValue) || !c.getClientRects().length) return;
      // (measured against the heading's own box: the heading itself grows past its line with it)
      var box = c.parentElement.parentElement, cs = getComputedStyle(box), br = box.getBoundingClientRect();
      var right = Math.min(br.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth),
        document.documentElement.clientWidth);
      if (c.getBoundingClientRect().right > right + 0.5) t.nodeValue = t.nodeValue.replace(/\u00a0$/, " ");
    });
  }
  function later(root) { pending.push(root); if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { later(document.body); });
  else later(document.body);
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) for (var j = 0; j < ms[i].addedNodes.length; j++) {
      var n = ms[i].addedNodes[j];
      if (n.nodeType === 1 && !n.classList.contains("glue")) later(n);
      else if (n.nodeType === 3 && n.parentElement && !n.parentElement.classList.contains("glue")) later(n.parentElement);
    }
  }).observe(document.body, { childList: true, subtree: true });
  // a new width or text size (a zoom, the system's text size: no resize event) lays the lines out
  // again: a pair that no longer fits its line goes back to wrapping; a panel or a fold opened
  // lays its text out only then
  var key = "";
  function again() { later(document.body); }
  if (window.ResizeObserver) new ResizeObserver(function () {
    var k = window.innerWidth + "|" + getComputedStyle(document.body).fontSize;
    if (k !== key) { key = k; again(); }
  }).observe(document.body);
  window.addEventListener("resize", again);
  document.addEventListener("toggle", again, true);
})();

// A strip of numbers (.tiles: the report's deck statistics and solo-test numbers, the deck page's
// stats, a Forge report's tiles) lays its cells out in columns that its rows all share, and never
// leaves one cell alone on a row (settled item 40 of loop pass 4: "GAME CHANGERS" alone on a
// second row; the solo test's second row off the first row's columns). It takes the most columns
// that fit at the strip's --cell-min, fewer where that would leave one cell over; a last row
// that is short of the others widens its first cell over the spare columns, so the rows end
// together on the same column lines. Each cell gets its row and column (data-row, data-col) for
// the rules between cells. Every strip is measured first, then written: one layout a pass.
(function () {
  function cellMin(t) {
    var cs = getComputedStyle(t), v = (cs.getPropertyValue("--cell-min") || "6.5rem").trim();
    var n = parseFloat(v) || 6.5;
    if (/rem$/.test(v)) return n * parseFloat(getComputedStyle(document.documentElement).fontSize);
    if (/em$/.test(v)) return n * parseFloat(cs.fontSize);
    return n;
  }
  function strips() {
    return Array.prototype.filter.call(document.querySelectorAll(".tiles"), function (t) {
      return t.children.length > 1 && t.getClientRects().length &&
        Array.prototype.every.call(t.children, function (k) { return k.classList.contains("tile"); });
    });
  }
  function cols(n, fit) {
    for (var c = Math.max(1, Math.min(n, fit)); c > 1; c--) if (c === n || n % c !== 1) return c;
    return 1;
  }
  var q = false;
  function run() {
    q = false;
    var plan = strips().map(function (t) {
      var cs = getComputedStyle(t), gap = parseFloat(cs.columnGap) || 0;
      var w = t.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
      return [t, cols(t.children.length, Math.floor((w + gap) / (cellMin(t) + gap)))];
    });
    plan.forEach(function (p) {
      var t = p[0], c = p[1], n = t.children.length, r = n % c, last = r ? n - r : -1;
      var tpl = "repeat(" + c + ",minmax(0,1fr))";
      if (t.style.gridTemplateColumns !== tpl) { t.style.display = "grid"; t.style.gridTemplateColumns = tpl; }
      t.setAttribute("data-cols", String(c));
      Array.prototype.forEach.call(t.children, function (k, i) {
        var span = i === last ? "span " + (c - r + 1) : "";
        if (k.style.gridColumn !== span) k.style.gridColumn = span;
        k.setAttribute("data-row", String(Math.floor(i / c)));
        k.setAttribute("data-col", String(i % c));
      });
    });
  }
  function later() { if (q) return; q = true; requestAnimationFrame(run); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later);
  else later();
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(later);
    var seen = [];
    var watch = function () {
      strips().forEach(function (t) { if (seen.indexOf(t) < 0) { seen.push(t); ro.observe(t); } });
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch); else watch();
    document.addEventListener("toggle", function () { watch(); later(); }, true);
  }
  window.addEventListener("resize", later);
})();

/* A hyphenated card name never breaks at its hyphen (the owner's pass-4 answer Q4: U+2011, the
   non-breaking hyphen, inside hyphenated card names): "Lim-Dûl the Necromancer" wraps between its
   words, never as "Lim-" / "Dûl". Only the drawn name changes; a card's name for scripts and the
   gateway is its data-card attribute, which keeps the plain hyphen. MtgNbName is the same for a
   name a script draws (the card viewer's title). */
(function () {
  "use strict";
  var HY = /(\S)-(?=\S)/g;
  function nb(s) { return String(s).replace(HY, "$1‑"); }
  window.MtgNbName = nb;
  // (a tag's name too: "landfall-and-ramp-synergies" wraps between its words where it has spaces and
  // is broken only where it is longer than its line; loop pass 5)
  var TAGS = ".tagrow .t";
  function swap(root) {
    var holders = [];
    if (root.nodeType === 1 && (root.hasAttribute("data-card") || root.matches(TAGS))) holders.push(root);
    if (root.querySelectorAll) holders = holders.concat(Array.prototype.slice.call(root.querySelectorAll("[data-card], " + TAGS)));
    holders.forEach(function (h) {
      var name = h.getAttribute("data-card") || (h.matches(TAGS) ? (h.textContent || "").trim() : "");
      if (name.indexOf("-") < 0) return;
      var drawn = nb(name);
      if (drawn === name) return;
      var w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT), t;
      while ((t = w.nextNode())) {
        var p = t.parentNode;
        if (p && p.closest && p.closest("script, style, textarea, input, option")) continue;
        if (t.nodeValue.indexOf(name) >= 0) {
          t.nodeValue = t.nodeValue.split(name).join(drawn);
          joined.push(t);
          if (ro && p) ro.observe(p);
        }
      }
    });
    queue();
  }
  // a joined word wider than its whole line would break inside a word ("Maro‑Sorcerer" in a
  // 136 px Stacks column at 200% text): there the plain hyphen comes back, the one place it may
  // break (a break inside a word is the one error, Q4). Measured again when its box resizes.
  // (a box's size, not only the window's: larger text or a column counted again moves the lines)
  var joined = [], queued = false;
  var ro = window.ResizeObserver ? new ResizeObserver(function () { queue(); }) : null;
  function queue() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(function () { queued = false; settle(); });
  }
  function settle() {
    joined = joined.filter(function (t) { return t.isConnected; });
    joined.forEach(function (t) {
      var v = t.nodeValue.replace(/\u00ad/g, "");
      var plain = v.replace(/(\S)-(?=\S)/g, "$1\u2011");  // all joined first, then each word measured
      if (plain !== t.nodeValue) t.nodeValue = plain;
      var re = /\S*\u2011\S*/g, m, back = [];
      while ((m = re.exec(t.nodeValue))) {
        var r = document.createRange();
        r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
        var rs = Array.prototype.filter.call(r.getClientRects(), function (q) { return q.width > 0; });
        if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2) back.push([m.index, m[0].length]);
      }
      if (!back.length) return;
      var s = t.nodeValue;
      back.reverse().forEach(function (b) {
        s = s.slice(0, b[0]) + s.slice(b[0], b[0] + b[1]).replace(/\u2011/g, "-") + s.slice(b[0] + b[1]);
      });
      t.nodeValue = s;
    });
  }
  window.addEventListener("resize", queue);
  function start() {
    swap(document.body);
    if (window.MutationObserver) new MutationObserver(function (ms) {
      ms.forEach(function (m) {
        Array.prototype.forEach.call(m.addedNodes, function (n) { if (n.nodeType === 1) swap(n); });
      });
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();

/* A numbered step's last word never stands alone on its line (owner's pass-4 answer Q5). The
   browser's text-wrap:pretty left "Deny." and "identity." alone at 200% on a phone, and a glue
   written into the page broke words where the pair is wider than the line (320 px, doubled font).
   So the last two words are joined with a no-break space only where the pair fits on one line, and
   measured again when the step's box changes size. */
(function () {
  "use strict";
  var items = [].slice.call(document.querySelectorAll("ol.setup > li"));
  if (!items.length) return;
  var glued = [];  // [text node, index] of each space made no-break
  function texts(li) {
    var out = [], tw = document.createTreeWalker(li, NodeFilter.SHOW_TEXT), t;
    while ((t = tw.nextNode())) {
      // its own words only: not a copy box, a button (a link drawn as one: "Download the skill
      // (ZIP)" was joined as if it were the step's sentence) or a note under the step
      if (t.parentElement.closest("pre, code, button, .btn, [role=button], .actions, .copyfield, .notice, .ui-actions") !== null) continue;
      out.push(t);
    }
    return out;
  }
  function lastSpace(ts, before) {
    // the last whitespace in the step's words before [node index, char index]
    for (var k = before[0]; k >= 0; k--) {
      var v = ts[k].nodeValue, end = k === before[0] ? before[1] : v.length;
      for (var i = end - 1; i >= 0; i--) if (/\s/.test(v.charAt(i))) return [k, i];
    }
    return null;
  }
  function fit() {
    glued.forEach(function (g) { if (g[0].nodeValue.charAt(g[1]) === "\u00a0") g[0].nodeValue = g[0].nodeValue.slice(0, g[1]) + " " + g[0].nodeValue.slice(g[1] + 1); });
    glued = [];
    items.forEach(function (li) {
      if (!li.getClientRects().length) return;
      var ts = texts(li);
      if (!ts.length) return;
      var last = ts.length - 1, endAt = [last, ts[last].nodeValue.replace(/\s+$/, "").length];
      var sp = lastSpace(ts, endAt);
      if (!sp) return;
      var prev = lastSpace(ts, sp);
      // the two words' drawn widths and a space between them (.3em of the space's own text)
      // (text by text: a range over a whole <strong> would count its box as well as its words)
      var width = function (a, b) {
        var s = 0;
        for (var k = a[0]; k <= b[0]; k++) {
          var r = document.createRange();
          r.setStart(ts[k], k === a[0] ? a[1] : 0);
          r.setEnd(ts[k], k === b[0] ? b[1] : ts[k].nodeValue.length);
          [].forEach.call(r.getClientRects(), function (q) { s += q.width; });
        }
        return s;
      };
      var w = width(prev ? [prev[0], prev[1] + 1] : [0, 0], sp) + width([sp[0], sp[1] + 1], endAt) +
        0.3 * parseFloat(getComputedStyle(ts[sp[0]].parentElement).fontSize);
      var cs = getComputedStyle(li);
      var room = li.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (w > 0 && w <= room - 1) {
        var t = ts[sp[0]];
        t.nodeValue = t.nodeValue.slice(0, sp[1]) + "\u00a0" + t.nodeValue.slice(sp[1] + 1);
        glued.push([t, sp[1]]);
      }
    });
  }
  var queued = false;
  function later() { if (!queued) { queued = true; requestAnimationFrame(function () { queued = false; fit(); }); } }
  fit();
  if (window.ResizeObserver) {
    // a new width or text size (a zoom, the system's text size: no resize event); measured again
    // the same glue comes back, so the step's size settles
    var ro = new ResizeObserver(later);
    items.forEach(function (li) { ro.observe(li); });
  }
  window.addEventListener("resize", later);
})();

/* A button whose words do not fit beside its neighbours moves to its own line at the full width of
   its row before its words wrap (pass-4 A14, loop pass 5, P5 and P18: "Ask your assistant to
   change it" in three lines beside the card's other buttons at 200%). Its words wrap only where
   they are longer than the whole row (theme.py .btn-row). Measured with the class off and on in one
   frame, so nothing is painted between; read again when the button's row changes size. */
(function () {
  "use strict";
  var SEL = "a.btn, a.btn-plain, a.btn-primary, button.btn, button.primary, button.btn-plain";
  // (a row of buttons that shares its lines evenly, .even-rows, lays itself out: static/feedback.js)
  var SKIP = ".ui-table, .tile, .c, .menu, .ctxmenu, .tabbar, header.topbar, .msel, nav, .ui-seg, .ui-chips, .hubseg, .segc, .even-rows";
  // the lines its shown words take (a name for screen readers only is not drawn), by the words'
  // boxes one under another: a count in a smaller type beside the word ("Filters 2") is on its line
  function lines(b) {
    var w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT), t, rs = [], n = 0, bottom = -Infinity;
    while ((t = w.nextNode())) {
      if (!t.nodeValue.trim() || !t.parentElement || t.parentElement.closest(".sr-only, [aria-hidden=true], svg")) continue;
      var rg = document.createRange(); rg.selectNodeContents(t);
      Array.prototype.forEach.call(rg.getClientRects(), function (r) { if (r.width > 1 && r.height > 1) rs.push(r); });
    }
    rs.sort(function (a, c) { return a.top - c.top; }).forEach(function (r) {
      if (r.top >= bottom - 1) { n++; bottom = r.bottom; } else bottom = Math.max(bottom, r.bottom);
    });
    return n;
  }
  var q = false, seen = typeof WeakSet === "function" ? new WeakSet() : null, ro = null;
  function fit() {
    q = false;
    var bs = document.querySelectorAll(SEL);
    for (var i = 0; i < bs.length; i++) {
      var b = bs[i];
      if (!b.getClientRects().length || b.closest(SKIP) || !/\S\s+\S/.test(b.textContent.trim())) continue;
      var had = b.classList.contains("btn-row");
      if (had) b.classList.remove("btn-row");
      var own = lines(b) > 1;
      if (own) {
        // only where the row is wider than the button already is: a button that fills its row
        // already has its own line, and its words are longer than the line
        var p = b.parentElement, pr = p.getBoundingClientRect(), cs = getComputedStyle(p);
        var room = pr.width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        own = b.getBoundingClientRect().width < room - 1;
      }
      if (own) b.classList.add("btn-row");
      if (own && b.parentElement) b.parentElement.classList.add("has-btn-row");
      if (ro && seen && !seen.has(b.parentElement)) { seen.add(b.parentElement); ro.observe(b.parentElement); }
      if (had !== own) { /* changed: the rows below may move */ }
    }
  }
  function later() { if (!q) { q = true; requestAnimationFrame(fit); } }
  if (window.ResizeObserver) ro = new ResizeObserver(later);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", later); else later();
  window.addEventListener("resize", later);
  if (window.MutationObserver) new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
})();

/* A one-line text that wraps (textarea.oneline: a setting's text, a deck's name): the whole value
   always shows, on more lines where it is longer than its box (owner's pass-4 answer Q3, loop pass
   5, P6). Enter saves the form as a text box's does, a pasted line break becomes a space, and the
   box grows with its words where the browser has no field-sizing. */
(function () {
  "use strict";
  var sized = !!(window.CSS && CSS.supports && CSS.supports("field-sizing", "content"));
  function fit(t) {
    if (sized) return;
    t.style.height = "auto";
    t.style.height = t.scrollHeight + "px";
  }
  var ro = !sized && window.ResizeObserver ? new ResizeObserver(function (es) { es.forEach(function (e) { fit(e.target); }); }) : null;
  function take(t) {
    if (t.hasAttribute("data-oneline")) return;
    t.setAttribute("data-oneline", "");
    fit(t);
    if (ro) ro.observe(t);
  }
  document.addEventListener("keydown", function (ev) {
    var t = ev.target;
    if (ev.key !== "Enter" || ev.isComposing || !t.matches || !t.matches("textarea.oneline")) return;
    ev.preventDefault();
    var f = t.form;
    if (f && f.requestSubmit) f.requestSubmit(); else if (f) f.submit();
  });
  document.addEventListener("input", function (ev) {
    var t = ev.target;
    if (!t.matches || !t.matches("textarea.oneline")) return;
    if (/[\r\n]/.test(t.value)) {
      var at = t.selectionStart;
      t.value = t.value.replace(/[\r\n]+/g, " ");
      t.setSelectionRange(at, at);
    }
    fit(t);
  });
  Array.prototype.forEach.call(document.querySelectorAll("textarea.oneline"), take);
  if (window.MutationObserver) new MutationObserver(function () {
    Array.prototype.forEach.call(document.querySelectorAll("textarea.oneline:not([data-oneline])"), take);
  }).observe(document.body, { childList: true, subtree: true });
})();

/* A box that scrolls as one (a box in "flow", static/box.js; the card viewer's sheet) fades at an
   end with more beyond it (theme.py more-start / more-end). The fade makes the box see-through
   there, so a plain layer of the box's own colour is drawn under it, in its place: the page, the
   bottom bar and the top bar never show through the box (loop pass 5, P8/P13/P14: the nav icons
   and "Sample" were drawn through the sheet's fades). Layout boxes (offset*) are used, so the box's
   opening slide does not move the layer. */
(function () {
  "use strict";
  var SEL = ".mtgbox-scrim > .mtgbox.flow, .cardview > .box";
  var queued = false;
  function lay() {
    queued = false;
    Array.prototype.forEach.call(document.querySelectorAll(".mtgbox-scrim, .cardview"), function (p) {
      var b = null;
      Array.prototype.forEach.call(p.children, function (c) { if (!b && c.matches(SEL)) b = c; });
      var on = !!(b && b.getClientRects().length &&
        (b.classList.contains("more-start") || b.classList.contains("more-end")));
      p.classList.toggle("under", on);
      if (!on) return;
      var cs = getComputedStyle(b), st = p.style;
      st.setProperty("--ux", b.offsetLeft + "px");
      st.setProperty("--uy", b.offsetTop + "px");
      st.setProperty("--uw", b.offsetWidth + "px");
      st.setProperty("--uh", b.offsetHeight + "px");
      st.setProperty("--ur", cs.borderRadius);
      st.setProperty("--ubg", cs.backgroundColor);
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(lay); } }
  if (window.MutationObserver) new MutationObserver(function (ms) {
    for (var i = 0; i < ms.length; i++) {
      var t = ms[i].target;
      if (t.nodeType === 1 && (t.matches(".mtgbox, .mtgbox-scrim, .cardview, .cardview > .box") ||
          ms[i].type === "childList" && t === document.body)) { later(); return; }
    }
  }).observe(document.body, { attributes: true, attributeFilter: ["class", "open", "hidden"], childList: true, subtree: true });
  window.addEventListener("resize", later);
  later();
})();


/* A long text folded to its first lines with Show more under it (.ui-fold[data-fold] and the
   button that names it, .ui-fold-more; owner's pass-4 answer Q12, loop pass 5, P41: a deck's
   whole description). Folded only where it is longer than its fold, measured again when its width
   or text size changes; opened, it stays open. */
(function () {
  "use strict";
  function btn(f) { return document.querySelector(".ui-fold-more[aria-controls='" + f.id + "']"); }
  function fit(f) {
    var b = btn(f);
    if (!b || b.getAttribute("aria-expanded") === "true") return;
    f.classList.add("folded");
    var more = f.scrollHeight > f.clientHeight + 1;
    f.classList.toggle("folded", more);
    b.hidden = !more;
  }
  function all() { Array.prototype.forEach.call(document.querySelectorAll(".ui-fold[data-fold][id]"), fit); }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest(".ui-fold-more");
    if (!b) return;
    var f = document.getElementById(b.getAttribute("aria-controls"));
    if (!f) return;
    var open = b.getAttribute("aria-expanded") !== "true";
    b.setAttribute("aria-expanded", open ? "true" : "false");
    b.textContent = open ? "Show less" : "Show more";
    f.classList.toggle("folded", !open);
    if (!open) fit(f);
  });
  var q = false;
  function later() { if (q) return; q = true; requestAnimationFrame(function () { q = false; all(); }); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", all); else all();
  window.addEventListener("resize", later);
  if (window.ResizeObserver) new ResizeObserver(later).observe(document.documentElement);
})();

/* A sideways strip of cards or covers (Home's decks on a phone, the deck's Scroll view rows) fades
   at an edge where more lies that way, as a chip row does (theme.py .strip-fade; loop pass 5, P35:
   a cover and its ⋮ cut flat at the panel's edge, pass 4 A39 / A4.2). */
(function () {
  "use strict";
  var SEL = ".home .recent, .deckview.scroll .cards";
  function edges(n) {
    var over = n.scrollWidth > n.clientWidth + 0.5 && /(auto|scroll)/.test(getComputedStyle(n).overflowX);
    n.classList.toggle("strip-fade", over);
    n.classList.toggle("more-start", over && n.scrollLeft > 0.5);
    n.classList.toggle("more-end", over && n.scrollLeft + n.clientWidth < n.scrollWidth - 0.5);
  }
  var seen = [];
  // (and a list in a text box that scrolls inside it, the Export box's: its pane fades at the
  // box's foot where more lines lie below; loop pass 5, P24)
  function vedges(t) {
    var p = t.parentElement;
    if (!p) return;
    var more = t.scrollHeight > t.clientHeight + 1 && t.scrollTop + t.clientHeight < t.scrollHeight - 1;
    p.classList.toggle("more-end", more);
    // ... and a line longer than the box, kept whole (the export's lines never break: they are
    // copied as they are), fades at the box's right edge while more of it lies that way
    var side = t.scrollWidth > t.clientWidth + 1 && t.scrollLeft + t.clientWidth < t.scrollWidth - 1;
    p.classList.toggle("more-right", side);
    if (more || side) p.style.setProperty("--ta-bg", getComputedStyle(t).backgroundColor);
  }
  // (and the proposal panel beside a list, which scrolls inside itself: it fades at its foot, above
  // its pinned buttons, while more of the proposal lies below; loop pass 5)
  function dedges(d) {
    var more = d.scrollHeight > d.clientHeight + 1 && d.scrollTop + d.clientHeight < d.scrollHeight - 1;
    d.classList.toggle("more-end", more);
  }
  function run() {
    Array.prototype.forEach.call(document.querySelectorAll(".ui-split.with-panel .ui-drawer"), function (d) {
      if (seen.indexOf(d) < 0) {
        seen.push(d);
        d.addEventListener("scroll", function () { dedges(d); }, { passive: true });
        if (window.ResizeObserver) new ResizeObserver(function () { dedges(d); }).observe(d);
      }
      dedges(d);
    });
    Array.prototype.forEach.call(document.querySelectorAll(".ui-tafade > textarea"), function (t) {
      if (seen.indexOf(t) < 0) {
        seen.push(t);
        t.addEventListener("scroll", function () { vedges(t); }, { passive: true });
        if (window.ResizeObserver) new ResizeObserver(function () { vedges(t); }).observe(t);
      }
      vedges(t);
    });
    Array.prototype.forEach.call(document.querySelectorAll(SEL), function (n) {
      if (seen.indexOf(n) < 0) {
        seen.push(n);
        n.addEventListener("scroll", function () { edges(n); }, { passive: true });
        if (window.ResizeObserver) new ResizeObserver(function () { edges(n); }).observe(n);
      }
      edges(n);
    });
  }
  run();
  if (window.MutationObserver) {
    var q = false;
    new MutationObserver(function () {
      if (q) return; q = true;
      requestAnimationFrame(function () { q = false; run(); });
    }).observe(document.body, { childList: true, subtree: true });
  }
})();

/* Short words (the owner's approved list, 12-23: 22 labels; "Keep the package's categories" is
   left full, as no package is named beside it): a label shows its short text only where its full
   text would wrap onto a second line, and its full text everywhere else. Where the short text
   shows, the full text stays the label's accessible name (a visually hidden copy; the short one
   is hidden from screen readers). Each pair holds only on its own page. */
(function () {
  "use strict";
  var SHORT = [
    ["^/decks/\\d+$", "Read the thread on Archidekt", "Read on Archidekt"],
    ["^/decks/\\d+$", "Post comment", "Post"],
    ["^/proposals/[^/]+$", "Apply these changes to Archidekt", "Apply changes"],
    ["^/proposals/[^/]+$", "Reject this proposal", "Reject"],
    ["^/install\\?(.*&)?for=chatgpt(&|$)", "Download the ChatGPT plugin (ZIP)", "Download plugin (ZIP)"],
    ["^/install\\?(.*&)?for=chatgpt(&|$)", "Download the icon (PNG)", "Download icon (PNG)"],
    ["^/install\\?(.*&)?for=skill(&|$)", "Download the skill (ZIP)", "Download skill (ZIP)"],
    ["^/forum(/|$)", "New thread on Archidekt", "New thread"],
    ["^/admin/settings$", "Save Archidekt and Scryfall pacing", "Save pacing"],
    ["^/admin/settings$", "Save deck sync", "Save sync"],
    ["^/history/reports/[^/]+$", "Copy a request for your assistant", "Copy request"],
    ["^/history/models$", "Ask your assistant to change it", "Ask your assistant"],
    ["^/history/reports/[^/]+$", "Copy as Markdown", "Copy Markdown"],
    ["^/decks/\\d+/compare$", "Paste a decklist instead", "Paste a list"],
    ["^/collection$", "Make it public\u2026", "Make public\u2026"],
    ["^/reports$", "Test a pasted list", "Test a list"],
    ["^/decks/\\d+$", "Remove from deck", "Remove"],
    ["^/history/reports/[^/]+$", "See its card model", "Card model"],
    ["^/decks/\\d+$", "Review the cards", "Review cards"],
    ["^/history/reports/[^/]+$", "Open the deck", "Open deck"],
    ["^/history/reports/[^/]+$", "See the cards", "See cards"],
    ["^/admin/settings$", "Set in your stack", "In your stack"]
  ];
  var here = location.pathname + location.search;
  var mine = SHORT.filter(function (s) { return new RegExp(s[0]).test(s[0].indexOf("\\?") >= 0 ? here : location.pathname); });
  if (!mine.length) return;
  var HARD = "script, style, textarea, option, select, input, .sr-only, [aria-hidden=true], [contenteditable]";
  var held = [], q = false;
  var ro = window.ResizeObserver ? new ResizeObserver(later) : null;
  function later() { if (!q) { q = true; requestAnimationFrame(fit); } }
  function look() {
    var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), t;
    while ((t = w.nextNode())) {
      var v = t.nodeValue.trim();
      if (!v || held.some(function (h) { return h.t === t; })) continue;
      for (var i = 0; i < mine.length; i++) {
        if (v !== mine[i][1] || !t.parentElement || t.parentElement.closest(HARD)) continue;
        var lead = /^\s*/.exec(t.nodeValue)[0], trail = /\s*$/.exec(t.nodeValue)[0];
        held.push({ t: t, full: mine[i][1], short: mine[i][2], lead: lead, trail: trail, on: false, s: null, f: null });
        if (ro) ro.observe(t.parentElement);
        break;
      }
    }
  }
  function lines(t) {
    var rg = document.createRange();
    rg.selectNodeContents(t);
    var tops = [];
    Array.prototype.forEach.call(rg.getClientRects(), function (r) {
      if (r.width > 0 && !tops.some(function (x) { return Math.abs(x - r.top) < 2; })) tops.push(r.top);
    });
    return tops.length;
  }
  function full(h) {
    if (!h.on) return;
    h.s.parentNode.removeChild(h.s); h.f.parentNode.removeChild(h.f);
    h.t.nodeValue = h.lead + h.full + h.trail;
    h.on = false;
    h.t.parentElement.removeAttribute("data-sw");
  }
  function short(h) {
    if (h.on) return;
    var p = h.t.parentElement;
    h.s = document.createElement("span"); h.s.className = "sw-s"; h.s.setAttribute("aria-hidden", "true");
    h.s.textContent = h.short;
    h.f = document.createElement("span"); h.f.className = "sr-only"; h.f.textContent = h.full;
    h.t.nodeValue = h.lead;
    p.insertBefore(h.s, h.t.nextSibling);
    p.insertBefore(h.f, h.s.nextSibling);
    if (h.trail) p.insertBefore(document.createTextNode(h.trail), h.f.nextSibling);
    h.on = true;
  }
  function fit() {
    q = false;
    held = held.filter(function (h) { return h.t.isConnected; });
    held.forEach(full);
    var wrap = held.map(function (h) {
      if (!h.t.parentElement.getClientRects().length) return 0;
      return lines(h.t);
    });
    held.forEach(function (h, i) {
      if (wrap[i] > 1) { short(h); h.t.parentElement.setAttribute("data-sw", String(wrap[i])); }
    });
    // a button's label changed its words: its content is centred again for them
    document.dispatchEvent(new CustomEvent("mtg:short-words", { detail: held.map(function (h) { return h.t.parentElement; }) }));
  }
  look();
  fit();
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
  if (ro) Array.prototype.forEach.call(document.querySelectorAll(".lbl-em"), function (e) { ro.observe(e); });
  var mq = false;
  if (window.MutationObserver) new MutationObserver(function (recs) {
    if (mq || recs.every(function (r) { return Array.prototype.every.call(r.addedNodes, function (n) { return n.nodeType === 1 && /\bsw-s\b|\bsr-only\b/.test(n.className); }); })) return;
    mq = true;
    requestAnimationFrame(function () { mq = false; var n = held.length; look(); if (held.length !== n) fit(); });
  }).observe(document.body, { childList: true, subtree: true });
})();
