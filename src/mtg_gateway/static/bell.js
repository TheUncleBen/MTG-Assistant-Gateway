(function () {
  "use strict";
  if (!window.fetch) return;
  var bells = Array.prototype.slice.call(document.querySelectorAll("[data-bell]"));
  var Menu = window.MtgMenu;
  var count = null;
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function setCount(n) {
    count = n;
    bells.forEach(function (bell) {
      var badge = bell.querySelector(".n");
      if (badge) {
        badge.textContent = n > 99 ? "99+" : String(n);
        badge.hidden = !(n > 0);
      }
      var name = bell.getAttribute("data-bell-label") || "Alerts";
      bell.setAttribute("aria-label", n > 0 ? name + ", " + n + " new" : name);
      bell.title = bell.getAttribute("aria-label");
    });
    var row = document.querySelector("[data-bell-row]"), num = document.querySelector("[data-bell-n]");
    var word = document.querySelector("[data-bell-word]");
    if (num) num.textContent = String(n);
    if (word) word.textContent = n === 1 ? "alert" : "alerts";
    if (row) row.hidden = !(n > 0);
    var section = document.querySelector("[data-bell-section]");
    if (section) section.hidden = !(n > 0);
  }
  function getJSON(href) {
    if (window.MtgFetch) return window.MtgFetch.json(href);
    return fetch(href, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); });
  }
  var KEEP_MS = 30000;
  function countKey() { return Menu && Menu.memberKey ? Menu.memberKey("mtg-bell") : ""; }
  function keep(n) {
    var key = countKey();
    if (!key) return;
    try { sessionStorage.setItem(key, JSON.stringify({ at: Date.now(), n: n })); } catch (e) {  }
  }
  function forget() {
    try { sessionStorage.removeItem(countKey()); } catch (e) {  }
  }
  function ask() {
    getJSON("/notifications/count").then(function (d) {
      if (d && d.ok) { setCount(d.unseen || 0); keep(d.unseen || 0); }
    }, function () {  });
  }
  function readCount() {
    try {
      var kept = JSON.parse(sessionStorage.getItem(countKey()) || "null");
      if (kept && Date.now() - kept.at < KEEP_MS && typeof kept.n === "number") { setCount(kept.n); return; }
    } catch (e) {  }
    ask();
  }
  function later(fn) {
    if (window.requestIdleCallback) window.requestIdleCallback(fn, { timeout: 2000 });
    else setTimeout(fn, 50);
  }
  if (bells.length || document.querySelector("[data-bell-row]")) {
    if (document.readyState === "complete") later(readCount);
    else window.addEventListener("load", function () { later(readCount); });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") { forget(); ask(); }
    });
    window.addEventListener("pageshow", function (e) { if (e.persisted) { forget(); ask(); } });
  }

  function post(body) {
    if (Menu && Menu.post) return Menu.post("/notifications/act", body);
    return Promise.resolve({ ok: false });
  }
  function failed(d) {
    var x = window.MtgFetch.problem(d);
    if (Menu && Menu.fail) Menu.fail(x.signedOut ? d : { message: x.text }, x.text);
  }
  function lists() { return $$(".al-list"); }
  var EMPTY_HINT = "Changes waiting for you, finished reports, price alerts, new assistants and your Archidekt alerts show here.";
  function emptyIfNone(kept) {
    lists().forEach(function (ul) {
      if (ul.querySelector(".al-row")) return;
      var words = kept ? "Newer alerts came in." : "You're all caught up.", page = !ul.closest(".mtgbox");
      var div = el("div", page ? "ui-empty panel" : "al-empty");
      if (page) {
        div.appendChild(el("p", "t", words));
        if (!kept) div.appendChild(el("p", "d", EMPTY_HINT));
      } else div.appendChild(el("p", null, "")).appendChild(el("b", null, words));
      if (kept) {
        var again = el("a", "btn btn-plain", "Show them");
        again.href = "/notifications";
        (page ? div.appendChild(el("p", "go")) : div).appendChild(again);
      }
      ul.parentNode.replaceChild(div, ul);
    });
  }
  function markRow(row, read) {
    row.classList.toggle("unread", !read);
    row.setAttribute("data-read", read ? "1" : "0");
    var dot = row.querySelector(".al-dot");
    if (read && dot) dot.remove();
    if (!read && !dot) {
      var meta = row.querySelector(".al-type").parentNode;
      dot = el("span", "al-dot");
      dot.setAttribute("aria-hidden", "true");
      if (meta) meta.insertBefore(dot, meta.firstChild);
    }
    var srs = row.querySelectorAll(".al-meta .sr-only");
    var sr = srs.length ? srs[srs.length - 1] : null;
    if (sr) sr.textContent = read ? ", Read" : ", Unread";
    var f = row.querySelector(".al-menu form");
    if (f) {
      var a = f.querySelector("input[name=action]");
      if (a) a.value = read ? "unread" : "read";
    }
  }
  function rowsById(ids) {
    var want = {};
    ids.forEach(function (i) { want[String(i)] = true; });
    return $$(".al-row[data-alert]").filter(function (r) { return want[r.getAttribute("data-alert")]; });
  }
  function boxOpen() { return !!(shown && shown.box.panel.isConnected); }
  function boxCounts(d) {
    if (!boxOpen() || !d || typeof d.kept_unread !== "number") return;
    shown.kept = d.kept;
    shown.unread = d.kept_unread;
    var h = shown.box.panel.querySelector(".bh h2");
    var badge = h && h.querySelector(".bell-badge");
    var n = d.kept_unread + $$(".al-row.live", shown.box.panel).length;
    if (!n) { if (badge) h.removeChild(badge); return; }
    if (!badge && h) { h.appendChild(document.createTextNode(" ")); badge = h.appendChild(el("span", "ui-tag bell-badge")); }
    if (badge) badge.textContent = n + " unread";
  }
  function settle(d) {
    forget();
    if (d && typeof d.unseen === "number") { setCount(d.unseen); keep(d.unseen); }
    boxCounts(d);
    $$("[data-al-all]").forEach(function (b) {
      var what = b.getAttribute("data-al-all");
      var inBox = boxOpen() && shown.box.panel.contains(b) && typeof shown.kept === "number";
      if (what === "read_all") b.disabled = inBox ? !shown.unread : !document.querySelector(".al-row.unread[data-alert]");
      if (what === "clear_all") b.disabled = inBox ? !shown.kept : !document.querySelector(".al-row[data-alert]");
    });
  }
  function undoButton(ids, action) {
    var b = el("button", "btn", "Undo");
    b.type = "button";
    b.addEventListener("click", function () {
      if (Menu.dismissToast) Menu.dismissToast();
      post({ action: action, ids: ids }).then(function (d) {
        if (!d || !d.ok) { failed(d); return; }
        if (boxOpen()) {
          var box = shown.box;
          fill(box).then(function () { box.note(d.message || "Done."); });
          return;
        }
        window.MtgBox.reload(d.message || "Done.");
      });
    });
    return b;
  }
  function act(action, ids, upto) {
    var body = { action: action, ids: ids };
    if (typeof upto === "number") body.upto = upto;
    return post(body).then(function (d) {
      if (!d || !d.ok) { failed(d); return; }
      var changed = d.changed || [];
      var touched = rowsById(changed);
      if (action === "read" || action === "read_all") touched.forEach(function (r) { markRow(r, true); });
      if (action === "unread") touched.forEach(function (r) { markRow(r, false); });
      if (action === "dismiss" || action === "clear_all") {
        touched.forEach(function (r) { r.remove(); });
        emptyIfNone(action === "clear_all" && d.kept > 0);
      }
      settle(d);
      var undo = { dismiss: "undo", clear_all: "undo", read_all: "unread" }[action];
      var extra = undo && changed.length ? [undoButton(changed, undo)] : [];
      if (boxOpen()) {
        var box = shown.box;
        var rowsLeft = box.panel.querySelectorAll(".al-row[data-alert]").length;
        if (action === "read_all" ? shown.unread > 0 :
            (action === "dismiss" || action === "clear_all") && typeof shown.kept === "number" && shown.kept > rowsLeft) {
          fill(box).then(function () { box.note(d.message || "Done.", false, extra); });
          return;
        }
        box.note(d.message || "Done.", false, extra);
        return;
      }
      if (Menu && Menu.toast) {
        Menu.toast(d.message || "Done.", { ok: true, actions: extra });
      }
    });
  }
  function rowMenu(row, x, y) {
    if (!Menu) return;
    var id = row.getAttribute("data-alert");
    var read = row.getAttribute("data-read") === "1";
    var main = row.querySelector(".al-main");
    var title = (row.querySelector(".al-title") || {}).textContent || "";
    var items = [
      Menu.item("Open", "next", function () { Menu.whenClosed(function () { location.href = main.getAttribute("href"); }); }),
      Menu.item(read ? "Mark unread" : "Mark read", read ? "bell" : "check", function () { act(read ? "unread" : "read", [id]); }),
      Menu.item("Dismiss", "x", function () { act("dismiss", [id]); })
    ];
    Menu.open({ items: items, head: title, label: "Menu: " + (title || "Alert") }, x, y);
  }
  function kebabs(root) {
    $$("details.al-menu", root).forEach(function (d) {
      var sum = d.querySelector("summary");
      var b = Menu.kebab((sum && sum.getAttribute("aria-label")) || "Actions");
      b.classList.add("al-kebab");
      d.parentNode.replaceChild(b, d);
    });
  }
  function bindRows(root) {
    if (!Menu || !Menu.bind || !Menu.kebab || !root) return;
    kebabs(root);
    if (root.getAttribute("data-al-bound")) return;
    root.setAttribute("data-al-bound", "1");
    Menu.bind(root, {
      itemOf: function (t) { return t && t.closest ? t.closest(".al-row[data-alert]") : null; },
      button: ".al-kebab",
      skip: ".al-kebab",
      open: function (row, x, y) { rowMenu(row, x, y); }
    });
  }
  $$("[data-al-page]").forEach(bindRows);
  document.addEventListener("click", function (e) {
    var b = e.target && e.target.closest ? e.target.closest("[data-al-all]") : null;
    if (!b || !Menu) return;
    e.preventDefault();
    var what = b.getAttribute("data-al-all");
    var inBox = boxOpen() && shown.box.panel.contains(b);
    var upto = inBox ? shown.newest : b.hasAttribute("data-upto") ? Number(b.getAttribute("data-upto")) : undefined;
    act(what, [], upto);
  });

  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || !f.hasAttribute || !f.hasAttribute("data-dismiss")) return;
    e.preventDefault();
    var box = f.closest("[data-dismissable]");
    if (box) box.remove();
    fetch(f.action, {
      method: "POST",
      credentials: "same-origin",
      body: new URLSearchParams(new FormData(f)),
      redirect: "manual"
    }).catch(function () {  });
  });

  var shown = null;
  function boxTools() {
    var bar = el("div", "al-boxacts");
    [["read_all", "Mark all read", "check"], ["clear_all", "Clear all", "x"]].forEach(function (a) {
      var b = el("button", "btn-plain");
      b.type = "button";
      b.setAttribute("data-al-all", a[0]);
      var ic = Menu && Menu.icon ? Menu.icon(a[2]) : null;
      if (ic) b.appendChild(ic);
      b.appendChild(document.createTextNode(a[1]));
      bar.appendChild(b);
    });
    return bar;
  }
  function fewWordsFit(box) {
    return box.panel.clientWidth < 20 * parseFloat(getComputedStyle(document.documentElement).fontSize);
  }
  function failNote(text) {
    var e = el("p", "notice error", text);
    e.setAttribute("role", "alert");
    return e;
  }
  function fill(box) {
    return getJSON("/notifications").then(function (d) {
      var wrap = el("div");
      if (!d || !d.ok) {
        wrap.appendChild(failNote((d && d.message) || "No connection; the list could not be read. Try again."));
      } else {
        wrap.setAttribute("data-al-page", "");
        var list = el("div", "al-boxlist"), tools = boxTools();
        list.innerHTML = d.html;
        wrap.appendChild(list);
        if (fewWordsFit(box)) wrap.appendChild(tools); else wrap.insertBefore(tools, list);
        box.note("");
        if (d.total > 8) {
          wrap.appendChild(el("p", "muted small bell-foot", "The newest 8 of " + d.total + ". Open all alerts for the rest, or to filter them."));
        }
        setCount(0);
        keep(0);
        if (shown) shown.newest = d.newest;
      }
      box.setBody(wrap);
      bindRows(wrap);
      settle(d && d.ok ? { kept: d.kept, kept_unread: d.kept_unread } : null);
      box.focusFirst();
    }, function (err) {
      if (err && err.signedOut && window.MtgFetch) box.setBody(window.MtgFetch.signedOut("the list"));
      else box.setBody(failNote("No connection; the list could not be read. Try again."));
      box.focusFirst();
    });
  }
  function open(back) {
    var Box = window.MtgBox;
    if (!Box) { location.href = "/notifications"; return; }
    var body = el("div");
    body.appendChild(el("p", "muted", "Reading your alerts…"));
    var all = el("a", "btn btn-primary");
    all.href = "/notifications";
    all.textContent = "Open all alerts";
    var settings = el("a", "btn btn-plain");
    settings.href = "/account/details/notifications";
    var gear = Menu && Menu.icon ? Menu.icon("settings") : null;
    if (gear) { settings.appendChild(gear); settings.appendChild(document.createTextNode(" ")); }
    settings.appendChild(document.createTextNode("Settings"));
    var box = Box.open({
      title: "Alerts",
      label: "Alerts",
      body: body,
      actions: [Box.button("Close", "btn", null, { cancel: true }), settings, all],
      returnFocus: back
    });
    box.panel.classList.add("al-box");
    shown = { box: box };
    fill(box);
  }
  document.addEventListener("click", function (e) {
    var a = e.target && e.target.closest ? e.target.closest("[data-bell], [data-bell-open]") : null;
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    if (location.pathname === "/notifications") return;
    e.preventDefault();
    open(a);
  });
  window.MtgBell = { count: function () { return count; }, open: open, ask: ask };
})();
