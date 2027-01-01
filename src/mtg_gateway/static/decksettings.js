"use strict";
(function () {
  var box = document.getElementById("tplbox");
  if (!box || !window.MtgBox) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var tree = $(".tree", box), go = $(".acts button[type=submit]", box);
  var iconTpl = $("template.tpl-icon", box);
  var section = document.getElementById("categories");
  var noneLeft = box.getAttribute("data-none-left") || "Every template's name is already a category in this deck.";

  function haveNames() {
    var out = [];
    try { out = JSON.parse(section && section.getAttribute("data-names") || "[]"); } catch (e) { out = []; }
    $$("#categories input[name^='name_']").forEach(function (i) { if (i.value.trim()) out.push(i.value.trim()); });
    return out.map(function (n) { return n.toLowerCase(); });
  }
  function count() {
    var n = $$("input[name=template]:checked", box).length;
    if (!go) return;
    window.MtgBox.setText(go, n === 0 ? "Add categories" : "Add " + n + (n === 1 ? " category" : " categories"));
    go.disabled = !$$("input[name=template]", box).length || n === 0;
  }
  function p(cls, text) { var e = document.createElement("p"); e.className = cls; e.textContent = text; return e; }
  function draw(templates) {
    var have = haveNames();
    tree.textContent = "";
    var free = templates.filter(function (t) { return have.indexOf(t.name.toLowerCase()) < 0; });
    $$("[data-tpl-says]", box).forEach(function (says) { says.hidden = !free.length; });
    if (go) go.removeAttribute("aria-describedby");
    if (!free.length) {
      var why = p("", templates.length ? noneLeft : "");
      if (!templates.length) why.innerHTML = box.getAttribute("data-none") || "";
      why.id = "tplbox-why";
      tree.appendChild(why);
      if (go) go.setAttribute("aria-describedby", why.id);
      count();
      return;
    }
    free.forEach(function (t) {
      var lab = document.createElement("label");
      var c = document.createElement("input");
      c.type = "checkbox"; c.name = "template"; c.value = t.name;
      lab.appendChild(c);
      if (iconTpl) lab.appendChild(iconTpl.content.cloneNode(true));
      lab.appendChild(document.createTextNode(" " + t.name));
      tree.appendChild(lab);
    });
    count();
  }
  function load() {
    if (box.__loaded || !tree) return;
    box.__loaded = true;
    tree.textContent = "";
    var wait = p("muted small loading", "Reading your templates from Archidekt…");
    wait.setAttribute("role", "status");
    tree.appendChild(wait);
    if (go) go.disabled = true;
    fetch("/decks/api/templates", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.ok) { box.__loaded = false; tree.textContent = ""; tree.appendChild(p("muted small", d.message || "Your templates could not be read.")); return; }
        draw(d.templates || []);
      }, function () { box.__loaded = false; tree.textContent = ""; tree.appendChild(p("muted small", "No connection; your templates could not be read.")); });
  }
  box.addEventListener("change", function (e) { if (e.target && e.target.name === "template") count(); });
  document.addEventListener("click", function (e) {
    var opener = e.target && e.target.closest ? e.target.closest("[data-box-open='tplbox']") : null;
    if (!opener || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    var n = $(".boxnote", box);
    if (n) { n.hidden = true; n.textContent = ""; }
    if ($$("input[name=template]", box).length) count(); else load();
  }, true);
  if (box.hasAttribute("data-open") || $$("input[name=template]", box).length) { box.__loaded = true; count(); }
  var form = document.getElementById("tplbox-f");
  if (form) form.addEventListener("submit", function (e) {
    if ($$("input[name=template]:checked", box).length) return;
    e.preventDefault();
    var b = window.MtgBox.current();
    if (b && b.panel === box) b.note("Tick at least one template.", true);
  });
})();

(function () {
  "use strict";
  var main = document.getElementById("ds-main");
  var fmtSel = main && main.querySelector("#deck_format"), bracketSel = main && main.querySelector("#edh_bracket");
  function syncBracket() {
    if (!fmtSel || !bracketSel) return;
    var off = fmtSel.value !== "commander";
    if (bracketSel.disabled === off) return;
    bracketSel.disabled = off;
    if (window.MtgSelect && window.MtgSelect.refresh) window.MtgSelect.refresh(bracketSel);
  }
  if (main) {
    main.addEventListener("change", syncBracket, true);
    main.addEventListener("input", syncBracket, true);
    syncBracket();
  }
  if (!main || !window.fetch || !window.FormData || !window.URLSearchParams) return;
  var Menu = window.MtgMenu, Box = window.MtgBox;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  function say(text, opts) { if (Menu && Menu.toast) Menu.toast(text, opts); }
  function button(text, onClick) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "btn";
    b.textContent = text;
    b.addEventListener("click", onClick);
    return b;
  }
  $$(".ds-save").forEach(function (n) { n.hidden = true; });
  var foot = $(".foot[data-instant]", main);
  if (foot) foot.textContent = foot.getAttribute("data-instant");
  var inFlight = 0, queue = Promise.resolve();
  window.addEventListener("beforeunload", function (ev) {
    if (inFlight) { ev.preventDefault(); ev.returnValue = ""; }
  });
  (window.mtgHolds = window.mtgHolds || []).push(function () { return inFlight > 0; });
  function send(form, fields) {
    inFlight++;
    return window.MtgFetch.answer(form.getAttribute("action").split("#")[0], {
      method: "POST", body: new URLSearchParams(fields).toString(), form: true
    }).then(function (d) { inFlight--; return d; });
  }
  function post(form, extra) {
    var fd = new FormData(form);
    fd.set("json", "1");
    Object.keys(extra || {}).forEach(function (k) { fd.set(k, extra[k]); });
    return send(form, fd);
  }
  function nothingToSave(d) { return /^Nothing to save|nothing would change\.$/.test(d.message || ""); }

  function fieldValue(c) { return c.type === "checkbox" ? c.checked : c.value; }
  function setField(c, v) {
    if (c.type === "checkbox") c.checked = v === true || v === "1";
    else c.value = v;
    if (window.MtgSelect && c.tagName === "SELECT" && window.MtgSelect.refresh) window.MtgSelect.refresh(c);
    if (c === fmtSel) syncBracket();
  }
  function values(root) {
    var out = {};
    $$("input[name], select[name], textarea[name]", root).forEach(function (c) { if (mainField(c)) out[c.name] = fieldValue(c); });
    return out;
  }
  function mainField(c) { return c && c.name && !/^(csrf|was_|json)/.test(c.name) && c.type !== "hidden"; }
  var mainSaved = values(main);
  function typedField(c) { return c.tagName !== "SELECT" && c.type !== "checkbox"; }
  function drawWas(d, sent, kept) {
    Object.keys(d.was).forEach(function (k) {
      var h = $("input[name='was_" + k + "']", main);
      if (h) h.value = d.was[k];
      var c = $("[name='" + k + "']:not([type=hidden])", main);
      if (!c) return;
      var now = k === "description" ? d.description : d.was[k];
      if (typeof now !== "string") return;
      if (c.tagName === "SELECT" && !$$("option", c).some(function (o) { return o.value === now; })) return;
      if (c.type === "checkbox") now = now === "1";
      if (fieldValue(c) === sent[k] && !(kept && kept[k]) && fieldValue(c) !== now) setField(c, now);
      mainSaved[k] = now;
    });
    syncBracket();
  }
  function drawTitle(name) {
    var line = $(".ds > .ui-sub");
    if (line) {
      var t = line.textContent, end = t.lastIndexOf("”");
      line.textContent = "“" + name + (end >= 0 ? t.slice(end) : "”");
    }
  }
  var held = {};
  function draftLeft(mark) {
    if (!window.MtgDraft) return;
    window.MtgDraft.accepted(main.getAttribute("data-draft"), mark);
    var typing = $$("input[name], select[name], textarea[name]", main).some(function (f) {
      return mainField(f) && fieldValue(f) !== mainSaved[f.name];
    });
    if (typing) main.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function undoMain(pid) {
    return button("Undo", function () {
      queue = queue.then(function () {
        var sent = values(main), mark = main.__draft ? main.__draft.mark() : "";
        return send(main, { csrf: $("input[name=csrf]", main).value, json: "1", undo: pid }).then(function (d) {
          if (d.was) { drawWas(d, sent); draftLeft(mark); }
          if (typeof d.title === "string") drawTitle(d.title);
          if (d.ok) { say(d.message, { ok: true, actions: d.undo ? [undoMain(d.undo)] : [] }); return; }
          say(d.message || "The change could not be undone.", {
            error: true, actions: d.was && !d.lost ? [] : [undoMain(pid)]
          });
        });
      });
    });
  }
  function saveMain(c, again) {
    var typed = typedField(c);
    queue = queue.then(function () {
      var sent = values(main), others = {}, kept = {};
      delete held[c.name];
      Object.keys(held).forEach(function (k) { sent[k] = others[k] = mainSaved[k]; });
      Object.keys(sent).forEach(function (k) {
        var f = $("[name='" + k + "']:not([type=hidden])", main);
        kept[k] = !!f && typedField(f) && sent[k] !== mainSaved[k];
      });
      var mark = main.__draft ? main.__draft.mark() : "";
      return post(main, others).then(function (d) {
        if (d.ok || nothingToSave(d)) {
          if (typed) c.removeAttribute("aria-invalid");
          mainSaved[c.name] = sent[c.name];
          if (d.was) drawWas(d, sent);
          if (typeof d.title === "string") drawTitle(d.title);
          draftLeft(mark);
          if (d.ok) say(d.message, { ok: true, actions: d.undo ? [undoMain(d.undo)] : [] });
          else if (again) say("That change is already saved on Archidekt.", { ok: true });
          return;
        }
        if (d.was) drawWas(d, sent, kept);
        if (typed) {
          held[c.name] = true;
          if (!d.lost) c.setAttribute("aria-invalid", "true");
          say((d.message || "The change could not be saved.") + (/Yours is still here/.test(d.message || "") ? ""
            : " What you typed is still in its field" + (d.lost ? "." : ", not saved.")),
            { error: true, actions: [button("Try again", function () { saveMain(c, true); })] });
          return;
        }
        if (fieldValue(c) === sent[c.name]) setField(c, mainSaved[c.name]);
        say(d.message || "The change could not be saved.", { error: true });
      });
    });
  }
  main.addEventListener("change", function (e) {
    var c = e.target;
    if (!mainField(c)) return;
    saveMain(c);
  });
  main.addEventListener("submit", function (e) { e.preventDefault(); });

  function catRow(c) { return c.closest ? c.closest("li[data-cat]") : null; }
  var CAT_KEYS = ["name", "premier", "not_in_deck", "not_in_price"];
  function catField(li, k, was) {
    return $("input[name='" + (was ? "was_" : "") + k + "_" + li.getAttribute("data-cat") + "']", li);
  }
  function catNow(li, was) {
    var out = {};
    CAT_KEYS.forEach(function (k) {
      var i = catField(li, k, was);
      if (i) out[k] = i.type === "checkbox" ? i.checked : k === "name" ? i.value.replace(/\s+/g, " ").trim() : i.value === "1";
    });
    return out;
  }
  function catFields(li, was, now) {
    var cid = li.getAttribute("data-cat"), out = { csrf: $("#catform input[name=csrf]").value, json: "1", action: "save" };
    CAT_KEYS.forEach(function (k) {
      out["was_" + k + "_" + cid] = k === "name" ? was[k] : was[k] ? "1" : "0";
      if (k === "name") out["name_" + cid] = now[k];
      else if (now[k]) out[k + "_" + cid] = "1";
    });
    return out;
  }
  function catNamed(name) {
    return $$("#catform li[data-cat]").filter(function (li) { return catNow(li, true).name === name; })[0] || null;
  }
  function drawCat(li, state, sent) {
    CAT_KEYS.forEach(function (k) {
      var i = catField(li, k);
      if (i && state[k] !== undefined && catNow(li)[k] === sent[k]) setField(i, state[k]);
    });
  }
  function swapCats(html, cid, sent) {
    var box = document.createElement("div");
    box.innerHTML = html;
    var cats = document.getElementById("categories"), fresh = $("#categories", box) || box;
    if (!cats) return;
    var drop = $("#catdel", cats), nextDrop = $("#catdel", fresh);
    if (drop && nextDrop) drop.replaceWith(nextDrop);
    var typing = false;
    $$("#catform li[data-cat]", cats).forEach(function (li) {
      var now = catNow(li), was = catNow(li, true), mine = li.getAttribute("data-cat") === cid;
      CAT_KEYS.forEach(function (k) { if (now[k] !== was[k] && !(mine && now[k] === sent[k])) typing = true; });
    });
    if (typing) {
      $$("#catform li[data-cat]", cats).forEach(function (li) {
        var next = $("li[data-cat='" + li.getAttribute("data-cat") + "']", fresh);
        if (!next) return;
        ["data-name", "data-cards"].forEach(function (k) {
          [[li, next], [$("button[form=catdel]", li), $("button[form=catdel]", next)]].forEach(function (two) {
            if (two[0] && two[1] && two[1].hasAttribute(k)) two[0].setAttribute(k, two[1].getAttribute(k));
          });
        });
        var now = catNow(li), was = catNow(li, true), stored = catNow(next, true), mine = li.getAttribute("data-cat") === cid;
        CAT_KEYS.forEach(function (k) {
          var hidden = catField(li, k, true), seen = catField(li, k);
          if (!hidden || !seen) return;
          hidden.value = catField(next, k, true).value;
          if (now[k] === was[k] || (mine && now[k] === sent[k])) setField(seen, stored[k]);
        });
      });
      return;
    }
    ["ul.ds-cats", ".acts.ds-unused"].forEach(function (sel) {
      var now = $(sel, cats), next = $(sel, fresh);
      if (now && next) now.replaceWith(next);
      else if (now && !next) now.remove();
      else if (next && !now && sel === ".acts.ds-unused") { var acts = $("#catform .acts", cats); if (acts) acts.after(next); }
    });
    var unused = $("#catunused", cats), nextUnused = $("#catunused", fresh);
    if (unused && nextUnused) unused.replaceWith(nextUnused);
    if (fresh.hasAttribute("data-names")) cats.setAttribute("data-names", fresh.getAttribute("data-names"));
    $$(".ds-save", cats).forEach(function (n) { n.hidden = true; });
  }
  function undoCat(was, made, keys) {
    return button("Undo", function () {
      queue = queue.then(function () {
        var li = catNamed(made.name);
        if (!li) { say("“" + made.name + "” is not in this list any more, so nothing was undone.", { error: true }); return null; }
        var now = {};
        CAT_KEYS.forEach(function (k) { now[k] = keys.indexOf(k) < 0 ? made[k] : was[k]; });
        return sendCat(li.getAttribute("data-cat"), made, now, { undo: "1" });
      });
    });
  }
  function sendCat(cid, was, now, extra) {
    var form = document.getElementById("catform"), li = form && $("li[data-cat='" + cid + "']", form);
    if (!li) return null;
    var fields = catFields(li, was, now), keys = CAT_KEYS.filter(function (k) { return was[k] !== now[k]; });
    Object.keys(extra || {}).forEach(function (k) { fields[k] = extra[k]; });
    var before = catNow(li, true);
    return send(form, fields).then(function (d) {
      if (d.needs_confirm && Box && Box.confirm) {
        var yes = false;
        Box.confirm({
          title: d.title || "", text: d.text || "", ok: "Save categories", icon: "check",
          onOk: function () {
            yes = true;
            var more = { confirmed: "1" };
            Object.keys(extra || {}).forEach(function (k) { more[k] = extra[k]; });
            queue = queue.then(function () { return sendCat(cid, was, now, more); });
          },
          onClose: function () { if (!yes) drawCat(li, before, now); }
        });
        return;
      }
      if (d.html) swapCats(d.html, cid, now);
      if (d.ok) {
        var made = d.made ? keys.filter(function (k) { return d.made.indexOf(k) >= 0; }) : keys;
        say(d.message, { ok: true, actions: [undoCat(was, now, made)] });
        return;
      }
      if (nothingToSave(d)) return;
      if (!d.html) drawCat(li, before, now);
      say(d.message || "The change could not be saved.", {
        error: true, actions: d.lost && extra && extra.undo ? [undoCat(now, was, keys)] : []
      });
    });
  }
  function saveCat(cid) {
    queue = queue.then(function () {
      var li = $("#catform li[data-cat='" + cid + "']");
      if (!li) return null;
      var was = catNow(li, true), now = catNow(li);
      if (!now.name) now.name = was.name;
      return sendCat(cid, was, now);
    });
  }
  document.addEventListener("change", function (e) {
    var c = e.target, form = c && c.form;
    if (!form || form.id !== "catform" || !c.name || /^was_/.test(c.name)) return;
    var li = catRow(c);
    if (li) saveCat(li.getAttribute("data-cat"));
  });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (form && form.id === "catform") { e.preventDefault(); e.stopPropagation(); }
  }, true);
})();
