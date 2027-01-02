(function () {
  "use strict";
  var Menu = window.MtgMenu, Box = window.MtgBox, Card = window.MtgCardMenu;
  if (!Menu || !Box) return;
  var el = Menu.el, item = Menu.item, link = Menu.link, sep = Menu.sep, toast = Menu.toast, post = Menu.post, getJSON = Menu.getJSON;
  var enc = encodeURIComponent;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var TOP = "No folder";

  function sendNumber() {
    var out = "", bytes = new Uint8Array(12);
    window.crypto.getRandomValues(bytes);
    for (var i = 0; i < bytes.length; i++) out += ("0" + bytes[i].toString(16)).slice(-2);
    return out;
  }
  var numbers = {};
  function cloneNumber(id) {
    var kept = numbers[id];
    if (!kept || Date.now() - kept.at >= WAIT_MS) kept = numbers[id] = { is: sendNumber(), at: Date.now() };
    return kept.is;
  }
  function cloneDeck(d) {
    submitForm("/decks/" + enc(d.id) + "/clone", { menu_id: cloneNumber(d.id) }, "Cloning “" + d.name + "” on Archidekt…", true);
  }

  function hiddenForm(action, fields) {
    var f = el("form");
    f.method = "post";
    f.action = action;
    f.hidden = true;
    var all = { csrf: Menu.csrf() };
    Object.keys(fields || {}).forEach(function (k) { all[k] = fields[k]; });
    Object.keys(all).forEach(function (k) {
      var i = el("input");
      i.type = "hidden"; i.name = k; i.value = all[k];
      f.appendChild(i);
    });
    document.body.appendChild(f);
    return f;
  }
  var underWay = {}, told = false, WAIT_MS = 120000;
  window.addEventListener("pageshow", function () { underWay = {}; numbers = {}; });
  document.addEventListener("mtg:stopped", function () {
    if (told) Menu.dismissToast();
    told = false;
    underWay = {};
  });
  if (window.navigation && window.navigation.addEventListener) window.navigation.addEventListener("navigateerror", function () {
    Object.keys(underWay).forEach(function (k) { if (underWay[k].again) delete underWay[k]; });
  });
  function submitForm(action, fields, said, joins) {
    if (underWay[action] && Date.now() - underWay[action].at < WAIT_MS) {
      toast("The gateway is still working on this. Its page opens when it is done.", { ms: WAIT_MS });
      return;
    }
    told = true;
    underWay[action] = { at: Date.now(), again: !!joins };
    if (said) toast(said, { ms: WAIT_MS });
    if (window.MtgNavStart) window.MtgNavStart(WAIT_MS);
    Menu.whenClosed(function () {
      document.dispatchEvent(new CustomEvent("mtg:sent"));
      hiddenForm(action, fields).submit();
    });
  }
  function field(labelText, input, id) {
    var wrap = el("div", "field");
    var lab = el("label", null, labelText);
    input.id = id;
    lab.htmlFor = id;
    wrap.appendChild(lab);
    wrap.appendChild(input);
    return wrap;
  }
  function textInput(value, o) {
    o = o || {};
    var i = el("input");
    i.type = "text";
    i.value = value || "";
    i.autocomplete = "off";
    if (o.maxlength) i.maxLength = o.maxlength;
    if (o.placeholder) i.placeholder = o.placeholder;
    if (o.shorter) i.setAttribute("data-ph", o.shorter);
    return i;
  }
  function cancelButton(text) { return Box.button(text || "Cancel", "btn", null, { cancel: true }); }
  function loading(text) {
    var p = el("p", "muted loading", text || "Reading from Archidekt…");
    p.setAttribute("role", "status");
    return p;
  }
  function failed(box, d, what) {
    var pr = window.MtgFetch.problem(d, null), waiting = $(".loading", box.body);
    if (!box.isOpen()) {
      if (what) toast(lateText(d, what, pr.text), { error: true, actions: pr.actions });
      return;
    }
    if (waiting) waiting.remove();
    box.busy(false);
    box.note(pr.text, true, pr.actions);
  }
  function lateText(d, what, text) {
    if (d.signedOut || d.noConnection) return window.MtgFetch.problem(d, what).text;
    if (!d.lost) return what + ": " + text;
    return window.MtgFetch.problem({ lost: true, noConnection: true }, what).text;
  }
  function done(box, notice, said, folder) {
    var ticking = document.body.classList.contains("decks-selecting");
    if (onDecks() && (box.isOpen() || !Box.isOpen() && !ticking)) return reloadDecks(notice, folder);
    box.close();
    var again = onDecks() ? Box.button("Reload", "btn", function () { reloadDecks("", folder); }) : null;
    toast(said, { ok: true, actions: again ? [again] : [], ms: again ? WAIT_MS : 0 });
  }
  function showName(id, name) {
    $$("li.deck[data-deck-id='" + id + "'], .rd[data-deck-id='" + id + "']").forEach(function (li) {
      li.setAttribute("data-deck-name", name);
      $$(".name, .nm, a[data-deck-name] > span", li).forEach(function (n) { n.textContent = name; if (n.title) n.title = name; });
      $$("a[data-deck-name]", li).forEach(function (a) { a.setAttribute("data-deck-name", name); });
      var kebab = $(".kebab", li);
      if (kebab) kebab.setAttribute("aria-label", "Menu for " + name);
    });
  }
  function currentFolder() {
    var i = $("#listform input[name=folder]");
    var v = i ? i.value : new URLSearchParams(location.search).get("folder");
    return v || "";
  }
  function reloadDecks(notice, folder) {
    var f = folder === undefined ? currentFolder() : folder;
    var q = [];
    if (f) q.push("folder=" + enc(f));
    if (notice) q.push("ok=" + enc(notice));
    location.href = "/decks" + (q.length ? "?" + q.join("&") : "");
  }
  function onDecks() { return location.pathname === "/decks"; }
  function typedGate(input, name, button) {
    var why = $("label[for='" + input.id + "']");
    if (why) { why.id = why.id || input.id + "-why"; button.setAttribute("aria-describedby", why.id); }
    var check = function () {
      var ok = Menu.norm(input.value) === Menu.norm(name);
      button.disabled = !ok;
      if (ok) button.removeAttribute("data-gate-off"); else button.setAttribute("data-gate-off", "");
    };
    input.addEventListener("input", check);
    check();
  }
  function treeRadios(info, current, skip, name) {
    var wrap = el("div", "tree");
    wrap.setAttribute("role", "radiogroup");
    wrap.setAttribute("aria-label", "Folders");
    var rows = [{ id: null, name: TOP, depth: 0 }].concat((info.folders || []).filter(function (f) { return f.depth > 0; }));
    rows.forEach(function (f) {
      if (f.id !== null && skip[f.id]) return;
      var lab = el("label");
      lab.style.paddingLeft = "calc(min(.4rem, 2cqi) + " + Math.max(0, f.depth - 1) + " * min(1.2rem, 18px, 5cqi))";
      var r = el("input");
      r.type = "radio";
      r.name = name || "mv";
      r.value = f.id === null ? "" : String(f.id);
      r.checked = f.id === current;
      lab.appendChild(r);
      lab.appendChild(Menu.icon(f.id === null ? "decks" : "folder"));
      var nm = el("span", "nm");
      nm.textContent = f.name;
      lab.appendChild(nm);
      wrap.appendChild(lab);
    });
    return wrap;
  }
  function mustPick(box, tree, ok, why) {
    if ($("input:checked", tree)) return;
    ok.disabled = true;
    ok.setAttribute("data-gate-off", "");
    tree.addEventListener("change", function () { ok.disabled = false; ok.removeAttribute("data-gate-off"); });
    box.note(why, true);
  }
  function picked(wrap, name) {
    var r = $("input[name=" + (name || "mv") + "]:checked", wrap);
    return r ? (r.value ? Number(r.value) : null) : null;
  }
  function familyOf(info, fid) {
    var out = {};
    out[fid] = true;
    var more = true;
    while (more) {
      more = false;
      (info.folders || []).forEach(function (f) {
        if (f.parent !== null && f.parent !== undefined && out[f.parent] && !out[f.id]) { out[f.id] = true; more = true; }
      });
    }
    return out;
  }
  function folderSelect(info, current) {
    var s = el("select");
    var rows = (info.folders || []).filter(function (f) { return f.depth > 0; });
    var o = el("option", null, TOP);
    o.value = "";
    s.appendChild(o);
    rows.forEach(function (f) {
      var op = el("option", null, "\u2003".repeat(Math.max(0, f.depth - 1)) + f.name);
      op.value = String(f.id);
      if (current !== null && current !== undefined && String(current) === String(f.id)) op.selected = true;
      s.appendChild(op);
    });
    return s;
  }

  function renameDeck(d) {
    var input = textInput(d.name, { maxlength: 200 });
    var ok = Box.button("Rename", "primary", function () {
      var name = input.value.trim();
      if (!name) { box.fieldError(input, "Give the deck a name."); return; }
      box.busy(true);
      post("/decks/api/decks/" + enc(d.id) + "/rename", { name: name }).then(function (r) {
        if (!r.ok) return failed(box, r, "“" + d.name + "” was not renamed");
        showName(d.id, r.name || name);
        done(box, r.notice || "saved", "“" + d.name + "” is now “" + (r.name || name) + "” on Archidekt.");
      });
    }, { icon: "check" });
    var box = Box.open({
      title: "Rename deck",
      body: field("New name", input, "mb-name"),
      actions: [cancelButton(), ok],
      returnFocus: d.focus
    });
    input.select();
  }
  function folderNow(d) {
    if (d.folder !== null) return Promise.resolve(d.folder);
    return getJSON("/api/decks/mine").then(function (r) {
      var row = (r.decks || []).filter(function (x) { return String(x.id) === String(d.id); })[0];
      return row ? row.folder_id : undefined;
    });
  }
  function moveDeck(d) {
    var box = Box.open({ title: "Move “" + d.name + "”", body: loading(), actions: [cancelButton()], returnFocus: d.focus });
    Promise.all([getJSON("/decks/api/folders"), folderNow(d)]).then(function (got) {
      var info = got[0];
      if (!info.ok) return failed(box, info);
      var current = got[1] ? Number(got[1]) : got[1] === undefined ? undefined : null;
      if (current === info.root_id) current = null;
      var tree = treeRadios(info, current, {});
      var ok = Box.button("Move", "primary", function () {
        box.busy(true);
        post("/decks/api/decks/" + enc(d.id) + "/move", { folder_id: picked(tree) }).then(function (r) {
          if (!r.ok) return failed(box, r, "“" + d.name + "” was not moved");
          done(box, r.notice || "moved", "“" + d.name + "” is moved on Archidekt.");
        });
      }, { icon: "moveto" });
      box.setBody(tree);
      box.setActions([cancelButton(), ok]);
      mustPick(box, tree, ok, "The deck's folder could not be read. Pick the folder it goes to.");
      box.focusFirst();
    });
  }
  function deleteDeck(d) {
    var box = Box.open({ title: "Delete “" + d.name + "”?", body: loading(), actions: [cancelButton("Keep it")], returnFocus: d.focus });
    getJSON("/decks/api/decks/" + enc(d.id) + "/delete-info").then(function (info) {
      if (!info.ok) return failed(box, info);
      var name = info.name || d.name;
      box.setTitle("Delete “" + name + "”?");
      var body = el("div", "stack");
      var n = info.cards || 0;
      body.appendChild(el("p", null, "This deletes the deck (" + n + " card" + (n === 1 ? "" : "s") + ") from your Archidekt account. "
        + "A snapshot stays under History, and History can make a new deck from it. Archidekt has no undo for a deleted deck."));
      var input = textInput("", { maxlength: 200, placeholder: name, shorter: "Deck name|Name" });
      body.appendChild(field("Type the deck's name to confirm", input, "mb-typed"));
      var ok = Box.button("Delete this deck", "danger", function () {
        box.busy(true);
        post("/decks/api/decks/" + enc(d.id) + "/delete", { typed_name: input.value }).then(function (r) {
          if (!r.ok) return failed(box, r, "“" + name + "” was not deleted");
          if (box.isOpen()) { location.href = "/decks?ok=" + enc(r.notice || "deleted"); return; }
          $$("li.deck[data-deck-id='" + d.id + "'], .rd[data-deck-id='" + d.id + "']").forEach(function (li) {
            var list = li.parentNode;
            li.remove();
            list.dispatchEvent(new CustomEvent("decks:loaded", { bubbles: true }));
          });
          done(box, r.notice || "deleted", "“" + name + "” is deleted from Archidekt.");
        });
      }, { icon: "trash" });
      box.setBody(body);
      box.setActions([cancelButton("Keep it"), ok]);
      typedGate(input, name, ok);
      box.focusFirst();
    });
  }
  function exportDeck(d) {
    var box = Box.open({ title: "Export “" + d.name + "”", body: loading(), actions: [cancelButton("Close")], wide: true, returnFocus: d.focus });
    getJSON("/decks/api/decks/" + enc(d.id) + "/export").then(function (x) {
      if (!x.ok) return failed(box, x);
      box.setTitle("Export “" + (x.name || d.name) + "”");
      var tabs = [["Archidekt text", x.archidekt || ""], ["Plain list", x.plain || ""]];
      if (x.side) tabs.push(["Side and maybe", x.side]);
      tabs.push(["Files", null]);
      var body = document.createDocumentFragment();
      var bar = el("div", "hubseg segc xtabs");
      bar.setAttribute("role", "tablist");
      bar.setAttribute("aria-label", "Export");
      var pane = el("div", "xpane ui-tafade"), more = el("div", "xpane"), area = el("textarea");
      area.readOnly = true;
      pane.appendChild(area);
      var files = el("div", "files");
      more.appendChild(files);
      (x.files || []).forEach(function (f) {
        var a = el("a", "btn", f.label);
        a.href = f.href;
        a.setAttribute("download", "");
        files.appendChild(a);
      });
      var copy = Box.button("Copy", "primary", function () { Menu.copyAndSay(area.value, "Copied."); }, { icon: "copy" });
      var buttons = [];
      function show(i) {
        buttons.forEach(function (b, k) { b.setAttribute("aria-selected", k === i ? "true" : "false"); b.tabIndex = k === i ? 0 : -1; });
        var text = tabs[i][1];
        pane.hidden = copy.hidden = text === null;
        more.hidden = text !== null;
        if (text !== null) { area.value = text; area.setAttribute("aria-label", tabs[i][0]); area.dispatchEvent(new Event("scroll")); }
      }
      tabs.forEach(function (t, i) {
        var b = el("button", null, t[0]);
        b.type = "button";
        b.setAttribute("role", "tab");
        b.addEventListener("click", function () { show(i); });
        buttons.push(b);
        bar.appendChild(b);
      });
      body.appendChild(bar);
      body.appendChild(pane);
      body.appendChild(more);
      if (x.custom_note) body.appendChild(el("p", "muted small", x.custom_note));
      show(0);
      box.setBody(body);
      box.setActions([cancelButton("Close"), copy]);
      buttons[0].focus();
    });
  }
  function byName(a, b) { return (a.name || "").localeCompare(b.name || ""); }
  function compareDeck(d) {
    var box = Box.open({ title: "Compare “" + d.name + "” with", body: loading(), actions: [cancelButton()], returnFocus: d.focus });
    getJSON("/api/decks/mine").then(function (mine) {
      if (mine.signedOut) return failed(box, mine);
      var form = el("form", "stack");
      form.method = "get";
      form.action = "/decks/" + enc(d.id) + "/compare";
      var s = el("select");
      (mine.decks || []).slice().sort(byName).forEach(function (x) {
        if (String(x.id) === String(d.id)) return;
        var o = el("option", null, x.name || "Unnamed deck");
        o.value = String(x.id);
        s.appendChild(o);
      });
      var any = el("option", null, "Any Archidekt deck (paste a link)…");
      any.value = "any";
      var typed = el("option", null, "A pasted deck list");
      typed.value = "list";
      s.appendChild(typed);
      s.appendChild(any);
      form.appendChild(field("Deck", s, "mb-cmp"));
      var ref = textInput("", { placeholder: "Archidekt link or deck ID", shorter: "Link or deck ID|Link or ID" });
      ref.name = "with";
      var refField = field("Archidekt deck", ref, "mb-ref");
      form.appendChild(refField);
      var fold = el("details", "fold"), list = el("textarea");
      var opener = el("summary", "fold-btn", "Paste a deck list instead");
      fold.appendChild(opener);
      list.name = "paste";
      list.rows = 5;
      list.setAttribute("aria-label", "Paste a deck list");
      list.placeholder = "1 Sol Ring\n1 Arcane Signet";
      fold.appendChild(list);
      form.appendChild(fold);
      var start = s.options[0] === typed ? "any" : s.value;
      s.value = start;
      var before = start;
      function shown() {
        if (s.value !== "list") before = s.value;
        refField.hidden = s.value !== "any";
        if (s.value === "list") fold.open = true;
        s.name = ref.value || list.value ? "source" : "";
      }
      function choose(v) {
        s.value = v || start;
        if (window.MtgSelect) window.MtgSelect.refresh(s);
        shown();
      }
      opener.addEventListener("click", function (e) {
        e.preventDefault();
        fold.open = !fold.open;
        if (fold.open) choose("list");
        else if (s.value === "list" && !list.value.trim()) choose(before);
      });
      s.addEventListener("change", function () {
        shown();
        if (s.value === "any") ref.focus();
        if (s.value === "list") list.focus();
      });
      ref.addEventListener("input", shown);
      list.addEventListener("input", function () { choose(list.value.trim() ? "list" : s.value === "list" ? before : s.value); });
      form.addEventListener("submit", function (e) {
        var pasted = s.value === "list", own = !pasted && s.value !== "any";
        if (!own && !(pasted ? list : ref).value.trim()) {
          e.preventDefault();
          box.note("Pick a deck, or paste an Archidekt link, a deck ID or a deck list.", true);
          return;
        }
        s.name = own ? "with" : "";
        ref.disabled = own || pasted;
        list.disabled = !pasted;
        setTimeout(function () { ref.disabled = list.disabled = false; shown(); }, 0);
      });
      box.setBody(form);
      box.setActions([cancelButton(), Box.button("Compare", "primary", function () { form.requestSubmit(); }, { icon: "swap" })]);
      s.name = "source";
      var key = "compare:" + d.id, kept = window.MtgDraft ? window.MtgDraft.keep(form, key) : null;
      var was = kept && kept.restored ? window.MtgDraft.read(key) : null;
      if (was && !(was.v && was.v.source)) s.value = list.value ? "list" : "any";
      if (list.value) fold.open = true;
      if (s.value === "list" && ref.value) before = "any";
      choose(s.value);
      form.addEventListener("input", function (e) {
        if (e.target === form && !ref.value && !list.value) choose("");
      });
      if (!mine.ok) box.note(window.MtgFetch.problem(mine, "your decks could not be read").text, true);
      box.focusFirst();
    });
  }
  window.MtgDeckCompare = compareDeck;
  function bookmarkDeck(d) {
    var box = Box.open({
      title: "Bookmark this deck on Archidekt?",
      body: el("p", null, "This adds “" + d.name + "” to your bookmarks on Archidekt."),
      actions: [cancelButton(), Box.button("Bookmark", "primary", function () {
        box.busy(true);
        post("/social/api/decks/" + enc(d.id) + "/bookmark", { on: true }).then(function (r) {
          if (!r.ok) return failed(box, r, "“" + d.name + "” was not bookmarked");
          box.close();
          toast("“" + d.name + "” is bookmarked on Archidekt.", { ok: true });
        });
      }, { icon: "bookmark" })],
      returnFocus: d.focus
    });
  }
  function watchDeck(d) {
    submitForm("/watchlist", { action: "add_deck", deck: typeof d === "object" ? d.id : d });
  }
  window.MtgDeckWatch = watchDeck;

  function deckOf(node) {
    var li = node && node.closest ? node.closest("li.deck[data-deck-id], .rd[data-deck-id]") : null;
    if (!li) return null;
    var a = $("a[href]", li);
    return {
      el: li, id: li.getAttribute("data-deck-id"), name: li.getAttribute("data-deck-name") || "Unnamed deck",
      own: li.getAttribute("data-own") === "1", folder: li.getAttribute("data-folder"),
      pkg: li.getAttribute("data-package") === "1",
      href: a ? a.getAttribute("href") : "/decks/" + li.getAttribute("data-deck-id"), focus: a || li
    };
  }
  function addPackageToDeck(d) {
    var box = Box.open({ title: "Add “" + d.name + "” to a deck", body: loading("Reading your decks…"), actions: [cancelButton()], returnFocus: d.focus });
    getJSON("/api/decks/mine").then(function (r) {
      if (!r.ok) return failed(box, r);
      var known = window.MtgPackages || {};
      var rows = (r.decks || []).filter(function (dk) {
        return String(dk.id) !== String(d.id) && !known[String(dk.id)];
      }).sort(byName);
      if (!rows.length) { box.setBody(el("p", "muted", "No decks to add it to.")); return; }
      var body = el("div", "stack");
      var sel = el("select");
      rows.forEach(function (dk) { var o = el("option", null, dk.name || "Unnamed deck"); o.value = String(dk.id); sel.appendChild(o); });
      body.appendChild(field("Deck", sel, "mb-pkdeck"));
      body.appendChild(el("p", "muted small", "Next, pick the options for that deck."));
      var next = Box.button("Next", "primary", function () {
        location.href = "/decks/" + enc(sel.value) + "/package?package=" + enc(d.id);
      }, { icon: "package" });
      box.setBody(body);
      box.setActions([cancelButton(), next]);
      box.focusFirst();
    });
  }
  function inApp() { return !!window.MtgNative; }
  function deckItems(d) {
    var id = enc(d.id), items = [];
    var archidekt = "https://archidekt.com/decks/" + id;
    items.push(link("Open", "decks", d.href));
    if (!inApp()) items.push(link("Open in a new tab", "newtab", d.href, { ext: true }));
    items.push(sep());
    items.push(item("Clone deck", "clone", function () { cloneDeck(d); }));
    items.push(link("Goldfish", "play", "/decks/" + id + "/goldfish"));
    items.push(item("Run test", "stats", function () { submitForm("/decks/" + id + "/report", {}, "Testing “" + d.name + "”…", true); }));
    if (d.own) {
      items.push(item("Rename…", "edit", function () { renameDeck(d); }));
      items.push(item("Move to folder…", "moveto", function () { moveDeck(d); }));
    }
    items.push(item("Export…", "download", function () { exportDeck(d); }));
    if (d.own && d.pkg) items.push(item("Add to a deck…", "package", function () { addPackageToDeck(d); }));
    items.push(item("Compare with…", "swap", function () { compareDeck(d); }));
    if (!d.own) items.push(item("Bookmark", "bookmark", function () { bookmarkDeck(d); }));
    if (Menu.enabled()) items.push(item("Watch deck price", "eye", function () { watchDeck(d); }));
    if (d.own) items.push(link("Deck settings", "settings", "/decks/" + id + "/settings"));
    items.push(sep());
    items.push(item("Copy link", "link", function () { Menu.copyAndSay(location.origin + "/decks/" + id, "Link copied."); }));
    items.push(link("Open on Archidekt", "external", archidekt, { ext: true }));
    if (d.own) {
      items.push(sep());
      items.push(item("Delete deck…", "trash", function () { deleteDeck(d); }, { danger: true }));
    }
    return items;
  }
  function openDeckMenu(li, x, y) {
    var d = deckOf(li);
    if (!d) return;
    Menu.open({ head: d.name, label: "Deck: " + d.name, items: deckItems(d), focusBack: d.focus }, x, y);
  }

  function newFolder(inside, focus) {
    var box = Box.open({ title: "New folder", body: loading(), actions: [cancelButton()], returnFocus: focus });
    getJSON("/decks/api/folders").then(function (info) {
      if (!info.ok) return failed(box, info);
      var body = el("div", "stack");
      var name = textInput("", { maxlength: 100, placeholder: "Folder name" });
      name.required = true;
      var where = folderSelect(info, inside);
      body.appendChild(field("Name", name, "mb-fname"));
      body.appendChild(field("Inside", where, "mb-finside"));
      var next = Box.button("Next", "primary", function () {
        var n = name.value.trim();
        if (!n) { box.fieldError(name, "Give the folder a name."); return; }
        var parent = where.value ? Number(where.value) : null;
        box.busy(true);
        post("/decks/api/folders/check", { name: n, parent_id: parent }).then(function (c) {
          if (!c.ok) return failed(box, c);
          box.note("");
          box.busy(false);
          var placed = c.top_level ? "your top level" : "“" + c.parent_name + "”";
          box.setTitle("Create this folder?");
          box.setBody(el("p", null, "Create the folder “" + c.name + "” in " + placed + " on Archidekt?"));
          var back = Box.button("Back", "btn", function () {
            box.setTitle("New folder");
            box.setBody(body);
            box.setActions([cancelButton(), next]);
            name.focus();
          });
          var create = Box.button("Create folder", "primary", function () {
            box.busy(true);
            post("/decks/api/folders", { name: c.name, parent_id: parent }).then(function (r) {
              if (!r.ok) return failed(box, r, "The folder “" + c.name + "” was not created");
              done(box, r.notice || "folder_created", "The folder “" + c.name + "” is created on Archidekt.");
            });
          }, { icon: "check" });
          box.setActions([back, create]);
          create.focus();
        });
      });
      box.setBody(body);
      box.setActions([cancelButton(), next]);
      name.focus();
    });
  }
  function renameFolder(f) {
    var input = textInput(f.name, { maxlength: 100 });
    var ok = Box.button("Rename", "primary", function () {
      var name = input.value.trim();
      if (!name) { box.fieldError(input, "Give the folder a name."); return; }
      box.busy(true);
      post("/decks/api/folders/" + enc(f.id) + "/rename", { name: name }).then(function (r) {
        if (!r.ok) return failed(box, r, "The folder “" + f.name + "” was not renamed");
        done(box, r.notice || "folder_renamed", "The folder “" + f.name + "” is now “" + name + "” on Archidekt.");
      });
    }, { icon: "check" });
    var box = Box.open({ title: "Rename folder", body: field("New name", input, "mb-fname"), actions: [cancelButton(), ok], returnFocus: f.focus });
    input.select();
  }
  function moveFolder(f) {
    var box = Box.open({ title: "Move the folder “" + f.name + "”", body: loading(), actions: [cancelButton()], returnFocus: f.focus });
    getJSON("/decks/api/folders").then(function (info) {
      if (!info.ok) return failed(box, info);
      var me = (info.folders || []).filter(function (x) { return String(x.id) === String(f.id); })[0];
      var current = !me ? undefined : me.parent === null || me.parent === info.root_id ? null : me.parent;
      var body = el("div", "stack");
      var tree = treeRadios(info, current, familyOf(info, Number(f.id)));
      body.appendChild(tree);
      body.appendChild(el("p", "muted small", "Everything inside moves with it. A folder can't go inside itself, so it and its own folders are not listed."));
      var ok = Box.button("Move", "primary", function () {
        box.busy(true);
        post("/decks/api/folders/" + enc(f.id) + "/move", { parent_id: picked(tree) }).then(function (r) {
          if (!r.ok && r.error === "backup_inside" && box.isOpen()) {
            box.busy(false);
            backupInTheWay(box, r, "“" + f.name + "” can't be moved yet", function () { moveFolder(f); });
            return;
          }
          if (!r.ok) return failed(box, r, "The folder “" + f.name + "” was not moved");
          done(box, r.notice || "folder_moved", "The folder “" + f.name + "” is moved on Archidekt.");
        });
      }, { icon: "moveto" });
      box.setBody(body);
      box.setActions([cancelButton(), ok]);
      mustPick(box, tree, ok, "The place of this folder could not be read. Pick the folder it goes to.");
      box.focusFirst();
    });
  }
  function plural(n, word) { return n + " " + word + (n === 1 ? "" : "s"); }
  function backupInTheWay(box, c, title, again) {
    box.setTitle(title);
    box.setBody(el("p", null, c.message || ""));
    if (!c.backup_folder_id) {
      box.setActions([Box.button("OK", "primary", null, { cancel: true })]);
      box.focusFirst();
      return;
    }
    var move = Box.button("Move the backup folder to your top level", "primary", function () {
      box.busy(true);
      post("/decks/api/folders/backup/" + enc(c.backup_folder_id) + "/top", {}).then(function (r) {
        if (!r.ok) return failed(box, r, "The backup folder was not moved");
        if (!box.isOpen()) { toast("The backup folder is at your top level now.", { ok: true }); return; }
        box.close();
        again();
      });
    }, { icon: "moveto" });
    box.setActions([cancelButton(), move]);
    move.focus();
  }
  function deleteFolder(f, said) {
    var box = Box.open({ title: "Delete the folder “" + f.name + "”?", body: loading(), actions: [cancelButton("Keep it")], returnFocus: f.focus });
    getJSON("/decks/api/folders/" + enc(f.id) + "/contents").then(function (c) {
      if (!c.ok && c.error === "backup_inside") {
        backupInTheWay(box, c, "“" + f.name + "” can't be deleted " + (c.backup_folder_id ? "yet" : "here"), function () { deleteFolder(f); });
        return;
      }
      if (!c.ok) return failed(box, c);
      var name = c.name || f.name;
      var body = el("div", "stack");
      if (said) body.appendChild(el("p", "notice warn", said));
      body.appendChild(el("p", null, "This deletes, on Archidekt:"));
      var ul = el("ul");
      if (c.decks) ul.appendChild(el("li", null, plural(c.decks, "deck") + ": " + (c.decks === 1 ? "it" : "each")
        + " gets a snapshot under History first (no copy on Archidekt, and a snapshot can't be restored onto a deleted deck)"));
      if (c.packages) ul.appendChild(el("li", null, plural(c.packages, "card package") + ": no snapshot or copy, " + (c.packages === 1 ? "it is" : "they are") + " lost"));
      ul.appendChild(el("li", null, c.folders ? plural(c.folders, "folder") + " inside it, and the folder itself" : "The folder itself"));
      body.appendChild(ul);
      body.appendChild(el("p", null, "Archidekt deletes everything in one step, which can't be undone."));
      var input = textInput("", { maxlength: 100, placeholder: name, shorter: "Folder name|Name" });
      body.appendChild(field("Type the folder's name to confirm", input, "mb-typed"));
      var ok = Box.button("Delete folder", "danger", function () {
        box.busy(true);
        post("/decks/api/folders/" + enc(f.id) + "/delete", { typed_name: input.value, decks: c.decks, packages: c.packages, folders: c.folders }).then(function (r) {
          if (!r.ok) return failed(box, r, "The folder “" + name + "” was not deleted");
          var line = el("p", "progress");
          line.setAttribute("role", "status");
          line.setAttribute("aria-live", "polite");
          line.textContent = c.decks ? "Saving every deck first…" : "Deleting on Archidekt…";
          box.setBody(line);
          box.setActions([]);
          if (box.isOpen()) box.lock(true);
          watchJob(r.job, line, box, f);
        });
      }, { icon: "trash" });
      box.setBody(body);
      box.setActions([cancelButton("Keep it"), ok]);
      typedGate(input, name, ok);
      box.focusFirst();
    });
  }
  function watchJob(job, line, box, f) {
    var silent = 0;
    function ended(text, more) {
      if (!box.isOpen()) { toast("The folder “" + f.name + "”: " + text, { error: true, actions: more }); return; }
      box.lock(false);
      line.textContent = text;
      line.className = "notice error";
      box.setActions([cancelButton("Close")].concat(more || []));
      box.focusFirst();
    }
    function tick() {
      getJSON("/decks/api/folders/jobs/" + enc(job.id)).then(function (r) {
        if (r.noConnection) {
          if (++silent === 5 && box.isOpen()) {
            box.lock(false);
            line.textContent = "No connection. The gateway may still be deleting the folder. You are told here when it answers.";
            box.setActions([cancelButton("Close")]);
            box.focusFirst();
          }
          setTimeout(tick, 3000);
          return;
        }
        if (silent >= 5 && box.isOpen()) { box.lock(true); box.setActions([]); }
        silent = 0;
        if (!r.ok) {
          var pr = window.MtgFetch.problem(r, null);
          ended(pr.signedOut ? "You're signed out. The gateway may still be deleting the folder: sign in and look at Decks." : pr.text, pr.actions);
          return;
        }
        var j = r.job || {};
        if (j.state === "done") { done(box, j.notice || "folder_deleted", "The folder “" + f.name + "” is deleted from Archidekt."); return; }
        if (j.state === "failed") {
          if (j.error === "changed" && box.isOpen()) {
            box.close();
            deleteFolder(f, j.message || "What is inside this folder changed, so nothing was deleted. Here is what it holds now.");
            return;
          }
          ended(j.message || "The folder could not be deleted.");
          return;
        }
        if (j.step) line.textContent = j.step;
        setTimeout(tick, 1500);
      });
    }
    setTimeout(tick, 1500);
  }

  function folderOf(node) {
    var li = node && node.closest ? node.closest("li.folder[data-folder-id]") : null;
    if (!li) return null;
    var a = $("a[href]", li);
    return {
      el: li, id: li.getAttribute("data-folder-id"), name: li.getAttribute("data-folder-name") || "",
      backup: li.hasAttribute("data-backup"),
      href: a ? a.getAttribute("href") : "/decks?folder=" + li.getAttribute("data-folder-id"), focus: a || li
    };
  }
  function folderItems(f) {
    var id = enc(f.id);
    var items = [
      link("Open", "folder", f.href),
      inApp() ? null : link("Open in a new tab", "newtab", f.href, { ext: true }),
      sep(),
      item("New folder inside…", "plus", function () { newFolder(f.id, f.focus); }),
      item("Rename…", "edit", function () { renameFolder(f); })
    ];
    if (!f.backup) items.push(item("Move to folder…", "moveto", function () { moveFolder(f); }));
    items.push(item("Copy link", "link", function () { Menu.copyAndSay(location.origin + "/decks?folder=" + id, "Link copied."); }));
    items.push(link("Open on Archidekt", "external", "https://archidekt.com/folders/" + id, { ext: true }));
    if (!f.backup) {
      items.push(sep());
      items.push(item("Delete folder…", "trash", function () { deleteFolder(f); }, { danger: true }));
    }
    return items;
  }
  function openFolderMenu(li, x, y) {
    var f = folderOf(li);
    if (!f) return;
    Menu.open({ head: f.name, label: "Folder: " + f.name, items: folderItems(f), focusBack: f.focus }, x, y);
  }

  function cardMenuBase(name, o) {
    o = o || {};
    var spec = {
      name: name,
      onOpen: o.onOpen || function () { Menu.whenClosed(function () { location.href = "/cards?q=" + enc(name); }); },
      addHref: o.noAdd ? null : "/cards?q=" + enc(name),
      collect: !o.noCollect,
      watch: Menu.enabled() && !o.noWatch ? { watched: !!o.watched, onWatch: function () { Card.watch({ name: name }, { was: !!o.watched }).catch(function () {}); } } : null,
      before: o.before || [], after: o.after || [], focusBack: o.focus
    };
    return spec;
  }
  function collectionRowOf(node) {
    var li = node && node.closest ? node.closest("ul.colllist li.row[data-id], ul.collgrid li.c[data-id]") : null;
    return li;
  }
  function openCollectionMenu(li, x, y) {
    var nameEl = $("input[name=name]", li), name = nameEl ? nameEl.value : "";
    var thumb = $(".thumbbtn", li), details = $("details.rowmenu", li), rm = $("form.rm button", li);
    var out = $("form.qty output", li), minus = $("form.qty button[value=dec]", li), plus = $("form.qty button[value=inc]", li);
    var qty = null;
    if (out && minus && plus) {
      qty = el("div", "item mqty");
      qty.setAttribute("role", "none");
      qty.appendChild(el("span", "lbl", "Copies"));
      var n = el("b", "n", out.textContent);
      var step = function (btn, text, by) {
        var b = item(text, null, function () { btn.click(); setTimeout(function () { n.textContent = out.textContent; }, 400); }, { keepOpen: true, cls: "step" });
        b.setAttribute("aria-label", (by < 0 ? "One fewer " : "One more ") + name);
        return b;
      };
      var steps = el("span", "steps ui-step");
      steps.appendChild(step(minus, "−", -1));
      steps.appendChild(n);
      steps.appendChild(step(plus, "+", 1));
      qty.appendChild(steps);
    }
    var before = [];
    if (qty) before.push(qty);
    if (details) before.push(item("Details…", "edit", function () {
      details.open = true;
      var f = $("select, input", details);
      if (f) f.focus();
    }));
    var after = [];
    if (rm) { after.push(sep()); after.push(item("Remove from binder", "trash", function () { rm.click(); }, { danger: true })); }
    Card.open(cardMenuBase(name, {
      onOpen: thumb ? function () { thumb.click(); } : null, noCollect: true, before: before, after: after, focus: thumb || li
    }), x, y);
  }
  function withUnit(input, unit) {
    if (!unit) return input;
    var hold = el("span", "ui-unit has-u"), sign = el("span", "unit", unit);
    sign.id = input.id + "-u";
    input.setAttribute("aria-describedby", sign.id);
    hold.appendChild(input);
    hold.appendChild(sign);
    return hold;
  }
  function alertBox(tr, inRow, focusBack) {
    var card = $(".wcard[data-card]", tr), name = card ? card.getAttribute("data-card") : "this card";
    var form = el("form");
    form.method = "post";
    form.action = inRow.getAttribute("action") || location.pathname;
    form.id = "wx-alert-box-f";
    $$("input[type=hidden][name]", inRow).forEach(function (src) {
      var h = el("input"); h.type = "hidden"; h.name = src.name; h.value = src.value; form.appendChild(h);
    });
    var stack = el("div", "stack");
    [["alert_drop", "Below the price when added (%)"], ["alert_rise", "Above the price when added (%)"],
     ["alert_pct", "A move in one day of more than (%)"], ["alert_above", "Price rises above"], ["alert_below", "Price falls below"]].forEach(function (f) {
      var src = inRow.elements[f[0]];
      if (!src) return;
      var said = (src.labels && src.labels[0] ? src.labels[0].textContent : f[1]).trim();
      var from = said.slice(-1) === ")" ? said.lastIndexOf("(") : -1;
      var there = src.closest(".ui-unit"), unit = there && $(".unit", there) ? $(".unit", there).textContent : from > 0 ? said.slice(from + 1, -1) : "";
      var wrap = el("div", "field"), lab = el("label", null, from > 0 ? said.slice(0, from).trim() : said), input = el("input");
      input.type = "text"; input.inputMode = "decimal"; input.name = f[0]; input.id = "wxb-" + f[0];
      input.value = src ? src.value : "";
      lab.htmlFor = input.id;
      wrap.appendChild(lab); wrap.appendChild(withUnit(input, unit)); stack.appendChild(wrap);
    });
    $$(".ui-hint", inRow).forEach(function (h) { stack.appendChild(el("p", "ui-hint", h.textContent)); });
    form.appendChild(stack);
    var save = Box.button("Save price alert", "primary", function () {
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    });
    Box.open({ title: "Price alert: “" + window.MtgCardMenu.shownName(name) + "”", body: form, actions: [Box.button("Cancel", "btn", null, { cancel: true }), save], returnFocus: focusBack });
  }
  function watchRowOf(node) {
    var tr = node && node.closest ? node.closest(".tr[id^='wr-']") : null;
    return tr;
  }
  function watchGroupOf(node) {
    var head = node && node.closest ? node.closest(".watch-page .tr.wgrp[data-list]") : null;
    return head && head.getAttribute("data-list") ? head : null;
  }
  function openWatchGroupMenu(head, x, y) {
    var name = head.getAttribute("data-list"), W = window.MtgWatchlist;
    if (!W || !W.openListBox) return;
    var items = [
      item("Rename list…", "edit", function () { W.openListBox("w-rename", head); }),
      sep(),
      item("Delete list…", "trash", function () { W.openListBox("w-delete", head); }, { danger: true })
    ];
    Menu.open({ head: name, label: "List: " + name, items: items, focusBack: $("summary.kebab", head) || head }, x, y);
  }
  function listRowOf(node) {
    var row = node && node.closest ? node.closest(".bn-lib .yrow.wlrow") : null;
    return row && $("details.rowmenu", row) ? row : null;
  }
  function openListRowMenu(row, x, y) {
    var name = row.getAttribute("data-name") || window.MtgPlain($("a.lbl span", row) || row);
    var items = [];
    $$("details.rowmenu .menu > a", row).forEach(function (a) {
      if (items.length) items.push(sep());
      items.push(link(a.textContent.replace(/\s+/g, " ").trim(), a.getAttribute("data-icon") || "", a.getAttribute("href"), { danger: a.classList.contains("danger") }));
    });
    Menu.open({ head: name, label: "List: " + name, items: items, focusBack: $("summary.kebab", row) || row }, x, y);
  }
  function openWatchMenu(tr, x, y) {
    var key = tr.id.slice(3);
    var wx = document.getElementById("wx-" + key);
    var more = $(".act .more", tr);
    var alert = item("Price alert…", "tag", function () {
      var inRow = wx ? $("form.wx-alert", wx) : null;
      if (inRow && Box && !(more && more.getAttribute("aria-expanded") === "true")) { alertBox(tr, inRow, more || tr); return; }
      if (more && more.getAttribute("aria-expanded") !== "true") more.click();
      var f = wx ? $("input[name=alert_pct], .wx-alert input, .wx-alert a", wx) : null;
      if (f) f.focus();
    });
    var rmBtn = wx ? $("form.rm button, button[form^='rm-']", wx) : null;
    var remove = rmBtn ? item("Stop watching", "eye-off", function () { rmBtn.click(); }, { danger: true }) : null;
    var card = $(".wcard[data-card]", tr);
    var details = more ? item(more.getAttribute("aria-expanded") === "true" ? "Close details" : "Details", "stats", function () { more.click(); }) : null;
    if (card) {
      var name = card.getAttribute("data-card");
      var W = window.MtgWatchlist;
      var move = W && $("#w-move") ? item("Move to list…", "moveto", function () { W.moveOne(tr, more || tr); }) : null;
      Card.open(cardMenuBase(name, {
        onOpen: function () { card.click(); }, noWatch: true,
        before: [details, alert, move].filter(Boolean), after: remove ? [sep(), remove] : [], focus: card
      }), x, y);
      return;
    }
    var title = $(".title .t", tr), open = wx ? $("a[href^='/decks/']", wx) : null;
    var name2 = title ? window.MtgPlain(title) : "Deck";
    var items = [];
    if (open) items.push(link("Open", "decks", open.getAttribute("href")));
    if (details) items.push(details);
    items.push(alert);
    if (remove) { items.push(sep()); items.push(remove); }
    Menu.open({ head: name2, label: "Deck: " + name2, items: items, focusBack: more || tr }, x, y);
  }
  function cardLinkOf(node) {
    if (!node || !node.closest) return null;
    var b = node.closest("button.cardlink[data-card]");
    if (b) return b;
    var row = node.closest(".kebab") ? node.closest(".tr, li") : null;
    return row ? $("button.cardlink[data-card]", row) : null;
  }
  function openCardLinkMenu(b, x, y) {
    var name = b.getAttribute("data-card");
    var open = function () { Menu.whenClosed(function () { b.click(); }); };
    Card.open(cardMenuBase(name, { onOpen: open, focus: b }), x, y);
  }
  function openCardLink(b) {
    var name = b.getAttribute("data-card") || "";
    var View = window.MtgCardView;
    if (!View || !View.open) { Menu.whenClosed(function () { location.href = "/cards?q=" + enc(name); }); return; }
    var search = el("a", "btn", "Search cards");
    search.href = "/cards?q=" + enc(name);
    search.insertBefore(Menu.icon("search"), search.firstChild);
    View.openRead(View.fromElement(b), [search]);
  }
  window.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button) return;
    var b = e.target && e.target.closest ? e.target.closest("button.cardlink[data-card]") : null;
    if (!b || b.hasAttribute("data-href") || b.closest(".ctxmenu, .cardview")) return;
    e.preventDefault();
    openCardLink(b);
  });

  function proposalRowOf(node) {
    var tr = node && node.closest ? node.closest(".pr-table .tr") : null;
    return tr && !tr.classList.contains("group") && !tr.classList.contains("th") && $("a[href^='/proposals/']", tr) ? tr : null;
  }
  function openProposalMenu(tr, x, y) {
    var review = $("a[href^='/proposals/']", tr);
    var pick = $("input[name=pick]", tr);
    var name = window.MtgPlain($(".title .t", tr)) || "Change";
    var deck = tr.getAttribute("data-deck") || (pick && pick.getAttribute("data-group") !== "untied" ? pick.getAttribute("data-group") : "");
    var items = [link("Review", "proposals", review.getAttribute("href"))];
    if (pick) {
      var risk = pick.getAttribute("data-risk") || "";
      var form = pick.form;
      var send = function (action) {
        var picks = $$("input[name=pick]", form);
        var was = picks.filter(function (p) { return p.checked; });
        picks.forEach(function (p) { p.checked = p === pick; });
        form.dispatchEvent(new Event("change", { bubbles: true }));
        var btn = $(".ui-bar button[name=action][value=" + action + "], .wbar button[name=action][value=" + action + "]", form);
        var restore = function () {
          var watch = new MutationObserver(function () {
            if (document.querySelector(".mtgbox-scrim") || (btn && btn.hasAttribute("data-busy"))) return;
            watch.disconnect();
            if ($("input[name=action]", form)) return;
            picks.forEach(function (p) { p.checked = was.indexOf(p) !== -1; });
            form.dispatchEvent(new Event("change", { bubbles: true }));
          });
          watch.observe(document.body, { childList: true, subtree: true });
        };
        Menu.whenClosed(function () {
          if (btn && !btn.disabled && btn.hasAttribute("data-asks")) { btn.click(); restore(); return; }
          var a = el("input");
          a.type = "hidden"; a.name = "action"; a.value = action;
          form.appendChild(a);
          form.submit();
        });
      };
      if (form && (risk === "low" || risk === "high")) items.push(item("Apply", "check", function () { send("apply"); }));
      if (form) items.push(item("Reject…", "x", function () { send("reject"); }, { danger: true }));
    }
    if (deck) { items.push(sep()); items.push(link("Open deck", "decks", "/decks/" + enc(deck))); }
    Menu.open({ head: name, label: "Change: " + name, items: items, focusBack: review }, x, y);
  }
  function historyRowOf(node) {
    var tr = node && node.closest ? node.closest(".hy-table .tr") : null;
    return tr && !tr.classList.contains("group") && !tr.classList.contains("th") && !tr.classList.contains("daygroup") && $(".title", tr) ? tr : null;
  }
  function openHistoryMenu(tr, x, y) {
    var name = window.MtgPlain($(".title .t", tr));
    var details = $(".act a[href*='open=']", tr), restore = $("form.hy-restore button", tr);
    var remake = $("form.hy-new-deck button", tr);
    var report = $("a[href^='/history/reports/']", tr), deck = tr.getAttribute("data-deck");
    var deckHref = tr.getAttribute("data-deck-href") || (deck ? "/decks/" + enc(deck) : "");
    var test = $("form.hy-test button", tr);
    var review = tr.getAttribute("data-review"), backup = tr.getAttribute("data-backup");
    var items = [];
    if (details) items.push(link("Details", "history", details.getAttribute("href")));
    if (review) items.push(link(restore || remake || test ? "Open the change after it" : "Open the review page", "proposals", review));
    if (backup) items.push(link("Backup copy on Archidekt", "external", backup, { ext: true }));
    if (restore) items.push(item("Restore (review first)", "undo", function () { restore.click(); }));
    if (remake) items.push(item("Make a new deck from this", "plus", function () { remake.click(); }));
    if (report) items.push(link("Open report", "report", report.getAttribute("href")));
    if (test) items.push(item("Test this version", "report", function () { test.click(); }));
    if (deckHref) {
      items.push(sep());
      var lists = deckHref === "/lists" || deckHref === "/collection/lists";
      items.push(lists ? link("Open Archidekt lists", "list", "/collection/lists") : link("Open deck", "decks", deckHref));
    }
    var chev = $("a.chev[href*='open=']", tr), dh = (details || chev) ? (details || chev).getAttribute("href") : "";
    if (/[?&]open=[sr]-/.test(dh)) { items.push(sep()); items.push(link("Delete…", "trash", dh + "&box=delete", { danger: true })); }
    Menu.open({ head: name, label: "History: " + name, items: items, focusBack: details || report || tr }, x, y);
  }
  function reportRowOf(node) {
    var tr = node && node.closest ? node.closest(".rp-t .tr") : null;
    return tr && $("a[href^='/history/reports/']", tr) ? tr : null;
  }
  function openReportMenu(tr, x, y) {
    var open = $(".title a[href^='/history/reports/']", tr) || $("a[href^='/history/reports/']", tr);
    var href = open.getAttribute("href");
    var name = window.MtgPlain($(".title .t a", tr)) || "Report";
    var deck = tr.getAttribute("data-deck") || ($(".title", tr) || tr).getAttribute("data-deck");
    var items = [
      link("Open", "report", href),
      link("Play more games", "play", href + "#forge-more"),
      item("Copy as Markdown", "copy", function () {
        fetch(href + "/export.md", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.text() : Promise.reject(new Error(String(r.status))); })
          .then(function (t) { Menu.copyAndSay(t, "Report copied as Markdown."); }, function () { toast("The report could not be read.", { error: true }); });
      })
    ];
    if (deck) { items.push(sep()); items.push(link("Open deck", "decks", "/decks/" + enc(deck))); }
    items.push(sep());
    items.push(link("Delete…", "trash", href + "?box=delete", { danger: true }));
    Menu.open({ head: name, label: "Report: " + name, items: items, focusBack: open }, x, y);
  }

  function modelRowOf(node) {
    var li = node && node.closest ? node.closest(".mm-list li.mm-item[data-card]") : null;
    return li && !(node.closest(".mm-acts") && !node.closest(".kebab")) ? li : null;
  }
  function openModelMenu(li, x, y) {
    var M = window.MtgCardModels, name = li.getAttribute("data-card") || "";
    var d = li.querySelector("details"), sum = li.querySelector("summary");
    var open = $(".mm-acts button.cardlink", li);
    var items = [
      item(d && d.open ? "Hide what's saved" : "Show what's saved", d && d.open ? "vote-up" : "chev", function () { if (M) M.toggle(li); else if (d) d.open = !d.open; }),
      open ? item("Open card", "card", function () { Menu.whenClosed(function () { open.click(); }); }) : null,
      M ? item("Ask your assistant to change it", "copy", function () { M.ask(li); }) : null,
      sep(),
      item("Remove…", "trash", function () {
        Menu.whenClosed(function () { if (M) M.remove(li, sum); else location.href = $("a[data-remove-model]", li).getAttribute("href"); });
      }, { danger: true })
    ].filter(Boolean);
    Menu.open({ head: name, label: "Card model: " + name, items: items, focusBack: $(".kebab", li) || sum }, x, y);
  }

  var KINDS = [
    { of: modelRowOf, open: openModelMenu },
    { of: deckOf, open: openDeckMenu, el: function (d) { return d.el; } },
    { of: folderOf, open: openFolderMenu, el: function (f) { return f.el; } },
    { of: collectionRowOf, open: openCollectionMenu },
    { of: watchGroupOf, open: openWatchGroupMenu },
    { of: listRowOf, open: openListRowMenu },
    { of: watchRowOf, open: openWatchMenu },
    { of: cardLinkOf, open: openCardLinkMenu },
    { of: proposalRowOf, open: openProposalMenu },
    { of: historyRowOf, open: openHistoryMenu },
    { of: reportRowOf, open: openReportMenu }
  ];
  function itemOf(target) {
    if (!target || !target.closest) return null;
    if (target.closest(".ctxmenu, .mtgbox, .cardview, .printpick, details.rowmenu .menu")) return null;
    for (var i = 0; i < KINDS.length; i++) {
      var got = KINDS[i].of(target);
      if (got) { var node = KINDS[i].el ? KINDS[i].el(got) : got; node.__mtgKind = KINDS[i]; return node; }
    }
    return null;
  }
  Menu.bind(document, {
    itemOf: itemOf,
    skip: "button:not(.thumbbtn), input, select, textarea, summary:not(.mm-sum), form.qty, form.rm, .wbtn",
    button: ".kebab",
    open: function (node, x, y) { node.__mtgKind.open(node, x, y); }
  });

  function decorate() {
    $$(".hy-table .tr, .rp-t .tr, .tr[id^='wr-'], .pr-table .tr").forEach(function (tr) {
      if ($(".kebab", tr)) return;
      var kind = historyRowOf(tr) || reportRowOf(tr) || watchRowOf(tr) || proposalRowOf(tr);
      if (!kind) return;
      var t = $(".title .t", tr), act = $(".act", tr);
      if (!act) return;
      act.appendChild(Menu.kebab("Menu for " + (window.MtgPlain(t) || "this row")));
    });
    $$(".home .recent a[data-deck-id]").forEach(function (a) {
      if (a.parentNode.classList.contains("rd")) return;
      var wrap = el("span", "rd");
      wrap.setAttribute("data-deck-id", a.getAttribute("data-deck-id"));
      wrap.setAttribute("data-deck-name", a.getAttribute("data-deck-name") || "");
      wrap.setAttribute("data-own", "1");
      if (a.hasAttribute("data-folder")) wrap.setAttribute("data-folder", a.getAttribute("data-folder"));
      a.parentNode.insertBefore(wrap, a);
      wrap.appendChild(a);
      wrap.appendChild(Menu.kebab("Menu for " + (a.getAttribute("data-deck-name") || "this deck")));
    });
  }
  decorate();
  document.addEventListener("decks:loaded", decorate);
  document.addEventListener("rows:loaded", decorate);

  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest("[data-new-folder]") : null;
    if (!b) return;
    e.preventDefault();
    newFolder(currentFolder() || null, b);
  });

  var typed = $("#delete input[data-typed]"), wipe = typed && $("#delete .acts button.danger");
  if (wipe) typedGate(typed, typed.getAttribute("data-typed") || "", wipe);

  var cats = $("#categories[data-confirm]");
  var countsByName = ["sideboard", "maybeboard"];
  var WORDS = {};
  try { WORDS = JSON.parse((cats && cats.getAttribute("data-words")) || "{}"); } catch (err) { WORDS = {}; }
  function words(key, fill) {
    fill = fill || {};
    if (fill.n === 1 && WORDS[key + "_one"]) key += "_one";
    return (WORDS[key] || "").replace(/\{(name|n|names)\}/g, function (_m, k) { return fill[k] === undefined ? "" : String(fill[k]); });
  }
  function quotedList(names) {
    var q = names.map(function (x) { return "“" + x + "”"; });
    return q.length < 2 ? q.join("") : q.slice(0, -1).join(", ") + " and " + q[q.length - 1];
  }
  var WITHOUT = " ";
  function withoutWords(n, outside, commander) {
    var one = n === 1, its = "Its " + n + (one ? " card " : " cards "), other = one ? "its other category" : "their other category";
    if (outside) return its + (one ? "joins" : "join") + " the deck, unless " + other + " keeps " + (one ? "it" : "them") + " out.";
    return its + (one ? "stays in the deck, listed by its type or " : "stay in the deck, listed by their type or ") + other +
      ", unless that category is kept out of the deck." +
      (!commander ? "" : one ? " It is no longer a commander, unless " + other + " makes it one."
        : " They are no longer commanders, unless " + other + " makes them one.");
  }
  function catConfirm(form, opts) {
    var body = el("div", "stack");
    body.appendChild(el("p", null, opts.text || ""));
    if (opts.extra) body.appendChild(opts.extra);
    var danger = opts.danger, submitter = opts.submitter;
    var box = Box.open({
      title: opts.title || "",
      body: body,
      actions: [cancelButton(danger ? words("keep") : undefined), Box.button(opts.ok, danger ? "danger" : "primary", function () {
        function hidden(name, value) {
          var c = el("input");
          c.type = "hidden"; c.name = name; c.value = value;
          form.appendChild(c);
        }
        var pick = $("select", body);
        hidden(pick ? "move_ok" : "confirmed", "1");
        if (submitter && submitter.name) hidden(submitter.name, submitter.value);
        if (pick && pick.value === WITHOUT) hidden("no_category", "1");
        else if (pick) hidden("move_cards_to", pick.value);
        box.busy(true);
        form.submit();
      }, { icon: opts.icon })],
      returnFocus: submitter || $("button", form)
    });
    var pick = $("select", body), ok = body.closest(".mtgbox") && $(".acts button.danger, .acts button.primary", body.closest(".mtgbox"));
    if (pick && ok) {
      var why = $("#move_to_why", body);
      if (why) ok.setAttribute("aria-describedby", why.id);
      var ready = function () { ok.disabled = !pick.value; };
      pick.addEventListener("change", ready);
      ready();
    }
  }
  if (cats) cats.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form") || $("input[name=confirmed], input[name=move_ok]", form)) return;
    var by = e.submitter || null;
    if (form.id === "catdel" || form.id === "catunused") {
      if (!by) return;
      e.preventDefault();
      var extra = null, okText = "", title = "";
      if (form.id === "catdel") {
        var name = by.getAttribute("data-name") || "", n = +by.getAttribute("data-cards") || 0;
        okText = "Delete category";
        title = "Delete “" + name + "”?";
        if (n > 0) {
          var names = [];
          try { names = JSON.parse(cats.getAttribute("data-names") || "[]"); } catch (err) { names = []; }
          extra = el("div");
          extra.appendChild(el("p", null, "“" + name + "” still has " + n + " card" + (n === 1 ? "" : "s") +
            ". Pick where " + (n === 1 ? "it goes" : "they go") + "."));
          extra.lastChild.id = "move_to_why";
          var sel = el("select");
          sel.required = true;
          var none = el("option", null, "Pick a category…");
          none.value = ""; none.disabled = true; none.hidden = true; none.selected = true;
          sel.appendChild(none);
          var mine = $$("li[data-name]", cats).filter(function (li) { return li.getAttribute("data-name") === name; })[0];
          var held = mine && $("input[name^=not_in_deck_]", mine), outside = !!(held && held.defaultChecked);
          var without = el("option", null, outside ? (n === 1 ? "Joins the deck, without a category" : "Join the deck, without a category")
            : n === 1 ? "Stays, without a category" : "Stay, without a category");
          without.value = WITHOUT;
          sel.appendChild(without);
          names.forEach(function (x) {
            if (x === name) return;
            var o = el("option", null, x);
            o.value = x;
            sel.appendChild(o);
          });
          extra.appendChild(field(n === 1 ? "Its card" : "Its cards", sel, "move_to_box"));
          var warn = el("p", "notice warn");
          warn.setAttribute("data-move-warn", "");
          warn.setAttribute("role", "status");
          var row = function (x) {
            return $$("li[data-name]", cats).filter(function (li) { return li.getAttribute("data-name") === x; })[0];
          };
          var flag = function (li, key) {
            var c = li && $("input[name^=" + key + "_]", li);
            return !!(c && c.defaultChecked);
          };
          var note = function () {
            var to = sel.value, li = row(to), from = row(name);
            var text = "";
            if (!to) text = "";
            else if (to === WITHOUT) text = withoutWords(n, flag(from, "not_in_deck"), flag(from, "premier"));
            else if (flag(li, "premier") || to.toLowerCase() === "commander") text = words("move_commander", { n: n });
            else if (flag(li, "not_in_deck") !== flag(from, "not_in_deck")) text = words("move_counts", { n: n });
            warn.textContent = text;
            warn.hidden = !text;
          };
          sel.addEventListener("change", note);
          note();
          extra.appendChild(warn);
        }
      } else {
        var unusedNames = [];
        try { unusedNames = JSON.parse(by.getAttribute("data-names") || "[]"); } catch (err) { unusedNames = []; }
        var fill = { n: unusedNames.length, name: unusedNames[0] || "", names: quotedList(unusedNames) };
        title = words("unused_title", fill);
        okText = words("unused_ok", fill);
        extra = el("p", null, words("deletes", fill));
      }
      var also = by.getAttribute("data-also");
      if (also) {
        var both = el("div", "stack");
        both.appendChild(el("p", null, also));
        if (extra) both.appendChild(extra);
        extra = both;
      }
      catConfirm(form, { title: title, text: cats.getAttribute("data-delete-confirm") || "", ok: okText,
        extra: extra, danger: true, icon: "trash", submitter: by });
      return;
    }
    if (form.id === "catnew") {
      var nm = (($("input[name=category]", form) || {}).value || "").trim();
      var p = $("input[name=premier]", form), nd = $("input[name=not_in_deck]", form);
      var kind = p && p.checked ? "create_commander" :
        ((nd && nd.checked) || countsByName.indexOf(nm.toLowerCase()) >= 0) ? "create_counts" : null;
      if (!kind) return;
      e.preventDefault();
      catConfirm(form, { title: words(kind + "_title", { name: nm }), text: words(kind), ok: "Create category",
        icon: "plus", submitter: by });
      return;
    }
    var commander = false, counts = false;
    $$("li[data-cat]", form).forEach(function (li) {
      var name = $("input[type=text]", li), premier = $("input[name^=premier_]", li);
      var notInDeck = $("input[name^=not_in_deck_]", li);
      var renamed = name && name.value.trim() !== name.defaultValue;
      var changed = renamed ||
        $$("input[type=checkbox]", li).some(function (c) { return c.checked !== c.defaultChecked; });
      if ((premier && premier.checked !== premier.defaultChecked) || (changed && li.hasAttribute("data-commander"))) commander = true;
      if ((notInDeck && notInDeck.checked !== notInDeck.defaultChecked) ||
          (renamed && (countsByName.indexOf(name.defaultValue.toLowerCase()) >= 0 ||
                       countsByName.indexOf(name.value.trim().toLowerCase()) >= 0))) counts = true;
    });
    if (!commander && !counts) return;
    e.preventDefault();
    var pre = commander ? "data-confirm" : "data-counts-confirm";
    catConfirm(form, { title: cats.getAttribute(pre + "-title") || "", text: cats.getAttribute(pre) || "",
      ok: "Save categories", icon: "check", submitter: $("button[name=action][value=save]", form) });
  });

  var collab = $("#collaborators[data-deck-name]");
  if (collab) collab.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form") || $("input[name=confirmed]", form)) return;
    var action = ($("input[name=action]", form) || {}).value;
    var who = ($("input[name=username]", form) || {}).value;
    who = (who || "").trim();
    if (!who || (action !== "add" && action !== "remove")) return;
    var listed = action === "add" && $("#collabname", form) ? $("#collabname", form).getAttribute("data-options") : null;
    if (listed) {
      var people = [];
      try { people = JSON.parse(listed); } catch (err) { people = []; }
      var low = who.toLowerCase();
      if (!people.some(function (n) { return String(n && n.name !== undefined ? n.name : n).toLowerCase() === low; })) return;
    }
    e.preventDefault();
    var deck = collab.getAttribute("data-deck-name") || "";
    var adding = action === "add";
    var box = Box.open({
      title: adding ? "Let “" + who + "” edit “" + deck + "” on Archidekt?" : "Stop “" + who + "” editing “" + deck + "” on Archidekt?",
      body: adding ? el("p", null, collab.getAttribute("data-note") || "") : el("p", null, "“" + who + "” can no longer change this deck. You can add them again later."),
      actions: [cancelButton(), Box.button(adding ? "Add “" + who + "”" : "Remove “" + who + "”", adding ? "primary" : "danger", function () {
        var c = el("input");
        c.type = "hidden"; c.name = "confirmed"; c.value = "1";
        form.appendChild(c);
        box.busy(true);
        form.submit();
      }, { icon: "check" })],
      returnFocus: $("button", form)
    });
  });
})();
