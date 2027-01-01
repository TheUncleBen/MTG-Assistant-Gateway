(function () {
  "use strict";
  var LIMIT = 20;
  var MIN = 2;
  var DELAY = 90;
  var NO_LIST = "The suggestions could not be read.";
  var memories = {};
  var cards = {};
  var completes = {};
  var counter = 0;

  function fold(s) {
    s = s.toLowerCase();
    try { s = s.normalize("NFKD").replace(/[\u0300-\u036f]/g, ""); } catch (e) {  }
    return s.replace(/[-'\u2019,]/g, " ").replace(/\s+/g, " ").trim();
  }
  function rank(f, q) {
    var at = f.indexOf(q);
    if (at < 0) return -1;
    if (at === 0) return 0;
    while (at > 0 && /[a-z0-9]/.test(f.charAt(at - 1))) {
      at = f.indexOf(q, at + 1);
      if (at < 0) return 2;
    }
    return 1;
  }
  function narrow(names, q, limit) {
    var starts = [], words = [], inside = [];
    names.forEach(function (n) {
      var where = rank(fold(n), q);
      if (where === 0) starts.push(n); else if (where === 1) words.push(n); else if (where === 2) inside.push(n);
    });
    return starts.concat(words, inside).slice(0, limit || LIMIT);
  }
  function highlight(li, name, q) {
    if (!q) { li.textContent = name; return; }
    var f = name.toLowerCase();
    try { f = f.normalize("NFKD").replace(/[\u0300-\u036f]/g, ""); } catch (e) {  }
    f = f.replace(/[-'\u2019,]/g, " ");
    var at = f.indexOf(q);
    if (at < 0 || f.length !== name.length) { li.textContent = name; return; }
    li.appendChild(document.createTextNode(name.slice(0, at)));
    var m = document.createElement("mark");
    m.textContent = name.slice(at, at + q.length);
    li.appendChild(m);
    li.appendChild(document.createTextNode(name.slice(at + q.length)));
  }

  function attach(input) {
    if (input.getAttribute("data-suggest-ready")) return;
    input.setAttribute("data-suggest-ready", "1");
    var wrap = document.createElement("span");
    wrap.className = "suggest";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    var id = (input.id || "sg" + (++counter)) + "-list";
    var list = document.createElement("ul");
    list.className = "suggest-list";
    list.id = id;
    list.setAttribute("role", "listbox");
    var named = input.getAttribute("data-suggest-head");
    var lab = input.labels && input.labels[0];
    if (named) list.setAttribute("aria-label", named);
    else if (lab) { if (!lab.id) lab.id = id + "-label"; list.setAttribute("aria-labelledby", lab.id); }
    else if (input.getAttribute("aria-label")) list.setAttribute("aria-label", input.getAttribute("aria-label"));
    list.hidden = true;
    wrap.appendChild(list);
    var status = document.createElement("span");
    status.className = "sr-only";
    status.setAttribute("aria-live", "polite");
    wrap.appendChild(status);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", id);
    input.setAttribute("aria-haspopup", "listbox");
    input.autocomplete = "off";
    input.removeAttribute("list");

    var src = input.getAttribute("data-suggest-src") || "/scan/api/search?q=";
    var memory = memories[src] || (memories[src] = {});
    var complete = completes[src] || (completes[src] = {});
    var delay = parseInt(input.getAttribute("data-suggest-delay"), 10) || DELAY;
    var taken = {};
    try {
      (JSON.parse(input.getAttribute("data-suggest-exclude") || "[]") || []).forEach(function (n) { taken[fold(String(n))] = true; });
    } catch (e) {  }
    var items = [], active = -1, timer = null, inflight = null, seq = 0, shownFor = "";
    var rich = input.hasAttribute("data-suggest-rich"), peeking = null;
    var site = input.getAttribute("data-suggest-site");
    if (site) rich = true;
    if (site) input.addEventListener("focus", function () { askMyDecks(); });
    var qtyMode = input.hasAttribute("data-suggest-qty");
    var pendingEnter = false, broke = "";
    function split(raw) {
      var m = qtyMode ? /^(\s*\d{1,2}\s*[xX]?\s+)(.*)$/.exec(raw) : null;
      return m ? { prefix: m[1], rest: m[2] } : { prefix: "", rest: raw };
    }
    function text() { return split(input.value).rest; }
    function emit(type, detail) { input.dispatchEvent(new CustomEvent(type, { bubbles: true, detail: detail })); }
    function announce() {
      var li = items[active >= 0 ? active : 0];
      if (!li) return;
      var name = li.getAttribute("data-name");
      emit("suggest:active", { name: name, card: cards[fold(name)] || null, implicit: active < 0 });
    }
    var fixed = null, edges = null;
    var whole = input.getAttribute("data-suggest") === "list";
    if (whole) list.className += " picklist";
    if (input.getAttribute("data-suggest") === "static" || whole) {
      try { fixed = JSON.parse(input.getAttribute("data-options") || "[]").map(function (o) { return typeof o === "string" ? o : o.l; }); }
      catch (e) { fixed = []; }
    }

    function close() {
      var was = !list.hidden;
      list.hidden = true;
      list.textContent = "";
      items = [];
      active = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      if (was) emit("suggest:close", {});
    }
    function leave() {
      clearTimeout(timer);
      if (inflight) inflight.abort();
      inflight = null;
      seq++;
      pendingEnter = false;
      close();
    }
    function setActive(i) {
      if (active >= 0 && items[active]) items[active].setAttribute("aria-selected", "false");
      active = i;
      if (i < 0 || !items[i]) { input.removeAttribute("aria-activedescendant"); return; }
      items[i].setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", items[i].id);
      if (items[i].scrollIntoView) items[i].scrollIntoView({ block: "nearest" });
      announce();
    }
    function decorate(li, c) {
      if (!c || li.querySelector(".rich")) return;
      var row = document.createElement("span");
      row.className = "rich";
      if (c.image_small) {
        var img = document.createElement("img");
        img.src = c.image_small; img.alt = ""; img.loading = "lazy"; img.className = "thumb";
        row.appendChild(img);
      }
      var text = document.createElement("span");
      text.className = "txt";
      var nm = document.createElement("span");
      nm.className = "nm";
      var label = document.createElement("span");
      label.className = "label";
      var keep = li.querySelector(".wbtn");
      while (li.firstChild && li.firstChild !== keep) label.appendChild(li.firstChild);
      nm.appendChild(label);
      if (c.mana_cost && window.MtgMana) nm.appendChild(window.MtgMana.mana(c.mana_cost));
      text.appendChild(nm);
      if (c.type_line) {
        var ty = document.createElement("span");
        ty.className = "ty"; ty.textContent = c.type_line;
        text.appendChild(ty);
      }
      row.appendChild(text);
      li.insertBefore(row, keep);
    }
    function peek(names) {
      var missing = names.filter(function (n) { return !(fold(n) in cards); });
      names.forEach(function (n, i) { if (cards[fold(n)] && items[i]) decorate(items[i], cards[fold(n)]); });
      if (!missing.length) return;
      if (peeking) peeking.abort();
      var ctrl = typeof AbortController === "function" ? new AbortController() : null;
      peeking = ctrl;
      var shown = shownFor;
      fetch("/scan/api/peek?names=" + encodeURIComponent(missing.join("|")), { credentials: "same-origin", signal: ctrl ? ctrl.signal : undefined })
        .then(function (r) { return r.ok ? r.json() : { cards: [] }; })
        .then(function (d) {
          (d.cards || []).forEach(function (c) { if (c && c.name) cards[fold(c.name)] = c; });
          missing.forEach(function (n) { if (!(fold(n) in cards)) cards[fold(n)] = null; });
          if (shownFor !== shown || list.hidden) return;
          items.forEach(function (li) { if (!li.hasAttribute("data-href")) decorate(li, cards[fold(li.getAttribute("data-name"))]); });
          if (site) commanderRows();
          announce();
        })
        .catch(function () {});
    }
    var SVG = { search: "<circle cx='11' cy='11' r='7'/><path d='M20 20l-4-4'/>",
      decks: "<path d='M4 7h16v13H4z'/><path d='M7 4h13v13'/>" };
    function head(label) {
      var li = document.createElement("li");
      li.className = "head";
      li.setAttribute("role", "presentation");
      li.textContent = label;
      li.addEventListener("mousedown", function (e) { e.preventDefault(); });
      return li;
    }
    function goRow(label, href, ic) {
      var li = document.createElement("li");
      li.id = id + "-" + items.length;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", "false");
      li.setAttribute("data-name", label);
      li.setAttribute("data-href", href);
      li.className = "go";
      var span = document.createElement("span");
      span.innerHTML = "<svg class='i' viewBox='0 0 24 24' aria-hidden='true'>" + (SVG[ic] || "") + "</svg>";
      li.appendChild(span.firstChild);
      li.appendChild(document.createTextNode(label));
      li.addEventListener("mousedown", function (e) { e.preventDefault(); });
      var at = items.length;
      li.addEventListener("click", function () { pick(at); });
      items.push(li);
      return li;
    }
    var myDecks = null, myDecksAsked = false;
    function askMyDecks() {
      if (myDecksAsked || !window.fetch) return;
      myDecksAsked = true;
      fetch("/api/decks/names", { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { myDecks = d && d.ok ? d.decks || [] : []; })
        .catch(function () { myDecks = []; });
    }
    function myDeckRows(raw) {
      var q = fold(raw);
      if (!q || !myDecks) return 0;
      var hits = myDecks.filter(function (d) { return fold(d.name).indexOf(q) >= 0; }).slice(0, 5);
      if (!hits.length) return 0;
      list.appendChild(head("Your decks"));
      hits.forEach(function (d) { list.appendChild(goRow(d.name, "/decks/" + encodeURIComponent(d.id), "decks")); });
      return hits.length;
    }
    function siteRows(names) {
      var raw = text().trim();
      if (names.length) list.insertBefore(head("Cards"), list.firstChild);
      myDeckRows(raw);
      list.appendChild(head("Decks"));
      list.appendChild(goRow("Search decks named “" + raw + "”", "/search?name=" + encodeURIComponent(raw), "search"));
      commanderRows();
      status.textContent = items.length + " suggestion" + (items.length === 1 ? "" : "s");
    }
    function commanderRows() {
      var shown = 0;
      items.slice().forEach(function (li) {
        if (li.hasAttribute("data-href") || shown >= 2) return;
        var c = cards[fold(li.getAttribute("data-name"))];
        if (!c || !/Legendary/.test(c.type_line || "") || !/Creature/.test(c.type_line || "")) return;
        var href = "/search?commander=" + encodeURIComponent(c.name);
        shown++;
        if (items.some(function (o) { return o.getAttribute("data-href") === href; })) return;
        list.appendChild(goRow("Decks with commander " + c.name, href, "decks"));
      });
    }
    function exactRow() {
      var q = fold(text());
      for (var i = 0; i < items.length; i++) {
        if (!items[i].getAttribute("data-href") && fold(items[i].getAttribute("data-name") || "") === q) return i;
      }
      return -1;
    }
    function pick(i) {
      var name = items[i] ? items[i].getAttribute("data-name") : "";
      if (!name) return;
      var href = items[i].getAttribute("data-href");
      if (href) { close(); location.href = href; return; }
      if (site) { input.value = name; close(); location.href = site + encodeURIComponent(name); return; }
      input.value = split(input.value).prefix + name;
      leave();
      input.dispatchEvent(new CustomEvent("suggest:pick", { bubbles: true, detail: { name: name, card: cards[fold(name)] || null } }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      if (input.hasAttribute("data-suggest-submit") && input.form) submit(input.form);
    }
    function submit(form) {
      if (form.requestSubmit) { form.requestSubmit(); return; }
      var ev = new Event("submit", { bubbles: true, cancelable: true });
      if (form.dispatchEvent(ev)) form.submit();
    }
    function show(names, q) {
      if (document.activeElement !== input) return;
      names = names.filter(function (n) { return !taken[fold(n)]; });
      list.textContent = "";
      items = [];
      active = -1;
      if (!names.length && fixed && !whole) { shownFor = q; close(); status.textContent = "No match"; return; }
      if (!names.length) {
        var none = document.createElement("li");
        none.className = "none";
        var noneText = input.getAttribute("data-suggest-none")
          || (fixed ? "No match" : "No card with that name");
        none.textContent = noneText;
        list.appendChild(none);
        status.textContent = noneText;
      } else {
        names.forEach(function (n, i) {
          var li = document.createElement("li");
          li.id = id + "-" + i;
          li.setAttribute("role", "option");
          li.setAttribute("aria-selected", "false");
          li.setAttribute("data-name", n);
          highlight(li, n, q);
          li.addEventListener("mousedown", function (e) { e.preventDefault(); });
          li.addEventListener("click", function () { pick(i); });
          list.appendChild(li);
          items.push(li);
        });
        status.textContent = names.length + " suggestion" + (names.length === 1 ? "" : "s");
      }
      if (site) siteRows(names);
      if (names.length) emit("suggest:rows", {});
      var heading = whole && names.length && input.getAttribute("data-suggest-head");
      if (heading) list.insertBefore(head(heading), list.firstChild);
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      shownFor = q;
      if (window.MtgLayers) {
        edges = edges || window.MtgLayers.edges(list);
        edges();
      }
      if (whole) reveal();
      if (rich && names.length) peek(names);
      announce();
      if (pendingEnter) {
        pendingEnter = false;
        if (site) { if (exactRow() >= 0) pick(exactRow()); else if (input.form) { close(); submit(input.form); } }
        else if (names.length) pick(0);
        else if (input.hasAttribute("data-suggest-submit") && input.form) { close(); submit(input.form); }
      }
    }
    if (!whole && !site && window.ResizeObserver) new ResizeObserver(bringUp).observe(list);
    var tall = 0;
    function bringUp() {
      var was = tall;
      tall = list.offsetHeight;
      if (tall <= was || list.style.maxHeight) return;
      var vv = window.visualViewport, seen = vv ? vv.offsetTop + vv.height : window.innerHeight, top = 8;
      var bar = document.querySelector(".tabbar"), b = bar && bar.getBoundingClientRect();
      if (b && b.height && getComputedStyle(bar).position === "fixed") seen = Math.min(seen, b.top);
      [].forEach.call(document.querySelectorAll(".topbar, .tabs"), function (pin) {
        if (pin.contains(wrap) || !/fixed|sticky/.test(getComputedStyle(pin).position)) return;
        top += pin.getBoundingClientRect().height;
      });
      var by = Math.min(list.getBoundingClientRect().bottom + 8 - seen, wrap.getBoundingClientRect().top - top);
      if (by <= 1) return;
      var box = wrap.parentElement;
      while (box && box !== document.body && !(/auto|scroll/.test(getComputedStyle(box).overflowY) && box.scrollHeight > box.clientHeight)) box = box.parentElement;
      var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion:reduce)").matches;
      (box && box !== document.body ? box : window).scrollBy({ top: by, behavior: calm ? "auto" : "smooth" });
    }
    function reveal() {
      var vv = window.visualViewport, seen = vv ? vv.height : window.innerHeight;
      if (list.getBoundingClientRect().bottom <= seen) return;
      var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion:reduce)").matches;
      wrap.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
    }
    if (whole && window.visualViewport) {
      window.visualViewport.addEventListener("resize", function () { if (!list.hidden) reveal(); });
    }
    var asking = false;
    function lookup() {
      var raw = text(), q = fold(raw);
      asking = false;
      clearTimeout(timer);
      if (whole) { show(q ? narrow(fixed, q, fixed.length) : fixed.slice(), q); return; }
      if (q.length < MIN) { leave(); return; }
      if (fixed) { show(narrow(fixed, q), q); return; }
      if (memory[q]) { show(memory[q], q); return; }
      for (var n = q.length - 1; n >= MIN; n--) {
        var shorter = q.slice(0, n);
        if (complete[shorter]) {
          memory[q] = narrow(memory[shorter], q);
          complete[q] = true;
          show(memory[q], q);
          return;
        }
      }
      if (inflight) inflight.abort();
      var ctrl = typeof AbortController === "function" ? new AbortController() : null;
      inflight = ctrl;
      asking = true;
      var mine = ++seq;
      fetch(src + encodeURIComponent(raw.trim()), { credentials: "same-origin", signal: ctrl ? ctrl.signal : undefined })
        .then(function (r) {
          if (!r.ok) { if (mine === seq) noList(); return null; }
          return r.json();
        })
        .then(function (d) {
          if (!d || mine !== seq) return;
          asking = false;
          var names = (d.names || []).slice(0, LIMIT);
          memory[q] = names;
          if (names.length < LIMIT && d.complete !== false) complete[q] = true;
          if (fold(text()) === q) show(names, q);
        })
        .catch(function () { if (mine === seq) noList(true); });
    }
    function enterLater() {
      pendingEnter = true;
      if (!asking) lookup();
    }
    function noList(kept) {
      asking = false;
      var waiting = pendingEnter;
      pendingEnter = false;
      if (!kept || waiting) close();
      status.textContent = NO_LIST;
      if (waiting && site && input.form) { submit(input.form); return; }
      broke = waiting ? fold(text()) : "";
      if (waiting && window.MtgMenu) window.MtgMenu.toast(NO_LIST + " Press Enter to try again.", { error: true });
    }
    input.addEventListener("input", function () {
      clearTimeout(timer);
      pendingEnter = false;
      var q = fold(text());
      if (fixed || memory[q]) { lookup(); return; }
      asking = true;
      timer = setTimeout(lookup, delay);
    });
    input.addEventListener("focus", function () { if ((whole || fold(text()).length >= MIN) && !items.length) lookup(); });
    if (whole) input.addEventListener("click", function () { if (list.hidden) lookup(); });
    input.addEventListener("blur", function () { setTimeout(function () { if (document.activeElement !== input) close(); }, 0); });
    input.addEventListener("keydown", function (e) {
      if (list.hidden) {
        if (e.key === "ArrowDown" && (whole || fold(text()).length >= MIN)) { e.preventDefault(); lookup(); }
        else if (e.key === "Enter" && broke && broke === fold(text())) {
          e.preventDefault();
          broke = "";
          if (window.MtgMenu) window.MtgMenu.dismissToast();
          pendingEnter = true;
          lookup();
        } else if (e.key === "Enter") leave();
        return;
      }
      if (e.key === "ArrowDown") { e.preventDefault(); if (items.length) setActive((active + 1) % items.length); }
      else if (e.key === "ArrowUp") { e.preventDefault(); if (items.length) setActive((active - 1 + items.length) % items.length); }
      else if (e.key === "Enter") { if (active >= 0) { e.preventDefault(); pick(active); } else if (items.length && input.hasAttribute("data-suggest-submit")) {
        e.preventDefault();
        if (shownFor === fold(text())) pick(0); else enterLater();
      } else if (site && items.length) {
        if (shownFor !== fold(text())) { e.preventDefault(); enterLater(); }
        else if (exactRow() >= 0) { e.preventDefault(); pick(exactRow()); }
        else leave();
      } else leave(); }
      else if (e.key === "Escape") { e.preventDefault(); leave(); }
      else if (e.key === "Tab") { close(); }
    });
  }

  function scan(root) {
    var inputs = (root || document).querySelectorAll("input[data-suggest]");
    for (var i = 0; i < inputs.length; i++) attach(inputs[i]);
  }
  scan(document);
  var NEED_NAME = "Type a card name.";
  function needName(input, need) {
    input.setCustomValidity(need ? NEED_NAME : "");
    if (need) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
  }
  window.MtgSuggest = { attach: attach, scan: scan, narrow: narrow, fold: fold, needName: needName };
})();
