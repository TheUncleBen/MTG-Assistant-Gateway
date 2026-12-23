// Loaded on every gateway page (theme.render).
// 1. A button that submits a form shows a busy state at once (aria-busy, styled in theme.py), and
//    a second press of the same form while it is sending is ignored, so a slow Apply or Create
//    never looks dead and never sends twice. Forms a page script handles itself (it calls
//    preventDefault) are left to that script.
// 2. Dropdown menus (details.dd: the account menu, a deck's More menu) close on a tap or click
//    anywhere outside them, on Escape, and on the Back button on phones, so one open menu never
//    has to be dismissed by finding its own button again.
// 3. Registers the gateway's service worker (/sw.js), which never caches a page: it only answers
//    with a plain "you're offline" page when a page can't be reached at all.
(function () {
  "use strict";
  var RESET_MS = 10000; // a download or a slow answer: allow another press after this long
  var LONG_RESET_MS = 120000; // a button with data-busy-label runs long (the deck simulation)

  function unbusy(button) {
    button.removeAttribute("aria-busy");
    if (button.dataset.busyRestore !== undefined) {
      button.disabled = false;
      var label = button.querySelector(".busy-label");
      if (label) label.textContent = button.dataset.busyRestore;
      delete button.dataset.busyRestore;
    }
  }
  function clear(form) {
    delete form.dataset.sending;
    var busy = form.querySelectorAll("[aria-busy=true]");
    for (var i = 0; i < busy.length; i++) unbusy(busy[i]);
    var outside = form.id ? document.querySelectorAll("[form='" + form.id + "'][aria-busy=true]") : [];
    for (var j = 0; j < outside.length; j++) unbusy(outside[j]);
  }
  // A button with data-busy-text says what it is doing ("Signing out…") and locks itself after the
  // form has been handed to the browser (next tick, so its own name=value still posts).
  // data-busy-label is the same for a long run (the deck simulation): the busy state lasts longer.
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
      // a button with an icon carries its words in a span of their own (Sign out)
      if (node.nodeType === 1 && node.tagName === "SPAN" && node.textContent.trim()) {
        label = node;
        label.classList.add("busy-label");
        break;
      }
    }
    if (!label) return;
    button.dataset.busyRestore = label.textContent;
    label.textContent = text;
    setTimeout(function () { button.disabled = true; }, 0);
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!(form instanceof HTMLFormElement) || e.defaultPrevented) return;
    if (form.dataset.sending) {
      e.preventDefault();
      return;
    }
    form.dataset.sending = "1";
    var button = e.submitter;
    if (button && button.tagName === "BUTTON") { button.setAttribute("aria-busy", "true"); busyText(button); }
    setTimeout(function () { clear(form); }, button && button.dataset && button.dataset.busyLabel ? LONG_RESET_MS : RESET_MS);
  });

  // Coming back with the Back button restores the page from memory, or from the browser's cache
  // as it was: nothing is sending any more, and the page was drawn with the look of its time.
  // After Theme changed on Account the theme is put right in place; after Layout changed (the
  // viewport itself) the page is read again.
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
  // a menu stays open only while the focus is in it: Tab out of it (or a focus put anywhere
  // else) closes it, as the shared menu does (static/cardmenu.js; audit F-13)
  document.addEventListener("focusin", function (e) {
    var open = openMenus();
    for (var i = 0; i < open.length; i++) if (!open[i].contains(e.target)) open[i].removeAttribute("open");
  });
  // An open drop-down is a layer (static/layers.js): on a phone (and in the app) Back closes the
  // menu instead of leaving the page, over the one history entry every layer shares where the
  // browser needs one. The menus open one at a time, so one layer stands for "a menu is open".
  var Layers = window.MtgLayers, layer = null;
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!(d instanceof HTMLDetailsElement) || !d.classList.contains("dd")) return;
    if (d.open) {
      closeMenus(d);
      keepOnScreen(d);
      if (!layer && Layers) layer = Layers.open({ name: "dropdown", close: function () { layer = null; closeMenus(null); } });
    } else {
      var m = d.querySelector(":scope > .menu");
      if (m) { m.style.left = ""; m.style.right = ""; }
      if (!openMenus().length && layer) { var l = layer; layer = null; Layers.release(l); }
    }
  }, true);
  // the window grown (or shrunk) past the width a menu is drawn at, its button hidden now: the
  // menu closes, so its layer and history entry never outlive what the screen shows
  window.addEventListener("resize", function () {
    openMenus().forEach(function (d) {
      var sm = d.querySelector(":scope > summary");
      if (sm && !sm.getClientRects().length) d.removeAttribute("open");
    });
  });
  // A menu panel hangs from one edge of its button: the right edge usually, the left edge for
  // the deck page's More menu (.menu.left). Near the matching edge of the window (the first
  // card of a grid, a row's menu on a phone, More at 720 px) part of it would be off screen.
  // The panel is moved back inside, with an 8px margin, whichever edge it hangs from: its
  // used left offset (what the stylesheet's left or right resolved to) plus the shift becomes
  // an explicit left, so no knowledge of the anchor is needed. (Not a transform: Chrome's
  // mobile layout still counts a translated panel's old place as page width.) The move is
  // undone when the menu closes.
  function keepOnScreen(d) {
    var menu = d.querySelector(":scope > .menu");
    if (!menu || menu.classList.contains("sheet")) return;
    menu.style.left = ""; menu.style.right = "";
    var r = menu.getBoundingClientRect(), vw = document.documentElement.clientWidth, shift = 0;
    if (r.left < 8) shift = 8 - r.left;
    else if (r.right > vw - 8) shift = (vw - 8) - r.right;
    if (shift) {
      menu.style.left = (parseFloat(getComputedStyle(menu).left) || 0) + shift + "px";
      menu.style.right = "auto";
    }
  }

  // Inside the Android app: the account menu's App section calls the app through window.MtgNative
  // (the server renders those buttons from the app's user agent; the class is also set here in
  // case a proxy rewrote the user agent).
  // The app's methods are called on window.MtgNative itself: Android's bridge refuses a method
  // called on anything else (a copy in a variable called on its own does nothing at all).
  // data-native-arg, when present, is passed as the one argument.
  if (window.MtgNative) {
    var nativeApp = window.MtgNative;
    var callNative = function (name, el) {
      var arg = el.getAttribute("data-native-arg");
      return arg === null ? nativeApp[name]() : nativeApp[name](arg);
    };
    document.body.classList.add("app");
    // An app older than this page has no such action: leave its button out rather than show a dead one.
    var actions = document.querySelectorAll("[data-native]");
    for (var k = 0; k < actions.length; k++) {
      if (typeof nativeApp[actions[k].getAttribute("data-native")] !== "function") actions[k].setAttribute("hidden", "");
    }
    // A box whose parts depend on the app's state (the Notifications card's "this phone" part):
    // data-native-state names the method that returns it; only the children whose
    // data-native-show matches are shown.
    var stateBoxes = document.querySelectorAll("[data-native-state]");
    for (var q = 0; q < stateBoxes.length; q++) {
      var box = stateBoxes[q], method = box.getAttribute("data-native-state"), now = "";
      if (typeof nativeApp[method] === "function") { try { now = String(callNative(method, box)); } catch (err) { now = ""; } }
      var parts = box.querySelectorAll("[data-native-show]");
      for (var p = 0; p < parts.length; p++) {
        if (parts[p].getAttribute("data-native-show").split(" ").indexOf(now) < 0) parts[p].setAttribute("hidden", "");
        else parts[p].removeAttribute("hidden");
      }
      // A row drawn hidden (data-native-row) shows once the app answered: an older app, without
      // the method, leaves it out rather than show an empty row.
      if (box.hasAttribute("data-native-row") && now) box.removeAttribute("hidden");
      // Just saved with notifications on (?connect=1): press the connect button once for the person.
      var auto = box.querySelector("[data-native-auto]");
      if (auto && !auto.closest("[hidden]") && /[?&]connect=1(&|$)/.test(location.search)) {
        try { history.replaceState(null, "", location.pathname + location.search.replace(/([?&])connect=1(&|$)/, "$1").replace(/[?&]$/, "") + location.hash); } catch (err) { /* keep the address */ }
        try { callNative(auto.getAttribute("data-native"), auto); } catch (err) { /* older app */ }
      }
    }
    document.addEventListener("click", function (e) {
      var b = e.target instanceof Element ? e.target.closest("[data-native]") : null;
      if (!b) return;
      var name = b.getAttribute("data-native");
      if (typeof nativeApp[name] === "function") { e.preventDefault(); closeMenus(null); try { callNative(name, b); } catch (err) { /* older app */ } }
    });
  } else {
    var nativeOnly = document.querySelectorAll("[data-native]");
    for (var n = 0; n < nativeOnly.length; n++) nativeOnly[n].setAttribute("hidden", "");
  }

  // 4. Shared text helpers for every page script (deck.js, scan.js, collection.js): one date
  //    format in the viewer's own time zone and locale, and real plurals.
  var MtgText = {
    when: function (value, timeOnly) {
      var d = value instanceof Date ? value : new Date(value);
      if (isNaN(d)) return "";
      try {
        return timeOnly ? d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
          : d.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
      } catch (e) { return d.toISOString().slice(0, 16).replace("T", " "); }
    },
    // The UI standard's one list date (ui.when_text is its twin on the server): "just now",
    // "40 min ago", "2 h ago", "1 day ago" up to "7 days ago", then "Oct 12" in the viewer's own
    // time zone, with the year only when it isn't this year.
    rel: function (value, now) {
      var d = value instanceof Date ? value : new Date(value);
      if (isNaN(d)) return "";
      var n = now instanceof Date ? now : new Date(now === undefined ? Date.now() : now);
      var age = Math.floor((n.getTime() - d.getTime()) / 1000);
      if (age < 60) return "just now";
      if (age < 3600) return Math.floor(age / 60) + " min ago";
      if (age < 86400) return Math.floor(age / 3600) + " h ago";
      if (age <= 7 * 86400) { var days = Math.floor(age / 86400); return days + (days === 1 ? " day ago" : " days ago"); }
      var opts = { month: "short", day: "numeric" };
      if (d.getFullYear() !== n.getFullYear()) opts.year = "numeric";
      try { return d.toLocaleDateString(undefined, opts); } catch (e) { return d.toISOString().slice(0, 10); }
    },
    plural: function (n, word, pluralWord) {
      var num = Number(n);
      return (isNaN(num) ? n : num.toLocaleString()) + " " + (num === 1 ? word : (pluralWord || word + "s"));
    }
  };
  window.MtgText = MtgText;
  // The lists that group and filter by day ("Today", "Yesterday", the When filters) are worked out
  // on the server, which knows only UTC: the page tells it how far this clock is from UTC (mtg_tzo,
  // minutes east) and the time zone's name (mtg_tz, "America/New_York": a past entry from the other
  // side of a clock change is then grouped by its own day's offset; localday.py). A page that shows
  // days is loaded once more when the server's days were not these, so the first History of a new
  // browser, and the first one after the clocks change, are right too.
  (function () {
    try {
      var east = String(-new Date().getTimezoneOffset());
      var zone = "";
      try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { /* none */ }
      if (!/^[A-Za-z0-9_+\/-]{1,64}$/.test(zone)) zone = "";
      var had = (document.cookie.match(/(?:^|; )mtg_tzo=(-?\d+)/) || [])[1];
      var hadZone = (document.cookie.match(/(?:^|; )mtg_tz=([^;]*)/) || [])[1] || "";
      if (had === east && hadZone === zone) return;
      var tail = "; path=/; max-age=31536000; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
      document.cookie = "mtg_tzo=" + east + tail;
      if (zone) document.cookie = "mtg_tz=" + zone + tail;
      else if (hadZone) document.cookie = "mtg_tz=; path=/; max-age=0";
      // without either cookie the server used UTC: right for a zone at UTC+0 all year
      var year = new Date().getFullYear();
      var seasons = new Date(year, 0, 1).getTimezoneOffset() || new Date(year, 6, 1).getTimezoneOffset();
      var key = east + " " + zone;
      if ((east !== "0" || had || hadZone || seasons) && document.querySelector("[data-local-days]") &&
          window.sessionStorage && sessionStorage.getItem("mtg_tzo_reload") !== key &&
          document.cookie.indexOf("mtg_tzo=" + east) >= 0) {
        sessionStorage.setItem("mtg_tzo_reload", key);
        location.reload();
      }
    } catch (e) { /* no cookies or storage: days stay UTC days */ }
  })();
  // Every <time datetime> the server rendered in UTC is shown in the viewer's time zone.
  // data-fmt=rel (ui.when): the list date, with the full local date and time as its tooltip,
  // kept current while the page stays open.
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
      if (shown && rel[r].textContent !== shown) rel[r].textContent = shown;
      if (full) rel[r].setAttribute("title", full);
    }
  }
  relTimes();
  window.MtgText.refreshTimes = relTimes;
  if (document.querySelector("time[data-fmt=rel]")) setInterval(relTimes, 60000);
  // A list's filter applies as soon as it changes (ui.toolbar; a Search button without scripts).
  document.addEventListener("change", function (e) {
    var sel = e.target;
    if (!(sel instanceof HTMLSelectElement) || !sel.form || !sel.form.classList.contains("ui-tools")) return;
    if (sel.form.requestSubmit) sel.form.requestSubmit(); else sel.form.submit();
  });
  // Esc closes an item's side panel (ui.side_panel) as its × does, when nothing else is open.
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    var close = document.querySelector(".ui-split.with-panel .ui-drawer .close");
    if (!close || !close.offsetParent) return;
    if (document.querySelector("details[open].dd, [aria-expanded=true], dialog[open], .mtgbox-scrim")) return;
    close.click();
  });
  // "1 card" / "7 cards" next to a number field: the word follows the value (the odds form).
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

  // 5. A card image that cannot be loaded (Scryfall down, an old link) shows the card's name on a
  //    plain tile instead of the browser's broken-image glyph. Inline onerror handlers are not
  //    allowed by the pages' script policy, so the error is caught here, on its way up.
  //    The tile takes the picture's own classes, so it lands in the picture's place and size in
  //    a row or grid (an editor row's 40 px thumbnail stays a 40 px cell, never an extra one);
  //    a tile too small for words is the plain tile a row without a picture shows, its name
  //    kept for screen readers and as a tooltip.
  document.addEventListener("error", function (e) {
    var img = e.target;
    if (!(img instanceof HTMLImageElement) || img.classList.contains("img-broken")) return;
    if (img.closest(".topbar") || img.classList.contains("av")) return;
    var own = img.className;
    img.classList.add("img-broken");
    var ph = document.createElement("span");
    ph.className = (own ? own + " " : "") + "ph img-fallback";
    // a decorative picture names its card through data-name or the card it stands in (data-card),
    // so its stand-in shows the name as every other stand-in does, never "Image unavailable"
    // beside named ones (loop pass 4, settled item 50: "Delver")
    var holder = img.closest("[data-card]");
    var name = img.getAttribute("alt") || img.getAttribute("title") || img.getAttribute("data-name") ||
      (holder ? holder.getAttribute("data-card") : "") || "";
    // a decorative picture (alt="": the card's name is already in its row) stays silent for
    // screen readers when it fails too; one with a real alt keeps that name
    var decorative = img.hasAttribute("alt") && !img.getAttribute("alt").trim();
    ph.textContent = name || "Image unavailable";
    if (decorative) {
      ph.setAttribute("aria-hidden", "true");
    } else {
      ph.setAttribute("role", "img");
      ph.setAttribute("aria-label", name ? name + " (image unavailable)" : "Image unavailable");
    }
    if (!img.parentNode) return;
    img.parentNode.insertBefore(ph, img.nextSibling);
    // a thumbnail's slot (28-56 px wide in the app's rows) is too narrow for a name; a tile
    // whose size came from its words alone keeps them (it would fold to nothing without)
    if (ph.getBoundingClientRect().width > 0 && ph.getBoundingClientRect().width < 72) {
      ph.classList.add("img-fallback-mini");
      if (ph.getBoundingClientRect().height < 16) ph.classList.remove("img-fallback-mini");
      else ph.setAttribute("title", ph.getAttribute("aria-label") || ph.textContent);
    }
  }, true);

  // 6. A deep link to an element whose id carries a member's text (#cat-Ramp, #card-Sol%20Ring):
  //    the browser cannot always find it, so it is found here, opened and marked for a moment.
  function reveal() {
    var hash = location.hash;
    if (!hash || hash.length < 2) return;
    var id;
    try { id = decodeURIComponent(hash.slice(1)); } catch (e) { id = hash.slice(1); }
    // only the editor's own deep links; plain anchors (the guide's sections) are the browser's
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

  // 7. A tap on a link to another gateway page shows a thin bar along the top at once (styled in
  //    theme.py), so a page that takes a moment to answer never looks like a missed tap. Links a
  //    page script handles itself, new tabs, downloads and anchors on the same page are left alone.
  var bar = null;
  function navStart() {
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "navprogress";
      bar.setAttribute("aria-hidden", "true");
      document.body.appendChild(bar);
    }
    document.documentElement.classList.add("navigating");
    clearTimeout(navStart.timer);
    navStart.timer = setTimeout(navEnd, 20000); // a download or a stopped load: never stuck on
  }
  function navEnd() { document.documentElement.classList.remove("navigating"); }
  window.MtgDropdowns = {
    // true while the layers' own history.back() has not landed yet (static/layers.js)
    backPending: function () { return !!(Layers && Layers.inFlight()); },
    backLanding: function () { return !!(Layers && Layers.landing()); },
    // a menu item that opens a box (static/box.js) closes its menu first, at once (the toggle
    // event, which gives the layer back, comes a task later)
    close: function (d) {
      if (!d || !d.open) return;
      d.removeAttribute("open");
      if (!openMenus().length && layer) { var l = layer; layer = null; Layers.release(l); }
    }
  };
  window.MtgNavStart = navStart;  // a menu link that waits for the menu's Back (static/cardmenu.js)
  document.addEventListener("click", function (e) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target instanceof Element ? e.target.closest("a[href]") : null;
    if (!a || (a.target && a.target !== "_self") || a.hasAttribute("download")) return;
    var url;
    try { url = new URL(a.href, location.href); } catch (err) { return; }
    if (url.origin !== location.origin || !/^https?:$/.test(url.protocol)) return;
    if (url.pathname === location.pathname && url.search === location.search) return; // same page
    if (/\.[A-Za-z0-9]{2,8}$/.test(url.pathname)) return; // a file: export.csv, the skill's zip
    // after the event has run its course: a page script may still take it over
    setTimeout(function () { if (!e.defaultPrevented) navStart(); }, 0);
  });
  // Back to this page from memory (the Back button): nothing is loading any more.
  window.addEventListener("pageshow", function (e) { if (e.persisted) navEnd(); });

  // 8. A page still being read from Archidekt (latepage.py) comes as the site's frame with a
  //    skeleton: wait for the page to finish, then load its address, which the gateway answers
  //    with the finished page. If the wait can't be asked, say so with a button that loads it.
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

  // 9. A deck shown as last read while the gateway reads it again (deckpage.deck_check_html):
  //    after a Reload, a deck that changed is loaded again at once; on another view the strip
  //    offers the changes. When Archidekt could not be asked, the strip says how old the copy is.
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

  // A pick-several list outside a search panel (a package's Intended formats: deck_extras.py) shows
  // what is picked on its button, as the panel's do (static/searchpanel.js); Esc closes it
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

  // Rows of buttons that wrap never leave one alone on its last line (audit AU2: at 600 px the deck
  // page's More and a report's Delete… sat by themselves under three buttons). Laid out as they
  // are, a row whose last line holds less than half of its first becomes an even grid: four
  // buttons two and two. Measured again whenever the row's room or its text size changes. A row
  // that is a grid of its own (the deck page's buttons on a phone) is left as it is. (A chart's
  // controls too: Colors' Bar / Pie switch and its Lands only, which wrapped to a line of its own
  // with the switch alone above it at 200% on a phone; loop pass 5, P19, UI-STANDARD Rows of
  // controls "never leaves one control alone with empty space beside it".)
  var EVEN_ROWS = ".banner .controls .primary, .ui-head.phead > .acts, .rv-page .rv-acts, .rv-page .ig-actions.two, .mm-acts, .spanel .srow, .spanel .colors .in, .gf-controls, .mtgbox .acts, main form.bn-tools, .statctl > .ui-chips, [data-even-rows]";
  function rowItems(row) {
    var out = [];
    Array.prototype.forEach.call(row.children, function (c) {
      var cs = getComputedStyle(c);
      if (cs.display === "contents") { out = out.concat(rowItems(c)); return; }
      if (cs.display === "none" || cs.position === "absolute" || cs.position === "fixed" || !c.getClientRects().length) return;
      // a piece given a line of its own (flex-basis 100%: Goldfish's card size on a phone) keeps it
      if (cs.flexBasis === "100%") return;
      out.push(c);
    });
    return out;
  }
  // a piece's own width with its words on one line (a button grown by its row, or squeezed by it,
  // measured as itself)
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
  // A row that wraps is laid out as even lines (loop pass 2, Q6; UI-STD Buttons): as many columns
  // as hold the widest piece's words on one line, the pieces spread over as few lines as that
  // allows and shared out evenly (six in three columns are three and three; five, three and two),
  // each piece its column's width. Where not even two columns hold it, one a line, each taking the
  // line. Before, the number of columns came from how the row happened to wrap: lines of 1, 2, 1, 2
  // on a 673 px Fold at 200%, and "Copy as Markdown" on two lines in a cell too narrow for it at
  // 360 px.
  function evenRow(row) {
    row.classList.remove("even-rows", "fill-lines", "grow-lines");
    row.style.removeProperty("--even-cols");
    Array.prototype.forEach.call(row.querySelectorAll(".even-span"), function (c) { c.classList.remove("even-span"); });
    var rcs0 = getComputedStyle(row);
    // a column is one piece a line already (the search panel's colour pills over their mode on a phone)
    if (rcs0.display !== "flex" || rcs0.flexDirection.indexOf("column") === 0) return;
    var items = rowItems(row);
    if (items.length < 2) return;
    // lines by overlap: controls of one line can differ in height (a field with its label beside
    // a button, bottom-aligned), so their tops differ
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
    // a piece narrower than its words on one line (squeezed by its row: its words on two lines)
    // (a button's words, not a group that wraps its own pieces: the colour pills)
    var squeezed = items.some(function (c, i) {
      return c.matches("a, button, summary, .btn") && c.getBoundingClientRect().width + 1 < own[i];
    });
    // a row on one line, its words whole, stays as it is
    if (found.length < 2 && !squeezed) return;
    var cs = getComputedStyle(row);
    var gap = parseFloat(cs.columnGap) || 0;
    var room = row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    // a page head's actions that wrap take the line under the title whole (theme .phead), so their
    // columns are counted in that line, not in the part left beside the title
    if (row.matches(".ui-head.phead > .acts")) {
      var hcs = getComputedStyle(row.parentElement);
      room = row.parentElement.clientWidth - parseFloat(hcs.paddingLeft) - parseFloat(hcs.paddingRight);
    }
    var cols = Math.max(1, Math.min(items.length, Math.floor((room + gap) / (widest + gap) + 0.001)));
    if (cols < 2) { row.classList.add("fill-lines"); return; }
    var lines = Math.ceil(items.length / cols);
    cols = Math.ceil(items.length / lines);
    row.style.setProperty("--even-cols", String(cols));
    row.classList.add("even-rows");
    // an odd one over in the last line takes the whole line rather than part of it
    if (items.length % cols === 1) items[items.length - 1].classList.add("even-span");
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
    // A button alone in a column narrower than its words (the deck's "+ Add category" under the
    // last stack at large text, loop pass 2, Q6.3) takes the whole row instead, its words on one
    // line (UI-STD Buttons); where the column holds them it keeps the column's width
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
    // a row a script fills later (the deck page adds Test and play and More)
    document.addEventListener("DOMContentLoaded", watchRows);
    window.addEventListener("load", watchRows);
  }
})();

/* One-time notices (0.7.47, the owner: "refresh does not get rid of the temporary notifications"): a
   page shows a form's result from its address (?ok=, ?err=, ?done=, ?deleted=, ?saved=). Shown
   once: a reload (also the app's pull to refresh) or a Back to such a page loads it again without
   that part of the address, so the notice is gone; every other part stays (a filter, ?connect=1).
   On the first showing nothing changes, so a page that reads its own address again (a live
   review page, a late page) still has it. Each notice also gets a × that takes it away. */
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
      // a notice with a close of its own (the Binder's strips: .nx, [data-dismiss]; the update
      // strip's form.nx) keeps that one: a second × would sit over its words or its Undo
      if (n.querySelector(":scope > .close, :scope > .nx, :scope > form.nx, [data-dismiss]") ||
          n.hasAttribute("data-dismissable") || n.closest(".mtgbox")) return;
      n.classList.add("once");
      var x = document.createElement("button");
      x.type = "button";
      x.className = "close icon-only";
      x.setAttribute("aria-label", "Dismiss");
      x.title = "Dismiss";
      // the × is drawn by the style sheet (.notice.once > .close::before), so the notice's own
      // words stay its text
      x.addEventListener("click", function () { n.remove(); });
      n.appendChild(x);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", closeable);
  else closeable();
})();
