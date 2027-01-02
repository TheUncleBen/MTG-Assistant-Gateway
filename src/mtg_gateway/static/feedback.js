(function () {
  "use strict";
  var RESET_MS = 10000;
  var LONG_RESET_MS = 120000;
  var held = new Map(), wide = window.innerWidth;

  function measureAgain(label) {
    document.dispatchEvent(new CustomEvent("mtg:short-words", { detail: [label] }));
  }
  function hold(button) {
    if (held.has(button)) return function () { return false; };
    var row = button.parentElement ? button.parentElement.children : [button], kept = [];
    for (var i = 0; i < row.length; i++) {
      if (!row[i].matches("button, .btn") || !row[i].getClientRects().length) continue;
      var box = row[i].getBoundingClientRect();
      kept.push({ b: row[i], w: box.width, h: box.height, minW: row[i].style.minWidth, minH: row[i].style.minHeight });
    }
    kept.forEach(function (k) { k.b.style.minWidth = k.w + "px"; k.b.style.minHeight = k.h + "px"; });
    held.set(button, kept);
    return function () {
      return kept.some(function (k) {
        var now = k.b.getBoundingClientRect();
        return now.width > k.w + 1 || now.height > k.h + 1;
      });
    };
  }
  function unhold(button) {
    (held.get(button) || []).forEach(function (k) { k.b.style.minWidth = k.minW; k.b.style.minHeight = k.minH; });
    held.delete(button);
  }
  window.addEventListener("resize", function () {
    if (window.innerWidth === wide) return;
    wide = window.innerWidth;
    held.forEach(function (kept, button) {
      unhold(button);
      var label = button.querySelector(".busy-label");
      if (label) measureAgain(label);
    });
  });
  function unbusy(button) {
    unhold(button);
    button.removeAttribute("aria-busy");
    if (button.dataset.busyRestore !== undefined) {
      button.disabled = false;
      var label = button.querySelector(".busy-label");
      if (label) label.textContent = button.dataset.busyRestore;
      delete button.dataset.busyRestore;
      if (label) measureAgain(label);
    }
  }
  function clear(form) {
    delete form.dataset.sending;
    var busy = form.querySelectorAll("[aria-busy=true]");
    for (var i = 0; i < busy.length; i++) unbusy(busy[i]);
    var outside = form.id ? document.querySelectorAll("[form='" + form.id + "'][aria-busy=true]") : [];
    for (var j = 0; j < outside.length; j++) unbusy(outside[j]);
  }
  function busyText(button) {
    var text = button.getAttribute("data-busy-text") || button.getAttribute("data-busy-label");
    if (!text) return;
    var label = null;
    for (var i = 0; i < button.childNodes.length; i++) {
      var node = button.childNodes[i];
      if (node.nodeType === 3 && node.textContent.trim()) {
        label = document.createElement("span");
        label.className = "busy-label";
        label.textContent = node.textContent;
        button.replaceChild(label, node);
        break;
      }
      if (node.nodeType === 1 && node.tagName === "SPAN" && node.textContent.trim()) {
        label = node;
        label.classList.add("busy-label");
        break;
      }
    }
    if (!label) return;
    button.dataset.busyRestore = label.textContent;
    var grown = hold(button);
    label.textContent = text;
    if (grown()) measureAgain(label);
    setTimeout(function () { button.disabled = true; }, 0);
  }

  var sent = false;
  document.addEventListener("mtg:sent", function () { sent = true; });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!(form instanceof HTMLFormElement) || e.defaultPrevented) return;
    if (form.dataset.sending) {
      e.preventDefault();
      return;
    }
    form.dataset.sending = "1";
    sent = true;
    var button = e.submitter;
    if (button && button.tagName === "BUTTON") { button.setAttribute("aria-busy", "true"); busyText(button); }
    var boxed = form.method === "post" && !!form.closest(".mtgbox");
    var long = boxed || button && button.dataset && button.dataset.busyLabel;
    setTimeout(function () { clear(form); }, long ? LONG_RESET_MS : RESET_MS);
  });

  if (window.navigation && window.navigation.addEventListener) {
    var moves = 0;
    window.navigation.addEventListener("navigate", function () { moves++; sent = false; });
    window.navigation.addEventListener("navigateerror", function () {
      if (sent) return;
      var then = moves, free = function (numbered) {
        Array.prototype.forEach.call(document.querySelectorAll("form[data-sending]"), function (f) {
          if (!numbered || f.querySelector("input[name=save_id]")) clear(f);
        });
      };
      free(true);
      setTimeout(function () {
        if (moves !== then) return;
        free(false);
        document.dispatchEvent(new CustomEvent("mtg:stopped"));
      }, 0);
    });
  }
  window.addEventListener("pageshow", function (e) {
    var forms = e.persisted ? document.querySelectorAll("form[data-sending]") : [];
    for (var i = 0; i < forms.length; i++) clear(forms[i]);
    var cookies = {};
    document.cookie.split(";").forEach(function (part) {
      var at = part.indexOf("=");
      if (at > 0) cookies[part.slice(0, at).trim()] = part.slice(at + 1).trim();
    });
    var root = document.documentElement, theme = cookies.mtg_theme || "";
    if (theme !== (root.getAttribute("data-theme") || "")) {
      if (theme) root.setAttribute("data-theme", theme); else root.removeAttribute("data-theme");
      var scheme = document.querySelector("meta[name=color-scheme]");
      if (scheme) scheme.setAttribute("content", theme || "dark light");
    }
    if ((cookies.mtg_layout === "desktop") !== document.body.classList.contains("desktop")) window.location.reload();
  });

  function openMenus() { return document.querySelectorAll("details.dd[open]"); }
  function closeMenus(except) {
    var open = openMenus();
    for (var i = 0; i < open.length; i++) if (open[i] !== except) open[i].removeAttribute("open");
  }
  document.addEventListener("click", function (e) {
    var inside = e.target instanceof Element ? e.target.closest("details.dd") : null;
    closeMenus(inside);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenus(null); });
  document.addEventListener("focusin", function (e) {
    var open = openMenus();
    for (var i = 0; i < open.length; i++) if (!open[i].contains(e.target)) open[i].removeAttribute("open");
  });
  var Layers = window.MtgLayers, layer = null;
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!d.matches || !d.matches("details.pickm[open]")) return;
    var pop = d.querySelector(".pickm-pop");
    if (!pop) return;
    if (!pop.mtgEnds && Layers) pop.mtgEnds = Layers.edges(pop);
    if (d.closest(".mtgbox, .ds")) pop.scrollIntoView({ block: "nearest" });
  }, true);
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("dd")) return;
    if (d.open) {
      closeMenus(d);
      keepOnScreen(d);
      if (!layer && Layers) layer = Layers.open({ name: "dropdown", close: function () { layer = null; closeMenus(null); } });
    } else {
      var m = d.querySelector(":scope > .menu");
      if (m) { m.style.left = ""; m.style.right = ""; m.style.maxWidth = ""; m.style.maxHeight = ""; m.style.overflowY = ""; }
      if (!openMenus().length && layer) { var l = layer; layer = null; Layers.release(l); }
    }
  }, true);
  window.addEventListener("resize", function () {
    openMenus().forEach(function (d) {
      var sm = d.querySelector(":scope > summary");
      if (sm && !sm.getClientRects().length) d.removeAttribute("open");
    });
  });
  function intoView(d, menu) {
    if (d.closest("header, .tabbar, .ui-bar, .mtgbox")) return;
    var bar = document.querySelector(".tabbar"), b = bar && bar.getClientRects().length ? bar.getBoundingClientRect() : null;
    var low = b && b.width > window.innerWidth / 2 ? b.top : window.innerHeight;
    var top = document.querySelector("header.topbar"), high = top ? Math.max(0, top.getBoundingClientRect().bottom) : 0;
    var over = menu.getBoundingClientRect().bottom + 8 - low, room = d.getBoundingClientRect().top - high - 8;
    if (over > 0 && room > 0) window.scrollBy({ top: Math.min(over, room), behavior: "instant" });
    var box = menu.getBoundingClientRect();
    if (box.bottom > low - 7 && low - 8 - box.top >= 96) {
      menu.style.maxHeight = low - 8 - box.top + "px";
      menu.style.overflowY = "auto";
    }
  }
  document.addEventListener("keydown", function (e) {
    var d = e.target instanceof Element ? e.target.closest("details.dd[open]") : null;
    if (!d || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || !/^(ArrowDown|ArrowUp|Home|End)$/.test(e.key)) return;
    if (e.target.matches("input:not([type=checkbox]):not([type=radio]), textarea, select, [role=combobox], [role=tab], [aria-expanded=true]")) return;
    var all = Array.prototype.filter.call(d.querySelectorAll(":scope > .menu :is(a[href], button:not([disabled]))"), function (x) { return x.getClientRects().length; });
    if (!all.length) return;
    e.preventDefault();
    var i = all.indexOf(e.target), last = all.length - 1;
    var to = e.key === "Home" ? 0 : e.key === "End" ? last : e.key === "ArrowDown" ? (i < last ? i + 1 : 0) : i > 0 ? i - 1 : last;
    all[to].focus();
  });
  function keepOnScreen(d) {
    var menu = d.querySelector(":scope > .menu");
    if (!menu || menu.classList.contains("sheet")) return;
    menu.style.left = ""; menu.style.right = ""; menu.style.maxWidth = "";
    menu.style.maxHeight = ""; menu.style.overflowY = "";
    var vw = document.documentElement.clientWidth, shift = 0;
    if (menu.getBoundingClientRect().width > vw - 16) menu.style.maxWidth = vw - 16 + "px";
    var r = menu.getBoundingClientRect();
    var from = Layers && !d.closest(".tabbar") ? Layers.side() + 8 : 8;
    if (vw - 8 - from < r.width) from = 8;
    if (r.left < from) shift = from - r.left;
    else if (r.right > vw - 8) shift = (vw - 8) - r.right;
    if (shift) {
      menu.style.left = (parseFloat(getComputedStyle(menu).left) || 0) + shift + "px";
      menu.style.right = "auto";
    }
    intoView(d, menu);
  }

  if (window.MtgNative) {
    var nativeApp = window.MtgNative;
    var callNative = function (name, el) {
      var arg = el.getAttribute("data-native-arg");
      return arg === null ? nativeApp[name]() : nativeApp[name](arg);
    };
    document.body.classList.add("app");
    var actions = document.querySelectorAll("[data-native]");
    for (var k = 0; k < actions.length; k++) {
      if (typeof nativeApp[actions[k].getAttribute("data-native")] !== "function") actions[k].setAttribute("hidden", "");
    }
    var stateBoxes = document.querySelectorAll("[data-native-state]");
    for (var q = 0; q < stateBoxes.length; q++) {
      var box = stateBoxes[q], method = box.getAttribute("data-native-state"), now = "";
      if (typeof nativeApp[method] === "function") { try { now = String(callNative(method, box)); } catch (err) { now = ""; } }
      var parts = box.querySelectorAll("[data-native-show]");
      for (var p = 0; p < parts.length; p++) {
        if (parts[p].getAttribute("data-native-show").split(" ").indexOf(now) < 0) parts[p].setAttribute("hidden", "");
        else parts[p].removeAttribute("hidden");
      }
      if (box.hasAttribute("data-native-row") && now) box.removeAttribute("hidden");
      var auto = box.querySelector("[data-native-auto]");
      if (auto && !auto.closest("[hidden]") && /[?&]connect=1(&|$)/.test(location.search)) {
        try { history.replaceState(null, "", location.pathname + location.search.replace(/([?&])connect=1(&|$)/, "$1").replace(/[?&]$/, "") + location.hash); } catch (err) {  }
        try { callNative(auto.getAttribute("data-native"), auto); } catch (err) {  }
      }
    }
    document.addEventListener("click", function (e) {
      var b = e.target instanceof Element ? e.target.closest("[data-native]") : null;
      if (!b) return;
      var name = b.getAttribute("data-native");
      if (typeof nativeApp[name] === "function") { e.preventDefault(); closeMenus(null); try { callNative(name, b); } catch (err) {  } }
    });
  } else {
    var nativeOnly = document.querySelectorAll("[data-native]");
    for (var n = 0; n < nativeOnly.length; n++) nativeOnly[n].setAttribute("hidden", "");
  }

  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var MtgText = {
    day: function (value, now) {
      var p = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value));
      var d = p ? new Date(Number(p[1]), Number(p[2]) - 1, Number(p[3])) : value instanceof Date ? value : new Date(value);
      if (value === null || value === undefined || isNaN(d)) return value ? String(value) : "";
      var n = now instanceof Date ? now : new Date(now === undefined ? Date.now() : now);
      var short = MONTHS[d.getMonth()] + "\u00a0" + d.getDate();
      return d.getFullYear() === n.getFullYear() ? short : short + ",\u00a0" + d.getFullYear();
    },
    when: function (value, timeOnly) {
      var d = value instanceof Date ? value : new Date(value);
      if (isNaN(d)) return "";
      try {
        return timeOnly ? d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
          : d.toLocaleString(undefined, {
            year: d.getFullYear() === new Date().getFullYear() ? undefined : "numeric",
            month: "short", day: "numeric", hour: "numeric", minute: "2-digit"
          });
      } catch (e) { return d.toISOString().slice(0, 16).replace("T", " "); }
    },
    rel: function (value, now) {
      var d = value instanceof Date ? value : new Date(value);
      if (isNaN(d)) return "";
      var n = now instanceof Date ? now : new Date(now === undefined ? Date.now() : now);
      var age = Math.floor((n.getTime() - d.getTime()) / 1000);
      if (age < 60) return "just now";
      if (age < 3600) return Math.floor(age / 60) + " min ago";
      if (age < 86400) return Math.floor(age / 3600) + " h ago";
      if (age <= 7 * 86400) { var days = Math.floor(age / 86400); return days + (days === 1 ? " day ago" : " days ago"); }
      return MtgText.day(d, n);
    },
    plural: function (n, word, pluralWord) {
      var num = Number(n);
      return (isNaN(num) ? n : num.toLocaleString()) + " " + (num === 1 ? word : (pluralWord || word + "s"));
    }
  };
  window.MtgText = MtgText;
  (function () {
    try {
      var east = String(-new Date().getTimezoneOffset());
      var zone = "";
      try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) {  }
      if (!/^[A-Za-z0-9_+\/-]{1,64}$/.test(zone)) zone = "";
      var had = (document.cookie.match(/(?:^|; )mtg_tzo=(-?\d+)/) || [])[1];
      var hadZone = (document.cookie.match(/(?:^|; )mtg_tz=([^;]*)/) || [])[1] || "";
      if (had === east && hadZone === zone) return;
      var tail = "; path=/; max-age=31536000; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
      document.cookie = "mtg_tzo=" + east + tail;
      if (zone) document.cookie = "mtg_tz=" + zone + tail;
      else if (hadZone) document.cookie = "mtg_tz=; path=/; max-age=0";
      var year = new Date().getFullYear();
      var seasons = new Date(year, 0, 1).getTimezoneOffset() || new Date(year, 6, 1).getTimezoneOffset();
      var key = east + " " + zone;
      if ((east !== "0" || had || hadZone || seasons) && document.querySelector("[data-local-days]") &&
          window.sessionStorage && sessionStorage.getItem("mtg_tzo_reload") !== key &&
          document.cookie.indexOf("mtg_tzo=" + east) >= 0) {
        sessionStorage.setItem("mtg_tzo_reload", key);
        location.reload();
      }
    } catch (e) {  }
  })();
  var times = document.querySelectorAll("time[datetime]");
  for (var t = 0; t < times.length; t++) {
    var iso = times[t].getAttribute("datetime");
    if (times[t].getAttribute("data-fmt") === "rel") continue;
    var local = MtgText.when(iso, times[t].getAttribute("data-fmt") === "time");
    if (local) { times[t].setAttribute("title", times[t].textContent); times[t].textContent = local; }
  }
  function relTimes() {
    var rel = document.querySelectorAll("time[datetime][data-fmt=rel]");
    for (var r = 0; r < rel.length; r++) {
      var at = rel[r].getAttribute("datetime"), shown = MtgText.rel(at), full = MtgText.when(at);
      if (rel[r].closest("ul.decklist,.act-table")) shown = shown.replace(",\u00a0", ", ");
      if (shown && rel[r].textContent !== shown) rel[r].textContent = shown;
      if (full) rel[r].setAttribute("title", full);
    }
  }
  relTimes();
  window.MtgText.refreshTimes = relTimes;
  if (document.querySelector("time[data-fmt=rel]")) setInterval(relTimes, 60000);
  document.addEventListener("change", function (e) {
    var sel = e.target;
    if (!(sel instanceof HTMLSelectElement) || !sel.form || !sel.form.classList.contains("ui-tools")) return;
    if (sel.form.requestSubmit) sel.form.requestSubmit(); else sel.form.submit();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    var close = document.querySelector(".ui-split.with-panel .ui-drawer .close");
    if (!close || !close.offsetParent) return;
    if (document.querySelector("details[open].dd, [aria-expanded=true], dialog[open], .mtgbox-scrim")) return;
    close.click();
  });
  document.addEventListener("input", function (e) {
    var input = e.target;
    if (!(input instanceof HTMLInputElement) || !input.form || !input.name) return;
    var words = input.form.querySelectorAll("[data-plural='" + input.name + "']");
    for (var w = 0; w < words.length; w++) {
      var one = words[w].getAttribute("data-one") || words[w].textContent.replace(/s$/, "");
      words[w].setAttribute("data-one", one);
      words[w].textContent = Number(input.value) === 1 ? one : one + "s";
    }
  });

  var unmeasured = [];
  function noPicture(img) {
    if (!(img instanceof HTMLImageElement) || img.classList.contains("img-broken")) return;
    if (img.closest(".topbar") || img.classList.contains("av")) return;
    var own = img.className;
    img.classList.add("img-broken");
    var ph = document.createElement("span");
    ph.className = (own ? own + " " : "") + "ph img-fallback";
    var holder = img.closest("[data-card]");
    var name = img.getAttribute("alt") || img.getAttribute("title") || img.getAttribute("data-name") ||
      (holder ? holder.getAttribute("data-card") : "") || "";
    var halves = name.split(" // ");
    if (halves.length === 2 && halves[0] === halves[1]) name = halves[0];
    var decorative = img.hasAttribute("alt") && !img.getAttribute("alt").trim();
    var words = ph;
    if (img.parentElement && img.parentElement.matches(".deckview .c")) {
      ph.innerHTML = "<span class='t'><span class='nm'></span></span>";
      words = ph.querySelector(".nm");
    }
    words.textContent = img.hasAttribute("data-no-name") ? "Image unavailable" : name || "Image unavailable";
    if (decorative) {
      ph.setAttribute("aria-hidden", "true");
    } else {
      ph.setAttribute("role", "img");
      ph.setAttribute("aria-label", name ? name + " (image unavailable)" : "Image unavailable");
    }
    if (!img.parentNode) return;
    img.parentNode.insertBefore(ph, img.nextSibling);
    if (!unmeasured.length) requestAnimationFrame(measureTiles);
    unmeasured.push(ph);
  }
  function measureTiles() {
    var small = unmeasured.splice(0).filter(function (ph) {
      var width = ph.getBoundingClientRect().width;
      return width > 0 && width < 72;
    });
    small.forEach(function (ph) { ph.classList.add("img-fallback-mini"); });
    var flat = small.map(function (ph) { return ph.getBoundingClientRect().height < 16; });
    small.forEach(function (ph, n) {
      if (flat[n]) ph.classList.remove("img-fallback-mini");
      else ph.setAttribute("title", ph.getAttribute("aria-label") || ph.textContent);
    });
  }
  document.addEventListener("error", function (e) { noPicture(e.target); }, true);
  Array.prototype.forEach.call(document.images, function (img) {
    if (img.currentSrc && img.complete && !img.naturalWidth) noPicture(img);
  });

  function reveal() {
    var hash = location.hash;
    if (!hash || hash.length < 2) return;
    var id;
    try { id = decodeURIComponent(hash.slice(1)); } catch (e) { id = hash.slice(1); }
    if (!/^(cat|card)-/.test(id)) return;
    var target = document.getElementById(id);
    if (!target) return;
    for (var d = target.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) d.open = true;
    target.classList.add("target");
    target.scrollIntoView({ block: "center" });
    if (target.tabIndex < 0) target.setAttribute("tabindex", "-1");
    target.focus({ preventScroll: true });
    setTimeout(function () { target.classList.remove("target"); }, 4000);
  }
  window.MtgReveal = reveal;
  window.addEventListener("hashchange", reveal);
  reveal();

  var bar = null;
  function navStart(ms) {
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "navprogress";
      bar.setAttribute("aria-hidden", "true");
      document.body.appendChild(bar);
    }
    document.documentElement.classList.add("navigating");
    clearTimeout(navStart.timer);
    navStart.timer = setTimeout(navEnd, +ms || 20000);
  }
  function navEnd() { document.documentElement.classList.remove("navigating"); }
  window.MtgDropdowns = {
    backLanding: function () { return !!(Layers && Layers.landing()); },
    close: function (d) {
      if (!d || !d.open) return;
      d.removeAttribute("open");
      if (!openMenus().length && layer) { var l = layer; layer = null; Layers.release(l); }
    }
  };
  window.MtgNavStart = navStart;
  function tabStep(e) {
    var bar = e.target.closest("[role=tablist]");
    var column = !!bar && bar.getAttribute("aria-orientation") === "vertical";
    if (e.key === "ArrowRight" || (column && e.key === "ArrowDown")) return 1;
    if (e.key === "ArrowLeft" || (column && e.key === "ArrowUp")) return -1;
    return 0;
  }
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    var t = e.target instanceof Element ? e.target.closest("[role=tablist] [role=tab]") : null;
    var d = t ? tabStep(e) : 0;
    if (!d) return;
    e.preventDefault();
    var tabs = Array.prototype.filter.call(t.closest("[role=tablist]").querySelectorAll("[role=tab]"), function (o) { return !o.disabled; });
    var n = tabs[(tabs.indexOf(t) + d + tabs.length) % tabs.length];
    n.click();
    n.focus();
  });
  document.addEventListener("click", function (e) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target instanceof Element ? e.target.closest("a[href]") : null;
    if (!a || (a.target && a.target !== "_self") || a.hasAttribute("download")) return;
    var url;
    try { url = new URL(a.href, location.href); } catch (err) { return; }
    if (url.origin !== location.origin || !/^https?:$/.test(url.protocol)) return;
    if (url.pathname === location.pathname && url.search === location.search) return;
    if (/\.[A-Za-z0-9]{2,8}$/.test(url.pathname)) return;
    setTimeout(function () { if (!e.defaultPrevented) navStart(); }, 0);
  });
  window.addEventListener("pageshow", function (e) { if (e.persisted) navEnd(); });

  var late = document.querySelector("[data-late]");
  if (late) {
    var lateTries = 0;
    var lateWait = function () {
      fetch(late.getAttribute("data-late"), { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } })
        .then(function (r) {
          if (r.status === 202 && ++lateTries < 10) { lateWait(); return; }
          location.replace(late.getAttribute("data-href"));
        })
        .catch(function () {
          if (++lateTries < 4) { setTimeout(lateWait, 2000); return; }
          var note = late.querySelector(".late-note");
          if (note) note.textContent = "The gateway can't be reached right now.";
          var again = document.createElement("a");
          again.className = "btn";
          again.href = late.getAttribute("data-href");
          again.textContent = "Try again";
          late.appendChild(again);
        });
    };
    lateWait();
  }

  var check = document.querySelector("[data-check]");
  if (check) {
    fetch(check.getAttribute("data-check"), { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (d) {
        var reload = check.getAttribute("data-reload") === "1";
        if (d.changed && reload) { location.replace(location.href); return; }
        if (d.changed) {
          check.textContent = "This deck changed on Archidekt. ";
          var show = document.createElement("a");
          show.className = "btn";
          show.href = location.href;
          show.textContent = "Show the changes";
          check.appendChild(show);
        } else if (d.failed) {
          check.className += " warn";
          check.textContent = check.getAttribute("data-failed");
        } else {
          check.hidden = true;
          return;
        }
        check.hidden = false;
      })
      .catch(function () { check.hidden = true; });
  }

  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
  }

  document.addEventListener("change", function (e) {
    var d = e.target && e.target.closest ? e.target.closest("details.pickm") : null;
    if (!d || d.closest(".spanel")) return;
    var v = d.querySelector(".v");
    if (!v) return;
    var picked = Array.prototype.map.call(d.querySelectorAll("input:checked"), function (i) {
      return (i.parentNode.textContent || "").trim();
    });
    v.textContent = picked.length ? picked.join(", ") : d.getAttribute("data-none") || "";
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    var d = e.target && e.target.closest ? e.target.closest("details.pickm[open]") : null;
    if (!d || d.closest(".spanel")) return;
    e.preventDefault();
    e.stopPropagation();
    d.open = false;
    var b = d.querySelector("summary");
    if (b) b.focus();
  }, true);

  var EVEN_ROWS = ".banner .controls .primary, .ui-head.phead > .acts, .rv-page .rv-acts, .rv-page .ig-actions.two, .mm-acts, .spanel .srow, .spanel .colors .in, .gf-controls, main form.bn-tools, .statctl > .ui-chips, [data-even-rows]";
  function rowItems(row) {
    var out = [];
    var kids = Array.prototype.slice.call(row.children);
    if (row.matches(".turned")) kids.sort(function (a, b) { return a.__place - b.__place; });
    kids.forEach(function (c) {
      var cs = getComputedStyle(c);
      if (cs.display === "contents") { out = out.concat(rowItems(c)); return; }
      if (cs.display === "none" || cs.position === "absolute" || cs.position === "fixed" || !c.getClientRects().length) return;
      if (cs.flexBasis === "100%") return;
      out.push(c);
    });
    return out;
  }
  function ownWidth(c) {
    var els = [c].concat(Array.prototype.slice.call(c.children));
    var keep = els.map(function (e) { return e.getAttribute("style"); });
    els.forEach(function (e) { e.style.setProperty("white-space", "nowrap", "important"); });
    c.style.setProperty("width", "max-content", "important");
    c.style.setProperty("max-width", "none", "important");
    c.style.setProperty("min-width", "0", "important");
    c.style.setProperty("flex", "none", "important");
    var w = c.getBoundingClientRect().width;
    els.forEach(function (e, i) { if (keep[i] === null) e.removeAttribute("style"); else e.setAttribute("style", keep[i]); });
    return w;
  }
  function evenRow(row) {
    row.classList.remove("even-rows", "fill-lines", "grow-lines");
    row.style.removeProperty("--even-cols");
    Array.prototype.forEach.call(row.querySelectorAll(".even-span"), function (c) { c.classList.remove("even-span"); });
    var rcs0 = getComputedStyle(row);
    if (rcs0.display !== "flex" || rcs0.flexDirection.indexOf("column") === 0) return;
    var items = rowItems(row);
    if (items.length < 2) return;
    var found = [];
    items.forEach(function (c) {
      var r = c.getBoundingClientRect(), hit = null;
      found.forEach(function (l) {
        if (!hit && Math.min(l.b, r.bottom) - Math.max(l.t, r.top) > Math.min(l.h, r.height) * 0.5) hit = l;
      });
      if (hit) hit.n++;
      else found.push({ t: r.top, b: r.bottom, h: r.height, n: 1 });
    });
    var own = items.map(ownWidth), widest = Math.max.apply(null, own);
    var size = items.filter(function (c) { return c.matches(".gf-size"); })[0], wide = size ? own[items.indexOf(size)] : 0;
    var plain = size ? Math.max.apply(null, own.filter(function (w, i) { return items[i] !== size; })) : widest;
    var squeezed = items.some(function (c, i) {
      return c.matches("a, button, summary, .btn") && c.getBoundingClientRect().width + 1 < own[i];
    });
    if (found.length < 2 && !squeezed) return;
    var cs = getComputedStyle(row);
    var gap = parseFloat(cs.columnGap) || 0;
    var room = row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    if (row.matches(".ui-head.phead > .acts")) {
      var hcs = getComputedStyle(row.parentElement);
      room = row.parentElement.clientWidth - parseFloat(hcs.paddingLeft) - parseFloat(hcs.paddingRight);
    }
    var two = Math.floor((room + gap) / (plain + gap) + 0.001);
    if (size && plain < wide && two > 1 && (room - gap * (Math.min(two, items.length - 1) - 1)) / Math.min(two, items.length - 1) < wide) {
      items.splice(items.indexOf(size), 1);
      widest = plain;
    } else size = null;
    var cols = Math.max(1, Math.min(items.length, Math.floor((room + gap) / (widest + gap) + 0.001)));
    if (cols < 2) { row.classList.add("fill-lines"); return; }
    var lines = Math.ceil(items.length / cols);
    cols = Math.ceil(items.length / lines);
    row.style.setProperty("--even-cols", String(cols));
    row.classList.add("even-rows");
    if (items.length % cols === 1) items[items.length - 1].classList.add("even-span");
    if (size) size.classList.add("even-span");
    Array.prototype.forEach.call(row.children, function (c) {
      if (getComputedStyle(c).flexBasis === "100%") c.classList.add("even-span");
    });
  }
  var WHOLE = ".deckview .addcat";
  function wholeWords(b) {
    b.classList.remove("whole-span");
    if (!b.getClientRects().length) return;
    if (ownWidth(b) > b.getBoundingClientRect().width + 1) b.classList.add("whole-span");
  }
  function overlaps(a, b) {
    var p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
    return p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 1 && q.top < p.bottom - 1;
  }
  if (window.ResizeObserver) {
    var evenRO = new ResizeObserver(function (entries) {
      var rows = [];
      entries.forEach(function (e) {
        var r = e.target.matches(EVEN_ROWS) ? e.target : e.target.querySelector(EVEN_ROWS);
        if (r && rows.indexOf(r) < 0) rows.push(r);
      });
      rows.forEach(evenRow);
    });
    var wideRO = new ResizeObserver(function (entries) {
      entries.forEach(function (e) {
        Array.prototype.forEach.call(e.target.querySelectorAll(WHOLE), wholeWords);
      });
    });
    var watchRows = function () {
      Array.prototype.forEach.call(document.querySelectorAll(EVEN_ROWS), function (row) {
        if (row.__evenWatched) return;
        row.__evenWatched = true;
        evenRO.observe(row);
        if (row.parentElement) evenRO.observe(row.parentElement);
        evenRow(row);
      });
      Array.prototype.forEach.call(document.querySelectorAll(WHOLE), function (b) {
        var box = b.parentElement;
        if (!box || box.__wideWatched) return;
        box.__wideWatched = true;
        wideRO.observe(box);
        wholeWords(b);
      });
    };
    watchRows();
    document.addEventListener("mtg:full-words", function (e) {
      var rows = [];
      (e.detail || []).forEach(function (el) {
        var row = el && el.closest(EVEN_ROWS);
        if (row && rows.indexOf(row) < 0) rows.push(row);
      });
      rows.forEach(evenRow);
    });
    document.addEventListener("DOMContentLoaded", watchRows);
    window.addEventListener("load", watchRows);
  }
})();

(function () {
  "use strict";
  var ONCE = ["ok", "err", "done", "deleted", "saved"];
  if (!window.URLSearchParams) return;
  var q = new URLSearchParams(location.search);
  var had = ONCE.filter(function (k) { return q.has(k); });
  if (!had.length) return;
  var how = "";
  try {
    var nav = performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
    how = nav ? nav.type : (performance.navigation && performance.navigation.type === 1 ? "reload" : "");
  } catch (e) { how = ""; }
  if (how === "reload" || how === "back_forward") {
    ONCE.forEach(function (k) { q.delete(k); });
    var s = q.toString();
    location.replace(location.pathname + (s ? "?" + s : "") + location.hash);
    return;
  }
  function closeable() {
    var main = document.querySelector("main") || document.body;
    Array.prototype.forEach.call(main.querySelectorAll(".notice[role=status], .notice[role=alert]"), function (n) {
      if (n.querySelector(":scope > .close, :scope > .nx, :scope > form.nx, [data-dismiss]") ||
          n.hasAttribute("data-dismissable") || n.closest(".mtgbox")) return;
      n.classList.add("once");
      var x = document.createElement("button");
      x.type = "button";
      x.className = "close icon-only";
      x.setAttribute("aria-label", "Dismiss");
      x.title = "Dismiss";
      x.addEventListener("click", function () { n.remove(); });
      n.appendChild(x);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", closeable);
  else closeable();
})();

(function () {
  "use strict";
  var PLACE = ".cardgrid .pic, .deckview .c, .gf-card, .pptile .ppimg, .pppreview .ppbig, .cardview .pane, .watch-page .w-t .thumb";
  var STEPS = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.2, 1.45, 1.75, 2.1, 2.6, 3.2];
  var PLAIN = STEPS.indexOf(1);
  var seen = new Set(), all = new Set(), queued = false;
  function squeezed(name) {
    var words = name.textContent.trim().split(/\s+/).length;
    var lines = Math.round(name.offsetHeight / (parseFloat(getComputedStyle(name).lineHeight) || 1e6));
    return lines >= 3 && words / lines < 2;
  }
  function tall(box) { return box.scrollHeight > box.clientHeight + 1; }
  function wider(box) {
    var room = box.clientWidth - parseFloat(getComputedStyle(box).paddingLeft) - parseFloat(getComputedStyle(box).paddingRight);
    return Array.prototype.some.call(box.querySelectorAll(":scope > .nm"), function (name) { return name.offsetWidth > room + 1; });
  }
  function counted(box) {
    var count = box.parentElement.querySelector(":scope > .qty:not([hidden])");
    if (!count) return false;
    var c = count.getBoundingClientRect(), range = document.createRange();
    return Array.prototype.some.call(box.querySelectorAll(".nm"), function (name) {
      range.selectNodeContents(name);
      return Array.prototype.some.call(range.getClientRects(), function (line) {
        return (line.left - c.left) / c.width + (line.top - c.top) / c.height < 0.95;
      });
    });
  }
  function marked(box) {
    if (box.closest(".deckview.stacks")) return false;
    if (box.matches(".img-fallback") && counted(box)) return true;
    var marks = box.parentElement.querySelectorAll(":scope > :is(.owned, .finish, .tagdot, .custom-badge)");
    return Array.prototype.some.call(marks, function (mark) {
      var m = mark.getBoundingClientRect();
      return Array.prototype.some.call(box.querySelectorAll(".nm, .ty, .pip"), function (part) {
        var range = document.createRange();
        range.selectNodeContents(part);
        var t = part.matches(".pip") ? part.getBoundingClientRect() : range.getBoundingClientRect();
        return t.width && m.width && t.left < m.right && m.left < t.right && t.top < m.bottom && m.top < t.bottom;
      });
    });
  }
  function shown(box) { return box.getBoundingClientRect().width / box.offsetWidth; }
  function parted(text, room) {
    var words = /\S+/g, word, range = document.createRange();
    function wide(sum, line) { return sum + line.width; }
    while ((word = words.exec(text.data))) {
      if (!/[^-\u2011][-\u2011][^-\u2011]/.test(word[0])) continue;
      range.setStart(text, word.index);
      range.setEnd(text, word.index + word[0].length);
      if (Array.prototype.reduce.call(range.getClientRects(), wide, 0) > room * 0.95) return true;
    }
    return false;
  }
  function split(box) {
    var walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), text;
    while ((text = walk.nextNode())) {
      if (!text.nodeValue.trim()) continue;
      var part = text.parentElement;
      while (part !== box && getComputedStyle(part).display === "inline") part = part.parentElement;
      var css = getComputedStyle(part), edge = part.getBoundingClientRect(), range = document.createRange();
      var shown = part.offsetWidth ? edge.width / part.offsetWidth : 1;
      range.selectNodeContents(text);
      var room = edge.width - (parseFloat(css.paddingLeft) + parseFloat(css.paddingRight)) * shown;
      if (range.getBoundingClientRect().width > room + 0.01 || parted(text, room)) return true;
    }
    return Array.prototype.some.call(box.querySelectorAll(".nm"), function (name) {
      return name.parentElement.querySelector(":scope > .mana") && squeezed(name);
    });
  }
  function broken(box) {
    var walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT), range = document.createRange(), text;
    while ((text = walk.nextNode())) {
      for (var words = /\S+/g, word; (word = words.exec(text.data));) {
        if (/[-\u2011\u00ad]/.test(word[0])) continue;
        range.setStart(text, word.index);
        range.setEnd(text, word.index + word[0].length);
        var tops = Array.prototype.map.call(range.getClientRects(), function (q) { return q.top; });
        if (tops.length > 1 && Math.max.apply(null, tops) - Math.min.apply(null, tops) > 2) return true;
      }
    }
    return false;
  }
  function fit() {
    queued = false;
    var root = parseFloat(getComputedStyle(document.documentElement).fontSize);
    var first = root > 14.5 ? 0 : PLAIN, last = first ? PLAIN : STEPS.length - 1, step = first, left = [], unfit;
    (first ? seen : all).forEach(function (box) {
      if (!box.isConnected) { seen.delete(box); all.delete(box); return; }
      var key = [root, box.parentElement.clientWidth, box.textContent, box.querySelectorAll(".wide-word").length].join("|");
      if (box.clientWidth && box.fitKey !== key) { box.fitKey = key; left.push(box); }
    });
    if (!left.length) return;
    function size(box, to) {
      if (to === PLAIN) box.style.removeProperty("--words"); else box.style.setProperty("--words", STEPS[to]);
    }
    if (last !== PLAIN) {
      left.forEach(function (box) { box.classList.add("words-try"); size(box, PLAIN); });
      left.forEach(function (box) { box.least = Math.min(1, shown(box) * root / 14) * 14 / root - 0.01; });
      unfit = left;
      [1, 0.7, 0.4, 0].forEach(function (clear) {
        var open = unfit, small = [];
        for (step = 0; step <= last && open.length; step++) {
          open.forEach(function (box) { size(box, step); });
          if (clear) open = open.filter(function (box) { return shown(box) >= box.least * clear || !small.push(box); });
          open = open.filter(function (box) { return tall(box) || wider(box) || split(box) || (clear && marked(box)); });
        }
        unfit = small.concat(open);
      });
      left.forEach(function (box) { box.classList.remove("words-try"); });
      left = unfit;
    }
    for (step = PLAIN; step < STEPS.length && left.length; step++) {
      left.forEach(function (box) { size(box, step); });
      left = left.filter(function (box) { return tall(box) || wider(box) || broken(box); });
    }
    level();
    document.dispatchEvent(new Event("mtg:words-fit"));
  }
  function level() {
    Array.prototype.forEach.call(document.querySelectorAll(".deckview.scroll .cards"), function (row) {
      var boxes = Array.prototype.filter.call(row.querySelectorAll(".ph"), function (b) { return all.has(b) && b.fitKey; });
      var words = boxes.map(function (b) { return parseFloat(b.style.getPropertyValue("--words")) || 1; });
      var most = Math.max.apply(null, words.filter(function (w) { return w <= 1; }).concat(0));
      boxes.forEach(function (b, i) {
        if (words[i] < most) { if (most === 1) b.style.removeProperty("--words"); else b.style.setProperty("--words", most); }
      });
    });
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(fit); } }
  if (!window.IntersectionObserver || !window.ResizeObserver) return;
  var near = new IntersectionObserver(function (list) {
    list.forEach(function (one) { if (one.isIntersecting) seen.add(one.target); else seen.delete(one.target); });
    later();
  }, { rootMargin: "400px" });
  var sizes = new ResizeObserver(later);
  function find() {
    Array.prototype.forEach.call(document.querySelectorAll(".ph"), function (box) {
      if (all.has(box) || !box.parentElement.matches(PLACE)) return;
      all.add(box);
      near.observe(box);
      sizes.observe(box.parentElement);
    });
  }
  Array.prototype.forEach.call(document.querySelectorAll(".lbl-em"), function (one) { sizes.observe(one); });
  find();
  later();
  new MutationObserver(function (list) {
    if (list.some(function (m) { return m.addedNodes.length; })) { find(); later(); }
  }).observe(document.body, { childList: true, subtree: true });
  document.addEventListener("mtg:wide-word", later);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () {
    all.forEach(function (box) { box.fitKey = ""; });
    later();
  });
})();

(function () {
  "use strict";
  if (!window.ResizeObserver || !window.navigation || !window.navigation.currentEntry) return;
  var KEY = "mtg_place", MOST = 40, AFTER = 600, seen = 0, fresh = 0, want = null, loaded = false;
  var here = window.navigation.currentEntry.key;
  function read() {
    try { return JSON.parse(sessionStorage.getItem(KEY)) || []; } catch (e) { return []; }
  }
  function look() {
    var now = document.documentElement.scrollHeight;
    if (now === seen) return;
    seen = now;
    fresh += 1;
    requestAnimationFrame(function () { requestAnimationFrame(function () { fresh -= 1; }); });
  }
  function away() { return Math.abs(window.scrollY - want[1]) >= 1; }
  function put() {
    look();
    if (window.MtgStill === false) want = null;
    if (want && window.MtgStill && Math.abs(seen - want[2]) <= 1 && away())
      window.scrollTo({ top: want[1], behavior: "instant" });
  }
  function moved() {
    look();
    if (!want || !loaded || !away()) return;
    if (fresh) put(); else want = null;
  }
  window.addEventListener("pagehide", function () {
    var me = window.navigation.currentEntry, key = me ? me.key : here;
    var rows = read().filter(function (r) { return r[0] !== key; });
    if (window.scrollY) rows.push([key, window.scrollY, seen, window.innerWidth]);
    try {
      if (rows.length) sessionStorage.setItem(KEY, JSON.stringify(rows.slice(-MOST)));
      else sessionStorage.removeItem(KEY);
    } catch (e) { return; }
  });
  function start() {
    new ResizeObserver(put).observe(document.body, { box: "border-box" });
    window.addEventListener("scroll", moved, { passive: true });
    put();
  }
  var nav = performance.getEntriesByType("navigation")[0];
  if (nav && (nav.type === "reload" || nav.type === "back_forward")) {
    want = read().filter(function (r) { return r[0] === here && r[1] && r[3] === window.innerWidth; })[0] || null;
  }
  if (want) window.addEventListener("load", function () {
    requestAnimationFrame(function () {
      put();
      requestAnimationFrame(function () { loaded = true; });
    });
    setTimeout(function () {
      var idle = window.requestIdleCallback || setTimeout;
      idle(function () { put(); want = null; });
    }, AFTER);
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
