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
    var says = $("[data-tpl-says]", box);
    if (says) says.hidden = !free.length;
    if (go) go.removeAttribute("aria-describedby");
    if (!free.length) {
      var why = p("muted small", templates.length ? noneLeft : "");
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
  function post(form, extra) {
    var fd = new FormData(form);
    fd.set("json", "1");
    Object.keys(extra || {}).forEach(function (k) { fd.set(k, extra[k]); });
    inFlight++;
    return window.MtgFetch.answer(form.getAttribute("action").split("#")[0], {
      method: "POST", body: new URLSearchParams(fd).toString(), form: true
    }).then(function (d) { inFlight--; return d; });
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
  function drawWas(was, sent) {
    Object.keys(was).forEach(function (k) {
      var h = $("input[name='was_" + k + "']", main);
      if (h) h.value = was[k];
      var c = $("[name='" + k + "']:not([type=hidden])", main);
      if (!c || k === "description") return;
      if (c.tagName === "SELECT" && !$("option[value='" + was[k] + "']", c)) return;
      if (fieldValue(c) !== sent[k]) { mainSaved[k] = c.type === "checkbox" ? was[k] === true || was[k] === "1" : was[k]; return; }
      setField(c, was[k]);
      mainSaved[k] = fieldValue(c);
    });
  }
  function drawTitle(name) {
    var line = $(".ds > .ui-sub");
    if (line) {
      var t = line.textContent, end = t.lastIndexOf("”");
      line.textContent = "“" + name + (end >= 0 ? t.slice(end) : "”");
    }
  }
  var held = {};
  function saveMain(c, prev) {
    var now = fieldValue(c), typed = c.tagName !== "SELECT" && c.type !== "checkbox";
    queue = queue.then(function () {
      var sent = values(main), others = {};
      delete held[c.name];
      Object.keys(held).forEach(function (k) { sent[k] = others[k] = mainSaved[k]; });
      return post(main, others).then(function (d) {
        if (d.ok || nothingToSave(d)) {
          if (typed) c.removeAttribute("aria-invalid");
          if (d.was) drawWas(d.was, sent);
          if (d.ok && typeof d.title === "string") drawTitle(d.title);
          mainSaved[c.name] = sent[c.name];
          if (window.MtgDraft) {
            window.MtgDraft.clear(main.getAttribute("data-draft"));
            var typing = $$("input[name], select[name], textarea[name]", main).some(function (f) {
              return mainField(f) && fieldValue(f) !== mainSaved[f.name];
            });
            if (typing) main.dispatchEvent(new Event("input", { bubbles: true }));
          }
          if (!d.ok) return;
          say(d.message, { ok: true, actions: [button("Undo", function () { setField(c, prev); saveMain(c, now); })] });
          return;
        }
        if (typed) {
          held[c.name] = true;
          if (!d.lost) c.setAttribute("aria-invalid", "true");
          say((d.message || "The change could not be saved.") + " What you typed is still in its field" + (d.lost ? "." : ", not saved."),
            { error: true, actions: [button("Try again", function () { saveMain(c, prev); })] });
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
    saveMain(c, mainSaved[c.name]);
  });
  main.addEventListener("submit", function (e) { e.preventDefault(); });

  function catRow(c) { return c.closest ? c.closest("li[data-cat]") : null; }
  function catState(li) {
    var out = {};
    $$("input[name]", li).forEach(function (i) {
      if (/^was_/.test(i.name)) return;
      out[i.name] = i.type === "checkbox" ? i.checked : i.value;
    });
    return out;
  }
  function catWas(li) {
    var cid = li.getAttribute("data-cat"), out = {};
    $$("input[name^='was_']", li).forEach(function (h) {
      var key = h.name.slice(4);
      if (key.slice(-cid.length - 1) !== "_" + cid) return;
      out[key] = key.indexOf("name_") === 0 ? h.value : h.value === "1";
    });
    return out;
  }
  function drawCat(li, state, sent) {
    Object.keys(state).forEach(function (k) {
      var i = $("input[name='" + k + "']", li);
      if (i && (!sent || fieldValue(i) === sent[k])) setField(i, state[k]);
    });
  }
  function swapCats(html, sent) {
    var box = document.createElement("div");
    box.innerHTML = html;
    var cats = document.getElementById("categories"), fresh = $("#categories", box) || box;
    if (!cats) return;
    var now = values(cats);
    if (Object.keys(sent).some(function (k) { return now[k] !== sent[k]; })) {
      $$("input[name^='was_']", cats).forEach(function (h) {
        var next = $("input[name='" + h.name + "']", fresh);
        if (next) h.value = next.value;
      });
      return;
    }
    ["ul.ds-cats", ".acts.ds-unused"].forEach(function (sel) {
      var now = $(sel, cats), next = $(sel, fresh);
      if (now && next) now.replaceWith(next);
      else if (now && !next) now.remove();
      else if (next && !now && sel === ".acts.ds-unused") { var acts = $("#catform .acts", cats); if (acts) acts.after(next); }
    });
    if (fresh.hasAttribute("data-names")) cats.setAttribute("data-names", fresh.getAttribute("data-names"));
    $$(".ds-save", cats).forEach(function (n) { n.hidden = true; });
  }
  function saveCats(cid, prev, extra) {
    queue = queue.then(function () {
      var form = document.getElementById("catform");
      var li = form && $("li[data-cat='" + cid + "']", form);
      if (!li) return null;
      var now = catState(li), sent = values(form);
      return post(form, extra).then(function (d) {
        if (d.needs_confirm && Box && Box.confirm) {
          var yes = false;
          Box.confirm({
            title: d.title || "", text: d.text || "", ok: "Save categories", icon: "check",
            onOk: function () { yes = true; saveCats(cid, prev, { confirmed: "1" }); },
            onClose: function () { if (!yes) drawCat(li, prev, now); }
          });
          return;
        }
        if (d.ok || nothingToSave(d)) {
          if (d.html) swapCats(d.html, sent);
          if (!d.ok) return;
          say(d.message, { ok: true, actions: [button("Undo", function () {
            var again = document.getElementById("catform"), row = again && $("li[data-cat='" + cid + "']", again);
            if (!row) return;
            var before = catWas(row);
            drawCat(row, prev);
            saveCats(cid, before);
          })] });
          return;
        }
        drawCat(li, prev, now);
        say(d.message || "The change could not be saved.", { error: true });
      });
    });
  }
  document.addEventListener("change", function (e) {
    var c = e.target, form = c && c.form;
    if (!form || form.id !== "catform" || !c.name || /^was_/.test(c.name)) return;
    var li = catRow(c);
    if (!li) return;
    saveCats(li.getAttribute("data-cat"), catWas(li));
  });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (form && form.id === "catform") { e.preventDefault(); e.stopPropagation(); }
  }, true);
})();
