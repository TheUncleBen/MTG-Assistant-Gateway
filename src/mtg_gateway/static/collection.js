(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var csrfInput = $("input[name=csrf]");
  var CSRF = csrfInput ? csrfInput.value : "";
  var list = $("#cards");
  var notes = $("#col-notes");
  var FIN = { nonfoil: "Normal", foil: "Foil", etched: "Etched" };
  var COND = { "": "Not set", NM: "Near Mint", LP: "Lightly Played", MP: "Moderately Played", HP: "Heavily Played", DMG: "Damaged" };
  var LANG = { EN: "English", ES: "Spanish", FR: "French", DE: "German", IT: "Italian", PT: "Portuguese", JA: "Japanese", KO: "Korean", RU: "Russian", ZHS: "Chinese (Simplified)", ZHT: "Chinese (Traditional)" };
  var writing = 0, wrote = 0, whenQuiet = null;
  var NOT_ANSWERING = "Archidekt can't be reached right now. Try again later.";
  var ICON_X = "<svg class='i' viewBox='0 0 24 24' aria-hidden='true'><path d='M18 6L6 18M6 6l12 12'/></svg>";

  function say(text) {
    var live = $("#live");
    if (live) live.textContent = text;
  }
  var unsure = {};
  function waiting(button) { return button.pressed && !button.done || Object.keys(unsure).some(function (id) { return unsure[id] === button; }); }
  function holds(notice) { return $$("button", notice).some(waiting); }
  function strip(text, kind, actions, about) {
    if (!notes) { say(text); return null; }
    var stack = $(".own-notes", notes);
    if (!stack) {
      stack = document.createElement("div");
      stack.className = "own-notes";
      notes.insertBefore(stack, notes.firstChild);
    }
    var card = (about || "").split("\n")[0];
    if (card && text.indexOf(card) === -1) text = "“" + card + "”: " + text;
    (actions || []).forEach(function (a) { var was = waiting(a) && a.closest(".notice, .toast"); if (was) was.remove(); });
    $$(".notice[data-strip]", notes).forEach(function (n) { if (!holds(n) && n.getAttribute("data-strip") === (about || "")) n.remove(); });
    var d = document.createElement("div");
    d.className = "notice " + (kind === "error" ? "error" : "ok");
    d.setAttribute("role", kind === "error" ? "alert" : "status");
    d.setAttribute("data-strip", about || "");
    var x = document.createElement("button");
    x.type = "button"; x.className = "nx"; x.setAttribute("aria-label", "Close"); x.title = "Close";
    x.setAttribute("data-dismiss", ""); x.innerHTML = ICON_X;
    d.appendChild(x);
    var body = document.createElement("div");
    body.className = "nt";
    body.appendChild(document.createTextNode(text));
    (actions || []).forEach(function (a) { body.appendChild(document.createTextNode(" ")); body.appendChild(a); });
    d.appendChild(body);
    stack.insertBefore(d, stack.firstChild);
    stack.scrollTop = 0;
    if (kind === "error") setTimeout(function () { point(d, card); }, 50);
    return d;
  }
  function point(note, card) {
    var Menu = window.MtgMenu;
    if (!Menu || !Menu.toast || !note.isConnected || note.getBoundingClientRect().bottom > 80) return;
    var show = document.createElement("button");
    show.type = "button"; show.className = "btn small"; show.textContent = "Show";
    show.addEventListener("click", function () {
      var told = show.closest(".toast"), to = $(".nt button, .nt a", note) || $(".nx", note);
      if (told) told.remove();
      note.scrollIntoView({ block: "center" });
      if (to) to.focus({ preventScroll: true });
    });
    Menu.toast("There is a message" + (card ? " about “" + card + "”" : "") + " at the top of the page.", { actions: [show] });
    new MutationObserver(function (_seen, watch) {
      if (show.isConnected && note.isConnected) return;
      watch.disconnect();
      var told = show.closest(".toast");
      if (told) told.remove();
    }).observe(document.body, { childList: true, subtree: true });
  }
  function open(told, name) { if (told) told.setAttribute("data-before", name || ""); }
  function failed(d, name, id, pressed) {
    var what = (name || "the card") + " was not changed";
    var why = d && d.error, undo = id && unsure[id] ? [unsure[id]] : pressed ? [pressed] : [];
    if (why === "saved_before") { open(strip(d.message, "error", undo, name)); return; }
    if (why === "accepted") { open(strip(name + ": " + d.message, "error", undo, name), name); return; }
    if (d && d.may_have_changed) { open(strip(d.message, "error", undo, name), name); return; }
    if (d && d.lost) { var lost = Fetch.problem({ lost: true, noConnection: true, signIn: d.signIn }, what); open(strip(lost.text, "error", undo.concat(lost.actions || []), name), name); return; }
    if (why === "unavailable" || why === "rate_limited" || (d && d.busy_text)) { open(strip(name + " was not changed. " + (d.busy_text || NOT_ANSWERING), "error", undo, name), name); return; }
    var pr = Fetch.problem(d, what);
    open(strip(pr.signedOut || pr.noConnection ? pr.text : name + " was not changed. " + pr.text, "error", undo.concat(pr.actions || []), name), name);
  }
  function known(id) {
    var undo = id && unsure[id], told = undo && undo.closest(".notice");
    if (!undo) return;
    delete unsure[id];
    if (told) told.remove();
  }
  var REMEMBER = "mtg.binder.closed.";
  document.addEventListener("click", function (e) {
    var x = e.target.closest ? e.target.closest("#col-notes [data-dismiss]") : null;
    if (!x) return;
    var n = x.closest(".notice");
    if (!n) return;
    var key = n.getAttribute("data-remember");
    if (key) { try { localStorage.setItem(REMEMBER + key, "1"); } catch (err) {  } }
    n.remove();
  });
  $$("#col-notes .notice[data-remember]").forEach(function (n) {
    try { if (localStorage.getItem(REMEMBER + n.getAttribute("data-remember"))) n.remove(); } catch (err) {  }
  });
  var Fetch = window.MtgFetch;
  var own = [];
  document.addEventListener("mtg-answered", function (e) {
    var said = e.detail;
    if (said.path !== "/collection/api/add" || own.indexOf(said.body) !== -1) return;
    var item = (JSON.parse(said.body).items || [])[0];
    wrote += 1;
    before(item && item.name);
    if (item && item.name) drawStored(item.name, true);
  });
  function before(name) {
    if (!notes) return;
    $$(".notice[data-before]", notes).forEach(function (told) {
      var of = told.getAttribute("data-before");
      if ((!of || of === name) && !holds(told)) told.remove();
    });
  }
  function request(method, url, body, id) {
    var item = body && (body.items || [])[0];
    var name = (body && body.name) || (item && item.name) || new URL(url, location.href).searchParams.get("name");
    before(name);
    writing += 1;
    var sent = body === undefined ? undefined : JSON.stringify(body);
    own.push(sent);
    return Fetch.answer(url, { method: method, body: sent, csrf: CSRF, headers: id ? { "X-Save-Id": id } : {} }).then(function (d) {
      writing -= 1; wrote += 1;
      own.splice(own.indexOf(sent), 1);
      if (d.error === "saved_before" && !(body && body.delta)) d.message = "One of your presses already saved this. The page shows what is stored now.";
      if (d.error === "saved_before" || d.error === "accepted" || d.lost || d.unsent) drawStored(name, d.error !== "saved_before");
      else if (!writing && whenQuiet) { var next = whenQuiet; whenQuiet = null; setTimeout(next, 0); }
      return d;
    });
  }
  function afterWrites(before, work) {
    if (writing) { whenQuiet = work; return true; }
    if (wrote !== before) { work(); return true; }
    return false;
  }
  function entriesOf(name, root) {
    return $$("li[data-id]", root).filter(function (li) { return nameOf(li) === name; });
  }
  function drawStored(name, quiet) {
    if (!list || !listform) return;
    var again = function () { drawStored(name, quiet); }, before = wrote;
    if (afterWrites(before, again)) return;
    var sent = new URLSearchParams({ view: new FormData(listform).get("view") || "", q: name || "" });
    Fetch.answer("/collection/api/rows?" + sent.toString()).then(function (d) {
      if (afterWrites(before, again)) return;
      if (!d.ok) { if (!quiet) search(); return; }
      var box = document.createElement("template");
      box.innerHTML = d.html;
      var stored = entriesOf(name, box.content), shown = entriesOf(name, list), byId = {};
      stored.forEach(function (li) { byId[li.getAttribute("data-id")] = li; });
      if (stored.length !== shown.length || !shown.every(function (li) { return byId[li.getAttribute("data-id")]; })) { search(); return; }
      shown.forEach(function (li) {
        var now = byId[li.getAttribute("data-id")], had = $(".chk input", li), has = $(".chk input", now);
        if (had && has) has.checked = had.checked;
        li.parentNode.replaceChild(now, li);
      });
      redraw();
    });
  }
  function nameOf(item) {
    var n = $("input[name=name]", item);
    return n ? n.value : "Card";
  }
  function bumpCount(delta) {
    var c = $("#col-count");
    if (!c) return;
    var n = Math.max(0, (parseInt(c.textContent.replace(/,/g, ""), 10) || 0) + delta);
    c.textContent = n.toLocaleString() + (n === 1 ? " entry" : " entries");
    var line = $(".loadmore p.muted");
    if (line && /^(Both|All [\d,]+|[\d,]+) (entry|entries) shown\.$/.test(window.MtgPlain(line))) {
      line.textContent = n === 1 ? "1 entry shown." : n === 2 ? "Both entries shown." : "All " + n.toLocaleString() + " entries shown.";
    }
  }
  function asked() {
    var f = new URLSearchParams(listform ? new FormData(listform) : "");
    f.delete("offset");
    return f.toString();
  }
  function gone(item, removed) {
    var name = nameOf(item);
    var next = item.nextElementSibling, shown = asked();
    item.remove();
    known(item.getAttribute("data-id"));
    bumpCount(-1);
    var undo = document.createElement("button");
    undo.type = "button"; undo.className = "btn small"; undo.textContent = "Undo";
    undo.addEventListener("click", function () { putBack(item, removed, next, undo, shown); });
    var many = removed && removed.quantity > 1 ? removed.quantity + " copies of " : "", which = printingOf(item);
    said(many + "“" + name + "” removed from your binder.", removed ? [undo] : [], name + "\n" + item.getAttribute("data-id"),
      many + "“" + name + "”" + which + " removed from your binder.");
    if (list && !$("li[data-id]", list)) list.hidden = true;
    redraw();
    return name;
  }
  function copies(item, n) {
    $$("output", item).forEach(function (o) { o.textContent = n; o.setAttribute("data-digits", String(n).length); });
  }
  function printingOf(item) {
    var finish = { foil: "Foil", etched: "Etched" }[item.getAttribute("data-fin")];
    var which = [item.getAttribute("data-setline"), finish].filter(Boolean).join(", ");
    return which ? " (" + which + ")" : "";
  }
  var TOAST = ".toast.cards-toast", latest = null;
  function said(text, actions, about, kept) {
    var Menu = window.MtgMenu;
    if (!Menu || !Menu.toast) { strip(kept || text, "ok", actions, about); return; }
    Menu.toast(text, { ok: true, actions: actions || [], ms: 15000 });
    say(text);
    var mine = latest = { toast: $(TOAST), about: about };
    new MutationObserver(function (_seen, watch) {
      if (mine.toast.isConnected) return;
      watch.disconnect();
      var told = String(latest.about);
      var same = latest !== mine && (told === about || !(actions || []).length && told.split("\n")[0] === about), done = (actions || []).some(function (a) { return a.done || a.closest(".notice"); });
      if (same || done || !$(TOAST)) return;
      var note = strip(kept || text, "ok", actions, about);
      if (note) note.removeAttribute("role");
      if (!(actions || []).length) open(note, about);
    }).observe(document.body, { childList: true });
  }
  function undone(undo) {
    undo.done = true;
    var told = undo.closest(".notice");
    if (told) told.remove();
  }
  function putBack(item, removed, next, undo, shown, ifGone) {
    var name = removed.name || nameOf(item);
    var byKey = undo.matches(":focus-visible"), from = scrollY;
    undo.disabled = true;
    undo.pressed = true;
    var again = !!undo.saveId;
    var spec = { name: name, quantity: removed.quantity || 1, finish: removed.finish || "nonfoil", condition: removed.condition || "", language: removed.lang || "EN" };
    if (removed.set) spec.set_code = removed.set;
    if (removed.collector_number) spec.collector_number = removed.collector_number;
    var sent = { items: [spec], source: "manual" };
    if (ifGone) sent.if_gone = ifGone;
    request("POST", "/collection/api/add", sent, undo.saveId = undo.saveId || Fetch.saveId()).then(function (d) {
      if (!d.lost && !d.unsent && !d.noConnection) undo.saveId = "";
      var row = d.ok && d.added && d.added[0];
      if (d.error === "still_there") { known(ifGone); undone(undo); strip(d.message, "ok", [], name); if (list) search(); return; }
      if (!row && d.may_have_changed) { known(ifGone); var toast = undo.closest(".toast"); if (toast) toast.remove(); undone(undo); failed(withoutOwn(d, removed), name); return; }
      if (!row) { var still = scrollY === from; undo.disabled = false; failed(d.ok ? { message: "Archidekt did not take the card back." } : d, name, ifGone, undo); focusAgain(undo, byKey && still); return; }
      known(ifGone);
      undone(undo);
      if (row.went_to === "existing") { joined(row, removed, name, d.finish_note); if (again) drawStored(name, true); return; }
      var there = again && list && $("li[data-id='" + row.id + "']", list);
      if (there) { item = there; next = there.nextElementSibling; }
      item.setAttribute("data-id", row.id);
      $$("button", item).forEach(function (b) { b.disabled = false; });
      copies(item, row.quantity);
      var moved = list && asked() !== shown;
      if (moved) search();
      else if (list) {
        list.hidden = false;
        if (next && next.parentNode === list) list.insertBefore(item, next); else list.appendChild(item);
      }
      if (!there && !moved) bumpCount(1);
      redraw();
      if (again && !moved) drawStored(name, true);
      var paid = removed.purchase_price, rest = { name: name };
      if (!(paid === null || paid === undefined || paid === "")) rest.purchase_price = String(paid);
      if (removed.tags && removed.tags.length) rest.tags = removed.tags.slice();
      if (row.finish && row.finish !== spec.finish) rest.finish = spec.finish;
      if (Object.keys(rest).length === 1) { backAgain(removed, name); return; }
      request("POST", "/collection/api/rows/" + encodeURIComponent(row.id), rest).then(function (u) {
        if (moved) search();
        if (u.ok) { backAgain(removed, name); return; }
        if (u.error === "accepted") { strip("“" + name + "” is back in your binder. " + u.message, "error", [], name); return; }
        if ("finish" in rest) drawStored(name, true);
        var lost = ["purchase_price" in rest ? "the price you paid" : "", "tags" in rest || removed.tags_unread ? "its tags" : "", "finish" in rest ? "its finish" : ""].filter(Boolean).join(" and ");
        strip("“" + name + "” is back in your binder, without " + lost + ". " + Fetch.problem(u, "that was not set").text, "error", Fetch.problem(u).actions, name);
      });
    });
  }
  function withoutOwn(d, removed) {
    var paid = removed.purchase_price, tags = removed.tags_unread || removed.tags && removed.tags.length;
    var own = [tags ? "its tags" : "", paid === null || paid === undefined || paid === "" ? "" : "the price you paid"].filter(Boolean).join(" and ");
    if (!own || !d.message) return d;
    return Object.assign({}, d, { message: d.message + " If it is back, it is without " + own + "." });
  }
  function focusAgain(button, show) {
    var at = document.activeElement;
    if (at && at !== document.body) return;
    button.focus({ preventScroll: !show });
  }
  function backAgain(removed, name) {
    if (removed.tags_unread) { strip("“" + name + "” is back in your binder, without its tags. They could not be read from Archidekt.", "error", [], name); return; }
    said("“" + name + "” is back in your binder.", [], name);
  }
  function notKnown(item, d, name) {
    var id = item.getAttribute("data-id");
    known(id);
    var undo = unsure[id] = document.createElement("button");
    undo.type = "button"; undo.className = "btn small"; undo.textContent = "Undo";
    undo.addEventListener("click", function () { putBack(item, d.removed, null, undo, null, id); });
    strip("“" + name + "”" + printingOf(item) + ": " + d.message, "error", [undo], name);
  }
  function joined(row, removed, name, finishNote) {
    var entry = list && $("li[data-id='" + row.id + "']", list);
    if (entry) copies(entry, row.quantity);
    var paid = removed.purchase_price, own = [];
    if (removed.tags && removed.tags.length) own.push("tags");
    if (!(paid === null || paid === undefined || paid === "") && paid !== row.purchase_price) own.push("price paid");
    var text = "“" + name + "” is back in your binder, in the entry you still had with the same printing, finish, condition and language.";
    if (finishNote) { strip("“" + name + "” is back in your binder. " + finishNote, "error", [], name); return; }
    if (own.length) { strip(text + " That entry keeps its own tags and price; the " + own.join(" and ") + " of the removed one " + (own.length === 1 && own[0] !== "tags" ? "is" : "are") + " not back.", "error", [], name); return; }
    said(text, [], name);
  }
  function askRemove(item, _back, one) { return doRemove(item, one); }
  function doRemove(item, one) {
    var id = item.getAttribute("data-id");
    var name = nameOf(item);
    $$("button", item).forEach(function (b) { b.disabled = true; });
    var out = $("form.qty output", item), shown = out ? parseInt(out.textContent, 10) : NaN;
    return request("DELETE", "/collection/api/rows/" + encodeURIComponent(id) + "?name=" + encodeURIComponent(name) + (shown >= 0 ? "&seen=" + shown : "")).then(function (d) {
      if (d.error === "changed" && d.quantity) {
        known(id);
        copies(item, d.quantity);
        $$("button", item).forEach(function (b) { b.disabled = false; });
        if (one) { change(item, -1); return false; }
        strip(d.message, "error", [], name);
        return false;
      }
      if (!d.ok) { if (d.removed) notKnown(item, d, name); else failed(d, name, id); $$("button", item).forEach(function (b) { b.disabled = false; }); return false; }
      gone(item, d.removed || null);
      return false;
    });
  }

  function change(item, by) {
    var id = item.getAttribute("data-id"), name = nameOf(item);
    $$("form.qty button", item).forEach(function (b) { b.disabled = true; });
    request("POST", "/collection/api/rows/" + encodeURIComponent(id), { delta: by, name: name }).then(function (d) {
      $$("form.qty button", item).forEach(function (b) { b.disabled = false; });
      if (!d.ok) { if (d.removed) notKnown(item, d, name); else failed(d, name, id); return; }
      if (!d.row || d.row.quantity === 0) { gone(item, d.removed || null); return; }
      known(id);
      copies(item, d.row.quantity);
      say(name + ": " + d.row.quantity + (d.row.quantity === 1 ? " copy" : " copies"));
    });
  }

  if (list) {
    list.addEventListener("click", function (e) {
      var show = e.target.closest(".thumbbtn");
      if (show && window.MtgCardView) {
        var card = show.closest("[data-card]");
        if (card) { e.preventDefault(); window.MtgCardView.open(window.MtgCardView.fromElement(card), []); return; }
      }
      var btn = e.target.closest("button[name=action]");
      if (!btn) return;
      var form = btn.form;
      var item = btn.closest("li[data-id]");
      if (!form || !item) return;
      var out = form.querySelector("output");
      var current = out ? parseInt(out.textContent, 10) || 0 : 0;
      var action = btn.value;
      e.preventDefault();
      if (action === "remove" || (action === "dec" && current <= 1)) { askRemove(item, $("form.qty button[value=dec]", item) || $(".kebab", item), action === "dec"); return; }
      if (action !== "inc" && action !== "dec") { form.submit(); return; }
      change(item, action === "inc" ? 1 : -1);
    });
    list.addEventListener("toggle", function (e) {
      var d = e.target;
      if (!d.matches || !d.matches("details.rowmenu") || !d.open) return;
      d.open = false;
      var item = d.closest("li[data-id]");
      if (item) openDetails(item, $(".kebab", item));
    }, true);
  }

  var detailsBox = $("#col-details");
  function setSelect(sel, value) {
    if (!sel) return;
    if (!Array.prototype.some.call(sel.options, function (o) { return o.value === value; })) {
      var o = document.createElement("option"); o.value = value; o.textContent = value; sel.insertBefore(o, sel.firstChild);
    }
    sel.value = value;
    if (window.MtgSelect && window.MtgSelect.refresh) window.MtgSelect.refresh(sel);
  }
  var detailsNo = 0;
  function openDetails(item, returnFocus) {
    if (!detailsBox) {
      var href = "/collection?details=" + encodeURIComponent(item.getAttribute("data-id"));
      if (window.MtgMenu) window.MtgMenu.whenClosed(function () { location.href = href; }); else location.href = href;
      return;
    }
    var form = $("form", detailsBox);
    var name = nameOf(item);
    var h = $("#col-details-title");
    if (h) h.textContent = "Details: “" + name + "”";
    detailsNo += 1;
    $$("button", detailsBox).forEach(function (b) { b.disabled = false; });
    form.setAttribute("data-id", item.getAttribute("data-id"));
    form.elements.id.value = item.getAttribute("data-id");
    var sub = $(".dsub", detailsBox);
    if (sub) sub.textContent = [item.getAttribute("data-setline"), item.getAttribute("data-setname")].filter(Boolean).join(" · ");
    setSelect(form.elements.finish, item.getAttribute("data-fin") || "nonfoil");
    setSelect(form.elements.condition, item.getAttribute("data-cond") || "");
    setSelect(form.elements.language, item.getAttribute("data-lang") || "EN");
    form.elements.purchase_price.value = item.getAttribute("data-paid") || "";
    var tags = [];
    try { tags = JSON.parse(item.getAttribute("data-tags") || "[]"); } catch (err) { tags = []; }
    form.elements.was.value = JSON.stringify({
      finish: item.getAttribute("data-fin") || "nonfoil", condition: item.getAttribute("data-cond") || "",
      language: item.getAttribute("data-lang") || "EN", purchase_price: item.getAttribute("data-paid") || "", tags: tags
    });
    var tagbox = $(".tags", detailsBox), line = $(".tagline", detailsBox);
    var ticks = $$("input[data-tag]", detailsBox);
    if (ticks.length) {
      var low = tags.map(function (t) { return String(t).toLowerCase(); });
      ticks.forEach(function (c) { c.checked = low.indexOf(c.getAttribute("data-tag").toLowerCase()) !== -1; });
    } else if (tagbox && line) {
      line.textContent = "";
      tags.forEach(function (t) { var s = document.createElement("span"); s.className = "pill"; s.title = t; s.textContent = t; line.appendChild(s); });
      tagbox.hidden = tags.length === 0;
    }
    if (window.MtgBox) window.MtgBox.openElement(detailsBox, { returnFocus: returnFocus });
    else detailsBox.hidden = false;
  }
  function itemOf(id) {
    return list ? $("li[data-id='" + id + "']", list) : null;
  }
  var TAG_CHIPS = 4, tagColors = null;
  function colorOf(name) {
    if (tagColors === null) {
      tagColors = {};
      try { tagColors = JSON.parse((list && list.getAttribute("data-tag-colors")) || "{}"); } catch (err) { tagColors = {}; }
    }
    var low = String(name).toLowerCase();
    for (var k in tagColors) if (k.toLowerCase() === low) return tagColors[k];
    return "";
  }
  function drawChips(item, tags) {
    var row = $(".tagrow", item);
    if (!tags.length) { if (row) row.remove(); return; }
    if (!row) {
      row = document.createElement("span");
      row.className = "tagrow";
      var home = $(".meta", item) || $(".cardc > .tx", item);
      if (!home) return;
      home.insertBefore(row, $(":scope > .sub", home));
    }
    row.textContent = "";
    tags.slice(0, TAG_CHIPS).forEach(function (t) {
      var chip = document.createElement("span"), sw = document.createElement("i");
      chip.className = "pill tag"; chip.title = t;
      var c = colorOf(t);
      if (c) chip.style.setProperty("--tagc", c);
      sw.className = "sw"; sw.setAttribute("aria-hidden", "true");
      chip.appendChild(sw); chip.appendChild(document.createTextNode(t));
      row.appendChild(chip);
    });
    if (tags.length > TAG_CHIPS) {
      var more = document.createElement("span");
      more.className = "pill tag more"; more.title = tags.slice(TAG_CHIPS).join(", ");
      more.textContent = "+" + (tags.length - TAG_CHIPS);
      row.appendChild(more);
    }
  }
  function applyRow(item, row) {
    item.setAttribute("data-fin", row.finish || "nonfoil");
    item.setAttribute("data-cond", row.condition || "");
    item.setAttribute("data-lang", row.lang || "EN");
    item.setAttribute("data-paid", row.purchase_price == null ? "" : row.purchase_price);
    if (row.tags) { item.setAttribute("data-tags", JSON.stringify(row.tags)); drawChips(item, row.tags); }
    item.setAttribute("data-finish", row.finish === "foil" ? "Foil" : row.finish === "etched" ? "Etched" : "");
    var fin = FIN[row.finish] || "Normal", cond = row.condition || "", lang = row.lang || "EN";
    row.lang_name = LANG[lang] || lang;
    var ty = $(".meta .ty", item);
    if (ty) {
      ty.textContent = "";
      [item.getAttribute("data-setline"), cond && (COND[cond] || cond), lang !== "EN" && row.lang_name].filter(Boolean).forEach(function (part, n, all) {
        var text = part + (n < all.length - 1 ? "\u00A0\u00B7" : "");
        if (!n) { ty.appendChild(document.createTextNode(text + (all.length > 1 ? " " : ""))); return; }
        var s = document.createElement("span");
        s.className = "brk"; s.textContent = text;
        if (n > 1) ty.appendChild(document.createTextNode(" "));
        ty.appendChild(s);
      });
    }
    var pic = $(".pic", item);
    if (pic) {
      var f = $(".fin", pic);
      if (fin !== "Normal") { if (!f) { f = document.createElement("span"); f.className = "fin"; pic.appendChild(f); } f.textContent = fin; }
      else if (f) f.remove();
    }
    var cells = $$(".md-hide", item);
    if (cells.length > 3) {
      $(".cv", cells[1]).textContent = fin; $(".cv", cells[2]).textContent = COND[cond] || cond || "Not set";
      $(".cv", cells[3]).textContent = row.lang_name || lang;
    }
    function facts(el, parts) {
      var pr = $(":scope > .pr", el) || $(".ui-dots > span > .pr", el), line = document.createElement("span");
      line.className = "tx ui-dots balanced";
      parts.filter(Boolean).forEach(function (p) {
        var s = document.createElement("span"); s.textContent = p; line.appendChild(s);
      });
      if (pr && !pr.classList.contains("lgh")) {
        var last = document.createElement("span"); last.appendChild(pr); line.appendChild(last); pr = null;
      }
      el.textContent = "";
      el.appendChild(line);
      if (pr) el.appendChild(pr);
    }
    var sub = $(".sub", item);
    if (sub) facts(sub, [item.getAttribute("data-setline"), item.getAttribute("data-setname"), fin, COND[cond] || cond || "Not set", row.lang_name || lang]);
    var sm = $(".smline", item);
    if (sm) facts(sm, [item.getAttribute("data-setline"), fin, COND[cond] || cond || "Not set", row.lang_name || lang]);
  }
  if (detailsBox) {
    detailsBox.addEventListener("click", function (e) {
      var rm = e.target.closest("button[name=action][value=remove]");
      if (!rm) return;
      var form = $("form", detailsBox);
      var item = itemOf(form.getAttribute("data-id"));
      if (!item) return;
      e.preventDefault();
      if (window.MtgBox) window.MtgBox.close();
      askRemove(item, $(".kebab", item));
    });
    detailsBox.addEventListener("submit", function (e) {
      var form = e.target.closest("form.detailsform");
      if (!form) return;
      var item = itemOf(form.getAttribute("data-id"));
      if (!item) return;
      var sub = e.submitter;
      if (sub && sub.value === "remove") { e.preventDefault(); return; }
      e.preventDefault();
      var body = {
        name: nameOf(item),
        finish: form.elements.finish.value,
        condition: form.elements.condition.value,
        language: form.elements.language.value,
        purchase_price: form.elements.purchase_price.value,
        was: JSON.parse(form.elements.was.value)
      };
      var ticks = $$("input[data-tag]", form);
      if (ticks.length) body.tags = ticks.filter(function (c) { return c.checked; }).map(function (c) { return c.getAttribute("data-tag"); });
      var name = nameOf(item);
      var btns = $$("button", detailsBox);
      btns.forEach(function (b) { b.disabled = true; });
      var mine = detailsNo;
      request("POST", "/collection/api/rows/" + encodeURIComponent(form.getAttribute("data-id")), body).then(function (d) {
        if (mine === detailsNo) btns.forEach(function (b) { b.disabled = false; });
        if (!d.ok) { failed(d, name); return; }
        applyRow(item, d.row || {});
        var open = window.MtgBox && window.MtgBox.current();
        if (open && open.panel === detailsBox && mine === detailsNo) window.MtgBox.close();
        strip("Card details saved to your binder.", "ok", [], name);
      });
    });
  }

  var addBox = $("#col-add");
  function showTab(which) {
    if (!addBox) return;
    $$("[data-coltab]", addBox).forEach(function (t) { t.setAttribute("aria-selected", t.getAttribute("data-coltab") === which ? "true" : "false"); });
    $$("[data-pane]", addBox).forEach(function (p) { p.hidden = p.getAttribute("data-pane") !== which; });
    $$("[data-pane-btn]", addBox).forEach(function (b) { b.hidden = b.getAttribute("data-pane-btn") !== which; });
    var first = $("[data-pane='" + which + "'] input:not([type=hidden]):not([type=file]), [data-pane='" + which + "'] textarea", addBox);
    if (first && addBox.contains(document.activeElement)) first.focus();
  }
  if (addBox) {
    addBox.addEventListener("click", function (e) {
      var t = e.target.closest("[data-coltab]");
      if (t) showTab(t.getAttribute("data-coltab"));
    });
    document.addEventListener("click", function (e) {
      var o = e.target.closest ? e.target.closest("[data-box-open='col-add']") : null;
      if (!o) return;
      showTab(/add=import/.test(o.getAttribute("href") || "") ? "import" : "add");
      setTimeout(function () {
        var which = $("[data-coltab][aria-selected=true]", addBox);
        var first = which && $("[data-pane='" + which.getAttribute("data-coltab") + "'] input:not([type=hidden]):not([type=file]), [data-pane='" + which.getAttribute("data-coltab") + "'] textarea", addBox);
        if (first) first.focus();
      }, 50);
    }, true);
  }

  var listform = $("#listform");
  var nomatch = $(".col-nomatch");
  var listQuery = (($("#col-q") || {}).value || "").trim().toLowerCase();
  function narrow(q) {
    if (!list) return;
    q = q.trim().toLowerCase();
    var any = false;
    $$("[data-name]", list).forEach(function (li) {
      var ok = !q || (li.getAttribute("data-name") || "").indexOf(q) !== -1;
      li.hidden = !ok;
      if (ok) any = true;
    });
    var all = !$(".loadmore [data-load-more]") && q.indexOf(listQuery) !== -1;
    if (nomatch) nomatch.hidden = any || !all || !$("[data-name]", list);
  }
  var searchSeq = 0, searchTimer = null;
  function search() {
    var sent = new URLSearchParams(new FormData(listform));
    sent.delete("offset");
    if (!sent.get("q")) sent.delete("q");
    if (!sent.get("tag")) sent.delete("tag");
    var params = new URLSearchParams(sent);
    if (params.get("sort") !== "edition") { params.delete("sort"); params.delete("dir"); }
    else if (params.get("dir") === "desc") params.delete("dir");
    var mine = ++searchSeq, before = wrote;
    if (list) list.setAttribute("aria-busy", "true");
    Fetch.answer("/collection/api/rows?" + sent.toString()).then(function (d) {
        if (mine !== searchSeq) return;
        if (list) list.removeAttribute("aria-busy");
        if (!d.ok) throw d;
        var marked = ticked().map(function (b) { return idIn(b.value); });
        if (list) { list.innerHTML = d.html; list.hidden = !d.total; }
        if (window.MtgLoadMore) window.MtgLoadMore.reset();
        var c = $("#col-count");
        if (c) c.textContent = d.count_text;
        var more = $(".loadmore");
        if (more && d.more) {
          var tmp = document.createElement("div");
          tmp.innerHTML = d.more;
          more.parentNode.replaceChild(tmp.firstChild, more);
        }
        tickAgain(marked);
        unread = [];
        redraw();
        if (nomatch) nomatch.hidden = d.total > 0;
        listQuery = (params.get("q") || "").trim().toLowerCase();
        if (!/[?&]view=/.test(location.search)) params.delete("view");
        var addr = "/collection" + (params.toString() ? "?" + params.toString() : "");
        if (window.MtgSearchPanel) window.MtgSearchPanel.address(addr);
        else try { history.replaceState(history.state, "", addr); } catch (err) {  }
        afterWrites(before, search);
        say(d.count_text + (params.get("q") ? " match “" + params.get("q") + "”." : "."));
      }).catch(function (d) {
        if (mine !== searchSeq) return;
        if (list) list.removeAttribute("aria-busy");
        var pr = Fetch.problem(d, "the rows could not be read");
        strip(pr.signedOut || pr.noConnection ? pr.text : (d && d.busy_text) || NOT_ANSWERING, "error", pr.actions);
      });
  }
  if (listform) {
    var qbox = $("#col-q", listform);
    if (qbox) qbox.addEventListener("input", function () {
      narrow(qbox.value);
      clearTimeout(searchTimer);
      searchTimer = setTimeout(search, 300);
    });
    if (qbox) window.addEventListener("pageshow", function () {
      if (qbox.value.trim().toLowerCase() !== listQuery) search();
    });
    listform.addEventListener("submit", function (e) {
      if (!qbox || document.activeElement !== qbox) return;
      if (window.MtgSearchPanel) window.MtgSearchPanel.closeSheet();
      e.preventDefault();
      clearTimeout(searchTimer);
      search();
    });
    var sortf = $(".sortf", listform), dirIn = $("input[name=dir]", listform), dirBtn = $(".dirbtn", listform), sortc = $(".sortc", listform);
    function go(sort, dir) {
      if (sortf) sortf.value = sort;
      if (dirBtn) dirBtn.removeAttribute("name");
      if (sort === "edition") {
        if (!dirIn) { dirIn = document.createElement("input"); dirIn.type = "hidden"; dirIn.name = "dir"; listform.appendChild(dirIn); }
        dirIn.value = dir || "desc";
      } else if (dirIn) dirIn.remove();
      submit();
    }
    function submit() { if (listform.requestSubmit) listform.requestSubmit(); else listform.submit(); }
    if (sortc) sortc.addEventListener("change", function () { var p = sortc.value.split(":"); go(p[0], p[1]); });
    if (sortf) sortf.addEventListener("change", function () { go(sortf.value, dirIn ? dirIn.value : "desc"); });
    $$("input[name=view]", listform).forEach(function (r) { r.addEventListener("change", submit); });
    var tagf = $("#col-tag", listform);
    if (tagf) tagf.addEventListener("change", submit);
  }

  var importing = $("[data-import]");
  if (importing) {
    var itext = $(".itext", importing);
    var failures = 0;
    var poll = function () {
      fetch("/collection/api/import/" + encodeURIComponent(importing.getAttribute("data-import")),
        { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.json(); }).then(function (d) {
          failures = 0;
          if (!d.ok) { location.replace("/collection"); return; }
          if (itext && itext.textContent !== d.text) { itext.textContent = d.text; }
          if ((d.state === "done" || d.state === "failed") && d.next) { location.replace(d.next); return; }
          setTimeout(poll, 1500);
        }).catch(function () { failures += 1; setTimeout(poll, Math.min(15000, 1500 * (failures + 1))); });
    };
    setTimeout(poll, 1000);
  }

  var valueReading = $("[data-value-reading]");
  if (valueReading) {
    var valueTries = 0;
    var valuePoll = function () {
      fetch("/collection/api/value", { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.json(); }).then(function (d) {
          valueTries = 0;
          var wdg = valueReading.closest(".wdg");
          if (!d.ok || !wdg) return;
          if (d.reading) { setTimeout(valuePoll, 2000); return; }
          if (d.html) {
            var tmp = document.createElement("div");
            tmp.innerHTML = d.html;
            if (tmp.firstElementChild) wdg.replaceWith(tmp.firstElementChild);
          }
          var live = $("#live");
          if (live) live.textContent = "Your binder's value is worked out.";
        }).catch(function () { valueTries += 1; setTimeout(valuePoll, Math.min(15000, 2000 * (valueTries + 1))); });
    };
    setTimeout(valuePoll, 1500);
  }

  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest(".loadmore [data-load-more]") : null;
    if (!a || !list || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault();
    var wrap = a.closest(".loadmore");
    var href = a.getAttribute("href").replace(/^\/collection(\?|$)/, "/collection/api/rows$1");
    a.setAttribute("aria-busy", "true"); a.setAttribute("aria-disabled", "true");
    var mine = searchSeq;
    Fetch.answer(href).then(function (d) {
      if (mine !== searchSeq) { a.removeAttribute("aria-busy"); a.removeAttribute("aria-disabled"); return; }
      if (!d.ok) throw d;
      var tmp = document.createElement("ul");
      tmp.innerHTML = d.html;
      var first = null;
      while (tmp.firstChild) { if (!first && tmp.firstChild.nodeType === 1) first = tmp.firstChild; list.appendChild(tmp.firstChild); }
      var q = $("#col-q");
      if (q && q.value) narrow(q.value);
      redraw();
      var line = $("p", wrap);
      if (d.has_more) {
        a.setAttribute("href", d.next); a.removeAttribute("aria-busy"); a.removeAttribute("aria-disabled");
        if (line) line.textContent = d.shown.toLocaleString() + " of " + d.total.toLocaleString();
      } else {
        a.remove();
        if (!line) { line = document.createElement("p"); line.className = "muted"; wrap.appendChild(line); }
        line.textContent = d.done;
      }
      say(d.shown + " of " + d.total + " shown.");
      var focus = first ? $(".thumbbtn, .kebab", first) : null;
      if (focus) focus.focus({ preventScroll: true });
      if (window.MtgLoadMore) window.MtgLoadMore.loaded();
    }).catch(function (d) {
      a.removeAttribute("aria-busy"); a.removeAttribute("aria-disabled");
      if (mine !== searchSeq) return;
      var pr = window.MtgLoadMore ? window.MtgLoadMore.failed(d, { inline: true }) : Fetch.problem(d, "nothing more could be loaded");
      strip(pr.text, "error", pr.actions);
    });
  });

  var section = $(".collection");
  function selecting() { return !!section && section.classList.contains("selecting"); }
  function boxes() { return $$(".collection #cards .chk input[name=sel]"); }
  function ticked() { return boxes().filter(function (b) { return b.checked; }); }
  function shown() { return boxes().filter(function (b) { var li = b.closest("li"); return li && !li.hidden; }); }
  var unread = [];
  function idIn(value) { return /^\d*/.exec(value)[0]; }
  function picked() { return ticked().length + unread.length; }
  function tickAgain(ids) {
    boxes().forEach(function (b) { if (ids.indexOf(idIn(b.value)) !== -1) b.checked = true; });
    redraw();
  }
  function redraw() {
    if (unread.length) {
      var here = {};
      boxes().forEach(function (b) { here[idIn(b.value)] = b; });
      unread = unread.filter(function (line) {
        var b = here[idIn(line)];
        if (b) b.checked = true;
        return !b;
      });
      if (!$(".loadmore [data-load-more]")) unread = [];
    }
    var n = picked(), bar = $(".collection .ui-bar[aria-label='Selected cards']");
    boxes().forEach(function (b) { var li = b.closest("li"); if (li) li.classList.toggle("sel", b.checked); });
    if (bar) {
      bar.hidden = !selecting();
      var c = $(".count", bar), num = c ? $(".n", c) : null;
      var unseen = unread.length ? unread.length + " not shown yet" : "";
      if (num) {
        num.textContent = n;
        var words = $(".unseen", c) || c.appendChild(document.createElement("span"));
        words.className = "unseen";
        words.textContent = unseen;
      } else if (c) c.textContent = n + " selected " + unseen;
      var on = shown(), all = $(".col-all", bar);
      if (all) all.textContent = n > 0 && on.length > 0 && on.every(function (b) { return b.checked; }) ? "Select none" : "Select all";
    }
    var sel = $(".collection .col-select");
    if (sel) sel.setAttribute("aria-pressed", selecting() ? "true" : "false");
    $$("[data-bulk-count]").forEach(function (w) { w.textContent = n === 1 ? "The selected card" : "The " + n + " selected cards"; });
    $$("#col-bulk-cond p, #col-bulk-finish p, #col-bulk-tags p").forEach(function (w) {
      var t = w.childNodes[1];
      if (t && t.nodeType === 3) t.textContent = t.textContent.replace(/^ gets? /, n === 1 ? " gets " : " get ");
    });
  }
  function setAll(on) { shown().forEach(function (b) { b.checked = on; }); if (!on) { unread = []; boxes().forEach(function (b) { b.checked = false; }); } redraw(); }
  function mode(on) {
    if (!section) return;
    section.classList.toggle("selecting", on);
    if (grid) lineUpLater();
    if (!on) { unread = []; setAll(false); } else redraw();
    say(on ? "Select is on: tick the cards, then pick an action." : "Select is off.");
  }
  var selectBtn = $(".collection .col-select");
  if (selectBtn) selectBtn.hidden = false;
  if (section && selectBtn) section.classList.add("selectable");
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t && t.name === "sel" && t.closest && t.closest(".collection #cards")) redraw();
  });
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var sel = e.target.closest ? e.target.closest(".collection .col-select") : null;
    if (sel) { mode(!selecting()); return; }
    var bar = e.target.closest ? e.target.closest(".collection .ui-bar[aria-label='Selected cards']") : null;
    if (!bar) return;
    if (e.target.closest(".col-clear")) { mode(false); if (selectBtn) selectBtn.focus(); return; }
    if (e.target.closest(".col-all")) { var on = shown(); setAll(!(on.length && on.every(function (b) { return b.checked; }))); return; }
    var opener = e.target.closest("a[data-box-open]");
    if (opener && picked() === 0) {
      e.preventDefault();
      var dd = opener.closest("details.dd[open]");
      if (dd) dd.removeAttribute("open");
      var Menu = window.MtgMenu;
      if (Menu && Menu.toast) Menu.toast("Tick a card first.", { error: true }); else say("Tick a card first.");
    }
  }, true);
  var bulkForm = $("#col-bulk");
  if (bulkForm) bulkForm.addEventListener("submit", function (e) {
    if (picked() === 0) {
      e.preventDefault();
      var Menu = window.MtgMenu;
      if (Menu && Menu.toast) Menu.toast("Tick a card first.", { error: true }); else say("Tick a card first.");
      return;
    }
    ticked().forEach(function (b) {
      var item = b.closest("li, .tr"), out = item && $("form.qty output", item), n = out ? parseInt(out.textContent, 10) : NaN;
      if (n >= 0) b.value = b.value.replace(/^(\d+)(?::\d+)?/, "$1:" + n);
    });
    $$("input[type=hidden][name=sel]", bulkForm).forEach(function (i) { i.remove(); });
    unread.forEach(function (line) {
      var i = document.createElement("input");
      i.type = "hidden"; i.name = "sel"; i.value = line;
      bulkForm.appendChild(i);
    });
    var bar = $(".collection .ui-bar[aria-label='Selected cards']");
    if (bar) { bar.setAttribute("aria-busy", "true"); $$("a, button", bar).forEach(function (b) { b.setAttribute("aria-disabled", "true"); }); }
  });
  var lined = new WeakSet();
  function linesUp(fresh) {
    var tiles = $$("ul.collgrid > li.cc:not([hidden])"), from = 0;
    if (fresh === true) {
      while (from < tiles.length && lined.has(tiles[from])) from += 1;
      if (from === tiles.length) return;
      var last = from && tiles[from - 1].getBoundingClientRect().top;
      while (from && Math.abs(tiles[from - 1].getBoundingClientRect().top - last) < 2) from -= 1;
      tiles = tiles.slice(from);
    }
    tiles.forEach(function (t) { lined.add(t); });
    var names = tiles.map(function (t) { return $(".meta > .nm", t); });
    names.forEach(function (nm) { nm.classList.remove("roomy"); nm.style.removeProperty("--nm-gap"); });
    var room = names.map(function (nm) {
      var name = $(".name", nm), dots = $(".kebab", nm), box = nm.parentNode.getBoundingClientRect();
      if (!name || !dots) return false;
      var spot = dots.getBoundingClientRect();
      if ((spot.top + spot.bottom) / 2 < name.getBoundingClientRect().bottom) return false;
      var words = document.createRange();
      words.selectNodeContents(name);
      var at = words.getBoundingClientRect(), one = parseFloat(getComputedStyle(name).fontSize) * 1.9;
      return at.height < one && at.width + spot.width + 2 <= box.width;
    });
    names.forEach(function (nm, i) { if (room[i]) nm.classList.add("roomy"); });
    if (!evenOut(tiles, names)) evenOut(tiles, names);
  }
  function evenOut(tiles, names) {
    var rows = {}, even = true;
    tiles.forEach(function (t, i) {
      var line = $(".meta > .ty", t), top = Math.round(t.getBoundingClientRect().top);
      if (line) (rows[top] = rows[top] || []).push([names[i], line.getBoundingClientRect().top]);
    });
    Object.keys(rows).forEach(function (top) {
      var most = Math.max.apply(null, rows[top].map(function (n) { return n[1]; }));
      rows[top].forEach(function (n) {
        if (n[1] >= most - 1) return;
        even = false;
        n[0].style.setProperty("--nm-gap", (parseFloat(n[0].style.getPropertyValue("--nm-gap")) || 0) + most - n[1] + "px");
      });
    });
    return even;
  }
  var binderList = $("ul.colllist"), siding = 0;
  function standBeside() {
    siding = 0;
    var rows = $$(":scope > .tr.row", binderList).map(function (r) { return { row: r, name: $(".cardc .name", r), room: $(".cardc", r) }; })
      .filter(function (r) { return r.name && r.room; });
    rows.forEach(function (r) { r.row.classList.remove("roomy", "far"); r.name.style.width = "min-content"; });
    rows.forEach(function (r) { r.over = r.name.getBoundingClientRect().width > r.room.clientWidth + 1; });
    rows.forEach(function (r) { r.name.style.width = "max-content"; });
    rows.forEach(function (r) {
      var dots = $(".act .kebab", r.row), css = getComputedStyle(r.row), name = r.name.getBoundingClientRect();
      r.beside = !!dots && name.right + dots.getBoundingClientRect().width + 8 <= r.row.getBoundingClientRect().right - parseFloat(css.paddingRight);
    });
    rows.forEach(function (r) {
      r.name.style.removeProperty("width");
      r.row.classList.toggle("far", r.over && r.row.classList.contains("wide-word"));
      r.row.classList.toggle("roomy", r.beside);
    });
  }
  function besideLater() { if (!siding) siding = requestAnimationFrame(standBeside); }
  if (binderList) {
    besideLater();
    document.addEventListener("mtg:wide-word", besideLater);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(besideLater);
    if (window.ResizeObserver) new ResizeObserver(besideLater).observe(binderList);
  }
  var grid = $("ul.collgrid"), gridWas = "", lining = 0, whole = false;
  function lineUp() {
    if (!lining) lining = requestAnimationFrame(function () { var all = whole; lining = 0; whole = false; linesUp(!all); });
  }
  function lineUpLater() { whole = true; lineUp(); }
  if (grid) {
    linesUp();
    document.addEventListener("mtg:wide-word", lineUpLater);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(lineUpLater);
    if (window.ResizeObserver) new ResizeObserver(function () {
      var now = grid.clientWidth + " " + getComputedStyle(grid).fontSize + " " + getComputedStyle(document.documentElement).fontSize;
      if (now !== gridWas) { gridWas = now; lineUpLater(); }
    }).observe(grid);
    new MutationObserver(function (all) {
      var moved = all.filter(function (m) { return m.target === grid || m.target.parentNode === grid && m.type === "attributes"; });
      if (!moved.length) return;
      moved.forEach(function (m) { m.removedNodes.forEach(function (n) { lined.delete(n); }); });
      if (moved.every(function (m) { return m.type === "childList" && !m.removedNodes.length && !m.nextSibling; })) lineUp(); else lineUpLater();
    }).observe(grid, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
    new MutationObserver(lineUpLater).observe(document.documentElement, { attributes: true, attributeFilter: ["data-card-size"] });
  }
  var stopped = $("#col-notes [data-left]");
  if (stopped && section) { unread = JSON.parse(stopped.getAttribute("data-left")); mode(true); } else redraw();
})();
