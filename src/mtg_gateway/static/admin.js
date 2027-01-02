(function () {
  "use strict";
  var Menu = window.MtgMenu;
  if (!Menu) return;
  var item = Menu.item, link = Menu.link, sep = Menu.sep;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  function post(action, fields) {
    var f = document.createElement("form");
    f.method = "post";
    f.action = action;
    f.hidden = true;
    var all = { csrf: Menu.csrf() };
    Object.keys(fields).forEach(function (k) { all[k] = fields[k]; });
    Object.keys(all).forEach(function (k) {
      var i = document.createElement("input");
      i.type = "hidden"; i.name = k; i.value = all[k];
      f.appendChild(i);
    });
    document.body.appendChild(f);
    Menu.whenClosed(function () { f.submit(); });
  }

  function userRowOf(node) {
    var tr = node && node.closest ? node.closest(".au .ui-table .tr.mem") : null;
    return tr;
  }
  function openUserMenu(tr, x, y) {
    var name = tr.getAttribute("data-name") || "this member";
    var act = tr.getAttribute("data-act");
    var you = tr.hasAttribute("data-you");
    var items = [];
    if (tr.hasAttribute("data-disabled")) items.push(item("Enable", "check", function () { post(act, { action: "enable" }); }));
    items.push(link("Activity", "activity", tr.getAttribute("data-activity")));
    items.push(sep());
    if (!you && !tr.hasAttribute("data-disabled")) items.push(link("Disable…", "x", tr.getAttribute("data-box-disable"), { danger: true }));
    items.push(item("Revoke tokens and sessions…", "lock", function () { ask("revoke", name, you, act); }, { danger: true }));
    if (tr.hasAttribute("data-linked")) items.push(item("Unlink Archidekt…", "link", function () { ask("unlink", name, you, act); }, { danger: true }));
    if (!you) items.push(link("Delete data…", "trash", tr.getAttribute("data-box-delete"), { danger: true }));
    Menu.open({ head: name, label: "Member: " + name, items: items, focusBack: $(".kebab", tr) || tr }, x, y);
  }
  function ask(action, name, you, act) {
    var Box = window.MtgBox;
    if (!Box) { post(act, { action: action }); return; }
    var words = action === "revoke" ? {
      title: you ? "Revoke your own tokens and sessions?" : "Revoke the tokens and sessions of “" + name + "”?",
      text: you
        ? "You are signed out here too, and your connected assistants lose access until you connect them again."
        : "“" + name + "” is signed out of every browser and app, and their connected assistants lose access until they connect them again. Their account stays.",
      ok: "Revoke tokens and sessions", icon: "lock", cancel: "Keep them"
    } : {
      title: you ? "Unlink Archidekt?" : "Unlink the Archidekt account of “" + name + "”?",
      text: you
        ? "The gateway deletes its copy of your Archidekt session at once. Your decks can't be read here until you link it again under Account; on Archidekt they are not touched. Whether the session also stops working on Archidekt's side is not known."
        : "The gateway deletes its copy of the Archidekt session of “" + name + "” at once. Their decks can't be read here until they link it again under Account; on Archidekt they are not touched. Whether the session also stops working on Archidekt's side is not known.",
      ok: "Unlink Archidekt", cancel: "Keep it"
    };
    Menu.whenClosed(function () {
      Box.confirm({
        title: words.title, text: words.text, ok: words.ok, icon: words.icon, cancel: words.cancel, danger: true, focus: "cancel",
        onOk: function () { post(act, { action: action }); return true; }
      });
    });
  }
  document.addEventListener("click", function (e) {
    var b = e.target && e.target.closest ? e.target.closest(".au form.ui-actions button[name=action]") : null;
    if (!b || e.defaultPrevented || (b.value !== "revoke" && b.value !== "unlink")) return;
    var f = b.form;
    if (!f || !f.hasAttribute("data-name")) return;
    e.preventDefault();
    ask(b.value, f.getAttribute("data-name") || "this member", f.hasAttribute("data-you"), f.getAttribute("action"));
  });
  document.addEventListener("click", function (e) {
    var tr = userRowOf(e.target);
    if (!tr || e.defaultPrevented) return;
    if (e.target.closest("a, button, input, select, label")) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    var href = tr.getAttribute("data-open");
    if (href) location.href = href;
  });

  function modelRowOf(node) {
    return node && node.closest ? node.closest(".amo .ui-table .tr.model") : null;
  }
  function openModelMenu(tr, x, y) {
    var card = tr.getAttribute("data-card") || "Card";
    var who = tr.getAttribute("data-who") || "this member";
    var items = [
      link("Show " + who + "'s models only", "user", tr.getAttribute("data-member")),
      link("Open card", "card", tr.getAttribute("data-open")),
      sep(),
      link("Remove…", "trash", tr.getAttribute("data-remove"), { danger: true })
    ];
    Menu.open({ head: card, label: "Card model: " + card, items: items, focusBack: $(".kebab", tr) || tr }, x, y);
  }

  function eventRowOf(node) {
    return node && node.closest ? node.closest(".act-admin .act-table .tr.ev") : null;
  }
  function openEventMenu(tr, x, y) {
    var name = window.MtgPlain($(".c-ev .en", tr)) || "Event";
    var items = [];
    $$(".more-body .ui-actions a", tr).forEach(function (a) {
      var text = a.textContent.trim();
      items.push(link(text, /setting/i.test(text) ? "settings" : "user", a.getAttribute("href")));
    });
    items.push(item("Copy details", "copy", function () {
      var lines = [name];
      $$(".more-body dt", tr).forEach(function (dt) {
        var dd = dt.nextElementSibling;
        lines.push(window.MtgPlain(dt) + ": " + window.MtgPlain(dd));
      });
      Menu.copyAndSay(lines.join("\n"), "Details copied.");
    }));
    Menu.open({ head: name, label: "Event: " + name, items: items, focusBack: $(".kebab", tr) || tr }, x, y);
  }

  var KINDS = [
    { of: userRowOf, open: openUserMenu },
    { of: modelRowOf, open: openModelMenu },
    { of: eventRowOf, open: openEventMenu }
  ];
  function itemOf(target) {
    if (!target || !target.closest) return null;
    if (target.closest(".ctxmenu, .mtgbox, .more-body")) return null;
    for (var i = 0; i < KINDS.length; i++) {
      var got = KINDS[i].of(target);
      if (got) { got.__admKind = KINDS[i]; return got; }
    }
    return null;
  }
  Menu.bind(document, {
    itemOf: itemOf,
    skip: "button, input, select, textarea, label, a:not(.kebab)",
    button: ".kebab",
    open: function (node, x, y) { node.__admKind.open(node, x, y); }
  });

  document.addEventListener("click", function (e) {
    var tr = e.target.closest && e.target.closest(".am .ui-table .tr.mrow");
    if (!tr || e.defaultPrevented) return;
    if (e.target.closest(".more-body")) return;
    var body = $(".more-body", tr), a = $(".title .t", tr);
    if (!body) return;
    e.preventDefault();
    var open = body.hidden;
    body.hidden = !open;
    tr.classList.toggle("open", open);
    if (a) a.setAttribute("aria-expanded", open ? "true" : "false");
  });

  function gate() {
    $$("[data-needs-tick]").forEach(function (b) {
      var form = b.form || (b.getAttribute("form") ? document.getElementById(b.getAttribute("form")) : null);
      var tick = form ? $("input[type=checkbox]", form) : null;
      if (!tick) return;
      var check = function () { b.disabled = !tick.checked; };
      tick.addEventListener("change", check);
      check();
    });
  }
  gate();
})();
