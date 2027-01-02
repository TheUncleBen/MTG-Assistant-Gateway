(function () {
  "use strict";
  var DOT = "\u00a0· ";
  var viewer = null;
  var lastFocus = null;
  var FORMATS = { commander: "Commander", paupercommander: "Pauper EDH", duel: "Duel Commander",
    oathbreaker: "Oathbreaker", standard: "Standard", pioneer: "Pioneer", modern: "Modern", legacy: "Legacy",
    vintage: "Vintage", pauper: "Pauper", brawl: "Brawl", standardbrawl: "Standard Brawl", historic: "Historic",
    historicbrawl: "Historic Brawl", alchemy: "Alchemy", timeless: "Timeless", explorer: "Explorer",
    gladiator: "Gladiator", premodern: "Premodern", oldschool: "Old School", penny: "Penny Dreadful",
    predh: "PreDH", future: "Future Standard", canlander: "Canadian Highlander", "1v1": "1v1 Commander", tlr: "Tiny Leaders Reborn",
    competitivebrawl: "Competitive Brawl" };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function once(words) {
    var p = (words || "").split(" // ");
    return p.length === 2 && p[0].trim().toLowerCase() === p[1].trim().toLowerCase() ? p[0] : words || "";
  }
  function called(card) { return once(card.name); }
  function mana(cost) { return window.MtgMana.mana(cost); }
  function symbolize(text, target) { return window.MtgMana.symbolize(text, target); }

  var extras = Object.create(null);
  var rulingsFor = Object.create(null);
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) {
        return r.json().catch(function () { return null; }).then(function (d) {
          return { ok: r.ok && !!d && d.ok !== false, status: r.status, d: d || {} };
        });
      }, function () { return { ok: false, status: 0, d: {} }; });
  }
  function why(x) {
    if (!x.status) return "no connection";
    if (x.status === 401) return "you are signed out";
    return String(x.d.message || "the gateway did not answer").trim().replace(/\.$/, "");
  }
  function day(iso) { return window.MtgText && window.MtgText.day ? window.MtgText.day(iso) : String(iso || ""); }
  function extraFor(name) {
    if (!extras[name]) {
      extras[name] = getJSON("/cards/api/text?name=" + encodeURIComponent(name))
        .then(function (x) {
          if (x.ok) return x.d.card || null;
          delete extras[name];
          return { failed: why(x), unknown: x.d.error === "not_found" };
        });
    }
    return extras[name];
  }
  function edhrecUrl(name) {
    return "https://edhrec.com/route/?cc=" + encodeURIComponent(name.split(" // ")[0]).replace(/%20/g, "+");
  }
  function outLink(text, href) {
    var a = el("a", "btn small", text + " ↗");
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.setAttribute("aria-label", text + " (opens a new tab)");
    return a;
  }

  function ensure() {
    if (viewer) return viewer;
    viewer = el("div", "cardview");
    viewer.setAttribute("role", "dialog");
    viewer.setAttribute("aria-modal", "true");
    viewer.setAttribute("aria-label", "Card");
    document.body.appendChild(viewer);
    viewer.addEventListener("click", function (e) { if (e.target === viewer) close(); });
    document.addEventListener("keydown", function (e) {
      if (!viewer.classList.contains("open")) return;
      if (e.key === "Escape") { e.preventDefault(); close(); return; }
      if (e.key === "Tab") {
        var f = viewer.querySelectorAll("a[href],button:not([disabled]),input,select,textarea,[tabindex]:not([tabindex='-1'])");
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    });
    return viewer;
  }
  var Layers = window.MtgLayers, layer = null;
  function hide() {
    if (!viewer) return;
    viewer.classList.remove("open");
    viewer.textContent = "";
    document.documentElement.classList.remove("cardview-open");
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  function close(fromBack) {
    if (!viewer || !viewer.classList.contains("open")) return;
    var l = layer;
    layer = null;
    if (l && !fromBack && Layers) Layers.release(l);
    hide();
  }

  function reveal(row, box) {
    if (box.hidden) return;
    var h = window.innerHeight || document.documentElement.clientHeight, top = 0;
    for (var a = box.parentElement; a && a !== document.body; a = a.parentElement) {
      if (/(auto|scroll)/.test(getComputedStyle(a).overflowY) && a.scrollHeight > a.clientHeight) {
        var ar = a.getBoundingClientRect();
        h = Math.min(h, ar.bottom);
        top = Math.max(top, ar.top);
      }
    }
    var r = box.getBoundingClientRect();
    if (r.bottom <= h) return;
    var tall = r.bottom - row.getBoundingClientRect().top > h - top;
    (tall ? row : box).scrollIntoView({ block: tall ? "start" : "end" });
  }
  function titleCase(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : ""; }
  function printLabel(set) { return String(set || "").trim().replace(/^([A-Za-z0-9]{2,6}) +(\S+)$/, "$1\u00a0#$2"); }
  function faceBlock(face, isOnly) {
    var block = el("div", "face");
    if (!isOnly) {
      var head = el("h4", null, face.name || "");
      if (face.mana) head.appendChild(mana(face.mana));
      block.appendChild(head);
    }
    var line = el("p", "typeline");
    if (face.type) line.appendChild(el("span", "type", face.type));
    if (face.pt) line.appendChild(el("span", "pt", face.pt));
    if (face.loyalty) line.appendChild(el("span", "pt", "Loyalty " + face.loyalty));
    if (line.childNodes.length) block.appendChild(line);
    if (face.text) block.appendChild(symbolize(face.text, el("p", "rules")));
    if (face.flavor) block.appendChild(el("p", "flavor", face.flavor));
    return block;
  }
  function fact(dl, term, value, cls) {
    if (!value) return;
    dl.appendChild(el("dt", null, term));
    var dd = el("dd", cls || null);
    if (typeof value === "string") dd.textContent = value; else dd.appendChild(value);
    dl.appendChild(dd);
  }
  function nameTile(card, cls) {
    var tile = el("div", cls || "ph");
    tile.appendChild(el("b", "nm", called(card)));
    if (card.type) tile.appendChild(el("span", "ty", card.type.replace(/ \u2014 /g, "\u00a0\u2014 ")));
    if (card.custom) tile.appendChild(el("span", "custom-badge", "Custom"));
    return tile;
  }
  var reading = null, OF_PRINTING = { price: true, artist: true, flavor: true };
  var SCROLLERS = [".box", ".info"], KEPT = [".more", ".pane"];
  function openRead(base, actions) {
    var start = {};
    Object.keys(base).forEach(function (k) { start[k] = base[k]; });
    start.loading = true;
    show(start, actions);
    var mine = reading = {};
    return extraFor(base.name || "").then(function (t) {
      if (reading !== mine) return;
      var card = {};
      Object.keys(base).forEach(function (k) { card[k] = base[k]; });
      var printed = (base.set || base.finish) && !(t && t.id && t.id === printingId(base));
      if (t) Object.keys(t).forEach(function (k) {
        if (printed && OF_PRINTING[k]) return;
        if (k === "price" && base.finish && !/^(normal|nonfoil)$/i.test(base.finish)) return;
        if (k === "name" ? t[k] : !card[k] || ((k === "faces" || k === "links") && !Object.keys(card[k]).length)) card[k] = t[k];
      });
      if (printed && card.faces !== base.faces) card.faces = (card.faces || []).map(function (f) {
        var out = {};
        Object.keys(f).forEach(function (k) { if (k !== "flavor") out[k] = f[k]; });
        return out;
      });
      delete card.loading;
      redraw(card, actions);
    });
  }
  function noText(card) {
    if (card.loading) return "Reading the card text…";
    if (card.custom) return "This custom card has no rules text.";
    if (!card.failed) return "No rules text available for this card.";
    return "The card text could not be read: " + card.failed + "." + (card.unknown ? "" : " Open the card again to retry.");
  }
  function open(card, actions) {
    var known = card.loading || card.failed || card.custom || card.text || (card.faces || []).length || !card.name;
    if (known) show(card, actions); else openRead(card, actions);
  }
  function show(card, actions) {
    reading = null;
    var v = ensure();
    lastFocus = document.activeElement;
    var closeBtn = draw(v, card, actions);
    switchOff(card);
    v.classList.add("open");
    document.documentElement.classList.add("cardview-open");
    if (!layer && Layers) layer = Layers.open({ name: "cardview", close: function () { close(true); } });
    closeBtn.focus();
  }
  function wordsOf(b) { return b.getAttribute("aria-label") || b.textContent; }
  function redraw(card, actions) {
    if (!viewer || !viewer.classList.contains("open")) return;
    var at = document.activeElement, inside = viewer.contains(at), words = inside ? wordsOf(at) : "", cls = inside ? at.classList[0] : "";
    var tops = SCROLLERS.map(function (q) { var e = viewer.querySelector(q); return e ? e.scrollTop : 0; });
    var kept = KEPT.map(function (q) { return viewer.querySelector(q); }).filter(function (e) { return e && (e.classList.contains("more") || e.querySelector(".flip:not([hidden])")); });
    var closeBtn = draw(viewer, card, actions);
    kept.forEach(function (old) {
      var now = viewer.querySelector("." + old.classList[0]);
      if (!now) return;
      var shop = now.querySelector("[data-shop]");
      if (shop && !old.querySelector("[data-shop]")) old.insertBefore(shop, old.querySelector("[data-scry]"));
      now.replaceWith(old);
    });
    switchOff(card);
    tops.forEach(function (y, i) { var e = viewer.querySelector(SCROLLERS[i]); if (e && y) e.scrollTop = y; });
    if (!inside) return;
    var same = viewer.contains(at) ? at : Array.from(viewer.querySelectorAll("button, a[href]")).filter(function (b) {
      return wordsOf(b) === words || (cls === "printrow" && b.classList.contains(cls));
    })[0];
    (same || closeBtn).focus({ preventScroll: true });
  }
  function draw(v, card, actions) {
    v.textContent = "";
    var box = el("div", "box");
    var pane = el("div", "pane");
    var pic;
    if (card.img) {
      pic = el("img");
      pic.src = card.img.replace("/small/", "/normal/");
      pic.alt = called(card);
      pic.decoding = "async";
      pic.addEventListener("error", function () {
        var was = pane.querySelector(".img-fallback");
        if (was) was.remove();
        pic.classList.add("img-broken");
        var tile = nameTile(card, "ph img-fallback");
        tile.setAttribute("role", "img");
        tile.setAttribute("aria-label", called(card) + " (image unavailable)");
        pic.insertAdjacentElement("afterend", tile);
      });
    } else {
      pic = nameTile(card);
    }
    pane.appendChild(pic);
    var front = pic.tagName === "IMG" ? pic.src : "";
    var flip = el("button", "btn small flip", "Show back");
    flip.type = "button";
    flip.hidden = true;
    var flipped = false;
    function showFace(back) {
      flipped = back;
      pic.classList.remove("img-broken");
      var tile = pane.querySelector(".img-fallback");
      if (tile) tile.remove();
      pic.src = flipped ? flip.getAttribute("data-back") : front;
      pic.alt = called(card) + (flipped ? " (back face)" : "");
      flip.textContent = flipped ? "Show front" : "Show back";
      flip.setAttribute("aria-pressed", flipped ? "true" : "false");
    }
    flip.addEventListener("click", function () { showFace(!flipped); });
    function offerBack(url) {
      if (!url || !front || flip.getAttribute("data-back")) return;
      flip.setAttribute("data-back", url);
      flip.setAttribute("aria-pressed", "false");
      flip.hidden = false;
      if (card.flipped) showFace(true);
    }
    pane.appendChild(flip);
    var side = el("div", "info");
    var head = el("div", "head");
    var title = el("h3", null, window.MtgNbName ? window.MtgNbName(called(card)) : called(card));
    title.id = "cardview-title";
    v.setAttribute("aria-labelledby", "cardview-title");
    if (card.mana) title.appendChild(mana(called(card) === card.name ? card.mana : once(card.mana)));
    if (card.custom) {
      var mark = el("span", "custom-badge", "Custom");
      mark.title = "A custom card, made on Archidekt";
      title.appendChild(mark);
    }
    head.appendChild(title);
    var closeBtn = el("button", "close icon-only");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "Close");
    closeBtn.setAttribute("title", "Close");
    closeBtn.appendChild(window.MtgMenu.icon("x"));
    closeBtn.addEventListener("click", function () { close(false); });
    var shut = el("div", "shut"), hold = el("div", "hold");
    hold.appendChild(closeBtn);
    shut.appendChild(hold);
    var faces = card.faces && card.faces.length > 1 ? card.faces : [{ type: card.type, text: card.text, pt: card.pt, loyalty: card.loyalty, flavor: card.flavor }];
    if (card.ctx) side.appendChild(ctxBlock(card));
    side.appendChild(marksBlock(card));
    var text = el("div", "cardtext");
    faces.forEach(function (f, i) {
      if (faces.length > 1 && i === faces.length - 1 && card.flavor && !f.flavor) f.flavor = card.flavor;
      text.appendChild(faceBlock(f, faces.length === 1));
    });
    if (!card.text && !(card.faces && card.faces.length)) text.appendChild(el("p", "muted", noText(card)));
    side.appendChild(text);
    var dl = el("dl", "facts");
    var printing = [printLabel(card.set), card.rarity ? titleCase(card.rarity) : "",
      card.finish && card.finish.toLowerCase() !== "normal" && card.finish.toLowerCase() !== "nonfoil" ? titleCase(card.finish) : ""].filter(Boolean).join(DOT);
    var price = card.price && !isNaN(Number(card.price)) ? money(card.price, "usd") : "";
    var opener = printingsOpener(card);
    if (printing && opener) {
      var prow = el("button", "printrow");
      prow.type = "button";
      prow.setAttribute("aria-label", "Printings: this one is " + printing + (price ? " · " + price : "") + ". See every printing");
      var pic2 = el("span", "pic");
      pic2.setAttribute("aria-hidden", "true");
      pic2.innerHTML = "<svg viewBox='0 0 24 24' width='18' height='18' fill='none' stroke='currentColor' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'><rect x='3' y='4' width='18' height='16' rx='2'/><circle cx='8.5' cy='9.5' r='1.5'/><path d='m21 16-5-5-8 8'/></svg>";
      prow.appendChild(pic2);
      var words = el("span", "txt");
      words.appendChild(el("span", "lbl", "Printings"));
      words.appendChild(el("span", "val", printing + (price ? DOT + price : "")));
      prow.appendChild(words);
      var chev = el("span", "chev");
      chev.setAttribute("aria-hidden", "true");
      prow.appendChild(chev);
      prow.addEventListener("click", function () {
        close();
        setTimeout(opener, 60);
      });
      side.appendChild(prow);
    } else {
      fact(dl, "Printing", printing);
      fact(dl, "Price", price);
    }
    fact(dl, "Artist", card.artist);
    fact(dl, "Salt", card.salt ? String(card.salt) : "");
    fact(dl, "EDHREC rank", card.rank ? Number(card.rank).toLocaleString() : "");
    if (card.gc) fact(dl, "Note", "Game changer", "gc");
    fact(dl, "Custom mana value", card.mv);
    fact(dl, "Card notes", card.notes, "notes");
    if (card.custom) {
      var inDeck = card.qty ? (String(card.qty) + (String(card.qty) === "1" ? " copy" : " copies")) : "";
      if (card.cat) inDeck += (inDeck ? DOT : "") + card.cat;
      fact(dl, "In this deck", inDeck);
      fact(dl, "Color tag", card.label ? String(card.label).split(",")[0] : "");
      fact(dl, "Note", "Custom card, made on Archidekt: not on Scryfall, and not counted in the deck's price here.");
    }
    if (card.legal) {
      var chips = el("span", "chips");
      card.legal.split(",").filter(Boolean).forEach(function (f) { chips.appendChild(el("span", "ui-tag", FORMATS[f] || titleCase(f))); });
      fact(dl, "Legal in", chips, "legal");
    }
    if (dl.childNodes.length) side.appendChild(dl);
    var more = el("div", "more");
    if (card.custom) {
      if (actions && actions.length) {
        var cacts = el("div", "acts");
        actions.forEach(function (a) { cacts.appendChild(a); });
        side.appendChild(cacts);
      }
      box.appendChild(pane);
      box.appendChild(head);
      box.appendChild(shut);
      box.appendChild(side);
      v.appendChild(box);
      keepShut(box, shut);
      return closeBtn;
    }
    var rbtn = el("button", "btn small cv-disc", "Rulings");
    rbtn.type = "button";
    rbtn.setAttribute("aria-expanded", "false");
    var rbox = el("div", "rulings");
    rbox.hidden = true;
    rbox.id = "cardview-rulings";
    rbtn.setAttribute("aria-controls", rbox.id);
    rbtn.addEventListener("click", function () {
      var opening = rbox.hidden || rbox.hasAttribute("data-failed");
      rbox.removeAttribute("data-failed");
      rbox.hidden = !opening;
      rbtn.setAttribute("aria-expanded", opening ? "true" : "false");
      if (!opening || rbox.getAttribute("data-done")) return;
      rbox.textContent = "";
      rbox.appendChild(el("p", "muted", "Reading the rulings…"));
      var name = card.name || "";
      if (!rulingsFor[name]) {
        rulingsFor[name] = getJSON("/cards/api/rulings?name=" + encodeURIComponent(name))
          .then(function (x) { if (!x.ok) delete rulingsFor[name]; return x; });
      }
      rulingsFor[name].then(function (x) {
        rbox.textContent = "";
        if (!x.ok && x.d.error === "not_found") {
          rbox.setAttribute("data-done", "1");
          rbox.appendChild(el("p", "muted", "Scryfall has no rulings page for this card."));
          reveal(rbtn, rbox);
          return;
        }
        if (!x.ok) {
          failedRead(rbox, rbtn, "The rulings could not be read: " + why(x) + ".");
          reveal(rbtn, rbox);
          return;
        }
        rbox.setAttribute("data-done", "1");
        var rows = x.d.rulings || [];
        if (!rows.length) { rbox.appendChild(el("p", "muted", "No official rulings have been published for this card.")); reveal(rbtn, rbox); return; }
        var list = el("ul");
        rows.forEach(function (r) {
          var li = el("li");
          if (r.date) {
            var t = el("time", null, day(r.date));
            t.setAttribute("datetime", r.date);
            li.appendChild(t);
          }
          li.appendChild(symbolize(r.text || "", el("p")));
          if (r.source) li.appendChild(el("span", "src muted", r.source));
          list.appendChild(li);
        });
        rbox.appendChild(list);
        reveal(rbtn, rbox);
      });
    });
    more.appendChild(rbtn);
    more.appendChild(rbox);
    var pbtn = document.body.hasAttribute("data-watchlist") ? priceButton(card) : null;
    if (pbtn) { more.appendChild(pbtn); more.appendChild(pbtn.box); }
    more.appendChild(outLink("EDHREC", card.links && card.links.edhrec || edhrecUrl(card.name || "")));
    var scryPill = outLink("Scryfall", card.scry || "https://scryfall.com/search?q=" + encodeURIComponent("!\"" + (card.name || "") + "\""));
    scryPill.setAttribute("data-scry", "1");
    more.appendChild(scryPill);
    function offerLinks(links) {
      if (links && links.tcgplayer && !more.querySelector("[data-shop]")) {
        var t = outLink("TCGplayer", links.tcgplayer);
        t.setAttribute("data-shop", "tcgplayer");
        more.insertBefore(t, scryPill);
      }
    }
    if (card.name) side.appendChild(more);
    offerLinks(card.links);
    offerBack(card.back_img || card.back);
    if (card.name && !card.failed && (!card.links || (!card.back_img && !card.back && card.faces && card.faces.length > 1))) {
      extraFor(card.name).then(function (x) {
        if (!x || x.failed || !viewer || !viewer.classList.contains("open") || !v.contains(more)) return;
        offerLinks(x.links);
        offerBack(x.back_img);
      });
    }
    if (actions && actions.length) {
      var acts = el("div", "acts");
      actions.forEach(function (a) { acts.appendChild(a); });
      side.appendChild(acts);
    }
    box.appendChild(pane);
    box.appendChild(head);
    box.appendChild(shut);
    box.appendChild(side);
    v.appendChild(box);
    keepShut(box, shut);
    return closeBtn;
  }
  function endInRow(side) {
    if (!side || !window.MtgBox) return;
    var at = side.scrollTop;
    side.style.maxHeight = "";
    if (getComputedStyle(side).overflowY !== "auto" || side.scrollHeight <= side.scrollTop + side.clientHeight + 1) return;
    var end = side.getBoundingClientRect().bottom, less = window.MtgBox.overRow(side, end);
    var main = side.querySelector(".acts .btn-primary"), low = main ? main.getBoundingClientRect().bottom : 0;
    if (low && low <= end && low > end - less - 4) return;
    if (less > 1) side.style.maxHeight = Math.floor(side.getBoundingClientRect().height - less) + "px";
    if (side.scrollTop !== at) side.scrollTop = at;
  }
  var UNKNOWN = "Scryfall has no page, no rulings and no price to watch for this card.";
  function switchOff(card) {
    var more = viewer.querySelector(".more");
    if (!card.unknown || !more || viewer.querySelector("#cardview-unknown")) return;
    var why = el("p", "muted", UNKNOWN);
    why.id = "cardview-unknown";
    viewer.querySelector(".info").insertBefore(why, viewer.querySelector(".info > .acts") || more);
    Array.from(more.querySelectorAll("[data-scry], [aria-controls=cardview-rulings]")).concat(Array.from(viewer.querySelectorAll(".acts > button, .acts > a")).filter(function (b) {
      return b.textContent.trim() === "Watch this card";
    })).forEach(function (b) {
      b.setAttribute("aria-disabled", "true");
      b.setAttribute("aria-describedby", why.id);
      if (b.matches("a")) b.removeAttribute("href"); else b.disabled = true;
    });
  }
  function keepShut(box, shut) {
    function run() {
      shut.style.height = "0px";
      shut.style.height = Math.max(0, box.scrollHeight - 1) + "px";
      endInRow(box.querySelector(".info"));
    }
    run();
    if (!window.ResizeObserver) return;
    var ro = new ResizeObserver(run);
    ro.observe(box);
    [].forEach.call(box.querySelectorAll(".pane, .head, .info, .info > *"), function (n) { ro.observe(n); });
  }
  function ctxBlock(card) {
    var box = el("div", "cv-ctx");
    box.appendChild(el("p", "k", "In this test"));
    box.appendChild(el("p", "t", card.ctx));
    if (card.ctxText) box.appendChild(el("p", "d", card.ctxText));
    if (card.model) {
      var a = el("a", "btn btn-plain small", card.model === "new" ? "What's a card model?" : "See its card model");
      a.href = card.model === "new" ? "/history/models" : card.model;
      if (card.model === "new") box.appendChild(el("p", "d", "A card model can teach the solo test what this card does."));
      else box.appendChild(el("p", "d", "You have a card model for it now: your next quick solo test plays its effect."));
      var go = el("div", "ui-actions");
      go.appendChild(a);
      box.appendChild(go);
    }
    return box;
  }
  function printingsOpener(card) {
    if (card.custom) return null;
    if (typeof card.onPrintings === "function") return card.onPrintings;
    var CardMenu = window.MtgCardMenu;
    if (!window.MtgPrintPick || !CardMenu || !CardMenu.artVariants || !document.body.hasAttribute("data-watchlist")) return null;
    var pr = String(card.set || "").trim().split(/\s+/);
    var current = pr.length === 2 && pr[0] ? { set: pr[0].toLowerCase(), number: pr[1] } : null;
    return function () { CardMenu.artVariants(card.name || "", { current: current, returnFocus: lastFocus }); };
  }
  var UUID = /([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/;
  function printingId(card) {
    if (card.sid) return card.sid;
    var m = UUID.exec(card.img || "");
    return m ? m[1] : "";
  }
  function priceTable(rows, cur, label) {
    var table = el("table");
    table.setAttribute("aria-label", label);
    var head = el("tr");
    head.appendChild(el("th", null, "Day"));
    head.appendChild(el("th", null, "Price"));
    head.childNodes.forEach(function (th) { th.setAttribute("scope", "col"); });
    table.appendChild(head);
    rows.forEach(function (h) {
      var tr = el("tr");
      var th = el("th", null, day(h.day));
      th.setAttribute("scope", "row");
      tr.appendChild(th);
      tr.appendChild(el("td", null, money(h.price, cur)));
      table.appendChild(tr);
    });
    return table;
  }
  function priceChart(points, cur, what) {
    if (points.length < 2) return null;
    var values = points.map(function (p) { return Number(p.price); });
    var lo = Math.min.apply(null, values), hi = Math.max.apply(null, values), span = (hi - lo) || 1;
    var w = 300, h = 80, step = w / (values.length - 1);
    var NS = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + w + " " + h);
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("width", "100%");
    svg.setAttribute("height", "80");
    svg.setAttribute("role", "img");
    svg.setAttribute("style", "display:block;color:var(--orange-text);margin:.25rem 0 .5rem");
    svg.setAttribute("aria-label", what + ": " + money(values[0], cur) + " on " + day(points[0].day) + ", " +
      money(values[values.length - 1], cur) + " on " + day(points[points.length - 1].day) + ".");
    var line = document.createElementNS(NS, "polyline");
    line.setAttribute("points", values.map(function (v, i) {
      var y = hi === lo ? h / 2 : h - 4 - (v - lo) / span * (h - 8);
      return (i * step).toFixed(1) + "," + y.toFixed(1);
    }).join(" "));
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", "currentColor");
    line.setAttribute("stroke-width", "2");
    line.setAttribute("vector-effect", "non-scaling-stroke");
    svg.appendChild(line);
    return svg;
  }
  var WHERE = { binder: "your binder", decks: "your decks" };
  function marksBlock(card) {
    var fin = String(card.finish || "").toLowerCase();
    var marks = [];
    if (card.owned) marks.push(["owned", "", "You own a copy"]);
    if (fin === "foil" || fin === "etched") marks.push(["finish", fin === "foil" ? "F" : "E", titleCase(fin)]);
    if (!marks.length) return document.createDocumentFragment();
    var ul = el("ul", "pv-marks");
    ul.setAttribute("aria-label", "Marks on this card");
    marks.forEach(function (m) {
      var li = el("li");
      var ic = el("span", m[0], m[1]);
      ic.setAttribute("aria-hidden", "true");
      li.appendChild(ic);
      li.appendChild(el("span", "", m[2]));
      ul.appendChild(li);
    });
    return ul;
  }
  function ownedBlock(o, name, priced) {
    var wrap = el("div", "pv-owned");
    var where = (o.where || []).map(function (k) { return WHERE[k] || k; }).join(" and ");
    wrap.appendChild(el("h4", null, "This printing, in " + where));
    var pts = (o.history || []).filter(function (h) { return h.price !== null && h.price !== undefined; });
    if (!pts.length) {
      wrap.appendChild(priced || (o.price !== null && o.price !== undefined) ? noHistoryLine() : noPriceLine());
      return wrap;
    }
    wrap.appendChild(el("p", null, titleCase(o.finish === "nonfoil" ? "normal" : o.finish) + ": " +
      money(o.price, o.currency) + (o.day ? " on " + day(o.day) : "")));
    var chart = priceChart(pts, o.currency, name + ", " + pts.length + " days");
    wrap.appendChild(chart || el("p", "muted", "The chart shows once there are two days of prices."));
    var det = el("details");
    det.appendChild(el("summary", "fold-btn", "Price history table"));
    det.appendChild(priceTable(pts.slice().reverse(), o.currency, name + ", newest first"));
    wrap.appendChild(det);
    return wrap;
  }
  function noPriceLine(lead) {
    var p = el("p", "muted", lead || "");
    p.appendChild(el("span", "muted unpriced", "Not priced yet"));
    p.appendChild(document.createTextNode(". The price comes with the next daily check."));
    return p;
  }
  function noHistoryLine(lead) {
    return el("p", "muted", (lead || "") + "No price history yet. It starts with the next daily check.");
  }
  function money(v, cur) {
    if (v === null || v === undefined) return "Not priced yet";
    return (cur === "eur" ? "€" : "$") + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function atEnd(control) {
    var row = el("div", "ui-actions end");
    row.appendChild(control);
    return row;
  }
  function failedRead(box, opener, text) {
    var p = el("p", "notice error again", text), again = el("button", "btn small", "Try again");
    again.type = "button";
    again.addEventListener("click", function () { opener.focus(); opener.click(); });
    p.appendChild(again);
    box.appendChild(p);
    box.setAttribute("data-failed", "1");
  }
  function priceButton(card) {
    var btn = el("button", "btn small cv-disc", "Price history");
    btn.type = "button";
    btn.setAttribute("aria-expanded", "false");
    var box = el("div", "rulings prices");
    box.hidden = true;
    box.id = "cardview-prices";
    btn.setAttribute("aria-controls", box.id);
    btn.box = box;
    var name = card.name || "";
    var fin = (card.finish || "").toLowerCase();
    fin = fin === "foil" || fin === "etched" ? fin : "nonfoil";
    var sid = printingId(card);
    var priced = !!card.price && !isNaN(Number(card.price));
    function same(v) {
      return printLabel([v.set || "", v.collector_number || ""].join(" ")).toLowerCase() === printLabel(card.set).toLowerCase() &&
        (v.finish || "nonfoil") === fin;
    }
    function show(watches, owned) {
      box.textContent = "";
      if (owned) box.appendChild(ownedBlock(owned, name, priced));
      if (!watches.length) {
        box.appendChild(el("p", "muted", owned ? "This card is not on your watchlist. Watch it for price alerts." :
          "This card is not on your watchlist. Watch it to record its price once a day."));
        var csrf = document.querySelector("input[name=csrf]");
        if (!csrf) return;
        var w = el("button", "btn small", "Watch this card");
        w.type = "button";
        w.addEventListener("click", function () {
          w.disabled = true;
          window.MtgFetch.answer("/watchlist/api/watch", { body: JSON.stringify({ name: name, finish: fin }), csrf: csrf.value, what: "the card was not watched" })
            .then(function (d) {
              if (d && d.ok) {
                if (window.MtgCardMenu) window.MtgCardMenu.markWatched(d.watch.name || name, true);
                show([d.watch], owned);
                return;
              }
              w.disabled = false;
              var pr = window.MtgFetch.problem(d, "the card was not watched");
              var p = el("p", "notice error", pr.text);
              p.setAttribute("role", "alert");
              pr.actions.forEach(function (a) { a.className = "btn small"; p.appendChild(document.createTextNode(" ")); p.appendChild(a); });
              box.appendChild(p);
            });
        });
        box.appendChild(atEnd(w));
        return;
      }
      watches.forEach(function (v) {
        var where = printLabel([(v.set || "").toUpperCase(), v.collector_number || ""].filter(Boolean).join(" ")) || "any printing";
        var unpriced = v.price === null || v.price === undefined;
        var lead = where + " \u00b7 " + titleCase(v.finish || "nonfoil") + ": ";
        var line = unpriced ? (priced && same(v) ? noHistoryLine(lead) : noPriceLine(lead))
          : el("p", null, lead + money(v.price, v.currency) + (v.day ? " on " + day(v.day) : ""));
        box.appendChild(line);
        var rows = (v.history || []).filter(function (h) { return h.price !== null; }).reverse().slice(0, 30);
        if (!rows.length) {
          if (!unpriced) box.appendChild(noHistoryLine());
          return;
        }
        box.appendChild(priceTable(rows, v.currency, name + ", " + where + ", newest first"));
      });
      var a = el("a", "btn small", location.pathname === "/watchlist" ? "Open its row" : "Open the watchlist");
      var wid = watches.length === 1 ? watches[0].watch_id : "";
      a.href = wid ? "/watchlist?open=" + encodeURIComponent(wid) + "#wr-" + encodeURIComponent(wid) : "/watchlist";
      box.appendChild(atEnd(a));
    }
    btn.addEventListener("click", function () {
      var opening = box.hidden || box.hasAttribute("data-failed");
      box.removeAttribute("data-failed");
      box.hidden = !opening;
      btn.setAttribute("aria-expanded", opening ? "true" : "false");
      if (!opening) return;
      box.textContent = "";
      box.appendChild(el("p", "muted", "Reading the price history…"));
      var url = "/watchlist/api/card?name=" + encodeURIComponent(name) +
        (sid ? "&sid=" + encodeURIComponent(sid) + "&finish=" + encodeURIComponent(fin) : "");
      getJSON(url).then(function (x) {
        if (!x.ok) {
          box.textContent = "";
          failedRead(box, btn, "The price history could not be read: " + why(x) + ".");
          reveal(btn, box);
          return;
        }
        show(x.d.watches || [], x.d.owned || null);
        reveal(btn, box);
      });
    });
    return btn;
  }
  function fromElement(node) {
    var faces = [];
    try { faces = JSON.parse(node.getAttribute("data-faces") || "[]"); } catch (e) { faces = []; }
    return {
      name: node.getAttribute("data-card") || "",
      img: node.getAttribute("data-img") || "",
      sid: node.getAttribute("data-sid") || "",
      scry: node.getAttribute("data-scry") || "",
      back_img: node.getAttribute("data-back") || "",
      flipped: node.hasAttribute("data-flipped"),
      set: node.getAttribute("data-set") || "",
      type: node.getAttribute("data-type") || "",
      mana: node.getAttribute("data-mana") || "",
      text: node.getAttribute("data-text") || "",
      pt: node.getAttribute("data-pt") || "",
      loyalty: node.getAttribute("data-loyalty") || "",
      finish: node.getAttribute("data-finish") || "",
      faces: faces,
      rarity: node.getAttribute("data-rarity") || "",
      price: node.getAttribute("data-price") || "",
      artist: node.getAttribute("data-artist") || "",
      flavor: node.getAttribute("data-flavor") || "",
      salt: node.getAttribute("data-salt") || "",
      rank: node.getAttribute("data-rank") || "",
      legal: node.getAttribute("data-legal") || "",
      gc: node.hasAttribute("data-gc"),
      mv: node.getAttribute("data-mv") || "",
      notes: node.getAttribute("data-notes") || "",
      custom: node.hasAttribute("data-custom"),
      qty: node.getAttribute("data-qty") || "",
      cat: node.getAttribute("data-cat") || "",
      label: node.getAttribute("data-label") || "",
      ctx: node.getAttribute("data-ctx") || "",
      ctxText: node.getAttribute("data-ctx-text") || "",
      model: node.getAttribute("data-model") || "",
      owned: !!node.querySelector(".owned")
    };
  }
  window.MtgCardView = { text: extraFor, open: open, openRead: openRead, close: function () { close(false); }, fromElement: fromElement, mana: mana, symbolize: symbolize };
})();
