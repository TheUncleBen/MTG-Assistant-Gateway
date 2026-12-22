/* The deck page's release-2 boxes (deck_extras.py): Request deck help, Report deck and Report card,
   the Registration PDF, Add a package, Lock personal categories and the contest entry. The deck
   menu and the card menu (static/deck.js) open them through window.MtgDeckExtras.open(id, opts);
   this file fills a box from the card it was opened for, counts words and characters, reads the
   lists a box needs when it opens (your packages, your templates), checks the form before it
   goes, and sends the two forms that answer in place (the PDF, the lock) without leaving the page.
   Everything works without this file: the boxes are plain forms at the old addresses.
   Needs static/box.js (window.MtgBox) and static/cardmenu.js (window.MtgMenu). */
(function () {
  "use strict";
  var Menu = window.MtgMenu, Box = window.MtgBox;
  var banner = document.querySelector(".banner[data-deck-id]");
  if (!Menu || !Box || !banner) return;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var el = Menu.el, toast = Menu.toast;
  var NO_CONNECTION = "No connection; nothing was changed.";

  function words(text) { var m = (text || "").match(/\S+/g); return m ? m.length : 0; }
  function countWords(ta) {
    var id = ta.getAttribute("data-words"), c = id ? document.getElementById(id) : null;
    if (!c) return;
    var n = words(ta.value);
    c.textContent = n + " words (10 to 200)";
    c.className = "small " + (n && (n < 10 || n > 200) ? "dx-bad" : "muted");
  }
  function countChars(ta) {
    var id = ta.getAttribute("data-count"), c = id ? document.getElementById(id) : null;
    if (c) c.textContent = ta.value.length + "\u00a0/\u00a0" + (ta.getAttribute("maxlength") || "");
  }
  document.addEventListener("input", function (e) {
    var t = e.target;
    if (!t || !t.closest || !t.closest(".dx-box")) return;
    if (t.hasAttribute("data-words")) countWords(t);
    if (t.hasAttribute("data-count")) countChars(t);
  });
  function note(box, text) {
    var b = Box.current();
    if (b && b.panel === box) b.note(text, true);
  }
  function clearNote(box) {
    var n = $(".boxnote", box);
    if (n) { n.hidden = true; n.textContent = ""; }
  }
  function fill(text, name) { return (text || "").replace("{name}", name); }
  function retitle(box, name) {
    var t = box.getAttribute("data-t"), h = $(".bh h2", box);
    if (t && h) h.textContent = fill(t, name);
  }
  function setValue(box, name, value) {
    var i = $("[name='" + name + "']", box);
    if (i) i.value = value == null ? "" : String(value);
  }
  function busy(box, on) {
    $$(".acts button[type=submit]", box).forEach(function (b) {
      b.disabled = !!on || b.hasAttribute("data-gate-off");
      if (on) b.setAttribute("aria-busy", "true"); else b.removeAttribute("aria-busy");
    });
  }
  function postForm(form) {
    var body = new URLSearchParams(new FormData(form));
    // never rejects: signed out and no connection come back as {ok: false} in the site's words
    return window.MtgFetch.answer(form.getAttribute("action"), { method: "POST", body: body.toString(), form: true });
  }

  // -- the Add a package box: the packages list with its chips and filters ---------------------------
  // The list is read when the box first opens (Mine) and again as the chips, the name box (after
  // a pause in typing, or Enter), the format or the budget change; Load more is a button that
  // adds the next page. A package named in the address (Add to a deck… on My decks) is picked
  // once it is listed. The filters are not part of the form: only the package goes.
  var WHOSE = {
    mine: { lbl: "Your packages", loading: "Reading your packages from Archidekt…",
      none: "You have no packages yet. Paste a package link or id, or make one on My decks.",
      empty: ["You have no packages yet", "Paste a package link or id, or make one on ", "My decks", "/decks?show=packages"],
      nomatch: "None of your packages match.",
      bad: "Your packages could not be read. Paste a package link or id instead.",
      net: "No connection; your packages could not be read. Paste a package link or id instead." },
    followed: { lbl: "Packages you follow", loading: "Reading the packages you follow from Archidekt…",
      none: "No followed packages yet.", nomatch: "No followed packages match.",
      bad: "The packages you follow could not be read. Paste a package link or id instead.",
      net: "No connection; the packages you follow could not be read. Paste a package link or id instead." },
    all: { lbl: "All packages", loading: "Reading packages from Archidekt…",
      none: "No packages match.", nomatch: "No packages match.",
      bad: "The packages could not be read. Paste a package link or id instead.",
      net: "No connection; the packages could not be read. Paste a package link or id instead." }
  };
  var MORE_FAILED = "The next packages could not be read. Press Load more to try again.";
  function packageList(box) {
    var wrap = $(".dx-mine", box), tree = wrap && $(".tree", wrap);
    if (!tree) return;
    if (wrap.__pk) { if (wrap.__pk.failed()) wrap.__pk.reload(); else wrap.__pk.pick(); return; }
    var st = { whose: "mine", q: "", format: "", budget: "", page: 1, more: false, seq: 0, timer: null, failed: false };
    var chips = $$(".ui-chip[data-whose]", wrap), q = $("#dx-pkq", wrap), fmt = $("#dx-pkfmt", wrap), bud = $("#dx-pkbud", wrap);
    var lbl = $(".lbl", wrap), moreWrap = $(".dx-more", wrap), moreBtn = moreWrap && $("button", moreWrap);
    function words() { return WHOSE[st.whose]; }
    function filtered() { return !!(st.q || st.format || st.budget); }
    function empty(w) {
      var box = el("div", "ui-empty panel");
      box.appendChild(el("p", "t", w[0]));
      var d = el("p", "d", w[1]);
      var a = el("a", "", w[2]); a.href = w[3];
      d.appendChild(a); d.appendChild(document.createTextNode("."));
      box.appendChild(d);
      return box;
    }
    function status(text, loading) {
      var p = el("p", "muted small" + (loading ? " loading" : ""), text);
      if (loading) p.setAttribute("role", "status");
      return p;
    }
    function row(pk) {
      var lab = el("label");
      var r = el("input");
      r.type = "radio"; r.name = "mine"; r.value = pk.id;
      r.setAttribute("aria-label", pk.name);
      r.addEventListener("change", function () { setValue(box, "package", pk.id); });
      lab.appendChild(r);
      lab.appendChild(Menu.icon("package"));
      var t = el("span");
      t.appendChild(el("b", null, pk.name));
      t.appendChild(el("span", "s", pk.line));
      lab.appendChild(t);
      return lab;
    }
    // the package the link-or-id field names, when it is listed, shows as picked
    function pick() {
      var want = ($("[name=package]", box) || { value: "" }).value.trim();
      if (!/^\d+$/.test(want)) return;
      $$("input[type=radio]", tree).forEach(function (r) { if (r.value === want) r.checked = true; });
    }
    function url() {
      var p = new URLSearchParams();
      p.set("whose", st.whose);
      if (st.q) p.set("q", st.q);
      if (st.format) p.set("format", st.format);
      if (st.budget) p.set("budget", st.budget);
      p.set("page", String(st.page));
      return wrap.getAttribute("data-src") + "?" + p.toString();
    }
    function showMore() {
      moreWrap.hidden = !st.more;
      moreBtn.disabled = false;
      moreBtn.removeAttribute("aria-busy");
    }
    function load(next) {
      var mine = ++st.seq;
      clearTimeout(st.timer);
      if (next) { st.page += 1; moreBtn.disabled = true; moreBtn.setAttribute("aria-busy", "true"); }
      else { st.page = 1; st.more = false; moreWrap.hidden = true; tree.textContent = ""; tree.appendChild(status(words().loading, true)); }
      lbl.textContent = words().lbl;
      Menu.getJSON(url()).then(function (d) {
        if (mine !== st.seq) return;
        if (!d.ok) {
          if (next) { st.page -= 1; showMore(); note(box, d.message || MORE_FAILED); return; }
          st.failed = true;
          tree.textContent = "";
          tree.appendChild(status(d.message || words().bad));
          return;
        }
        st.failed = false;
        if (!next) tree.textContent = "";
        if (!d.packages.length && !next) {
          // none of your own: the empty state (ui.empty's look: a bold line, a muted line with the
          // way to make one; loop pass 4, A37)
          if (!filtered() && words().empty) tree.appendChild(empty(words().empty));
          else tree.appendChild(status(filtered() ? words().nomatch : words().none));
        }
        d.packages.forEach(function (pk) { tree.appendChild(row(pk)); });
        st.more = !!d.more;
        showMore();
        pick();
        if (next && d.packages.length) { var first = $$("input[type=radio]", tree)[Math.max(0, $$("input[type=radio]", tree).length - d.packages.length)]; if (first) first.focus(); }
      }, function () {
        if (mine !== st.seq) return;
        if (next) { st.page -= 1; showMore(); note(box, MORE_FAILED); return; }
        st.failed = true;
        tree.textContent = "";
        tree.appendChild(status(words().net));
      });
    }
    chips.forEach(function (c) {
      c.addEventListener("click", function () {
        if (c.getAttribute("aria-pressed") === "true") return;
        chips.forEach(function (x) { x.setAttribute("aria-pressed", String(x === c)); });
        st.whose = c.getAttribute("data-whose");
        load(false);
      });
    });
    if (q) {
      q.addEventListener("input", function () {
        clearTimeout(st.timer);
        st.timer = setTimeout(function () { if (q.value.trim() !== st.q) { st.q = q.value.trim(); load(false); } }, 250);
      });
      // Enter asks at once and never sends the form
      q.addEventListener("keydown", function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();
        st.q = q.value.trim();
        load(false);
      });
    }
    if (fmt) fmt.addEventListener("change", function () { st.format = fmt.value; load(false); });
    if (bud) bud.addEventListener("change", function () { st.budget = bud.value; load(false); });
    if (moreBtn) moreBtn.addEventListener("click", function () { load(true); });
    wrap.__pk = { pick: pick, reload: function () { load(false); }, failed: function () { return st.failed; } };
    load(false);
  }

  // -- the Add a package box's Color tag: the member's own tags, read once as the box first opens,
  //    added to the deck's own; the dot beside the select takes the chosen tag's colour ----------------
  function colorTags(box) {
    var sel = $("#dx-ptag", box), dot = $(".dx-tagdot", box);
    if (!sel) return;
    function swatch() {
      var v = sel.value, m = /,(#[0-9a-fA-F]{6})$/.exec(v);
      if (!dot) return;
      if (m) { dot.style.background = m[1]; dot.hidden = false; } else { dot.hidden = true; }
    }
    if (!sel.__tags) {
      sel.__tags = true;
      sel.addEventListener("change", swatch);
      Menu.getJSON(sel.getAttribute("data-src")).then(function (d) {
        if (!d.ok) return;  // the deck's own tags stay on offer
        var have = {};
        $$("option", sel).forEach(function (o) { have[o.value.split(",")[0].toLowerCase()] = true; });
        (d.tags || []).forEach(function (t) {
          var key = String(t.name || "").toLowerCase();
          if (!t.name || have[key]) return;
          have[key] = true;
          var colour = /^#[0-9a-fA-F]{6}$/.test(t.color || "") ? t.color.toLowerCase() : "";
          var o = el("option", null, t.name);
          o.value = colour ? t.name + "," + colour : t.name;
          sel.appendChild(o);
        });
        if (window.MtgSelect) window.MtgSelect.refresh(sel);
      }, function () { /* no connection: the deck's own tags stay on offer */ });
    }
    swatch();
  }

  // -- what each box does when it opens ------------------------------------------------------------
  var openers = {
    help: function (box) { $$("[data-words]", box).forEach(countWords); },
    report: function (box) {},
    reportcard: function (box, o) {
      retitle(box, o.card || "");
      setValue(box, "card", o.card || "");
    },
    pdf: function (box) {
      var done = $(".dx-pdf-done", box);
      if (done) { done.hidden = true; done.textContent = ""; }
    },
    contest: function (box) { $$("[data-count]", box).forEach(countChars); },
    withdraw: function (box) {},
    package: function (box) { packageList(box); colorTags(box); },
    lock: function (box, o) {
      var name = o.card || "", cats = o.cats || [];
      retitle(box, name);
      setValue(box, "card", name);
      var sentence = $("[data-sentence]", box), left = $("[data-left]", box), ok = $$(".acts button[type=submit]", box)[0];
      sentence.textContent = "Checking which of its categories are templates…";
      sentence.className = "muted loading";
      left.hidden = true;
      if (ok) { ok.disabled = true; ok.setAttribute("data-gate-off", ""); }
      Menu.getJSON("/decks/api/templates").then(function (d) {
        sentence.className = "";
        if (!d.ok) { sentence.textContent = d.message || "Your category templates could not be read."; return; }
        var names = (d.templates || []).map(function (t) { return t.name; });
        var kept = cats.filter(function (c) { return names.indexOf(c) >= 0; });
        var out = cats.filter(function (c) { return names.indexOf(c) < 0; });
        sentence.textContent = "";
        if (!kept.length) {
          sentence.appendChild(document.createTextNode("None of this card's categories (" + (cats.join(", ") || "none") + ") is one of your category templates, so there is nothing to lock. Make a template first on "));
          var a = el("a", null, "Binder › Lists › Category templates"); a.href = "/lists/templates";
          sentence.appendChild(a);
          sentence.appendChild(document.createTextNode("."));
          return;
        }
        sentence.appendChild(document.createTextNode("From now on, when you add “" + name + "” to any deck, it goes into "));
        sentence.appendChild(el("b", null, kept.join(", ")));
        sentence.appendChild(document.createTextNode(" (its categories in this deck). Saved to Binder › Lists › Default categories."));
        if (out.length) { left.hidden = false; left.textContent = "Left out, not a template: " + out.join(", ") + "."; }
        if (ok) { ok.removeAttribute("data-gate-off"); ok.disabled = false; }
      }, function () { sentence.className = ""; sentence.textContent = "No connection; your category templates could not be read."; });
    }
  };
  function open(id, o) {
    o = o || {};
    var box = document.getElementById(id);
    if (!box) return null;
    clearNote(box);
    if (openers[id]) openers[id](box, o);
    return Box.openElement(box, { returnFocus: o.returnFocus || null });
  }
  window.MtgDeckExtras = { open: open };
  // the strip's Edit or delist and the old addresses open the boxes through box.js (data-box-open);
  // those get their counters too
  document.addEventListener("click", function (e) {
    var opener = e.target && e.target.closest ? e.target.closest("[data-box-open]") : null;
    if (!opener || e.defaultPrevented) return;
    var box = document.getElementById(opener.getAttribute("data-box-open"));
    if (box && box.classList.contains("dx-box") && openers[box.id] && box.id !== "reportcard" && box.id !== "lock") {
      clearNote(box);
      openers[box.id](box, {});
    }
  }, true);
  var addressed = $(".dx-box[data-open]");
  if (addressed && openers[addressed.id] && addressed.id !== "lock" && addressed.id !== "reportcard") openers[addressed.id](addressed, {});

  // -- Add a package: "Review the cards" waits for a package, its reason shown under the form ---------
  // (UI-STANDARD: a disabled control says why beside it; loop pass 4, settled item 51: it was orange
  // and pressable with nothing picked)
  (function () {
    var f = document.getElementById("dx-pkg-f");
    if (!f) return;
    var box = f.closest(".dx-box"), field = $("[name=package]", f);
    var go = box && $("button[form='dx-pkg-f'][type=submit], .acts button[type=submit].btn-primary", box);
    if (!field || !go) return;
    var why = el("p", "muted small dx-why", "Pick one of your packages, or paste a package link or id, to review its cards.");
    why.id = "dx-pkg-why";
    f.appendChild(why);
    go.setAttribute("aria-describedby", why.id);
    function gate() {
      var none = !field.value.trim();
      if (none) go.setAttribute("data-gate-off", ""); else go.removeAttribute("data-gate-off");
      if (go.getAttribute("aria-busy") !== "true") go.disabled = none;
      why.hidden = !none;
    }
    field.addEventListener("input", gate);
    field.addEventListener("change", gate);
    // a picked package sets the field from script (setValue): watch the radios too
    f.addEventListener("change", gate);
    gate();
  })();

  // -- the checks before a form goes, and the two forms answered in place ------------------------------
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || !f.closest || !f.closest(".dx-box")) return;
    var box = f.closest(".dx-box");
    var bad = "";
    if (f.id === "dx-help-f") {
      if ($$("[data-words]", f).some(function (t) { var n = words(t.value); return n < 10 || n > 200; })) bad = "Each box needs 10 to 200 words.";
    } else if (f.id === "report-f" || f.id === "reportcard-f") {
      if (!$("[name=message]", f).value.trim()) bad = "Say what is wrong first.";
    } else if (f.id === "dx-pkg-f") {
      if (!$("[name=package]", f).value.trim()) bad = "Pick one of your packages, or paste a package link or id.";
    } else if (f.id === "dx-contest-f") {
      if (!$("[name=contest]", f).value.trim()) bad = "Give the contest's id or its page address.";
      else if (!$("[name=summary]", f).value.trim()) bad = "A summary is required.";
    } else if (f.id === "dx-withdraw-f") {
      if (!$("[name=contest]", f).value.trim()) bad = "Give the contest's id or its page address.";
    }
    if (bad) {
      e.preventDefault();
      e.stopImmediatePropagation();
      note(box, bad);
      var first = $("textarea, input[type=text]", f);
      if (first) first.focus();
      return;
    }
    if (!f.hasAttribute("data-fetches")) { busy(box, true); return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    clearNote(box);
    busy(box, true);
    postForm(f).then(function (d) {
      busy(box, false);
      if (!d.ok) { note(box, d.message || "Archidekt refused it."); return; }
      if (f.id === "dx-pdf-f") {
        var done = $(".dx-pdf-done", box);
        done.textContent = "Archidekt made the PDF. ";
        var a = el("a", null, "");
        a.href = d.pdf_url; a.target = "_blank"; a.rel = "noreferrer noopener";
        a.appendChild(Menu.icon("external"));
        a.appendChild(document.createTextNode(" Open the PDF"));
        done.appendChild(a);
        done.hidden = false;
        a.focus();
        return;
      }
      if (f.id === "dx-lock-f") {
        var b = Box.current();
        if (b) b.close();
        if (d.verified === false) toast(d.notice || "Sent to Archidekt, but the read-back didn't confirm every change.", { error: true });
        else toast(d.notice || "Default categories saved on Archidekt and read back.", { ok: true, ms: 5000 });
      }
    }, function () { busy(box, false); note(box, NO_CONNECTION); });
  }, true);
})();
