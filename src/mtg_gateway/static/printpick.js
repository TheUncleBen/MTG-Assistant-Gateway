(function () {
  "use strict";
  var FINISH_NAMES = { nonfoil: "Normal", foil: "Foil", etched: "Etched" };
  var FINISHES = [["", "Any finish"], ["nonfoil", "Normal"], ["foil", "Foil"], ["etched", "Etched"]];
  var FRAMES = [["", "Any frame"], ["1993", "1993 frame"], ["1997", "1997 frame"], ["2003", "2003 frame"], ["2015", "2015 frame"], ["future", "Future frame"]];
  var BORDERS = [["", "Any border"], ["black", "Black border"], ["white", "White border"], ["borderless", "Borderless"], ["silver", "Silver border"], ["gold", "Gold border"]];
  var SORTS = [["newest", "Newest first"], ["oldest", "Oldest first"], ["cheapest", "Cheapest (USD)"]];
  var PRICE_KEY = { nonfoil: "usd", foil: "usd_foil", etched: "usd_etched" };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }
  function getJSON(url) {
    return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok || !d || d.ok === false) {
            var err = new Error((d && d.message) || (r.status === 401 ? "you are signed out" : "the gateway did not answer"));
            err.status = r.status;
            err.kind = (d && d.error) || "";
            err.wait = parseInt(r.headers.get("Retry-After") || "", 10) || 0;
            throw err;
          }
          return d;
        });
      });
  }
  function busy(err) { return !!err && (err.status === 429 || err.kind === "busy" || err.kind === "rate_limited"); }
  function getPatient(url, tries) {
    tries = tries || 0;
    return getJSON(url).catch(function (err) {
      if (!busy(err) || tries >= 3) throw err;
      var ms = Math.min(5000, err.wait ? err.wait * 1000 : 800 * (tries + 1));
      return new Promise(function (ok) { setTimeout(ok, ms); }).then(function () { return getPatient(url, tries + 1); });
    });
  }

  function scryFinish(f) {
    f = String(f || "").toLowerCase();
    return f === "foil" || f === "etched" ? f : "nonfoil";
  }
  function deckFinish(f) { return f === "nonfoil" ? "normal" : f; }
  function finishOn(p, current) {
    var have = (p && p.finishes) || [];
    var want = scryFinish(current);
    if (!have.length || have.indexOf(want) >= 0) return { finish: want, changed: false };
    return { finish: have.indexOf("nonfoil") >= 0 ? "nonfoil" : have[0], changed: true };
  }
  function priceOf(p, finish) {
    var v = p && p.prices && p.prices[PRICE_KEY[finish]];
    var n = v === undefined || v === null || v === "" ? NaN : Number(v);
    return isNaN(n) ? null : n;
  }
  function money(n) { return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function day(iso) { return window.MtgText && window.MtgText.day ? window.MtgText.day(iso) : String(iso || ""); }
  function asOfLine(d) {
    if (!d || !d.from_local_copy) return "";
    var iso = d.as_of ? String(d.as_of) : "", t = iso ? Date.parse(iso) : NaN;
    if (isNaN(t)) return d.as_of_note ? String(d.as_of_note) : "";
    return "As of " + day(new Date(t).toISOString().slice(0, 10)) + " · Scryfall can't be reached right now";
  }
  function samePrint(p, ref) {
    return !!(ref && p && String(p.set || "").toLowerCase() === String(ref.set || "").toLowerCase() &&
      String(p.collector_number) === String(ref.number));
  }
  function code(p) { return String(p.set || "").toUpperCase() + " #" + (p.collector_number || ""); }
  function year(p) { return String(p.released_at || "").slice(0, 4); }
  function preview(p) { return !!p.unreleased; }
  function digital(p) { return p.paper === false && !p.unreleased; }
  function english(p) { return !p.lang || p.lang === "en"; }
  function flagText(p) { return preview(p) ? "Preview" : digital(p) ? "Digital only" : ""; }

  var oracleIds = Object.create(null);
  var pages = Object.create(null);
  function oracleFor(name, ref) {
    if (ref && ref.set && ref.number) {
      var pk = "print:" + String(ref.set).toLowerCase() + "#" + ref.number;
      if (!oracleIds[pk]) {
        oracleIds[pk] = getPatient("/scan/api/printing?set=" + encodeURIComponent(ref.set) + "&number=" + encodeURIComponent(ref.number))
          .then(function (d) {
            if (!d.card || !d.card.oracle_id) throw new Error("Scryfall does not know " + name);
            return d.card.oracle_id;
          });
        oracleIds[pk].catch(function () { delete oracleIds[pk]; });
      }
      return oracleIds[pk].catch(function (err) {
        if (err && (err.kind === "not_found" || err.kind === "invalid")) return oracleFor(name, null);
        throw err;
      });
    }
    var key = name.toLowerCase();
    if (!oracleIds[key]) {
      oracleIds[key] = getPatient("/scan/api/peek?names=" + encodeURIComponent(name)).then(function (d) {
        var face = key.split(" // ")[0];
        var hit = (d.cards || []).filter(function (c) {
          var n = String(c.name || "").toLowerCase();
          return n === key || n.split(" // ")[0] === face;
        })[0];
        if (!hit || !hit.oracle_id) {
          var err = new Error("Scryfall does not know a card named \u201c" + name + "\u201d");
          err.kind = "not_found";
          throw err;
        }
        return hit.oracle_id;
      });
      oracleIds[key].catch(function () { delete oracleIds[key]; });
    }
    return oracleIds[key];
  }
  function pageFor(oid, params, page) {
    var q = "oracle_id=" + encodeURIComponent(oid) + (page > 1 ? "&page=" + page : "");
    ["finish", "frame", "border", "order"].forEach(function (k) {
      if (params && params[k] && !(k === "order" && params[k] === "newest")) q += "&" + k + "=" + encodeURIComponent(params[k]);
    });
    if (!pages[q]) {
      pages[q] = getPatient("/scan/api/prints?" + q);
      pages[q].catch(function () { delete pages[q]; });
    }
    return pages[q];
  }
  function oneFor(oid, ref) {
    var q = "oracle_id=" + encodeURIComponent(oid) + "&set=" + encodeURIComponent(ref.set) + "&number=" + encodeURIComponent(ref.number);
    if (!pages[q]) {
      pages[q] = getPatient("/scan/api/prints?" + q);
      pages[q].catch(function () { delete pages[q]; });
    }
    return pages[q];
  }
  function defaults(list) { return list.filter(function (p) { return english(p) && !preview(p) && !digital(p); }); }

  function shownName(name) { return window.MtgCardMenu && window.MtgCardMenu.shownName ? window.MtgCardMenu.shownName(name) : name; }
  function chips(p, cls, noFinish) {
    var box = el("span", cls || "ppchips");
    if (!noFinish) (p.finishes || []).forEach(function (f) { box.appendChild(el("span", "pill ppchip", FINISH_NAMES[f] || f)); });
    var flag = flagText(p);
    if (flag) box.appendChild(el("span", "pill ppchip ppflag", flag));
    return box;
  }
  function codeLine(p, compact) {
    if (!year(p) || compact) return el("span", "ppcode", code(p));
    var parts = code(p).split(" "), line = el("span", "ppcode", parts[0] + " ");
    line.appendChild(el("span", "as-one", parts.slice(1).join("\u00a0") + "\u00a0·\u00a0" + year(p)));
    return line;
  }
  function priceLine(price) {
    if (price !== null) return el("span", "ppprice", money(price));
    var none = el("span", "ppprice none unpriced"), dash = el("span", "unpriced-big", "—");
    dash.setAttribute("aria-hidden", "true");
    none.appendChild(dash);
    none.appendChild(el("span", "unpriced-cap", "Not priced yet"));
    return none;
  }
  function tile(p, o) {
    o = o || {};
    var b = el("button", "pptile" + (o.compact ? " compact" : ""));
    b.type = "button";
    var img = p.image_normal || p.image_small;
    var pic = el("span", "ppimg");
    if (img) {
      var i = el("img");
      i.src = o.compact ? (p.image_small || img) : img;
      i.alt = "";
      i.loading = "lazy";
      i.decoding = "async";
      pic.appendChild(i);
    } else pic.appendChild(el("span", "ph", shownName(p.name || "")));
    b.appendChild(pic);
    var cap = el("span", "ppcap");
    if (!o.compact) cap.appendChild(el("span", "ppsetname", p.set_name || String(p.set || "").toUpperCase()));
    cap.appendChild(codeLine(p, o.compact));
    if (!o.compact) {
      cap.appendChild(chips(p));
      cap.appendChild(priceLine(priceOf(p, o.finish || "nonfoil")));
    }
    b.appendChild(cap);
    var words = [p.set_name || "", code(p), year(p)];
    if (!o.compact) {
      words.push((p.finishes || []).map(function (f) { return FINISH_NAMES[f] || f; }).join(", "));
      var pr = priceOf(p, o.finish || "nonfoil");
      if (pr !== null) words.push(money(pr));
      if (flagText(p)) words.push(flagText(p));
    }
    if (o.mark) {
      b.appendChild(el("span", "ppmark", o.mark));
      words.push(o.mark);
    }
    b.setAttribute("aria-label", words.filter(Boolean).join(", "));
    if (o.compact) b.title = (p.set_name || "") + " " + code(p);
    return b;
  }

  var dlg = null, st = null, lastFocus = null;
  var wideQuery = window.matchMedia ? window.matchMedia("(min-width: 900px)") : null;
  var hoverQuery = window.matchMedia ? window.matchMedia("(hover: hover) and (pointer: fine)") : null;
  function wide() { return !!(wideQuery && wideQuery.matches); }

  var Layers = window.MtgLayers, layer = null;
  function isOpen() { return !!(dlg && dlg.classList.contains("open")); }
  function close(fromBack) {
    if (!isOpen()) return;
    var l = layer;
    layer = null;
    if (st && st.actsSize) st.actsSize.disconnect();
    if (st && st.liftSize) st.liftSize.disconnect();
    if (l && !fromBack && Layers) Layers.release(l);
    dlg.classList.remove("open");
    dlg.textContent = "";
    document.documentElement.classList.remove("printpick-open");
    st = null;
    var back = lastFocus;
    lastFocus = null;
    if (back && back.isConnected && back.focus) back.focus();
  }
  function focusables() {
    return Array.prototype.filter.call(
      dlg.querySelectorAll("a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex='-1'])"),
      function (e) { return e.offsetParent !== null && !e.closest("[hidden]") && !e.matches("select.msel-native"); }
    );
  }
  function ensure() {
    if (dlg) return dlg;
    dlg = el("div", "printpick");
    dlg.setAttribute("role", "dialog");
    dlg.setAttribute("aria-modal", "true");
    dlg.setAttribute("aria-labelledby", "pp-title");
    document.body.appendChild(dlg);
    dlg.addEventListener("click", function (e) { if (e.target === dlg) close(); });
    document.addEventListener("keydown", function (e) {
      if (!isOpen()) return;
      if (e.defaultPrevented || document.querySelector(".msel-list")) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (st && st.box.classList.contains("previewing") && !wide()) { hidePreview(); return; }
        close();
        return;
      }
      if (e.key === "Tab") {
        var f = focusables();
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (!dlg.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
        else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    }, true);
    if (wideQuery && wideQuery.addEventListener) wideQuery.addEventListener("change", function () {
      if (!st) return;
      if (wide()) {
        st.box.classList.remove("previewing");
        st.tools.inert = false;
        st.scroll.inert = false;
        showPreview(inPane());
      }
    });
    return dlg;
  }

  function select(label, options, value, onchange) {
    var s = el("select");
    s.setAttribute("aria-label", label);
    options.forEach(function (o) {
      var opt = el("option", "", o[1]);
      opt.value = o[0];
      if (o[0] === value) opt.selected = true;
      s.appendChild(opt);
    });
    s.addEventListener("change", function () { onchange(s.value); });
    return s;
  }

  function open(opts) {
    if (!opts || !opts.name || (typeof opts.onPick !== "function" && typeof opts.onWatch !== "function")) return;
    ensure();
    if (isOpen()) close();
    lastFocus = opts.returnFocus || document.activeElement;
    dlg.textContent = "";
    st = {
      opts: opts, oid: null, list: [], page: 0, hasMore: false, total: 0, complete: false, loading: false, waiting: true,
      params: { finish: "", frame: "", border: "", order: "newest" }, q: "", all: false, pinned: null, seq: 0,
      scope: "all", binder: null, binderAsked: false,
      mine: Object.create(null), mineAsked: false, watched: Object.create(null),
      finish: scryFinish(opts.finish)
    };
    if (typeof opts.onWatch === "function") askWatched(st);
    var box = el("div", "ppbox");
    st.box = box;
    var head = el("div", "pphead");
    var h2 = el("h2", "", "Printings of “" + shownName(opts.name) + "”");
    h2.id = "pp-title";
    var closeBtn = el("button", "close icon-only");
    closeBtn.type = "button";
    closeBtn.appendChild(window.MtgMenu.icon("x"));
    closeBtn.setAttribute("aria-label", "Close");
    closeBtn.title = "Close";
    closeBtn.addEventListener("click", function () { close(false); });
    head.appendChild(h2);
    var hold = el("div", "xhold");
    hold.appendChild(closeBtn);
    box.appendChild(hold);
    box.appendChild(head);
    var tools = el("div", "pptools");
    var search = el("input");
    search.type = "search";
    search.id = "pp-q";
    search.placeholder = "Filter by set name or code";
    search.setAttribute("data-ph", "Set or code");
    search.setAttribute("aria-label", "Filter these printings by set name or code");
    search.autocomplete = "off";
    search.setAttribute("enterkeyhint", "search");
    search.addEventListener("input", function () { st.q = search.value.trim().toLowerCase(); draw(); });
    var searchRow = el("div", "ppsearch");
    var qbox = el("span", "ui-search ppq");
    qbox.innerHTML = "<svg class='i' viewBox='0 0 24 24' aria-hidden='true'><circle cx='11' cy='11' r='7'/><path d='M20 20l-3.5-3.5'/></svg>";
    qbox.appendChild(search);
    searchRow.appendChild(qbox);
    var filtBtn = el("button", "ppfiltbtn"), filtWords = el("span", null, "Filters"), turn = window.MtgMenu.icon("chev");
    turn.classList.add("chev");
    filtBtn.appendChild(filtWords);
    filtBtn.appendChild(turn);
    filtBtn.type = "button";
    filtBtn.setAttribute("aria-expanded", "false");
    filtBtn.setAttribute("aria-controls", "pp-filters");
    searchRow.appendChild(filtBtn);
    var sizes = el("span", "sizeseg");
    sizes.setAttribute("role", "group");
    sizes.setAttribute("aria-label", "Card size");
    sizes.setAttribute("data-card-size-page", "printings");
    var now = document.documentElement.getAttribute("data-card-size-printings") || "m";
    dlg.setAttribute("data-card-size", now);
    [["s", "Small"], ["m", "Medium"], ["l", "Large"]].forEach(function (pair) {
      var b = el("button", "", pair[0].toUpperCase());
      b.type = "button";
      b.setAttribute("data-card-size-set", pair[0]);
      b.setAttribute("aria-pressed", pair[0] === now ? "true" : "false");
      b.setAttribute("aria-label", pair[1] + " cards");
      b.title = pair[1] + " cards";
      sizes.appendChild(b);
    });
    tools.appendChild(searchRow);
    var scope = el("div", "ppscope ui-chips");
    scope.setAttribute("role", "group");
    scope.setAttribute("aria-label", "Which printings");
    [["all", "All"], ["art", "Different art"], ["mine", "In my binder"]].forEach(function (pair) {
      var c = el("button", "ui-chip", pair[1]);
      c.type = "button";
      c.setAttribute("data-scope", pair[0]);
      c.setAttribute("aria-pressed", pair[0] === "all" ? "true" : "false");
      c.addEventListener("click", function () { setScope(pair[0]); });
      scope.appendChild(c);
    });
    tools.appendChild(scope);
    st.scope_el = scope;
    var filters = el("div", "ppfilters");
    filters.id = "pp-filters";
    filters.setAttribute("role", "group");
    filters.setAttribute("aria-label", "Filters");
    filtBtn.addEventListener("click", function () {
      var on = !filters.classList.contains("open");
      filters.classList.toggle("open", on);
      filtBtn.setAttribute("aria-expanded", on ? "true" : "false");
    });
    var setParam = function (k) { return function (v) { st.params[k] = v; refilter(); }; };
    filters.appendChild(select("Finish", FINISHES, "", setParam("finish")));
    filters.appendChild(select("Frame", FRAMES, "", setParam("frame")));
    filters.appendChild(select("Border", BORDERS, "", setParam("border")));
    var order = el("span", "ui-sort");
    order.appendChild(select("Sort by", SORTS, "newest", setParam("order")));
    filters.appendChild(order);
    var sw = el("label", "switch ppall");
    var swIn = el("input");
    swIn.type = "checkbox";
    swIn.addEventListener("change", function () { st.all = swIn.checked; draw(); });
    sw.appendChild(swIn);
    sw.appendChild(el("span", "track"));
    sw.appendChild(document.createTextNode("Include digital-only and preview printings"));
    filters.appendChild(sw);
    tools.appendChild(filters);
    box.appendChild(tools);
    st.tools = tools;
    st.filtWords = filtWords;
    st.search = search;
    st.selects = filters.querySelectorAll("select");
    st.switchIn = swIn;
    var status = el("p", "ppstatus");
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    var foot = el("div", "ppcount");
    foot.appendChild(status);
    if (window.MtgPrefs) foot.appendChild(sizes);
    box.appendChild(foot);
    st.status = status;
    var asof = el("p", "ppasof notice");
    asof.setAttribute("role", "status");
    asof.hidden = true;
    box.appendChild(asof);
    st.asof = asof;
    var main = el("div", "ppmain");
    var scroll = el("div", "ppscroll");
    var grid = el("ul", "ppgrid");
    grid.setAttribute("aria-label", "Printings");
    scroll.appendChild(grid);
    var empty = el("div", "ppempty");
    empty.hidden = true;
    scroll.appendChild(empty);
    var moreRow = el("div", "ppmore");
    var more = el("button", "btn", "Load more printings");
    more.type = "button";
    more.addEventListener("click", function () { load(false); });
    moreRow.appendChild(more);
    moreRow.hidden = true;
    scroll.appendChild(moreRow);
    main.appendChild(scroll);
    var pv = el("aside", "pppreview");
    pv.setAttribute("aria-label", "Preview");
    main.appendChild(pv);
    box.appendChild(main);
    if (window.ResizeObserver) {
      st.liftSize = new ResizeObserver(function () {
        if (main.offsetHeight) main.style.setProperty("--lift", main.offsetTop - tools.offsetTop + "px");
      });
      st.liftSize.observe(foot);
      st.liftSize.observe(tools);
      st.liftSize.observe(asof);
      st.liftSize.observe(main);
    }
    st.main = main;
    st.grid = grid; st.empty = empty; st.more = more; st.moreRow = moreRow; st.pv = pv; st.scroll = scroll;
    grid.addEventListener("mouseleave", function () { if (wide() && st.pinned) showPreview(inPane()); });
    dlg.appendChild(box);
    dlg.classList.add("open");
    document.documentElement.classList.add("printpick-open");
    if (Layers) layer = Layers.open({ name: "printpick", close: function () { close(true); } });
    if (window.MtgSelect && window.MtgSelect.enhance) window.MtgSelect.enhance(filters);
    closeBtn.focus();
    looking();
    var seq = ++st.seq;
    var mine = st;
    (opts.oracleId ? Promise.resolve(opts.oracleId) : oracleFor(opts.name, opts.current)).then(function (oid) {
      if (st !== mine || seq !== st.seq) return;
      st.oid = oid;
      load(true);
    }).catch(function (err) { if (st === mine) failed(err); });
  }

  function refilter() {
    if (!st) return;
    if (st.complete || !st.oid) { draw(); return; }
    load(true);
  }
  function load(reset) {
    if (!st || !st.oid || (st.loading && !reset)) return;
    var mine = st, seq = ++st.seq;
    var params = st.complete ? {} : st.params;
    var page = reset ? 1 : st.page + 1;
    st.loading = true;
    st.more.disabled = true;
    st.more.setAttribute("aria-busy", "true");
    st.more.textContent = "Loading…";
    if (reset) { st.waiting = true; looking(); }
    pageFor(st.oid, params, page).then(function (d) {
      if (st !== mine || seq !== st.seq) return;
      st.loading = st.waiting = false;
      var cards = (d.cards || []).filter(function (c) { return c && c.set; });
      if (reset) st.list = [];
      var seen = Object.create(null);
      st.list.forEach(function (c) { seen[c.set + "#" + c.collector_number] = true; });
      cards.forEach(function (c) { if (!seen[c.set + "#" + c.collector_number]) st.list.push(c); });
      keepMine(cards);
      st.page = page;
      st.hasMore = !!d.has_more;
      st.total = typeof d.total_cards === "number" ? d.total_cards : st.list.length;
      var plain = !st.params.finish && !st.params.frame && !st.params.border && st.params.order === "newest";
      if (page === 1 && !st.hasMore && plain) st.complete = true;
      st.box.classList.remove("failed");
      if (page === 1 && !st.pinned) st.pinned = startPick();
      if (page === 1) {
        var note = asOfLine(d);
        st.asof.textContent = note;
        st.asof.hidden = !note;
      }
      var held = document.activeElement === st.status;
      draw();
      var first = held && st.box.querySelector(".pptile");
      if (first) first.focus();
      if (page === 1 && st.hasMore) askMine();
    }).catch(function (err) {
      if (st !== mine || seq !== st.seq) return;
      st.loading = false;
      failed(err);
    });
  }
  function looking() {
    st.box.classList.remove("failed");
    st.main.hidden = false;
    st.status.className = "ppstatus";
    st.status.textContent = "";
    var ring = el("span", "ui-spin");
    ring.setAttribute("aria-hidden", "true");
    st.status.appendChild(ring);
    st.status.appendChild(document.createTextNode(" Looking up printings…"));
  }
  function why(err) {
    if (!err) return "The gateway did not answer.";
    if (err.status === 401) return "You are signed out. Sign in again, then try again.";
    if (busy(err)) return "Your other card lookups are still running. Try again when you’re ready.";
    if (err.kind === "not_found") return stop(err.message || "No card is called that");
    if (err.kind === "unavailable") return "Scryfall can't be reached right now.";
    if (!err.status) return "The gateway did not answer. Check the connection, then try again.";
    return stop(err.message || "The gateway did not answer");
  }
  function stop(text) {
    text = text.charAt(0).toUpperCase() + text.slice(1);
    return /[.?!…]$/.test(text) ? text : text + ".";
  }
  function failed(err) {
    st.waiting = false;
    var held = document.activeElement === st.status;
    st.main.hidden = !st.list.length;
    st.box.classList.toggle("failed", !st.list.length);
    st.status.textContent = "";
    st.status.className = "ppstatus notice error";
    st.status.appendChild(el("span", "pperr", "Printings could not be loaded. " + why(err)));
    var again = el("button", "btn small", "Try again");
    again.type = "button";
    st.status.appendChild(document.createTextNode(" "));
    again.addEventListener("click", function () {
      st.status.className = "ppstatus";
      st.status.tabIndex = -1;
      st.status.focus();
      if (st.oid) load(true); else { open(st.opts); st.status.tabIndex = -1; st.status.focus(); }
    });
    st.status.appendChild(again);
    if (held) again.focus();
    st.more.disabled = false;
    st.more.removeAttribute("aria-busy");
    st.more.textContent = "Load more printings";
  }
  function mineRefs() { return [st.opts.current, st.opts.pending].filter(function (r) { return r && r.set && r.number; }); }
  function keepMine(cards) {
    mineRefs().forEach(function (r) {
      cards.forEach(function (c) { if (samePrint(c, r)) st.mine[c.set + "#" + c.collector_number] = c; });
    });
  }
  function askMine() {
    if (st.mineAsked || !st.oid) return;
    var missing = mineRefs().filter(function (r) {
      return !Object.keys(st.mine).some(function (k) { return samePrint(st.mine[k], r); });
    });
    if (!missing.length) return;
    st.mineAsked = true;
    var mine = st;
    missing.forEach(function (r) {
      oneFor(st.oid, r).then(function (d) {
        if (st !== mine) return;
        keepMine(d.cards || []);
        if (!st.pinned) st.pinned = startPick();
        draw();
      }).catch(function () {  });
    });
  }
  function startPick() {
    var o = st.opts;
    return st.list.concat(extraMine()).filter(function (p) { return samePrint(p, o.pending) || samePrint(p, o.current); })[0] || null;
  }

  function isMine(p) { return samePrint(p, st.opts.current) || samePrint(p, st.opts.pending); }
  function extraMine() {
    var have = Object.create(null);
    st.list.forEach(function (c) { have[c.set + "#" + c.collector_number] = true; });
    return Object.keys(st.mine).filter(function (k) { return !have[k]; }).map(function (k) { return st.mine[k]; });
  }
  function matches(p) { return isMine(p) || wanted(p); }
  function wanted(p) {
    if (!english(p)) return false;
    if (!st.all && (preview(p) || digital(p))) return false;
    if (st.scope === "mine" && !(st.binder && st.binder[printKey(p)])) return false;
    if (st.scope === "art" && artOf(p) === ownArt()) return false;
    if (st.complete) {
      if (st.params.finish && (p.finishes || []).indexOf(st.params.finish) < 0) return false;
      if (st.params.frame && String(p.frame || "") !== st.params.frame) return false;
      if (st.params.border && String(p.border || "") !== st.params.border) return false;
    }
    if (st.q) {
      var hay = (String(p.set_name || "") + " " + String(p.set || "")).toLowerCase();
      if (hay.indexOf(st.q) < 0) return false;
    }
    return true;
  }
  function effFinish(p) { return st.params.finish && (p.finishes || []).indexOf(st.params.finish) >= 0 ? st.params.finish : finishOn(p, st.finish).finish; }
  function sorted(list) {
    var order = st.params.order;
    var num = function (p) { var n = parseInt(p.collector_number, 10); return isNaN(n) ? 1e9 : n; };
    var byDate = function (a, b) {
      var x = String(a.released_at || ""), y = String(b.released_at || "");
      if (x !== y) return order === "oldest" ? (x < y ? -1 : 1) : (x < y ? 1 : -1);
      return num(a) - num(b);
    };
    return list.slice().sort(function (a, b) {
      if (order === "cheapest") {
        var pa = priceOf(a, effFinish(a)), pb = priceOf(b, effFinish(b));
        if (pa === null && pb !== null) return 1;
        if (pb === null && pa !== null) return -1;
        if (pa !== null && pb !== null && pa !== pb) return pa - pb;
      }
      return byDate(a, b);
    });
  }
  var IN_DECK = "In the deck now", SHOWN = "Shown now";
  function markOf(p) {
    var o = st.opts;
    if (samePrint(p, o.pending)) return "Picked";
    if (samePrint(p, o.current)) return o.deck ? IN_DECK : SHOWN;
    return "";
  }
  function draw() {
    if (!st || st.box.classList.contains("failed")) return;
    if (st.waiting) { st.empty.hidden = true; looking(); return; }
    if (st.scope === "mine" && !st.binder) { st.grid.textContent = ""; st.empty.hidden = true; looking(); return; }
    var extra = extraMine();
    var listed = st.list.filter(matches);
    var filtered = st.q || st.params.finish || st.params.frame || st.params.border || st.scope !== "all";
    var ownOnly = sorted(listed.filter(function (p) { return !wanted(p); }).concat(extra));
    var shown = sorted(listed.filter(wanted));
    if (st.scope === "art") shown = onePerArt(shown);
    shown = shown.concat(ownOnly);
    var hits = shown.length - ownOnly.length;
    var hidden = st.all ? 0 : st.list.filter(function (p) {
      return english(p) && (preview(p) || digital(p)) && !samePrint(p, st.opts.current) && !samePrint(p, st.opts.pending);
    }).length;
    st.shown = shown;
    st.grid.textContent = "";
    shown.forEach(function (p) {
      var li = el("li");
      var mark = markOf(p);
      var b = tile(p, { mark: mark, finish: effFinish(p) });
      if (mark) b.classList.add(mark === "Picked" ? "picked" : "current");
      b.setAttribute("data-print", printKey(p));
      b.addEventListener("click", function () { pin(p, b); });
      b.addEventListener("mouseenter", function () {
        if (st.pv.contains(document.activeElement)) return;
        if (wide() && hoverQuery && hoverQuery.matches) showPreview(p);
      });
      b.addEventListener("focus", function () { if (wide()) showPreview(p); });
      li.appendChild(b);
      st.grid.appendChild(li);
    });
    var english_n = st.list.filter(function (p) { return english(p) && (st.all || !(preview(p) || digital(p))); }).length;
    var said = [], onlyCount = false;
    if (!st.list.length) said = filtered || st.all ? [] : ["Scryfall lists no printing of this card."];
    else if (st.complete && filtered) said = [hits + " of " + plural(english_n, "printing") + (hits === 1 ? " matches." : " match.")];
    else if (st.complete) { said = [plural(hits, "printing")]; onlyCount = true; }
    else {
      if (st.q) said.push(plural(hits, "match", "matches") + ".");
      said.push("Showing " + st.list.length + " of " + plural(st.total, "printing"));
      onlyCount = !st.q;
    }
    if (ownOnly.length) said.push(ownWords(ownOnly, !hits));
    if (hidden) said.push(plural(hidden, "digital-only or preview printing") + " hidden.");
    var words = onlyCount && said.length === 1 ? said[0] : said.map(stop).join(" ");
    var readOnly = !words && !shown.length;
    if (readOnly) words = st.scope === "mine" && st.binder ? "None of this card's printings is in your binder." : "No printing matches these filters.";
    st.status.className = readOnly ? "ppstatus sr-only" : "ppstatus";
    st.status.textContent = words;
    var stuck = !hits && (st.list.length > 0 || !!filtered || st.all);
    st.empty.textContent = "";
    st.empty.hidden = !stuck;
    if (stuck) {
      var noneWhy = "No printing matches these filters.";
      if (st.hasMore && st.list.length) noneWhy = noneYet(st.list.length);
      else if (st.scope === "mine" && st.binder) noneWhy = "None of this card's printings is in your binder.";
      else if (st.scope === "art") noneWhy = "No printing has a different picture.";
      st.empty.appendChild(el("p", "", noneWhy));
      var clear = el("button", "btn", "Clear filters");
      clear.type = "button";
      clear.addEventListener("click", clearFilters);
      st.empty.appendChild(clear);
      var typed = st.search.value.trim();
      if (st.q && !/^[a-z0-9]{2,6}$/.test(st.q)) {
        var all = el("a", "btn", "Search all cards for \u201c" + typed + "\u201d");
        all.href = "/cards?q=" + encodeURIComponent(typed);
        st.empty.appendChild(all);
      }
    }
    st.moreRow.hidden = !st.hasMore;
    keepHeight();
    st.more.disabled = false;
    st.more.removeAttribute("aria-busy");
    st.more.textContent = "Load more printings";
    var n = ["finish", "frame", "border"].filter(function (k) { return st.params[k]; }).length + (st.all ? 1 : 0) + (st.params.order !== "newest" ? 1 : 0);
    st.filtWords.textContent = n ? "Filters (" + n + ")" : "Filters";
    if (wide()) showPreview(inPane());
    else frame(st.pinned);
  }
  function noneYet(n) {
    var what = st.scope === "mine" && st.binder ? "is in your binder" : st.scope === "art" ? "has a different picture" : "matches these filters";
    return "None of the printings loaded so far (" + n + ") " + what + ". Load more to go on.";
  }
  function keepHeight() {
    var narrowed = st.q || st.params.finish || st.params.frame || st.params.border || st.scope !== "all";
    if (st.whole || st.hasMore || !st.list.length || narrowed) return;
    st.whole = true;
    st.box.classList.add("whole");
    st.box.style.setProperty("--whole-h", st.box.offsetHeight + "px");
  }
  function inPane() {
    var list = st.shown || [], held = st.pinned;
    return list.filter(function (p) { return !!held && printKey(p) === printKey(held); })[0] || list[0] || null;
  }
  function frame(p) {
    var key = p ? printKey(p) : "";
    Array.prototype.forEach.call(st.grid.querySelectorAll(".pptile"), function (t) {
      t.classList.toggle("on", !!key && t.getAttribute("data-print") === key);
    });
  }
  function ownWords(own, alone) {
    var cur = own.some(function (p) { return samePrint(p, st.opts.current); });
    var pick = own.some(function (p) { return samePrint(p, st.opts.pending); });
    if (alone) {
      if (cur && pick) return "Only the card's current and picked printings are shown.";
      return pick ? "Only the picked printing is shown." : "Only the card's current printing is shown.";
    }
    if (cur && pick) return "The card's current and picked printings are shown too.";
    return pick ? "The picked printing is shown too." : "The card's current printing is shown too.";
  }
  function clearFilters() {
    st.q = ""; st.search.value = "";
    st.params = { finish: "", frame: "", border: "", order: "newest" };
    st.all = false; st.switchIn.checked = false;
    setScope("all", true);
    Array.prototype.forEach.call(st.selects, function (s, i) {
      s.value = i === 3 ? "newest" : "";
      if (window.MtgSelect) window.MtgSelect.refresh(s);
    });
    refilter();
    st.search.focus();
  }

  function printKey(p) { return String(p.set || "").toLowerCase() + "#" + String(p.collector_number || ""); }
  function artOf(p) { return p.illustration_id ? "art:" + p.illustration_id : "print:" + printKey(p); }
  function ownArt() {
    var own = st.list.concat(extraMine()).filter(isMine)[0];
    return own ? artOf(own) : null;
  }
  function onePerArt(list) {
    var seen = Object.create(null);
    return list.filter(function (p) {
      var key = artOf(p);
      if (seen[key]) return false;
      seen[key] = true;
      return true;
    });
  }
  function setScope(which, quiet) {
    if (!st) return;
    st.scope = which;
    Array.prototype.forEach.call(st.scope_el.querySelectorAll(".ui-chip"), function (c) {
      c.setAttribute("aria-pressed", c.getAttribute("data-scope") === which ? "true" : "false");
    });
    if (which === "mine" && !st.binderAsked) askBinder();
    if (!quiet) draw();
  }
  function askBinder() {
    var mine = st;
    st.binderAsked = true;
    var have = Object.create(null), want = String(st.opts.name).toLowerCase(), asked = Object.create(null);
    var read = function (href) {
      asked[href] = true;
      return getPatient(href).then(function (d) {
        if (st !== mine) return;
        gather(d);
        var next = d.has_more ? String(d.next || "").replace(/^\/collection\?/, "/collection/api/rows?") : "";
        if (next && !asked[next]) return read(next);
      });
    };
    var gather = function (d) {
      var doc = new DOMParser().parseFromString("<ul>" + (d.html || "") + "</ul>", "text/html");
      Array.prototype.forEach.call(doc.querySelectorAll("[data-name][data-set]"), function (r) {
        if (r.getAttribute("data-name") !== want) return;
        var parts = String(r.getAttribute("data-set") || "").trim().split(/\s+/);
        if (parts.length >= 2) have[parts[0].toLowerCase() + "#" + parts.slice(1).join(" ")] = true;
      });
    };
    read("/collection/api/rows?view=list&q=" + encodeURIComponent(st.opts.name)).then(function () {
      if (st !== mine) return;
      st.binder = have;
      draw();
    }).catch(function (err) {
      if (st !== mine) return;
      st.binderAsked = false;
      st.binder = null;
      setScope("all", true);
      draw();
      st.status.className = "ppstatus notice error";
      st.status.textContent = "Your binder could not be read. " + why(err);
    });
  }

  function pin(p, b) {
    st.pinned = p;
    st.pinnedTile = b || null;
    showPreview(p);
    if (!wide()) {
      st.box.classList.add("previewing");
      st.tools.inert = true;
      st.scroll.inert = true;
    }
    var use = st.pv.querySelector(".ppuse");
    if (use && !use.disabled) use.focus();
    else { var back = st.pv.querySelector(".ppback"); if (back && !wide()) back.focus(); }
    clearPicture();
  }
  function pinActs(pv, acts) {
    pv.classList.remove("low");
    if (wide()) {
      var choices = pv.querySelector(".ppfinish"), room = pv.clientHeight - acts.offsetHeight;
      var under = choices ? choices.getBoundingClientRect().bottom - pv.getBoundingClientRect().top + pv.scrollTop : 0;
      if (under > room || acts.offsetHeight > pv.clientHeight * 0.6) pv.classList.add("low");
    }
    var loose = acts.offsetHeight > pv.clientHeight * (wide() ? 0.6 : 0.5);
    acts.style.position = loose ? "static" : "";
    var pinned = loose ? 0 : acts.offsetHeight + 6;
    pv.style.setProperty("--pinned", pinned + "px");
    return pinned;
  }
  function scrollClear(pic, acts) {
    [st.pv, st.box].forEach(function (pane) {
      var at = pic.getBoundingClientRect(), under = at.bottom - acts.getBoundingClientRect().top;
      if (under <= 0 || pane.scrollHeight <= pane.clientHeight) return;
      var free = at.top - pane.getBoundingClientRect().top - (parseFloat(getComputedStyle(pane).scrollPaddingTop) || 0);
      pane.scrollTop += Math.ceil(Math.min(under + 4, Math.max(0, free)));
    });
  }
  function clearPicture(pressed) {
    var pic = st.pv.querySelector(".ppbig"), acts = st.pv.querySelector(".ppacts");
    st.clearAt = st.box.scrollTop;
    if (!pic || !acts || !wide() && !pressed) return;
    pinActs(st.pv, acts);
    st.pv.classList.remove("tight");
    scrollClear(pic, acts);
    if (wide() && pic.getBoundingClientRect().bottom > acts.getBoundingClientRect().top) {
      st.pv.classList.add("tight");
      scrollClear(pic, acts);
    }
    var low = 0;
    Array.prototype.forEach.call(acts.children, function (b) { low = Math.max(low, b.getBoundingClientRect().bottom); });
    if (!wide()) st.pv.scrollTop += Math.ceil(Math.max(0, low + 4 - st.pv.getBoundingClientRect().bottom));
    st.box.scrollTop += Math.ceil(Math.max(0, low + 8 - st.box.getBoundingClientRect().bottom));
    st.clearAt = st.box.scrollTop;
  }
  var clearing = 0;
  window.addEventListener("resize", function () {
    if (clearing || !isOpen() || !st || st.clearAt === undefined) return;
    clearing = requestAnimationFrame(function () {
      clearing = 0;
      if (!isOpen() || !st || st.clearAt === undefined) return;
      if (!wide()) { st.pv.classList.remove("tight"); return; }
      var at = st.box.scrollTop, last = st.box.scrollHeight - st.box.clientHeight;
      var moved = Math.abs(at - Math.min(st.clearAt, last)) > 2 || st.tools.contains(document.activeElement);
      var kept = st.clearAt;
      clearPicture();
      if (moved) { st.box.scrollTop = at; st.clearAt = kept; }
    });
  });
  function picture(b) {
    b.removeAttribute("data-pic");
    if (window.MtgBox && window.MtgBox.dress) window.MtgBox.dress(b);
  }
  function watchKey(set, number, finish) { return String(set || "").toLowerCase() + "#" + number + "#" + finish; }
  function askWatched(mine) {
    getJSON("/watchlist/api/card?name=" + encodeURIComponent(mine.opts.name)).then(function (d) {
      if (st !== mine) return;
      (d.watches || []).forEach(function (w) {
        if (w.set && w.collector_number) mine.watched[watchKey(w.set, w.collector_number, w.finish)] = true;
      });
      if (st.pv && st.pv.querySelector(".ppwatch") && !st.pv.contains(document.activeElement)) {
        st.pv.dataset.shows = "";
        showPreview(st.pvShown || null);
      }
    }).catch(function () {  });
  }
  function hidePreview() {
    st.pv.scrollTop = 0;
    st.box.classList.remove("previewing");
    st.tools.inert = false;
    st.scroll.inert = false;
    if (st.pinnedTile && st.pinnedTile.isConnected) st.pinnedTile.focus();
  }
  function showPreview(p) {
    st.pvShown = p;
    frame(p);
    var pv = st.pv;
    if (pv.dataset.shows === (p ? p.set + "#" + p.collector_number : "") && pv.childNodes.length) return;
    pv.dataset.shows = p ? p.set + "#" + p.collector_number : "";
    pv.textContent = "";
    pv.scrollTop = 0;
    pv.classList.remove("tight");
    if (!p) {
      pv.appendChild(el("p", "muted pphint", "Point at a printing, or tap one, to see the whole card here."));
      return;
    }
    var o = st.opts;
    var fit = finishOn(p, st.finish);
    var pic = el("div", "ppbig");
    var src = p.image_normal || p.image_small;
    if (src) { var i = el("img"); i.src = src; i.alt = shownName(p.name || o.name) + ", " + (p.set_name || "") + " printing"; i.setAttribute("data-no-name", ""); pic.appendChild(i); }
    else pic.appendChild(el("span", "ph", shownName(p.name || o.name)));
    pv.appendChild(pic);
    var info = el("div", "ppinfo");
    info.appendChild(el("h3", "", p.set_name || String(p.set || "").toUpperCase()));
    var line = code(p);
    if (p.released_at) line += " · " + (preview(p) ? "Out " : "Released ") + day(p.released_at);
    info.appendChild(el("p", "ppline", line));
    var cs = chips(p, "", (p.finishes || []).length < 2);
    var mark = markOf(p);
    if (mark) cs.insertBefore(el("span", "pill ppchip ppmine", mark === "Picked" ? "Picked, not saved yet" : mark), cs.firstChild);
    if (cs.firstChild) info.appendChild(cs);
    var prices = el("dl", "ppprices");
    (p.finishes && p.finishes.length ? p.finishes : ["nonfoil"]).forEach(function (f) {
      prices.appendChild(el("dt", "", FINISH_NAMES[f] || f));
      var v = priceOf(p, f);
      prices.appendChild(el("dd", v === null ? "muted unpriced" : "", v === null ? "Not priced yet" : money(v)));
    });
    info.appendChild(prices);
    var same = samePrint(p, o.pending || o.current);
    var chosen = typeof o.onPick === "function" ? fit.finish : effFinish(p);
    var word = function () {}, follow = function () {};
    var note = null;
    if (fit.changed && !same) {
      note = el("p", "ppnote", "Not made in a " + FINISH_NAMES[st.finish].toLowerCase() + " finish: the card becomes " +
        FINISH_NAMES[fit.finish].toLowerCase() + " with this printing.");
      info.appendChild(note);
    }
    var acts = el("div", "ppacts");
    var made = p.finishes && p.finishes.length ? p.finishes : ["nonfoil"];
    if (made.length > 1 && (typeof o.onPick === "function" || typeof o.onWatch === "function")) {
      var fs = el("fieldset", "ppfinish");
      fs.appendChild(el("legend", "", "Finish"));
      made.forEach(function (f) {
        var lab = el("label", "ppfin", "");
        var r = el("input", "");
        r.type = "radio"; r.name = "ppfinish"; r.value = f; r.checked = f === chosen;
        r.addEventListener("change", function () { if (r.checked) { chosen = f; word(); follow(); } });
        lab.appendChild(r);
        lab.appendChild(document.createTextNode(FINISH_NAMES[f] || f));
        fs.appendChild(lab);
      });
      info.appendChild(fs);
    }
    if (typeof o.onPick === "function") {
      var use = el("button", "btn-primary ppuse", "");
      use.type = "button";
      word = function () {
        var had = same && chosen === st.finish;
        use.disabled = had;
        use.textContent = had ? (samePrint(p, o.pending) ? "Already picked" : o.deck ? "Already in the deck" : "Already this printing") : (o.pickLabel || "Use this printing");
        if (!had) picture(use);
        if (note) note.hidden = chosen !== fit.finish;
      };
      word();
      use.addEventListener("click", function () {
        var opts = st.opts, had = st.finish, from = deckFinish(had);
        close();
        opts.onPick(p, {
          finish: deckFinish(chosen), changed: chosen !== had, from: from,
          chosen: chosen !== fit.finish,
          onlyFinish: same && chosen !== had
        });
      });
    }
    var back = el("button", "btn ppback", "Back to printings");
    back.type = "button";
    back.addEventListener("click", hidePreview);
    acts.appendChild(back);
    if (typeof o.onWatch === "function") {
      var watch = el("button", "", "");
      watch.type = "button";
      var onList = el("a", "btn ppwatched", "Open the watchlist");
      onList.href = "/watchlist?q=" + encodeURIComponent(p.name || o.name);
      follow = function () {
        var on = !!st.watched[watchKey(p.set, p.collector_number, chosen)];
        watch.textContent = on ? "On your watchlist" : "Watch this printing";
        watch.disabled = on;
        watch.className = (on || typeof o.onPick === "function" ? "btn" : "btn-primary") + " ppwatch";
        picture(watch);
        if (on && !onList.parentNode) acts.insertBefore(onList, watch.nextSibling);
        else if (!on) onList.remove();
      };
      watch.addEventListener("click", function () {
        watch.disabled = true;
        var mine = st, finish = chosen;
        Promise.resolve(o.onWatch(p, finish)).then(function () {
          mine.watched[watchKey(p.set, p.collector_number, finish)] = true;
          var had = document.activeElement === watch || document.activeElement === document.body;
          if (mine === st) follow();
          if (had && onList.parentNode) onList.focus();
          if (mine === st) clearPicture(true);
        }, function () { watch.disabled = false; });
      });
      acts.appendChild(watch);
      follow();
    }
    if (use) acts.appendChild(use);
    pv.appendChild(info);
    pv.appendChild(acts);
    if (window.MtgBox) window.MtgBox.keepOrder(acts);
    if (window.ResizeObserver) {
      if (st.actsSize) st.actsSize.disconnect();
      st.actsSize = new ResizeObserver(function () {
        var at = document.activeElement, was = st.actsWere, seen = window.innerWidth + "x" + window.innerHeight;
        var pinned = pinActs(pv, acts);
        st.actsWere = { pinned: pinned, seen: seen };
        if (!was || was.seen !== seen || pinned <= was.pinned) return;
        if (at && pv.contains(at) && !acts.contains(at)) at.scrollIntoView({ block: "nearest" });
      });
      st.actsSize.observe(acts);
      st.actsSize.observe(pv);
    }
  }

  window.MtgPrintPick = {
    open: open,
    close: function () { close(false); },
    isOpen: isOpen,
    tile: tile,
    defaults: defaults,
    oracleFor: oracleFor,
    pageFor: pageFor,
    finishOn: function (p, current) { var f = finishOn(p, current); return { finish: deckFinish(f.finish), changed: f.changed }; },
    priceOf: function (p, finish) { return priceOf(p, scryFinish(finish)); }
  };
})();
