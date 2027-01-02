(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var boxes = Array.prototype.slice.call(document.querySelectorAll("[data-decks-src]"));
  if (typeof fetch !== "function") return;

  function failed(box) {
    box.removeAttribute("aria-busy");
    box.textContent = "";
    var p = document.createElement("p");
    p.className = "notice error";
    p.textContent = "Your decks could not be loaded. ";
    var a = document.createElement("a");
    a.href = window.location.pathname + window.location.search;
    a.textContent = "Reload";
    p.appendChild(a);
    box.appendChild(p);
  }

  function fillToolbar(data) {
    var total = $("#decks-total");
    if (!total) return;
    if (typeof data.count_text === "string") total.textContent = data.count_text;
    else if (typeof data.total === "number") total.textContent = data.total + (data.total === 1 ? " deck" : " decks");
    total.hidden = data.total === null;
  }

  var seq = 0, inflight = null;
  function load(box, src) {
    var mine = ++seq;
    if (inflight) { try { inflight.abort(); } catch (e) {  } }
    var ctl = typeof AbortController === "function" ? new AbortController() : null;
    inflight = ctl;
    var opts = { credentials: "same-origin", headers: { Accept: "application/json" } };
    if (ctl) opts.signal = ctl.signal;
    return fetch(src, opts)
      .then(function (r) {
        if (r.ok) return r.json();
        var err = new Error(String(r.status));
        err.wait = (r.status === 429 || r.status === 503) ? parseInt(r.headers.get("Retry-After") || "", 10) : NaN;
        return Promise.reject(err);
      })
      .then(function (data) {
        if (!data || typeof data.html !== "string") throw new Error("bad answer");
        if (mine !== seq) return null;
        box.removeAttribute("aria-busy");
        box.innerHTML = data.html;
        var head = document.querySelector("main .dkhead");
        if (head) {
          var back = box.querySelector(":scope > .ui-back-line, :scope > nav.crumbs");
          var old = head.previousElementSibling;
          if (old && old.matches(".ui-back-line, nav.crumbs")) old.remove();
          if (back) head.parentNode.insertBefore(back, head);
        }
        fillToolbar(data);
        box.dispatchEvent(new CustomEvent("decks:loaded", { bubbles: true, detail: data }));
        return data;
      }, function (err) {
        if (mine !== seq) return null;
        throw err;
      });
  }

  var STILL_MS = 3000, BUSY_WAIT_MAX = 30;
  function still(box) {
    if (!box.hasAttribute("aria-busy")) return;
    var say = box.querySelector("[role=status]");
    if (!say) {
      say = document.createElement("p");
      say.setAttribute("role", "status");
      box.appendChild(say);
    }
    say.className = "muted";
    say.textContent = "Still reading your decks from Archidekt.";
  }
  boxes.forEach(function (box) {
    var src = box.getAttribute("data-decks-src");
    var timer = setTimeout(function () { still(box); }, STILL_MS);
    function done() { clearTimeout(timer); }
    load(box, src).then(done, function (err) {
      var wait = err && err.wait;
      if (wait > 0 && wait <= BUSY_WAIT_MAX && box.hasAttribute("aria-busy")) {
        still(box);
        return new Promise(function (go) { setTimeout(go, wait * 1000); })
          .then(function () { return load(box, src); });
      }
      throw err;
    }).then(done, function () { done(); failed(box); });
  });

  var form = $("#listform[data-live]"), list = $("#decks-list");
  if (!form || !list) return;
  var timer = null;

  var pkgs = null, pkgFailed = false, pkgAsked = false, pkgRetried = false, PKG_PAGES = 4, PKG_WAIT_MAX = 120;
  var NOT_TOLD = "Packages couldn't be told apart from decks just now; every deck is shown.";
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function pkgIcon() {
    if (window.MtgMenu && window.MtgMenu.icon) return window.MtgMenu.icon("package");
    return el("span", null, "P");
  }
  function showMode() {
    var s = form.querySelector("input[name=show]");
    return s && s.value === "packages" ? "packages" : "decks";
  }
  function pkgNote() {
    var n = document.getElementById("pk-note");
    if (!n) {
      n = el("p", "muted small", NOT_TOLD);
      n.id = "pk-note";
      n.hidden = true;
      n.setAttribute("role", "status");
      list.parentNode.insertBefore(n, list);
    }
    return n;
  }
  function readPackages() {
    if (pkgAsked) return;
    pkgAsked = true;
    var found = {}, page = 1;
    function one() {
      return fetch("/decks/api/packages?whose=mine&page=" + page, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) {
          var wait = parseInt(r.headers.get("Retry-After") || "", 10);
          if ((r.status === 429 || r.status === 503) && !pkgRetried && wait > 0 && wait <= PKG_WAIT_MAX) {
            pkgRetried = true;
            return new Promise(function (go) { setTimeout(go, wait * 1000); }).then(one);
          }
          return r.json().then(answered);
        });
    }
    function answered(d) {
      if (!d || !d.ok) throw new Error("packages");
      (d.packages || []).forEach(function (p) { found[String(p.id)] = p; });
      if (d.more && page < PKG_PAGES) { page += 1; return one(); }
      return null;
    }
    one().then(function () { pkgs = found; window.MtgPackages = found; mark(); },
      function () { pkgFailed = true; mark(); });
  }
  function pkgLabel(pk) {
    var lb = el("span", "ui-lbl grey");
    lb.appendChild(pkgIcon());
    lb.appendChild(document.createTextNode("Package"));
    return lb;
  }
  function pkgLine(fmt, pk) {
    fmt.textContent = "";
    fmt.appendChild(pkgLabel(pk));
    if (pk.budget) fmt.appendChild(document.createTextNode(" · " + pk.budget));
    var bits = [pk.budget, pk.formats].filter(Boolean);
    fmt.title = "Package" + (bits.length ? " · " + bits.join(" · ") : "");
  }
  function decorate(li, pk) {
    li.classList.add("pkg");
    li.setAttribute("data-package", "1");
    var ini = li.querySelector(".thumb .ini");
    if (ini) { ini.textContent = ""; ini.appendChild(pkgIcon()); }
    var fmt = li.querySelector(".info .fmt");
    if (fmt) pkgLine(fmt, pk);
  }
  function extraTile(pk) {
    var li = el("li", "deck pkg pkg-extra");
    li.setAttribute("data-deck-id", String(pk.id));
    li.setAttribute("data-deck-name", pk.name);
    li.setAttribute("data-own", "1");
    li.setAttribute("data-package", "1");
    var a = el("a");
    a.href = "/decks/" + encodeURIComponent(String(pk.id));
    var thumb = el("span", "thumb noart"), ini = el("span", "ini");
    ini.appendChild(pkgIcon());
    thumb.appendChild(ini);
    a.appendChild(thumb);
    var info = el("span", "info plain"), text = el("span", "text");
    var name = el("span", "name", pk.name); name.title = pk.name;
    var fmt = el("span", "fmt");
    pkgLine(fmt, pk);
    text.appendChild(name); text.appendChild(fmt);
    info.appendChild(text);
    a.appendChild(info);
    li.appendChild(a);
    if (window.MtgMenu && window.MtgMenu.kebab) li.appendChild(window.MtgMenu.kebab("Menu for " + pk.name));
    return li;
  }
  function decksArea() { return list.querySelector(".fv-area[aria-labelledby='fv-decks']"); }
  function extrasList() {
    var ul = list.querySelector("ul.decklist");
    if (ul) return ul;
    var area = decksArea();
    if (!area) return null;
    var empty = area.querySelector(".empty");
    if (empty) empty.hidden = true;
    var view = (form.querySelector("input[name=view]:checked") || { value: "grid" }).value;
    ul = el("ul", "plain decklist " + (view === "list" ? "list" : "grid"));
    area.appendChild(ul);
    return ul;
  }
  function asked() {
    var p = params();
    var pick = form.querySelector("select[name=format]"), at = pick && p.get("format") ? pick.options[pick.selectedIndex] : null;
    return {
      name: (p.get("q") || "").trim().toLowerCase(), color: p.has("c"),
      format: p.get("format") ? (at ? at.text : p.get("format")).trim().toLowerCase() : ""
    };
  }
  function matches(pk, filter) {
    return !filter.color && String(pk.name || "").toLowerCase().indexOf(filter.name) >= 0
      && (!filter.format || !pk.formats || String(pk.formats || "").toLowerCase().split(", ").indexOf(filter.format) >= 0);
  }
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }
  function mark() {
    var mode = showMode(), note = pkgNote();
    note.hidden = !pkgFailed;
    if (pkgFailed) mode = "";
    var shownPk = 0, shownDk = 0;
    Array.prototype.slice.call(list.querySelectorAll("li.deck[data-deck-id]")).forEach(function (li) {
      var id = li.getAttribute("data-deck-id"), pk = pkgs && pkgs[id];
      if (pk && !li.hasAttribute("data-package")) decorate(li, pk);
      var isPk = li.hasAttribute("data-package");
      var off = mode === "decks" ? isPk : mode === "packages" ? !isPk : false;
      li.classList.toggle("sh-off", off);
      var tick = off && li.querySelector("input[name=deck_id]");
      if (tick) { tick.checked = false; li.classList.remove("sel"); }
      if (!off) { if (isPk) shownPk += 1; else shownDk += 1; }
    });
    var top = !form.querySelector("input[name=folder]");
    var filter = asked();
    if (pkgs && top && mode !== "decks") {
      Object.keys(pkgs).forEach(function (id) {
        if (!matches(pkgs[id], filter)) return;
        if (list.querySelector("li.deck[data-deck-id='" + id + "']")) return;
        var ul = extrasList();
        if (!ul) return;
        ul.appendChild(extraTile(pkgs[id]));
        shownPk += 1;
      });
    }
    var total = $("#decks-total"), head = list.querySelector("#fv-decks");
    var named = function (word, n) {
      if (!head) return;
      head.textContent = n ? word + " " : word;
      if (n) head.appendChild(el("span", "ui-sub", String(n)));
    };
    var empty = $("#pk-empty"), none = list.querySelector("#fv-decks ~ p.empty");
    if (mode === "packages" && !shownPk && !empty) {
      empty = el("p", "empty");
      empty.id = "pk-empty";
      empty.setAttribute("role", "status");
      if (head) head.parentNode.insertBefore(empty, head.nextSibling);
      else list.parentNode.insertBefore(empty, list);
    }
    if (empty) {
      empty.hidden = mode !== "packages" || shownPk > 0;
      empty.textContent = filter.color || filter.format ? "No packages match these filters."
        : filter.name ? "No packages matching “" + params().get("q").trim() + "”."
          : "No packages here yet. New package makes one.";
    }
    if (none) none.hidden = mode === "packages";
    if (mode === "packages") {
      if (total) total.textContent = plural(shownPk, "package");
      named("Packages", shownPk);
    } else if (mode === "decks") {
      var inFolders = 0;
      Array.prototype.forEach.call(list.querySelectorAll("li.folder[data-decks]"), function (f) {
        inFolders += parseInt(f.getAttribute("data-decks"), 10) || 0;
      });
      if (total) total.textContent = plural(shownDk + inFolders, "deck") + (inFolders ? " · " + inFolders + " in folders" : "");
      named("Decks", shownDk);
    }
    list.dispatchEvent(new CustomEvent("decks:marked", { bubbles: true }));
  }
  function setAddress() {
    var q = params().toString(), url = "/decks" + (q ? "?" + q : "");
    var P = window.MtgSearchPanel;
    if (P && P.address) P.address(url); else history.replaceState(history.state, "", url);
  }
  list.addEventListener("decks:loaded", function () { if (pkgs || pkgFailed) mark(); else readPackages(); });
  if (!list.hasAttribute("data-decks-src")) setTimeout(readPackages, 0);
  function params() {
    var fd = new FormData(form), out = new URLSearchParams();
    fd.forEach(function (v, k) { if (String(v) !== "") out.append(k, String(v)); });
    return out;
  }
  var shownQ = params().toString();
  function refresh(keep) {
    var p = params();
    var api = new URLSearchParams(p);
    api.set("shape", "list");
    list.setAttribute("aria-busy", "true");
    load(list, "/api/decks/mine?" + api.toString())
      .then(function (data) {
        if (!data) return;
        shownQ = p.toString();
        if (!keep) setAddress();
      })
      .catch(function () { failed(list); });
  }
  function soon() {
    clearTimeout(timer);
    list.setAttribute("aria-busy", "true");
    timer = setTimeout(refresh, 250);
  }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    clearTimeout(timer);
    if (params().toString() !== shownQ) refresh();
    else list.removeAttribute("aria-busy");
    if (window.MtgSearchPanel) window.MtgSearchPanel.closeSheet();
  });

  var seg = $(".dkhead .hubseg");
  function isPackages(href) { return /[?&]show=packages(?:&|$)/.test(href || ""); }
  function applyShow(packages, href) {
    var s = form.querySelector("input[name=show]");
    if (packages && !s) {
      s = document.createElement("input");
      s.type = "hidden";
      s.name = "show";
      form.appendChild(s);
    }
    if (s) { if (packages) s.value = "packages"; else s.parentNode.removeChild(s); }
    Array.prototype.forEach.call(seg.querySelectorAll("a"), function (a) {
      if (isPackages(a.getAttribute("href")) === packages) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    var word = packages ? "Packages" : "My decks";
    document.title = document.title.replace(/^(My [Dd]ecks|Packages)/, word);
    var newDeck = $(".dkhead .acts a[href='/decks/new']"), newPkg = $(".dkhead .acts a[href='/decks/new-package']");
    if (newDeck) newDeck.classList.toggle("btn-primary", !packages);
    if (newPkg) newPkg.classList.toggle("btn-primary", packages);
    var q = $("#q", form), lab = form.querySelector("label[for=q]"), show = form.querySelector(".sp-show");
    if (q) q.placeholder = packages ? "Package name" : "Deck name";
    if (lab) lab.textContent = packages ? "Filter package name" : "Filter deck name";
    if (show) show.lastChild.nodeValue = packages ? "Show packages" : "Show decks";
    if (href !== null) {
      history.pushState({ show: packages ? "packages" : "" }, "", href);
      if (window.MtgSearchPanel && window.MtgSearchPanel.showing) window.MtgSearchPanel.showing();
    }
    if (pkgs || pkgFailed) mark(); else readPackages();
  }
  if (seg) {
    seg.addEventListener("click", function (ev) {
      var a = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
      if (!a || !seg.contains(a) || ev.defaultPrevented || ev.button !== 0) return;
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      ev.preventDefault();
      if (a.hasAttribute("aria-current")) return;
      applyShow(isPackages(a.getAttribute("href")), a.getAttribute("href"));
    });
  }
  function fromAddress() {
    if (seg) applyShow(isPackages(window.location.search), null);
    var P = window.MtgSearchPanel;
    if (P && P.setForm) P.setForm(new URLSearchParams(window.location.search));
    clearTimeout(timer);
    refresh(true);
  }
  if (window.MtgSearchPanel && window.MtgSearchPanel.onAddress) window.MtgSearchPanel.onAddress(fromAddress);
  else if (seg) window.addEventListener("popstate", function () { applyShow(isPackages(window.location.search), null); });
  form.addEventListener("input", function (e) {
    var t = e.target;
    if (t && t.type === "search") soon();
  });
  form.addEventListener("change", function (e) {
    var t = e.target;
    if (!t || t.closest(".sortcw")) return;
    if (t.type === "search") return;
    if (t.type === "checkbox" || t.type === "radio" || t.tagName === "SELECT") { clearTimeout(timer); refresh(); }
  });
})();

(function () {
  "use strict";
  var main = document.querySelector("main") || document.body, root = document.documentElement, seen = null, queued = false;
  if (!document.querySelector("[data-decks-src], ul.folderlist")) return;
  function px(s, k) { return parseFloat(s[k]) || 0; }
  function wordOf(name) {
    var most = 0, walk = document.createTreeWalker(name, NodeFilter.SHOW_TEXT), g = document.createRange(), t, m;
    while ((t = walk.nextNode())) {
      for (var re = /\S+/g; (m = re.exec(t.nodeValue));) {
        g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
        most = Math.max(most, Array.prototype.reduce.call(g.getClientRects(), function (n, q) { return n + q.width; }, 0));
      }
    }
    return most;
  }
  function lay() {
    queued = false;
    var list = main.querySelector("ul.folderlist");
    if (watch && seen !== list) {
      if (seen) watch.unobserve(seen);
      if (list) watch.observe(list);
      seen = list;
    }
    if (!list || !list.clientWidth) return;
    var rows = Array.prototype.slice.call(list.querySelectorAll(":scope > .folder > a"));
    if (!rows.length) return;
    var word = Math.ceil(Math.max.apply(null, rows.map(function (a) { return wordOf(a.querySelector(".name")); }))) + 1;
    var a = getComputedStyle(rows[0]), pad = 2 * px(a, "paddingLeft") + px(a, "borderLeftWidth") + px(a, "borderRightWidth");
    var dots = rows[0].parentElement.querySelector(":scope > .kebab");
    var under = word + pad, beside = under + rows[0].querySelector(".ic").offsetWidth + px(a, "columnGap") + (dots ? dots.offsetWidth : 0);
    var least = Math.max(15 * px(getComputedStyle(root), "fontSize"), beside);
    var small = list.classList.contains("grid") && root.getAttribute("data-card-size") === "s";
    var on = small || list.clientWidth < least - 0.5;
    list.style.setProperty("--name-room", (small ? under : beside) + "px");
    list.classList.add("measured");
    rows.forEach(function (row) { row.classList.toggle("wide-word", on); });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(lay); } }
  var watch = window.ResizeObserver ? new ResizeObserver(later) : null;
  lay();
  if (window.MutationObserver) {
    new MutationObserver(lay).observe(main, { childList: true, characterData: true, subtree: true });
    new MutationObserver(lay).observe(root, { attributes: true, attributeFilter: ["data-card-size"] });
  }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  window.addEventListener("resize", later);
})();
