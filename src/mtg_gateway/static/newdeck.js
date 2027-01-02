"use strict";
(function () {
  var form = document.getElementById("ndf");
  if (!form) return;
  var $ = function (sel, root) { return (root || form).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || form).querySelectorAll(sel)); };
  var tabs = $$(".nd-tabs [role=tab]");
  var src = $(".nd-src"), pick = $(".nd-src .filepick"), area = $("#source"), readAs = $(".nd-as");
  var name = $("#name"), count = $(".nd-cnt");
  var fmt = $("#format"), priv = $("input[name=private]"), theory = $("input[name=theorycrafted]"), game = $("#game");
  var tileName = $(".nd-pt"), tileFmt = $(".nd-pf"), tileN = $(".nd-pn"), tileIni = $(".ndtile .ini"), tileCards = $(".nd-pc");

  function show(key) {
    form.setAttribute("data-src", key);
    tabs.forEach(function (t) {
      var on = t.getAttribute("data-src") === key;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
    });
    if (src) src.hidden = key === "empty";
    if (pick) pick.hidden = key !== "file";
    if (area) area.hidden = key === "file" && !area.value;
    if (readAs) readAs.hidden = key === "empty";
    if (key === "paste" && area) area.focus();
  }
  tabs.forEach(function (t) {
    t.addEventListener("click", function () { if (!t.disabled) show(t.getAttribute("data-src")); });
  });
  var kept = form.__draft && form.__draft.restored;
  show(kept && area && area.value && form.getAttribute("data-src") === "empty" ? "paste" : (form.getAttribute("data-src") || "empty"));

  function csvRows(text) {
    var rows = [], row = [], cell = "", quoted = false;
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i);
      if (quoted) {
        if (ch !== '"') cell += ch;
        else if (text.charAt(i + 1) === '"') { cell += ch; i++; }
        else quoted = false;
      } else if (ch === '"') quoted = true;
      else if (ch === ",") { row.push(cell); cell = ""; }
      else if (ch === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
      else if (ch !== "\r") cell += ch;
    }
    row.push(cell); rows.push(row);
    return rows.filter(function (r) { return r.some(function (c) { return c.trim(); }); });
  }
  function added(list) {
    var n = list.reduce(function (sum, q) { return sum + q; }, 0);
    return list.every(function (q) { return q > 0 && q % 1 === 0; }) ? n : 0;
  }
  function csvCards(text) {
    var rows = csvRows(text), at = (rows.shift() || []).map(function (h) { return h.replace(/^\uFEFF/, "").trim().toLowerCase(); })
      .reduce(function (found, h, i) { return found < 0 && /^(quantity|count|qty)$/.test(h) ? i : found; }, -1);
    return at < 0 ? 0 : added(rows.map(function (r) { return Number((r[at] || "").trim()); }));
  }
  function jsonCards(text) {
    var data;
    try { data = JSON.parse(text); } catch (e) { return 0; }
    var rows = Array.isArray(data) ? data : data && data.cards;
    return Array.isArray(rows) ? added(rows.map(function (r) { return !r ? 0 : r.quantity === undefined ? 1 : Number(r.quantity); })) : 0;
  }
  function cards() {
    if (!area || form.getAttribute("data-src") === "empty") return 0;
    var n = 0, kind = ($("#kind") || {}).value;
    if (kind === "csv") return csvCards(area.value);
    if (kind === "json") return jsonCards(area.value);
    area.value.split(/\r?\n/).forEach(function (line) {
      line = line.trim();
      if (!line || line.charAt(0) === "#" || line.charAt(0) === "/" || /^(commander|sideboard|maybeboard|main(board)?|deck):?$/i.test(line)) return;
      var m = line.match(/^(\d+)\s*x?\s+\S/i);
      n += m ? Number(m[1]) : 1;
    });
    return n;
  }
  function preview() {
    var nm = name ? name.value.trim() : "";
    if (count) count.textContent = (name ? name.value.length : 0) + "\u00a0/\u00a0120";
    if (tileName) { tileName.textContent = nm || "Unnamed deck"; tileName.classList.toggle("muted", !nm); }
    if (tileIni) tileIni.textContent = (nm || "Unnamed deck").charAt(0).toUpperCase();
    if (tileFmt && fmt) {
      var label = fmt.options[fmt.selectedIndex] ? fmt.options[fmt.selectedIndex].text : "";
      var gameLabel = game && game.value !== "any" && game.options[game.selectedIndex] ? game.options[game.selectedIndex].text : "";
      tileFmt.textContent = label + " · " + (priv && priv.checked ? "Private" : "Public") +
        (theory && theory.checked ? " · Theorycrafted" : "") + (gameLabel ? " · " + gameLabel : "");
    }
    var n = cards();
    if (tileN) {
      tileN.hidden = !n && form.getAttribute("data-src") !== "empty" && !!area && !!area.value.trim();
      tileN.textContent = n + (n === 1 ? " card" : " cards");
    }
    if (tileCards) {
      tileCards.hidden = !n;
      tileCards.textContent = n ? n + (n === 1 ? " card" : " cards") + " named in the list; Archidekt checks the names." : "";
    }
  }
  ["input", "change"].forEach(function (t) { form.addEventListener(t, preview); });
  preview();

  var folder = $("#nd-folder"), shell = form.closest(".ui-box"), reading = false, standIn = false, asked = false, failed = null;
  var LOOSE = " Without a folder the deck goes to the top level; you can move it later.";
  var draft = form.__draft && window.MtgDraft ? window.MtgDraft.read(form.__draft.key) : null;
  var wanted = draft && draft.v ? String(draft.v.folder_id || "") : "";
  if (folder && wanted && !Array.prototype.some.call(folder.options, function (o) { return o.value === wanted; })) {
    standIn = true;
    folder.add(new Option("The folder of your draft", wanted));
    if (form.__draft.restored) folder.value = wanted;
    else {
      var key = form.__draft.key;
      form.__draft.key = "";
      window.MtgDraft.keep(form, key);
      window.MtgDraft.clear("");
    }
    showFolder();
  }
  function showFolder() {
    if (window.MtgSelect) window.MtgSelect.refresh(folder);
    roomForFolder();
  }
  function roomForFolder() {
    var row = folder && folder.closest(".nd-top"), shown = document.getElementById("nd-folder-btn");
    if (!row || !shown || !shown.offsetWidth) return;
    row.classList.remove("nd-long");
    var text = document.createRange(), tops = {};
    text.selectNodeContents(shown);
    Array.prototype.forEach.call(text.getClientRects(), function (r) { if (r.width) tops[Math.round(r.top)] = true; });
    row.classList.toggle("nd-long", Object.keys(tops).length > 2);
  }
  if (folder) {
    folder.addEventListener("change", function () { requestAnimationFrame(roomForFolder); });
    if (window.ResizeObserver) {
      var formWidth = 0;
      new ResizeObserver(function () {
        if (form.clientWidth === formWidth) return;
        formWidth = form.clientWidth;
        roomForFolder();
      }).observe(form);
    }
  }
  function describe(id) {
    [folder, document.getElementById("nd-folder-btn")].forEach(function (e) {
      if (!e) return;
      if (id) e.setAttribute("aria-describedby", id); else e.removeAttribute("aria-describedby");
    });
  }
  function say(text) {
    var said = document.getElementById("nd-fs");
    if (!text) {
      if (said) said.remove();
      describe("");
      return null;
    }
    if (!said) {
      said = document.createElement("p");
      said.id = "nd-fs";
      said.className = "muted small";
      said.setAttribute("role", "status");
      folder.closest(".field").appendChild(said);
      describe(said.id);
    }
    said.textContent = text;
    return said;
  }
  function offer(list) {
    var rows = [["", folder.options[0].text]].concat(list.filter(function (f) { return f.depth; }).map(function (f) {
      return [String(f.id), new Array(f.depth).join("\u2003") + f.name];
    }));
    var same = rows.length === folder.options.length && rows.every(function (r, i) {
      return folder.options[i].value === r[0] && folder.options[i].text === new Option(r[1]).text;
    });
    if (same) return;
    var chosen = folder.value, open = document.querySelector("#nd-folder-btn[aria-expanded=true]");
    var row = open && document.getElementById(open.getAttribute("aria-activedescendant"));
    var at = row ? folder.options[Number(row.getAttribute("data-index"))] : null, atValue = at ? at.value : chosen;
    if (open) window.MtgSelect.close();
    folder.textContent = "";
    rows.forEach(function (r) { folder.add(new Option(r[1], r[0], false, r[0] === chosen)); });
    if (open) {
      var now = folder.selectedIndex;
      folder.value = atValue;
      if (folder.selectedIndex < 0) folder.selectedIndex = now;
      open.click();
      folder.selectedIndex = now;
      Array.prototype.forEach.call(document.querySelectorAll("#msel-list [data-index]"), function (e) {
        e.classList.toggle("on", Number(e.getAttribute("data-index")) === now);
      });
    }
    showFolder();
    if (chosen && folder.value !== chosen) say("The folder chosen before is not there any more." + LOOSE);
  }
  function tell() {
    var said = say(failed.text + (folder.value ? " The deck goes to the folder of your draft." : LOOSE));
    failed.actions.forEach(function (a) { said.appendChild(document.createTextNode(" ")); said.appendChild(a); });
  }
  function readFolders() {
    if (asked || reading || !folder || !window.MtgFetch) return;
    asked = reading = true;
    failed = null;
    var known = folder.options.length > (standIn ? 2 : 1);
    if (!known) say("Reading your folders…");
    window.MtgFetch.answer("/decks/api/folders", { ownBusy: true }).then(function (d) {
      reading = false;
      if (d.ok && Array.isArray(d.folders)) {
        say("");
        offer(d.folders);
        standIn = false;
        return;
      }
      if (known) return;
      failed = window.MtgFetch.problem(d, "your folders could not be read");
      tell();
    });
  }
  if (folder) {
    form.addEventListener("input", function () {
      if (standIn && !folder.value) {
        standIn = false;
        folder.querySelector("option:last-child").remove();
        showFolder();
        if (failed) tell();
      }
    });
    form.addEventListener("click", function (e) {
      if (e.target.closest(".draft-note button") && !reading && !failed) say("");
    });
    folder.addEventListener("change", function () { if (!reading && !failed) say(""); });
  }
  if (shell) {
    document.addEventListener("click", function (e) {
      if (e.target.closest && e.target.closest("[data-box-open='" + shell.id + "']") && !reading) asked = false;
    }, true);
    if (shell.contains(document.activeElement)) readFolders();
    shell.addEventListener("focusin", function (e) { if (!shell.contains(e.relatedTarget)) readFolders(); });
  }

  form.addEventListener("submit", function (e) {
    if (name && !name.value.trim()) {
      e.preventDefault();
      var box = window.MtgBox && window.MtgBox.current();
      if (box) box.fieldError(name, "Give the deck a name."); else name.focus();
      return;
    }
    if (form.getAttribute("data-src") === "empty" && area) area.value = "";
    var go = document.querySelector("[form=ndf][data-busy-label]");
    if (go && !go.hasAttribute("aria-busy")) {
      if (window.MtgHold) window.MtgHold(go);
      go.setAttribute("aria-busy", "true");
      var node = null;
      for (var i = go.childNodes.length - 1; i >= 0; i--) if (go.childNodes[i].nodeType === 3 && go.childNodes[i].textContent.trim()) { node = go.childNodes[i]; break; }
      if (node) { go.dataset.busyRestore = node.textContent; node.textContent = " " + go.getAttribute("data-busy-label"); }
    }
  });
})();
