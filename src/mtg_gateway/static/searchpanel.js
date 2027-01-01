(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var panel = $(".spanel");
  if (!panel) return;
  var Layers = window.MtgLayers;
  var form = panel.tagName === "FORM" ? panel : panel.closest("form") || $("form", panel);
  var sheetQuery = window.matchMedia ? window.matchMedia("(max-width:599.98px),(pointer:coarse)") : null;
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  var openPick = null, scrim = null, pickLayer = null;
  function pickLabel(d) {
    var v = $(".v", d);
    if (!v) return;
    var picked = $$("input:checked", d).map(function (i) { return (i.parentNode.textContent || "").trim(); });
    v.textContent = picked.length ? picked.join(", ") : d.getAttribute("data-none") || "";
  }
  function closePick(focusBack, fromBack) {
    if (!openPick) return;
    var d = openPick, layer = pickLayer;
    openPick = null; pickLayer = null;
    d.open = false;
    d.classList.remove("sheet");
    var title = $(".pickm-pop > .title", d);
    if (title) title.remove();
    if (scrim) { scrim.remove(); scrim = null; }
    if (layer && !fromBack && Layers) Layers.release(layer);
    if (focusBack) { var b = $("summary", d); if (b) b.focus(); }
  }
  $$("details.pickm", panel).forEach(function (d) {
    pickLabel(d);
    d.addEventListener("toggle", function () {
      if (!d.open) { if (openPick === d) closePick(false); return; }
      if (openPick && openPick !== d) closePick(false);
      openPick = d;
      if (Layers) pickLayer = Layers.open({ name: "pickm", close: function () { if (openPick === d) closePick(true, true); } });
      if (sheetQuery && sheetQuery.matches) {
        d.classList.add("sheet");
        var label = $(".l", d.parentNode), pop = $(".pickm-pop", d);
        if (label && pop) pop.insertBefore(el("div", "head title", label.textContent), pop.firstChild);
        scrim = el("div", "pickm-scrim");
        scrim.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); closePick(true); });
        (d.closest(".sp-filters.open") || document.body).appendChild(scrim);
      }
    });
    d.addEventListener("change", function () { pickLabel(d); });
  });
  var lastPointer = 0;
  document.addEventListener("pointerdown", function () { lastPointer = Date.now(); }, true);
  document.addEventListener("pointerdown", function (e) {
    if (openPick && !openPick.classList.contains("sheet") && !openPick.contains(e.target)) closePick(false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && openPick) { e.preventDefault(); e.stopPropagation(); closePick(true); }
  }, true);

  var sheet = $("#sp-filters", panel), openBtn = $(".sp-open", panel), badgeEl = openBtn ? $(".n", openBtn) : null;
  var phoneQuery = window.matchMedia ? window.matchMedia("(max-width:599.98px)") : null;
  var folds = !!(sheet && openBtn && openBtn.classList.contains("fold"));
  function inPlace() { return folds && !(phoneQuery && phoneQuery.matches); }
  function folded() { return inPlace() && sheet.classList.contains("folded"); }
  function setFold(open) {
    sheet.classList.toggle("folded", !open);
    openBtn.setAttribute("aria-expanded", open ? "true" : "false");
    var pref = sheet.getAttribute("data-pref");
    if (pref && window.MtgPrefs) window.MtgPrefs.set(pref, open ? "open" : "closed");
  }
  function sheetOpen() { return !!(sheet && sheet.classList.contains("open")); }
  var sheetScrim = null, madeInert = [];
  var sheetLayer = null, sheetHref = null, carry = null;
  function here() { return location.pathname + location.search; }
  var shownAddr = here(), shownForm = formSerial(), onAddr = null;
  function formSerial() { return form ? new URLSearchParams(new FormData(form)).toString() : ""; }
  function shownHere() { return here() === shownAddr; }
  function address(url) {
    if (Layers && Layers.inFlight() && !landed) { carry = url; return; }
    try { history.replaceState(history.state, "", url); } catch (err) {  }
    if (sheetOpen()) sheetHref = location.href;
    shownAddr = here();
    shownForm = formSerial();
  }
  var landed = false;
  var lateHref = null;
  function showing() { shownAddr = here(); shownForm = formSerial(); }
  function redraw() {
    shownAddr = here();
    if (onAddr) { onAddr(); shownForm = formSerial(); } else location.reload();
  }
  function setForm(p) {
    if (!form) return;
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name || el.type === "hidden" || el.type === "submit" || el.type === "button") return;
      if (el.closest(".sortcw")) return;
      if (el.type === "checkbox") el.checked = p.getAll(el.name).indexOf(el.value) >= 0;
      else if (el.type === "radio") el.checked = p.has(el.name) ? p.get(el.name) === el.value : el.defaultChecked;
      else if (el.tagName === "SELECT") {
        var want = p.get(el.name), at = -1, none = -1;
        Array.prototype.forEach.call(el.options, function (o, i) {
          if (want !== null ? o.value === want : o.defaultSelected) at = i;
          if (o.value === "") none = i;
        });
        el.selectedIndex = want === null && none >= 0 ? none : at >= 0 ? at : 0;
        if (window.MtgSelect) window.MtgSelect.refresh(el);
      } else el.value = p.get(el.name) || "";
    });
    $$("details.pickm, .rbar .g.sort .sortf, .rbar .g.sort .dir", form).forEach(function (el) {
      el.dispatchEvent(new Event("change"));
    });
    badge();
    shownForm = formSerial();
  }
  function backPending() { return !!(Layers && Layers.backPending()); }
  function giveBack(layer, then) {
    var href = sheetHref;
    var go = function () {
      var early = !!(Layers && Layers.inFlight());
      landed = true;
      if (href) address(href);
      if (carry) { address(carry); carry = null; }
      landed = false;
      if (early) lateHref = here();
      if (then) then();
    };
    if (layer && Layers) Layers.release(layer, go); else go();
  }
  function pageInert(on) {
    if (!on) { madeInert.forEach(function (k) { k.inert = false; }); madeInert = []; return; }
    for (var node = sheet; node && node.parentNode && node !== document.body; node = node.parentNode) {
      var kids = node.parentNode.children;
      for (var i = 0; i < kids.length; i++) {
        var k = kids[i];
        if (k === node || k === sheetScrim || k.tagName === "SCRIPT" || k.tagName === "STYLE" || k.classList.contains("toast") || k.inert) continue;
        k.inert = true;
        madeInert.push(k);
      }
    }
  }
  function inClosedFold(f) {
    for (var d = f.parentElement && f.parentElement.closest("details:not([open])"); d;
         d = d.parentElement && d.parentElement.closest("details:not([open])")) {
      var sm = $(":scope > summary", d);
      if (!(sm && sm.contains(f))) return true;
    }
    return false;
  }
  function stopsIn(root) {
    return $$("a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex='-1'])", root)
      .filter(function (f) { return f.getClientRects().length > 0 && !inClosedFold(f); });
  }
  function sheetStops() { return stopsIn(sheet); }
  function openSheet() {
    if (!sheet || (phoneQuery && !phoneQuery.matches)) return;
    sheet.classList.add("open");
    document.documentElement.classList.add("sp-sheet-open");
    var foot = $(".sp-sheet-foot", sheet);
    if (foot && !sheet._footWatch && window.ResizeObserver) {
      sheet._footWatch = new ResizeObserver(function () {
        sheet.style.setProperty("--sp-foot", Math.ceil(foot.getBoundingClientRect().height) + "px");
      });
      sheet._footWatch.observe(foot);
    }
    if (openBtn) openBtn.setAttribute("aria-expanded", "true");
    if (!sheetScrim) {
      sheetScrim = el("div", "sp-scrim");
      sheetScrim.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); closeSheet(); });
      sheet.parentNode.insertBefore(sheetScrim, sheet);
    }
    sheet.setAttribute("role", "dialog");
    sheet.setAttribute("aria-modal", "true");
    pageInert(true);
    if (!sheetLayer && Layers) sheetLayer = Layers.open({ name: "sheet", close: function () { closeSheet(true); } });
    sheetHref = location.href;
    var c = $(".sp-sheet-head .close", sheet);
    if (Date.now() - lastPointer < 1500) {
      sheet.setAttribute("tabindex", "-1");
      sheet.focus({ preventScroll: true });
    } else if (c) c.focus();
  }
  function closeSheet(fromBack, then) {
    if (!sheetOpen()) { if (then) then(); return; }
    sheet.classList.remove("open");
    document.documentElement.classList.remove("sp-sheet-open");
    sheet.removeAttribute("role");
    sheet.removeAttribute("aria-modal");
    pageInert(false);
    if (sheetScrim) { sheetScrim.remove(); sheetScrim = null; }
    if (openPick) closePick(false);
    var layer = sheetLayer;
    sheetLayer = null;
    if (fromBack) { if (sheetHref) address(sheetHref); if (then) then(); }
    else giveBack(layer, then);
    if (openBtn) openBtn.setAttribute("aria-expanded", "false");
    var back = openBtn && openBtn.getClientRects().length ? openBtn : sheetStops()[0] || stopsIn(panel)[0];
    if (back) back.focus();
  }
  window.addEventListener("popstate", function () {
    var late = lateHref;
    lateHref = null;
    if (late && Layers && Layers.landing()) {
      landed = true;
      address(late);
      landed = false;
      return;
    }
    if (backPending()) return;
    if (!shownHere()) redraw();
  });
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented || e.target !== form || !sheetOpen()) return;
    e.preventDefault();
    var submitter = e.submitter && e.submitter.form === form ? e.submitter : null;
    if (submitter && submitter.classList.contains("sp-show") && formSerial() === shownForm) { closeSheet(); return; }
    closeSheet(false, function () {
      if (form.requestSubmit) { if (submitter) form.requestSubmit(submitter); else form.requestSubmit(); } else form.submit();
    });
  });
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest("a.sp-clear[href]") : null;
    if (!a || e.defaultPrevented || !sheet || !sheet.contains(a) || !sheetOpen()) return;
    if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || (a.target && a.target !== "_self")) return;
    e.preventDefault();
    var href = a.href;
    closeSheet(false, function () { location.href = href; });
  });
  function badge() {
    if (!badgeEl || !sheet || form.hasAttribute("data-count-own")) return;
    var n = 0, seen = {};
    $$("input, select", sheet).forEach(function (f) {
      if (!f.name || f.closest(".sheet-size")) return;
      if (f.type === "checkbox" || f.type === "radio") { if (f.checked && !seen[f.name]) { seen[f.name] = 1; n += 1; } }
      else if (f.tagName === "SELECT") { if (f.selectedIndex > 0 && f.closest(".fg") && !f.closest(".colors")) n += 1; }
      else if (f.type !== "hidden" && f.value.trim()) n += 1;
    });
    badgeEl.textContent = n ? String(n) : "";
    var named = $$(".sp-name input", form).some(function (f) { return f.type !== "hidden" && f.value.trim(); });
    clearShown(n > 0 || named);
  }
  function clearShown(on) {
    $$(".sp-clear", panel).forEach(function (c) { c.hidden = !on; });
  }
  panel.addEventListener("click", function (e) {
    if (e.target.closest(".sp-open")) { if (inPlace()) setFold(sheet.classList.contains("folded")); else openSheet(); return; }
    if (e.target.closest(".sp-sheet-head .close")) { closeSheet(); return; }
    var show = e.target.closest(".sp-show");
    if (show && show.type === "button") { closeSheet(); return; }
  });
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || !sheetOpen()) return;
    if (window.MtgSelect && window.MtgSelect.isOpen()) return;
    if (e.key === "Tab") {
      var stops = sheetStops();
      if (!stops.length) return;
      var a = document.activeElement, first = stops[0], last = stops[stops.length - 1];
      if (e.shiftKey && (a === first || !sheet.contains(a))) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (a === last || !sheet.contains(a))) { e.preventDefault(); first.focus(); }
      return;
    }
    if (e.key === "Escape") closeSheet();
  });
  if (form) {
    form.addEventListener("input", badge);
    form.addEventListener("change", badge);
  }
  badge();
  if (phoneQuery && sheet && openBtn) {
    var onWidth = function () {
      if (!phoneQuery.matches && sheetOpen()) closeSheet();
      openBtn.setAttribute("aria-expanded", (phoneQuery.matches || !folds ? sheetOpen() : !sheet.classList.contains("folded")) ? "true" : "false");
    };
    onWidth();
    if (phoneQuery.addEventListener) phoneQuery.addEventListener("change", onWidth); else if (phoneQuery.addListener) phoneQuery.addListener(onWidth);
  }

  $$(".rbar .g.sort", panel).forEach(function (g) {
    var sortf = $(".sortf", g), dir = $(".dir", g);
    if (!sortf || !dir) return;
    var wrap = el("span", "sortcw"), sel = el("select");
    sel.setAttribute("aria-label", "Sort by");
    var down = (sortf.getAttribute("data-down") || "").split(" "), hasAuto = !!$("option[value=auto]", dir);
    function build() {
      sel.textContent = "";
      $$("option", sortf).forEach(function (o) {
        var own = down.indexOf(o.value) >= 0 ? "desc" : "asc", now = dir.value === "auto" ? own : dir.value;
        [["asc", "↑"], ["desc", "↓"]].forEach(function (d) {
          var x = el("option", null, o.text + " " + d[1]);
          x.value = o.value + "|" + (hasAuto && d[0] === own ? "auto" : d[0]);
          if (o.value === sortf.value && now === d[0]) x.selected = true;
          sel.appendChild(x);
        });
      });
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
    }
    build();
    wrap.appendChild(sel);
    g.appendChild(wrap);
    sel.addEventListener("change", function () {
      var parts = sel.value.split("|");
      sortf.value = parts[0]; dir.value = parts[1];
      if (window.MtgSelect) { window.MtgSelect.refresh(sortf); window.MtgSelect.refresh(dir); }
      sortf.dispatchEvent(new Event("change", { bubbles: true }));
    });
    sortf.addEventListener("change", function (e) { if (e.target === sortf) build(); });
    dir.addEventListener("change", build);
  });

  if (form && form.getAttribute("data-apply") === "submit") {
    form.addEventListener("change", function (e) {
      var t = e.target;
      if (!t || t.closest(".sortcw")) return;
      var apply = (t.tagName === "SELECT") || (t.type === "radio" && t.name === "view")
        || (t.type === "checkbox" && t.closest(".pickm"));
      if (!apply) return;
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    });
  }

  window.MtgSearchPanel = {
    openSheet: openSheet,
    closeSheet: function (then) { closeSheet(false, typeof then === "function" ? then : null); },
    isSheetOpen: sheetOpen, badge: badge, address: address, backPending: backPending,
    onAddress: function (fn) { onAddr = typeof fn === "function" ? fn : null; },
    showing: showing, setForm: setForm
  };
})();
