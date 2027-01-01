(function () {
  "use strict";
  var tabBar = document.querySelector(".lp-tabs[data-counts], .lp-hubrows[data-counts]");
  if (tabBar && window.fetch) {
    fetch(tabBar.getAttribute("data-counts"), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.counts) return;
        Array.prototype.forEach.call(tabBar.querySelectorAll("a[href]"), function (a) {
          var n = d.counts[a.getAttribute("href").split("/").pop()];
          if (typeof n !== "number" || a.querySelector(".n")) return;
          var val = a.querySelector(".val");
          if (val) { if (!val.textContent) val.textContent = n.toLocaleString("en"); return; }
          var span = document.createElement("span");
          span.className = "n";
          span.textContent = n.toLocaleString("en");
          a.appendChild(span);
        });
      })
      .catch(function () {  });
  }
  var Menu = window.MtgMenu, Box = window.MtgBox;
  var hubIn = document.querySelector(".lp-hub") ? document.querySelector(".ui-tools input[type=search]") : null;
  if (hubIn) {
    var narrowHub = function () {
      var q = hubIn.value.trim().toLowerCase(), n = 0;
      Array.prototype.forEach.call(document.querySelectorAll(".lp-hub .ygrp"), function (g) {
        var shown = 0;
        Array.prototype.forEach.call(g.querySelectorAll(".yrow[data-q]"), function (row) {
          var on = !q || row.getAttribute("data-q").indexOf(q) >= 0;
          row.hidden = !on;
          if (on) shown++;
        });
        g.hidden = !shown;
        n += shown;
      });
      var status = document.querySelector("[data-filter-count]");
      if (status) status.textContent = !q ? "" : n ? n + " shown." : "No list matches.";
    };
    hubIn.addEventListener("input", narrowHub);
    if (hubIn.value) narrowHub();
    window.addEventListener("pageshow", narrowHub);
  }
  var root = document.querySelector(".lp[data-tab]");
  if (!root || !Menu || !Box) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var el = Menu.el, icon = Menu.icon, toast = Menu.toast;
  var tab = root.getAttribute("data-tab");

  function rowOf(target) {
    if (!target || !target.closest) return null;
    if (target.closest(".ctxmenu, .mtgbox, .printpick, details.rowmenu .menu")) return null;
    return target.closest(".lp .ui-table .tr[data-row]");
  }
  function dataOf(tr) {
    try { return JSON.parse(tr.getAttribute("data-row") || "{}"); } catch (e) { return {}; }
  }
  function nameOf(tr) { return tr.getAttribute("data-name") || ""; }
  function kebabOf(tr) { return $(".kebab", tr); }

  function postForm(path, fields) {
    var body = new URLSearchParams();
    Object.keys(fields).forEach(function (k) { if (fields[k] !== undefined && fields[k] !== null) body.append(k, fields[k]); });
    if (!fields.csrf) body.append("csrf", Menu.csrf());
    return window.MtgFetch.answer(path, { method: "POST", body: body.toString(), form: true });
  }
  function said(d, fallback, path) {
    if (d.verified === false) { toast(d.notice || fallback, { error: true }); return; }
    var actions = [];
    if (d.undo && path) {
      var undo = el("button", "btn small", "Undo");
      undo.type = "button";
      undo.addEventListener("click", function () {
        undo.disabled = true;
        postForm(path, { action: "undo", token: d.undo }).then(function (r) {
          if (r.ok) { if (r.location) location.assign(r.location); else if (Box.reload) Box.reload("Undone."); else location.reload(); return; }
          undo.disabled = false;
          toast(r.message || "That Undo is no longer available.", { error: true });
        });
      });
      actions.push(undo);
    }
    toast(d.notice || fallback, { ok: true, ms: actions.length ? 15000 : 5000, actions: actions });
  }

  function fill(text, name) { return (text || "").replace("{name}", name); }
  function retitle(box, mode, name) {
    var t = box.getAttribute(mode === "edit" ? "data-t-edit" : mode === "new" ? "data-t-new" : "data-t");
    var h = $(".bh h2", box);
    if (t && h) h.textContent = fill(t, name);
    var ok = box.getAttribute(mode === "edit" ? "data-ok-edit" : mode === "new" ? "data-ok-new" : "data-ok");
    var btns = $$(".acts button[type=submit]", box);
    if (ok) Box.setText(btns[btns.length - 1], fill(ok, name));
  }
  function setValue(box, name, value) {
    var i = $("[name='" + name + "']", box);
    if (i) i.value = value == null ? "" : String(value);
    return i;
  }
  function countOf(field) {
    var id = field.getAttribute("data-count"), c = id ? document.getElementById(id) : null;
    if (c) c.textContent = field.value.length + "\u00a0/\u00a0" + (field.getAttribute("maxlength") || "");
  }
  function clearNote(box) {
    var n = $(".boxnote", box);
    if (n) { n.hidden = true; n.textContent = ""; }
  }
  function readDecks(box, then) {
    var sel = $("select[name=deck]", box);
    if (!sel) return;
    if (box.__decks) { if (then && !sel.disabled) then(sel); return; }
    box.__decks = true;
    function show(text) {
      sel.textContent = "";
      if (text) sel.appendChild(el("option", null, text));
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
    }
    show("Reading your decks…");
    sel.disabled = true;
    Menu.getJSON(sel.getAttribute("data-src")).then(function (r) {
      var rows = (r.decks || []).slice().sort(function (a, b) { return (a.name || "").localeCompare(b.name || ""); });
      if (!rows.length) { box.__decks = false; show(r.message || "No decks to add it to."); return; }
      show("");
      rows.forEach(function (dk) { var o = el("option", null, dk.name); o.value = dk.id; sel.appendChild(o); });
      sel.disabled = false;
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
      if (then) then(sel);
    }, function () { box.__decks = false; show("No connection; your decks could not be read."); });
  }
  function showCats(cat, names, text) {
    var keep = cat.value;
    cat.textContent = "";
    var first = el("option", null, text || "The deck's default");
    first.value = "";
    cat.appendChild(first);
    (names || []).forEach(function (n) { var o = el("option", null, n); o.value = n; cat.appendChild(o); });
    cat.value = keep;
    if (cat.selectedIndex < 0) cat.selectedIndex = 0;
    cat.disabled = !names;
    if (window.MtgSelect) window.MtgSelect.refresh(cat);
  }
  function loadCats(box, deckId) {
    var cat = $("select[name=category]", box);
    if (!cat || !/^\d+$/.test(deckId || "")) return;
    var src = cat.getAttribute("data-src").replace("{id}", deckId);
    var cached = (box.__cats = box.__cats || {})[deckId];
    if (cached) { showCats(cat, cached); return; }
    showCats(cat, null, "Reading the deck's categories…");
    Menu.getJSON(src).then(function (r) {
      var names = r.ok ? (r.categories || []) : [];
      box.__cats[deckId] = names;
      if ($("select[name=deck]", box).value === deckId) showCats(cat, names);
    }, function () { showCats(cat, []); });
  }
  var fillers = {
    "tpl-box": function (box, mode, d) {
      var editing = mode === "edit";
      setValue(box, "action", editing ? "edit" : "create");
      setValue(box, "was_name", editing ? d.name : "");
      setValue(box, "name", editing ? d.name : "");
      ["in_deck", "in_price", "premier"].forEach(function (k) {
        var c = $("[name='" + k + "']", box);
        if (c) c.checked = editing ? !!d[k] : k !== "premier";
      });
      $$("[data-edit-only]", box).forEach(function (x) { x.hidden = !editing; });
    },
    "tpl-del": function (box, mode, d) {
      setValue(box, "was_name", d.name);
      var n = $("[data-name]", box);
      if (n) n.textContent = d.name;
    },
    "tpl-deck": function (box, mode, d) {
      setValue(box, "was_name", d.name);
      readDecks(box);
    },
    "cc-add": function (box, mode, d) {
      setValue(box, "was_name", d.name);
      setValue(box, "custom_id", d.id);
      var qty = setValue(box, "quantity", "1");
      var cat = $("select[name=category]", box);
      if (cat) { showCats(cat, null); }
      readDecks(box, function (sel) {
        if (!sel.__cats) {
          sel.__cats = true;
          sel.addEventListener("change", function () { loadCats(box, sel.value); });
        }
        if (sel.value) loadCats(box, sel.value);
      });
      if (qty) qty.focus();
    },
    "def-box": function (box, mode, d) {
      setValue(box, "card", d.name);
      var cats = d.categories || [];
      $$("input[name=cat]", box).forEach(function (c) { c.checked = cats.indexOf(c.value) >= 0; });
      $$("input[name=main]", box).forEach(function (r) { r.checked = cats.length > 0 && r.value === cats[0]; });
    },
    "def-clear": function (box, mode, d) { setValue(box, "card", d.name); },
    "tag-box": function (box, mode, d) {
      var editing = mode === "edit";
      setValue(box, "action", editing ? "edit" : "create");
      setValue(box, "was_name", editing ? d.name : "");
      setValue(box, "name", editing ? d.name : "");
      var color = editing && d.color ? d.color : (box.getAttribute("data-default-color") || "#fa890d");
      var hex = $("#tag-h", box), pick = $("#tag-c", box);
      if (hex) hex.value = color;
      if (pick) pick.value = color;
      tagPreview(box);
      $$("[data-edit-only]", box).forEach(function (x) { x.hidden = !editing; });
    },
    "tag-del": function (box, mode, d) { setValue(box, "was_name", d.name); },
    "pin-rm": function (box, mode, d) { setValue(box, "pin_id", d.id); },
    "pin-all": function () {},
    "cc-box": function (box, mode, d) {
      var editing = mode === "edit";
      setValue(box, "action", editing ? "edit" : "create");
      setValue(box, "was_name", editing ? d.name : "");
      var keys = { n: "Name", m: "ManaCost", t: "Types", st: "SubTypes", su: "SuperTypes", x: "Text", p: "Power", tg: "Toughness", l: "Loyalty", a: "ArtistName" };
      [["f", "front"], ["b", "back"]].forEach(function (pf) {
        Object.keys(keys).forEach(function (k) {
          setValue(box, pf[0] + "_" + k, editing ? (d[pf[1] + keys[k]] || "") : "");
        });
        var crop = $(".lp-crop[data-crop='" + pf[0] + "']", box);
        var has = editing && !!d[pf[1] + "ImageUrl"];
        if (crop) resetCrop(crop, has, has ? "/lists/api/custom_picture/" + d.id + "?face=" + pf[1] : "");
      });
      setValue(box, "set_code", editing ? (d.setCode || "") : "");
      setValue(box, "cn", editing ? (d.collectorNumber || "") : "");
      var back = $("#cc-back", box);
      if (back) back.checked = editing && !!d.hasBack;
      backFace(box);
      showFace(box, "f");
      var err = $("#cc-err", box);
      if (err) { err.hidden = true; err.textContent = ""; }
      box.__ccName = editing ? d.name : "";
      $$(".lp-pick", box).forEach(function (b) {
        b.disabled = !editing;
        if (editing) b.removeAttribute("title"); else b.title = "Create the card first";
      });
      $$(".lp-img > div > p.muted:not(.lp-pichelp)", box).forEach(function (p) { p.hidden = editing; });
    },
    "cc-del": function (box, mode, d) {
      setValue(box, "was_name", d.name);
      var gate = $("[data-gate]", box);
      if (gate) { gate.checked = false; gateButton(box, false); }
    }
  };
  function draftOf(box, mode, d) {
    var form = box.id === "cc-box" ? $("#cc-f", box) : box.id === "tpl-box" ? $("#tpl-f", box) : null;
    if (!form || !window.MtgDraft) return;
    if (form.__draft) form.__draft.key = "";
    window.MtgDraft.keep(form, box.id + ":" + (mode === "edit" ? (d.id || d.name || "edit") : "new"), true);
  }
  function openBox(id, mode, tr, back) {
    var box = document.getElementById(id);
    if (!box) return;
    var d = tr ? dataOf(tr) : {};
    var name = tr ? nameOf(tr) : "";
    clearNote(box);
    if (fillers[id]) fillers[id](box, mode, d);
    setValue(box, "seen", mode === "edit" ? JSON.stringify(d) : "");
    draftOf(box, mode, d);
    retitle(box, mode, name);
    $$("[data-count]", box).forEach(countOf);
    Box.openElement(box, { returnFocus: back || (tr ? kebabOf(tr) : null) });
  }
  document.addEventListener("click", function (e) {
    var opener = e.target && e.target.closest ? e.target.closest("[data-box-open]") : null;
    if (!opener || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    var box = document.getElementById(opener.getAttribute("data-box-open"));
    if (!box || !fillers[box.id] || opener.closest(".tr")) return;
    if (opener.hasAttribute("data-only-row")) {
      e.preventDefault();
      openBox(box.id, "", $(".lp .tr[data-row]"), opener);
      return;
    }
    clearNote(box);
    fillers[box.id](box, "new", {});
    setValue(box, "seen", "");
    draftOf(box, "new", {});
    retitle(box, "new", "");
    $$("[data-count]", box).forEach(countOf);
  }, true);

  function openRowMenu(tr, x, y) {
    var links = $$("details.rowmenu .menu > *", tr);
    var items = [];
    links.forEach(function (a) {
      if (a.classList.contains("head")) return;
      if (a.classList.contains("sep")) { items.push(Menu.sep()); return; }
      var text = a.textContent.replace(/\s+/g, " ").trim(), ic = a.getAttribute("data-icon") || "";
      var danger = a.classList.contains("danger");
      if (a.hasAttribute("data-box")) {
        items.push(Menu.item(text, ic, function () { openBox(a.getAttribute("data-box"), a.getAttribute("data-mode") || "", tr); }, { danger: danger }));
      } else if (a.hasAttribute("data-printing")) {
        items.push(Menu.item(text, ic, function () { changePrinting(tr); }, { danger: danger }));
      } else {
        items.push(Menu.link(text, ic, a.getAttribute("href"), { danger: danger }));
      }
    });
    Menu.open({ head: nameOf(tr), label: "Menu for " + nameOf(tr), items: items, focusBack: kebabOf(tr) }, x, y);
  }
  Menu.bind(root, {
    itemOf: rowOf,
    skip: "button, input, select, textarea, summary, a, form, label",
    button: ".kebab",
    open: openRowMenu
  });

  document.addEventListener("input", function (e) {
    var t = e.target;
    if (t && t.hasAttribute && t.hasAttribute("data-count")) countOf(t);
  });
  function gateButton(box, on) {
    $$("[data-gated]", box).forEach(function (b) {
      b.disabled = !on;
      if (on) b.removeAttribute("data-gate-off"); else b.setAttribute("data-gate-off", "");
    });
  }
  $$("[data-gate]").forEach(function (c) {
    var box = c.closest(".ui-box");
    gateButton(box, c.checked);
    c.addEventListener("change", function () { gateButton(box, c.checked); });
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || !f.closest || !f.closest(".lp-box") || f.hasAttribute("data-fetches") || e.defaultPrevented) return;
    var box = f.closest(".ui-box");
    if (f.getAttribute("id") === "cc-add-f") {
      var sel = $("select[name=deck]", f), qty = $("input[name=quantity]", f), bad = "";
      if (!sel || sel.disabled || !/^\d+$/.test(sel.value || "")) bad = "Pick a deck first.";
      else if (!/^[0-9]{1,2}$/.test(qty.value.trim()) || parseInt(qty.value, 10) < 1) bad = "Copies must be a whole number from 1 to 99.";
      if (bad) {
        e.preventDefault();
        var at = bad === "Pick a deck first." ? sel : qty, open = window.MtgBox && window.MtgBox.current();
        if (open && open.panel === box) open.fieldError(at, bad);
        else at.focus();
        return;
      }
    }
    $$(".acts button[type=submit]", box).forEach(function (b) { b.disabled = true; b.setAttribute("aria-busy", "true"); });
  });

  function tagPreview(box) {
    var hex = $("#tag-h", box), pick = $("#tag-c", box), pv = $("#tag-pv", box), name = $("#tag-n", box);
    if (!hex || !pv) return;
    var v = hex.value.trim();
    var ok = /^#[0-9a-fA-F]{6}$/.test(v);
    if (ok) {
      if (pick) pick.value = v.toLowerCase();
      pv.style.borderColor = v;
      var sw = $(".lp-swatch", pv);
      if (sw) sw.style.background = v;
    }
    var nm = $(".nm", pv);
    if (nm) nm.textContent = (name && name.value.trim()) || "Preview";
  }
  var tagBox = $("#tag-box");
  if (tagBox) {
    var hexIn = $("#tag-h", tagBox), pickIn = $("#tag-c", tagBox);
    if (pickIn) pickIn.addEventListener("input", function () { if (hexIn) hexIn.value = pickIn.value; tagPreview(tagBox); });
    if (hexIn) hexIn.addEventListener("input", function () { tagPreview(tagBox); });
    var tagName = $("#tag-n", tagBox);
    if (tagName) tagName.addEventListener("input", function () { tagPreview(tagBox); });
    tagPreview(tagBox);
  }

  var defBox = $("#def-box");
  if (defBox) {
    defBox.addEventListener("change", function (e) {
      var t = e.target;
      if (t.name === "main") {
        var c = $("input[name=cat][value='" + CSS.escape(t.value) + "']", defBox);
        if (c) c.checked = true;
      } else if (t.name === "cat") {
        var mains = $$("input[name=main]", defBox);
        var main = mains.filter(function (r) { return r.checked; })[0];
        var ticked = $$("input[name=cat]", defBox).filter(function (c) { return c.checked; });
        if (!t.checked && main && main.value === t.value) main.checked = false;
        main = mains.filter(function (r) { return r.checked; })[0];
        if (!main && ticked.length) {
          var r = mains.filter(function (x) { return x.value === ticked[0].value; })[0];
          if (r) r.checked = true;
        }
      }
    });
    var defForm = $("#def-f", defBox);
    if (defForm) defForm.addEventListener("submit", function (e) {
      if ($$("input[name=cat]", defBox).some(function (c) { return c.checked; })) return;
      e.preventDefault();
      var note = $(".boxnote", defBox);
      if (note) { note.hidden = false; note.className = "notice error boxnote"; note.textContent = "Tick at least one category, or use Clear… to remove them all."; note.scrollIntoView({ block: "nearest" }); }
    });
  }
  function filterRows(q) {
    q = q.trim().toLowerCase();
    var n = 0;
    $$(".lp .ui-table .tr[data-q]").forEach(function (tr) {
      var on = !q || tr.getAttribute("data-q").indexOf(q) >= 0;
      tr.hidden = !on;
      if (on) n++;
    });
    var status = $("[data-filter-count]");
    if (status) status.textContent = q ? n + " shown." : "";
  }
  var searchIn = $(".lp .ui-tools input[type=search]");
  if (searchIn && tab !== "custom") {
    searchIn.addEventListener("input", function () { filterRows(searchIn.value); });
    if (searchIn.value) filterRows(searchIn.value);
    window.addEventListener("pageshow", function () { filterRows(searchIn.value); });
  }
  var searchTimer = null;
  if (searchIn && tab === "custom") {
    var form = searchIn.closest("form");
    var run = function () {
      var q = searchIn.value.trim();
      var href = "/lists/custom" + (q ? "?q=" + encodeURIComponent(q) : "");
      loadRows(href, true).then(function (drawn) {
        if (drawn !== false) try { history.replaceState(null, "", href); } catch (e) {  }
      });
    };
    searchIn.addEventListener("input", function () { clearTimeout(searchTimer); searchTimer = setTimeout(run, 400); });
    window.addEventListener("pageshow", function () {
      if (searchIn.value.trim() !== (new URLSearchParams(location.search).get("q") || "").trim()) run();
    });
    if (form) form.addEventListener("submit", function (e) { e.preventDefault(); clearTimeout(searchTimer); run(); });
  }

  var rowsSeq = 0;
  function loadRows(href, replace) {
    var table = $(".lp .ui-table"), wrap = $(".lp .loadmore"), a = wrap ? $("[data-load-more]", wrap) : null;
    if (!table) return Promise.resolve();
    if (a) { a.setAttribute("aria-busy", "true"); a.setAttribute("aria-disabled", "true"); }
    var mine = replace ? ++rowsSeq : rowsSeq;
    return Menu.getJSON(href).then(function (d) {
      if (mine !== rowsSeq) return false;
      if (!d.ok) { var no = new Error(d.message || ""); no.answered = true; throw no; }
      if (replace) $$(".tr:not(.th)", table).forEach(function (tr) { tr.remove(); });
      var tmp = el("div");
      tmp.innerHTML = d.html;
      var first = null;
      while (tmp.firstChild) { if (!first && tmp.firstChild.nodeType === 1) first = tmp.firstChild; table.appendChild(tmp.firstChild); }
      if (!$(".tr:not(.th)", table)) {
        var empty = el("div", "tr lp-empty");
        empty.appendChild(el("span", "muted", replace ? "No custom card matches that name." : "Nothing more."));
        table.appendChild(empty);
      }
      if (!wrap) { wrap = el("div", "loadmore"); table.insertAdjacentElement("afterend", wrap); }
      wrap.textContent = "";
      if (d.has_more) {
        a = el("a", "btn btn-plain", d.label);
        a.href = d.next; a.rel = "next"; a.setAttribute("data-load-more", "");
        wrap.appendChild(a);
      } else if (d.total) {
        wrap.appendChild(el("p", "muted", d.done));
      }
      var count = $(".lp-head h1 .cn, .list-head .ui-sub");
      if (count && d.total != null) {
        var unit = count.closest(".lp-head") ? (d.total === 1 ? " card" : " cards") : "";
        count.textContent = d.total.toLocaleString() + unit;
      }
      if (!replace && first) { var k = $(".kebab", first); if (k) k.focus({ preventScroll: true }); }
      return true;
    }).catch(function (err) {
      if (mine !== rowsSeq) return false;
      if (a) { a.removeAttribute("aria-busy"); a.removeAttribute("aria-disabled"); }
      toast((err && err.answered && err.message) || "No connection; the rows could not be read. Try again.", { error: true });
      return false;
    });
  }
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest(".lp .loadmore [data-load-more]") : null;
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault();
    if (a.getAttribute("aria-disabled") === "true") return;
    loadRows(a.getAttribute("href"), false);
  });

  function pinChanged(tr, patch) {
    var d = dataOf(tr);
    Object.keys(patch).forEach(function (k) { d[k] = patch[k]; });
    tr.setAttribute("data-row", JSON.stringify(d));
    return d;
  }
  function drawCopies(tr, q) {
    var step = $(".lp-step", tr);
    if (!step) return;
    var n = $(".n", step), bs = $$("button", step);
    if (n) n.textContent = q;
    if (bs[0]) {
      bs[0].value = String(q - 1);
      if (q <= 1) { bs[0].setAttribute("data-removes", ""); bs[0].title = "Below 1 removes the pin"; }
      else { bs[0].removeAttribute("data-removes"); bs[0].title = "One fewer"; }
    }
    if (bs[1]) { bs[1].value = String(q + 1); bs[1].disabled = q >= 100; }
  }
  root.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".lp-step button") : null;
    if (!b) return;
    e.preventDefault();
    var tr = b.closest(".tr"), form = b.closest("form");
    if (b.hasAttribute("data-removes")) { openBox("pin-rm", "", tr, b); return; }
    var want = parseInt(b.value, 10);
    if (!(want >= 1)) return;
    var held = document.activeElement === b;
    $$("button", form).forEach(function (x) { x.disabled = true; });
    form.setAttribute("aria-busy", "true");
    var free = function () {
      if (!held || (document.activeElement && document.activeElement !== document.body)) return;
      var to = b.disabled ? $$("button", form).filter(function (x) { return !x.disabled; })[0] : b;
      if (to) to.focus();
    };
    postForm(form.getAttribute("action"), { action: "edit", pin_id: $("[name=pin_id]", form).value, quantity: want, seen: JSON.stringify({ quantity: dataOf(tr).quantity }) }).then(function (d) {
      form.removeAttribute("aria-busy");
      $$("button", form).forEach(function (x) { x.disabled = false; });
      if (d.now) pinChanged(tr, { quantity: d.now.quantity });
      if (!d.ok) { drawCopies(tr, dataOf(tr).quantity); Menu.fail(d, "Archidekt refused the change."); free(); return; }
      pinChanged(tr, { quantity: want });
      drawCopies(tr, want);
      free();
      said(d, "Saved on Archidekt.", form.getAttribute("action"));
    });
  });
  $$(".lp-note textarea[data-saves]").forEach(function (ta) {
    var form = ta.closest("form"), tr = ta.closest(".tr"), seen = $("[name=seen]", form);
    var saving = Promise.resolve();
    var saveNote = function () { saving = saving.catch(function () {}).then(sendNote); };
    var sendNote = function () {
      var was = dataOf(tr).notes || "";
      if (ta.value === was) return null;
      var text = ta.value, draft = window.MtgDraft, mark = form.__draft && form.__draft.mark ? form.__draft.mark() : "";
      ta.setAttribute("aria-busy", "true");
      return postForm(form.getAttribute("action"), { action: "edit", pin_id: $("[name=pin_id]", form).value, notes: text, seen: seen.value }).then(function (d) {
        ta.removeAttribute("aria-busy");
        if (d.now) { pinChanged(tr, { notes: d.now.notes }); seen.value = JSON.stringify({ notes: d.now.notes }); }
        if (!d.ok) { Menu.fail(d, "Archidekt refused the note."); return; }
        pinChanged(tr, { notes: text });
        seen.value = JSON.stringify({ notes: text });
        if (draft && draft.accepted) draft.accepted(form.getAttribute("data-draft"), mark);
        else if (draft && ta.value === text) draft.clear(form.getAttribute("data-draft"));
        said(d, "Saved on Archidekt.", form.getAttribute("action"));
      });
    };
    ta.addEventListener("blur", saveNote);
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ta.blur(); }
    });
    form.addEventListener("submit", function (e) { e.preventDefault(); saveNote(); });
  });
  function changePrinting(tr) {
    var Pick = window.MtgPrintPick;
    var d = dataOf(tr);
    if (!Pick) { Menu.whenClosed(function () { location.href = "/cards?q=" + encodeURIComponent(d.name); }); return; }
    var finish = String(d.finish || "normal").toLowerCase();
    Pick.open({
      name: d.name,
      current: d.set_code ? { set: d.set_code, number: d.collector_number } : null,
      finish: finish === "normal" ? "normal" : finish,
      returnFocus: kebabOf(tr),
      pickLabel: "Use this printing",
      onPick: function (p, info) {
        var form = $(".lp-step", tr);
        var fin = info && info.finish ? info.finish : finish;
        var ark = { normal: "Normal", foil: "Foil", etched: "Etched" }[fin] || "Normal";
        return postForm("/lists/pins", {
          action: "edit", pin_id: d.id, set_code: p.set, collector_number: p.collector_number, finish: ark
        }).then(function (r) {
          if (!r.ok) { Menu.fail(r, "Archidekt refused the printing."); return false; }
          said(r, "Saved on Archidekt.");
          pinChanged(tr, { set_code: p.set, collector_number: p.collector_number, set_name: p.set_name || "", finish: ark });
          var s = $(".title .s", tr);
          if (s) s.textContent = (p.set_name ? p.set_name + " (" + String(p.set).toUpperCase() + ") " : String(p.set).toUpperCase() + " ") + p.collector_number + (ark !== "Normal" ? " · " + ark : "");
          var img = $(".lp-thumb", tr);
          if (img && img.tagName === "IMG" && p.uid) img.src = img.src.replace(/\/[^/]+\.(jpg|png)(\?|$)/, "/" + p.uid + ".jpg$2");
          if (form) form.focus && form.focus();
          return true;
        });
      }
    });
  }

  function showFace(box, p) {
    $$(".lp-faces [role=tab]", box).forEach(function (t) {
      var on = t.getAttribute("data-face") === p;
      t.setAttribute("aria-selected", on ? "true" : "false");
      var pane = document.getElementById(t.getAttribute("aria-controls"));
      if (pane) pane.hidden = !on;
    });
  }
  function backFace(box) {
    var back = $("#cc-back", box), t = $(".lp-faces [data-face=b]", box);
    if (!t) return;
    t.disabled = !(back && back.checked);
    if (t.disabled && t.getAttribute("aria-selected") === "true") showFace(box, "f");
  }
  var ccBox = $("#cc-box");
  if (ccBox) {
    ccBox.addEventListener("click", function (e) {
      var t = e.target.closest ? e.target.closest(".lp-faces [role=tab]") : null;
      if (t && !t.disabled) { showFace(ccBox, t.getAttribute("data-face")); return; }
      var pick = e.target.closest ? e.target.closest(".lp-pick") : null;
      if (pick && !pick.disabled) { e.preventDefault(); choosePicture(ccBox, pick); }
    });
    var backSw = $("#cc-back", ccBox);
    if (backSw) backSw.addEventListener("change", function () { backFace(ccBox); if (backSw.checked) showFace(ccBox, "b"); });
    var ccForm = $("#cc-f", ccBox);
    if (ccForm) ccForm.addEventListener("submit", function (e) {
      var n = $("#f-n", ccBox), t = $("#f-t", ccBox), err = $("#cc-err", ccBox);
      var bad = !n.value.trim() ? "Give the card a name." : !t.value.trim() ? "Give the card at least one type." : "";
      if (!bad) { err.hidden = true; return; }
      e.preventDefault();
      e.stopImmediatePropagation();
      showFace(ccBox, "f");
      var at = !n.value.trim() ? n : t, b = window.MtgBox && window.MtgBox.current();
      if (b && b.panel === ccBox) { err.hidden = true; b.fieldError(at, bad); return; }
      err.hidden = false;
      err.textContent = bad;
      at.focus();
    }, true);
    backFace(ccBox);
    $$(".lp-pick", ccBox).forEach(function (b) {
      var has = $(".lp-crop", b.closest(".lp-img"));
      var editing = $("[name=action]", ccBox).value === "edit";
      b.disabled = !editing;
      var cur = has && has.querySelector("img.lp-cur");
      if (has) resetCrop(has, has.hasAttribute("data-has"), cur ? cur.getAttribute("src") : "");
    });
    ccBox.__ccName = $("[name=was_name]", ccBox).value;
  }
  function lost(img) {
    if (!(img instanceof HTMLImageElement) || !(img.classList.contains("lp-cur") || img.classList.contains("custom"))) return;
    if (!img.classList.contains("lp-thumb") && !img.classList.contains("lp-cur")) return;
    var tile = img.nextElementSibling;
    if (tile && tile.classList.contains("img-fallback")) tile.remove();
    if (img.classList.contains("lp-thumb")) {
      var tr = img.closest(".tr"), name = tr ? nameOf(tr) : "";
      var type = tr ? $(".sm-hide .cv", tr) : null, sub = tr ? $(".tx .sm-only", tr) : null;
      var slot = el("span", "lp-thumb lp-thumb-none");
      slot.setAttribute("role", "img");
      slot.setAttribute("aria-label", [name, type ? type.textContent.trim() : ""].filter(Boolean).join(", ") + " (picture unavailable)");
      slot.appendChild(icon("image-off"));
      img.replaceWith(slot);
      if (sub && !$(".lp-nopic", sub)) sub.appendChild(el("span", "lp-nopic", " · picture unavailable"));
      if (type && !$(".lp-nopic", type)) type.appendChild(el("span", "muted lp-nopic", " · picture unavailable"));
    } else {
      pictureWords(img.closest(".lp-crop"));
    }
  }
  document.addEventListener("error", function (e) { lost(e.target); }, true);
  $$("img.custom, img.lp-cur").forEach(function (img) {
    if (img.getAttribute("src") && img.complete && !img.naturalWidth) lost(img);
  });
  function pictureWords(crop) {
    if (!crop) return;
    var p = crop.getAttribute("data-crop") || "f", box = crop.closest(".ui-box") || document;
    var v = function (k) { var i = $("#" + p + "-" + k, box); return i ? i.value.trim() : ""; };
    var type = [v("su"), v("t")].filter(Boolean).join(" ");
    if (v("st")) type = type ? type + " — " + v("st") : v("st");
    crop.textContent = "";
    if (v("n")) crop.appendChild(el("span", "lp-nm", v("n")));
    if (type) crop.appendChild(el("span", "lp-ty", type));
    crop.appendChild(el("span", "lp-why", "Picture set, but it can't be shown right now"));
    keepFit(crop);
  }
  function keepFit(crop) {
    fitWords(crop);
    if (window.ResizeObserver && !crop.__fit) {
      crop.__fit = new ResizeObserver(function () { fitWords(crop); });
      crop.__fit.observe(crop.parentNode);
    }
  }
  function fitWords(crop) {
    crop.style.removeProperty("font-size");
    if ($("img", crop) || !crop.offsetWidth) return;
    var css = getComputedStyle(crop), size = parseFloat(css.fontSize), most = crop.offsetWidth * 1.4 + 1;
    var room = crop.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight) + 0.5;
    var plain = !$("span", crop), words = document.createRange();
    words.selectNodeContents(crop);
    var wide = function () {
      if (plain) return words.getBoundingClientRect().width > room;
      return $$("span", crop).some(function (s) { return s.getBoundingClientRect().width > room; });
    };
    crop.style.overflowWrap = "normal";
    if (plain) crop.style.whiteSpace = "nowrap";
    while (size > 8 && (crop.offsetHeight > most || wide())) {
      size = Math.max(8, size - 0.5);
      crop.style.fontSize = size + "px";
    }
    crop.style.removeProperty("overflow-wrap");
    crop.style.removeProperty("white-space");
  }
  var MAX_BYTES = 1500000;
  function resetCrop(crop, has, cur) {
    crop.__saved = { has: has, cur: cur || "" };
    drawCrop(crop, has, cur);
  }
  function savedCrop(crop) {
    var was = crop.__saved || { has: false, cur: "" };
    drawCrop(crop, was.has, was.cur);
  }
  function drawCrop(crop, has, cur) {
    if (crop.__url) { try { URL.revokeObjectURL(crop.__url); } catch (e) {  } crop.__url = null; }
    crop.style.removeProperty("font-size");
    crop.textContent = has ? "Picture set" : "No picture yet";
    if (has) crop.setAttribute("data-has", "1"); else crop.removeAttribute("data-has");
    if (has && cur) {
      var im = el("img", "lp-cur");
      im.alt = "";
      im.draggable = false;
      im.src = cur;
      crop.appendChild(im);
    }
    crop.classList.remove("has");
    crop.__img = null;
    var ui = crop.parentNode.querySelector(".lp-cropper");
    if (ui) ui.remove();
    keepFit(crop);
  }
  function choosePicture(box, btn) {
    var input = el("input");
    input.type = "file";
    input.accept = "image/jpeg,image/png,image/webp";
    input.className = "lp-file";
    input.addEventListener("change", function () {
      var f = input.files && input.files[0];
      input.remove();
      if (!f) return;
      if (["image/jpeg", "image/png", "image/webp"].indexOf(f.type) < 0) { toast("Choose a JPEG, PNG or WebP picture.", { error: true }); return; }
      if (f.size > MAX_BYTES) { toast("The picture is larger than 1.5 MB, Archidekt's limit. Choose a smaller one.", { error: true }); return; }
      startCrop(box, btn, f);
    });
    box.appendChild(input);
    input.click();
  }
  function startCrop(box, btn, file) {
    var p = btn.getAttribute("data-for") ? btn.getAttribute("data-for").charAt(0) : (btn.closest("#cc-face-b") ? "b" : "f");
    var face = p === "b" ? "back" : "front";
    var crop = $(".lp-crop[data-crop='" + p + "']", box);
    if (!crop) return;
    savedCrop(crop);
    var url = URL.createObjectURL(file);
    crop.__url = url;
    var img = el("img");
    img.alt = "";
    img.draggable = false;
    var st = { s: 1, min: 1, ox: 0, oy: 0, W: 0, H: 0, w: 0, h: 0 };
    function place() {
      var W = crop.clientWidth, H = crop.clientHeight;
      st.W = W; st.H = H;
      st.ox = Math.min(0, Math.max(W - st.w * st.s, st.ox));
      st.oy = Math.min(0, Math.max(H - st.h * st.s, st.oy));
      img.style.width = (st.w * st.s) + "px";
      img.style.height = (st.h * st.s) + "px";
      img.style.transform = "translate(" + st.ox + "px," + st.oy + "px)";
    }
    img.addEventListener("load", function () {
      st.w = img.naturalWidth; st.h = img.naturalHeight;
      if (!st.w || !st.h) { toast("That picture could not be read.", { error: true }); savedCrop(crop); return; }
      crop.textContent = "";
      crop.removeAttribute("data-has");
      crop.classList.add("has");
      crop.appendChild(img);
      var W = crop.clientWidth, H = crop.clientHeight;
      st.min = Math.max(W / st.w, H / st.h);
      st.s = st.min;
      st.ox = (W - st.w * st.s) / 2;
      st.oy = (H - st.h * st.s) / 2;
      place();
      zoom.min = "1"; zoom.max = "300"; zoom.value = "1";
      ui.hidden = false;
    });
    img.addEventListener("error", function () { toast("That picture could not be read.", { error: true }); savedCrop(crop); });
    var ui = el("div", "lp-cropper");
    ui.hidden = true;
    var zl = el("label", "lp-zoom");
    zl.appendChild(el("span", "small", "Size"));
    var zoom = el("input");
    zoom.type = "range";
    zoom.setAttribute("aria-label", "Picture size");
    zl.appendChild(zoom);
    ui.appendChild(zl);
    ui.appendChild(el("p", "muted small", "Drag the picture to place it in the frame."));
    var acts = el("div", "acts");
    var use = Box.button("Use this picture", "primary", null, { icon: "check" });
    var drop = Box.button("Choose another…", "btn", function () { savedCrop(crop); choosePicture(box, btn); });
    acts.appendChild(drop);
    acts.appendChild(use);
    ui.appendChild(acts);
    crop.insertAdjacentElement("afterend", ui);
    zoom.addEventListener("input", function () {
      var cx = st.W / 2, cy = st.H / 2;
      var ns = st.min * (1 + (parseInt(zoom.value, 10) - 1) / 100);
      st.ox = cx - (cx - st.ox) * ns / st.s;
      st.oy = cy - (cy - st.oy) * ns / st.s;
      st.s = ns;
      place();
    });
    var drag = null;
    crop.addEventListener("pointerdown", function (e) {
      if (!crop.__img) return;
      drag = { x: e.clientX, y: e.clientY, ox: st.ox, oy: st.oy };
      try { crop.setPointerCapture(e.pointerId); } catch (err) {  }
      e.preventDefault();
    });
    crop.addEventListener("pointermove", function (e) {
      if (!drag) return;
      st.ox = drag.ox + (e.clientX - drag.x);
      st.oy = drag.oy + (e.clientY - drag.y);
      place();
    });
    ["pointerup", "pointercancel"].forEach(function (t) { crop.addEventListener(t, function () { drag = null; }); });
    crop.addEventListener("keydown", function (e) {
      if (!crop.__img) return;
      var step = 10, moved = true;
      if (e.key === "ArrowLeft") st.ox += step; else if (e.key === "ArrowRight") st.ox -= step;
      else if (e.key === "ArrowUp") st.oy += step; else if (e.key === "ArrowDown") st.oy -= step;
      else moved = false;
      if (moved) { e.preventDefault(); place(); }
    });
    crop.tabIndex = 0;
    crop.setAttribute("aria-label", "The picture in its frame: drag or use the arrow keys to place it");
    crop.__img = img;
    use.addEventListener("click", function () {
      var name = box.__ccName || $("[name=was_name]", box).value;
      if (!name) { toast("Create the card first, then choose its picture.", { error: true }); return; }
      var l = Math.max(0, Math.round(-st.ox / st.s)), t = Math.max(0, Math.round(-st.oy / st.s));
      var w = Math.min(st.w - l, Math.round(st.W / st.s)), h = Math.min(st.h - t, Math.round(st.H / st.s));
      var fd = new FormData();
      fd.append("csrf", Menu.csrf());
      fd.append("name", name);
      fd.append("face", face);
      fd.append("crop", l + "," + t + "," + w + "," + h);
      fd.append("picture", file, file.name || "picture");
      use.disabled = true; drop.disabled = true;
      use.setAttribute("aria-busy", "true");
      window.MtgFetch.answer("/lists/custom/picture", { method: "POST", body: fd })
        .then(function (d) {
          use.disabled = false; drop.disabled = false; use.removeAttribute("aria-busy");
          if (!d.ok) { Menu.fail(d, "Archidekt refused the picture."); return; }
          var here = (box.__ccName || $("[name=was_name]", box).value) === name;
          if (here && crop.__img === img) resetCrop(crop, true);
          else if (here) crop.__saved = { has: true, cur: "" };
          said(d, "Picture saved on Archidekt and read back.");
          var tr = $$(".lp .ui-table .tr[data-row]").filter(function (x) { return nameOf(x) === name; })[0];
          if (tr) { var patch = {}; patch[face + "ImageUrl"] = "set"; pinChanged(tr, patch); }
          if (here) btn.focus();
        });
    });
    img.src = url;
  }
})();
