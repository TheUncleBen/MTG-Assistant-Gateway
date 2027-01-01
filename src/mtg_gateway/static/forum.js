(function () {
  "use strict";
  var Menu = window.MtgMenu;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  var toast = Menu ? Menu.toast : function (t) { window.alert(t); };

  function loadRows(a) {
    var table = $(".fm .fm-threads"), wrap = a.closest(".loadmore");
    if (!table || !Menu) return;
    a.setAttribute("aria-busy", "true");
    a.setAttribute("aria-disabled", "true");
    Menu.getJSON(a.getAttribute("href")).then(function (d) {
      if (!d.ok) throw new Error(d.message || "");
      var tmp = el("div"), first = null;
      tmp.innerHTML = d.html;
      while (tmp.firstChild) {
        if (!first && tmp.firstChild.nodeType === 1) first = tmp.firstChild;
        table.appendChild(tmp.firstChild);
      }
      wrap.textContent = "";
      if (d.has_more) {
        var next = el("a", "btn btn-plain", d.label);
        next.href = d.next; next.rel = "next"; next.setAttribute("data-load-more", "");
        wrap.appendChild(next);
      } else {
        wrap.appendChild(el("p", "muted", d.done));
      }
      if (first && first.focus) first.focus({ preventScroll: true });
      if (window.MtgLoadMore) window.MtgLoadMore.loaded();
    }).catch(function (err) {
      a.removeAttribute("aria-busy");
      a.removeAttribute("aria-disabled");
      if (window.MtgLoadMore) window.MtgLoadMore.failed(err);
      else toast("No connection; nothing more could be loaded. Try again.", { error: true });
    });
  }
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest(".fm .loadmore [data-load-more]") : null;
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault();
    if (a.getAttribute("aria-disabled") === "true") return;
    loadRows(a);
  });

  var table = $(".fm .fm-threads");
  if (table && Menu) {
    var rowOf = function (t) { return t && t.closest ? t.closest("a.tr[data-id]") : null; };
    Menu.bind(table, {
      itemOf: rowOf,
      skip: "button, input, select, textarea, summary, form, label",
      open: function (row, x, y) {
        var named = ($(".t", row) || row).cloneNode(true), tag = $(".ui-lbl", named);
        if (tag) tag.remove();
        var title = window.MtgPlain(named);
        var href = row.getAttribute("href"), id = row.getAttribute("data-id");
        var items = [
          Menu.link("Open thread", "comment", href),
          window.MtgNative ? null : Menu.link("Open in a new tab", "external", href, { ext: true }),
          Menu.item("Copy link", "link", function () {
            Menu.copyAndSay(location.origin + href, "Copied the thread's link.");
          }),
          Menu.link("Open on Archidekt", "external", "https://archidekt.com/forum/thread/" + id, { ext: true })
        ];
        Menu.open({ head: title, label: "Menu for " + title, items: items, focusBack: row }, x, y);
      }
    });
  }

  var post = $(".fm-post[data-id]");
  var Comments = window.MtgComments;
  if (post && Menu) {
    var postMenu = function (it, x, y) {
      var tid = post.getAttribute("data-id"), who = post.getAttribute("data-owner") || "someone";
      var own = post.hasAttribute("data-own");
      var items = [];
      if (Comments && $(".comments form.newcomment")) {
        items.push(Menu.item("Reply", "comment", function () { Comments.replyTo(null); }));
      }
      items.push(Menu.item("Copy link", "link", function () {
        Menu.copyAndSay(location.origin + location.pathname + "#post-" + tid, "Copied the post's link.");
      }));
      items.push(Menu.link("Open on Archidekt", "external", "https://archidekt.com/forum/thread/" + tid, { ext: true }));
      if (!own && Comments && document.getElementById("reportcomment")) {
        items.push(Menu.sep());
        items.push(Menu.item("Report post…", "flag", function () { Comments.report(tid, who, 1, post, true); }));
      }
      Menu.open({ head: who + "'s post", label: "Menu for " + who + "'s post", items: items, focusBack: post }, x, y);
    };
    Menu.bind(post, {
      itemOf: function (t) { return t && t.closest && t.closest(".fm-post") === post ? post : null; },
      skip: "button, a, input, select, textarea, form, label",
      button: ".fm-post .ph .kebab",
      open: postMenu
    });
  }

  var Box = window.MtgBox;
  function countChars(ta) {
    var id = ta.getAttribute("data-count"), c = id ? document.getElementById(id) : null;
    if (c) c.textContent = ta.value.length + "\u00a0/\u00a0" + (ta.getAttribute("maxlength") || "");
  }
  function errorAt(box, field, text) {
    var b = Box && Box.current ? Box.current() : null;
    if (b && b.panel === box) b.fieldError(field, text); else field.focus();
  }
  function noDeck(box, sel, text) {
    if (!sel) return;
    var btn = $(".msel-btn", sel.parentNode) || sel;
    errorAt(box, btn, text);
    if (btn === sel) return;
    sel.setAttribute("aria-invalid", "true");
    sel.addEventListener("change", function () {
      var line = $(".field-err", sel.parentNode);
      if (line) line.hidden = true;
      sel.removeAttribute("aria-invalid");
      btn.removeAttribute("aria-invalid");
      if (line) btn.removeAttribute("aria-describedby");
    }, { once: true });
  }
  function clearNote(box) {
    var n = $(".boxnote", box);
    if (n) { n.hidden = true; n.textContent = ""; }
  }
  function busy(box, on) {
    Array.prototype.forEach.call(box.querySelectorAll(".acts button[type=submit]"), function (b) {
      b.disabled = !!on;
      if (on) b.setAttribute("aria-busy", "true"); else b.removeAttribute("aria-busy");
    });
  }
  function waitForDecks(box, sel) {
    if (sel.value && !sel.disabled) return;
    setTimeout(function () {
      if (!box.contains(document.activeElement)) return;
      if (!sel.disabled) { sel.focus({ preventScroll: true }); return; }
      box.tabIndex = -1;
      box.focus({ preventScroll: true });
    }, 0);
  }
  function fillDecks(box) {
    var sel = $("select[name=deck]", box);
    if (!sel || !Menu) return;
    if (box.__decks) { waitForDecks(box, sel); return; }
    box.__decks = true;
    var keep = sel.value;
    function show(text) {
      sel.textContent = "";
      if (text) sel.appendChild(el("option", null, text));
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
    }
    show("Reading your decks…");
    sel.disabled = true;
    if (!keep) waitForDecks(box, sel);
    Menu.getJSON(sel.getAttribute("data-src")).then(function (r) {
      var rows = (r.decks || []).filter(function (dk) { return !dk.package && !dk.cardPackage; })
        .sort(function (a, b) { return (a.name || "").localeCompare(b.name || ""); });
      if (!rows.length) { box.__decks = false; show(r.message || "No decks to enter."); return; }
      show("");
      var pick = el("option", null, "Pick a deck…");
      pick.value = ""; pick.disabled = true; pick.selected = true; pick.hidden = true;
      sel.appendChild(pick);
      rows.forEach(function (dk) { var o = el("option", null, dk.name); o.value = dk.id; sel.appendChild(o); });
      if (keep && rows.some(function (dk) { return String(dk.id) === keep; })) sel.value = keep;
      sel.disabled = false;
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
      if (document.activeElement === box) sel.focus({ preventScroll: true });
    }, function () { box.__decks = false; show("No connection; your decks could not be read."); });
  }
  function prepare(box) {
    clearNote(box);
    if (box.id === "enter") {
      fillDecks(box);
      Array.prototype.forEach.call(box.querySelectorAll("[data-count]"), countChars);
    }
  }
  document.addEventListener("click", function (e) {
    var opener = e.target && e.target.closest ? e.target.closest("#fm-contest [data-box-open]") : null;
    if (!opener || e.defaultPrevented) return;
    var box = document.getElementById(opener.getAttribute("data-box-open"));
    if (box) prepare(box);
  }, true);
  var drawnOpen = $("#enter[data-open], #withdraw[data-open]");
  if (drawnOpen) prepare(drawnOpen);
  document.addEventListener("input", function (e) {
    var t = e.target;
    if (t && t.hasAttribute && t.hasAttribute("data-count") && t.closest("#enter")) countChars(t);
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || f.id !== "fm-enter-f" && f.id !== "fm-withdraw-f") return;
    var box = f.closest(".ui-box");
    var bad = "";
    if (f.id === "fm-enter-f") {
      var sel = $("select[name=deck]", f), ta = $("textarea[name=summary]", f);
      if (!sel || sel.disabled || !/^\d+$/.test(sel.value || "")) bad = "Pick a deck first.";
      else if (!ta.value.trim()) bad = "A summary is required.";
    }
    if (bad) {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (bad === "A summary is required.") errorAt(box, $("textarea", f), bad);
      else noDeck(box, sel, bad);
      return;
    }
    if (box) busy(box, true);
  }, true);

  var hubSearch = $(".fm .ui-tools input[type=search]");
  if (hubSearch && $(".fm .fm-group")) {
    var narrow = function () {
      var q = hubSearch.value.trim().toLowerCase(), n = 0;
      Array.prototype.forEach.call(document.querySelectorAll(".fm .fm-group"), function (g) {
        var shown = 0;
        Array.prototype.forEach.call(g.querySelectorAll(".tr[data-q]"), function (tr) {
          var on = !q || tr.getAttribute("data-q").indexOf(q) >= 0;
          tr.hidden = !on;
          if (on) shown++;
        });
        g.hidden = !shown;
        n += shown;
      });
      var status = $("[data-filter-count]");
      if (status) status.textContent = !q ? "" : n ? n + " shown." : "No section matches.";
    };
    hubSearch.addEventListener("input", narrow);
    window.addEventListener("pageshow", narrow);
    if (hubSearch.value) narrow();
  }
})();
