"use strict";
(function () {
  var form = document.getElementById("ndf");
  if (!form) return;
  var $ = function (sel, root) { return (root || form).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || form).querySelectorAll(sel)); };
  var tabs = $$(".nd-tabs [role=tab]");
  var src = $(".nd-src"), pick = $(".nd-src .filepick"), area = $("#source"), readAs = $(".nd-as");
  var name = $("#name"), count = $(".nd-cnt"), nameErr = $("#nd-ne");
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

  function cards() {
    if (!area || form.getAttribute("data-src") === "empty") return 0;
    var n = 0;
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
    if (count) count.textContent = (name ? name.value.length : 0) + "/120";
    if (tileName) { tileName.textContent = nm || "Unnamed deck"; tileName.classList.toggle("muted", !nm); }
    if (tileIni) tileIni.textContent = (nm || "Unnamed deck").charAt(0).toUpperCase();
    if (tileFmt && fmt) {
      var label = fmt.options[fmt.selectedIndex] ? fmt.options[fmt.selectedIndex].text : "";
      var gameLabel = game && game.value !== "any" && game.options[game.selectedIndex] ? game.options[game.selectedIndex].text : "";
      tileFmt.textContent = label + " · " + (priv && priv.checked ? "Private" : "Public") +
        (theory && theory.checked ? " · Theorycrafted" : "") + (gameLabel ? " · " + gameLabel : "");
    }
    var n = cards();
    if (tileN) tileN.textContent = n + (n === 1 ? " card" : " cards");
    if (tileCards) {
      tileCards.hidden = !n;
      tileCards.textContent = n ? n + (n === 1 ? " card" : " cards") + " named in the list; Archidekt checks the names." : "";
    }
    if (nm && nameErr && !nameErr.hidden) { nameErr.hidden = true; name.removeAttribute("aria-invalid"); }
  }
  ["input", "change"].forEach(function (t) { form.addEventListener(t, preview); });
  preview();

  var folder = $("#nd-folder"), shell = form.closest(".ui-box"), asked = false;
  var draft = form.__draft && window.MtgDraft ? window.MtgDraft.read(form.__draft.key) : null;
  var wanted = draft && draft.v ? String(draft.v.folder_id || "") : "";
  function readFolders() {
    if (asked || !folder || folder.options.length > 1 || !window.MtgFetch) return;
    asked = true;
    var said = document.getElementById("nd-fs") || document.createElement("p");
    said.id = "nd-fs";
    said.className = "muted small";
    said.setAttribute("role", "status");
    said.textContent = "Reading your folders…";
    folder.closest(".field").appendChild(said);
    folder.setAttribute("aria-describedby", said.id);
    window.MtgFetch.answer("/decks/api/folders").then(function (d) {
      if (!d.ok || !Array.isArray(d.folders)) {
        asked = false;
        var why = window.MtgFetch.problem(d, "your folders could not be read");
        said.textContent = why.text + " Without a folder the deck goes to the top level; you can move it later.";
        why.actions.forEach(function (a) { said.appendChild(document.createTextNode(" ")); said.appendChild(a); });
        return;
      }
      said.remove();
      folder.removeAttribute("aria-describedby");
      d.folders.forEach(function (f) {
        if (!f.depth) return;
        var o = new Option(new Array(f.depth).join("\u2003") + f.name, String(f.id));
        folder.add(o);
        if (o.value === wanted) o.selected = true;
      });
    });
  }
  if (shell) {
    if (shell.contains(document.activeElement)) readFolders();
    shell.addEventListener("focusin", function (e) { if (!shell.contains(e.relatedTarget)) readFolders(); });
  }

  form.addEventListener("submit", function (e) {
    if (name && !name.value.trim()) {
      e.preventDefault();
      if (nameErr) nameErr.hidden = false;
      name.setAttribute("aria-invalid", "true");
      name.focus();
      return;
    }
    if (form.getAttribute("data-src") === "empty" && area) area.value = "";
    var go = document.querySelector("[form=ndf][data-busy-label]");
    if (go && !go.hasAttribute("aria-busy")) {
      go.setAttribute("aria-busy", "true");
      var node = null;
      for (var i = go.childNodes.length - 1; i >= 0; i--) if (go.childNodes[i].nodeType === 3 && go.childNodes[i].textContent.trim()) { node = go.childNodes[i]; break; }
      if (node) { go.dataset.busyRestore = node.textContent; node.textContent = " " + go.getAttribute("data-busy-label"); }
    }
  });
})();
