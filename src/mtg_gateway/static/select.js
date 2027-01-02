(function () {
  "use strict";
  var counter = 0;
  var open = null;
  var buttons = new WeakMap();
  var selects = new WeakMap();
  var typed = "", typedAt = 0;
  var sheetQuery = window.matchMedia ? window.matchMedia("(max-width:599.98px),(pointer:coarse)") : null;

  function skip(select) {
    return select.multiple || select.size > 1 || select.hidden || select.hasAttribute("data-native")
      || select.hasAttribute("data-msel");
  }
  function labelText(select) {
    var o = select.options[select.selectedIndex];
    return o ? o.text : "";
  }
  function refresh(select) {
    var btn = buttons.get(select);
    if (!btn) return;
    btn.firstChild.textContent = labelText(select) || " ";
    btn.title = labelText(select);
    btn.disabled = !!select.disabled;
  }
  function accessibleName(select, btn) {
    var own = select.getAttribute("aria-label");
    if (own) { btn.setAttribute("aria-label", own); return; }
    var labs = select.labels, lab = labs && labs[0];
    if (!lab) return;
    if (lab.htmlFor && !lab.contains(select)) {
      if (!lab.id) lab.id = "msel-lbl" + (++counter);
      btn.setAttribute("aria-labelledby", lab.id);
      return;
    }
    var text = "";
    Array.prototype.forEach.call(lab.childNodes, function (n) {
      if (n === select || n === btn || (n.nodeType === 1 && n.tagName === "SELECT")) return;
      text += n.textContent;
    });
    text = text.replace(/\s+/g, " ").trim();
    if (text) btn.setAttribute("aria-label", text);
  }
  function nameOf(btn) {
    var by = btn.getAttribute("aria-labelledby"), el = by && document.getElementById(by);
    return (el ? el.textContent : btn.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
  }

  function enhance(select) {
    if (select.tagName !== "SELECT" || skip(select)) return;
    select.setAttribute("data-msel", "1");
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "msel-btn";
    if (select.id) btn.id = select.id + "-btn";
    btn.setAttribute("role", "combobox");
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    btn.appendChild(document.createElement("span")).className = "msel-txt";
    select.parentNode.insertBefore(btn, select.nextSibling);
    select.classList.add("msel-native");
    select.setAttribute("tabindex", "-1");
    select.setAttribute("aria-hidden", "true");
    buttons.set(select, btn);
    selects.set(btn, select);
    accessibleName(select, btn);
    var why = select.getAttribute("aria-describedby");
    if (why) btn.setAttribute("aria-describedby", why);
    refresh(select);
    btn.addEventListener("click", function () {
      if (open && open.select === select) close(); else show(select);
    });
    btn.addEventListener("keydown", onKey);
    btn.addEventListener("focusout", function () {
      setTimeout(function () { if (open && open.btn === btn && document.activeElement !== btn) close(); }, 0);
    });
  }
  function scan(root) {
    if (root.tagName === "SELECT") { enhance(root); return; }
    if (!root.querySelectorAll) return;
    Array.prototype.forEach.call(root.querySelectorAll("select"), enhance);
  }

  function build(select, titled) {
    var list = document.createElement("div");
    list.className = "menu msel-list";
    list.id = "msel-list";
    list.setAttribute("role", "listbox");
    var items = [], group = null, chosen = select.selectedIndex;
    Array.prototype.forEach.call(select.options, function (o, i) {
      if (o.hidden) return;
      var g = o.parentNode.tagName === "OPTGROUP" ? o.parentNode : null;
      if (g && g !== group) {
        var head = document.createElement("div");
        head.className = "head";
        head.textContent = g.label;
        list.appendChild(head);
      }
      group = g;
      var row = document.createElement("button");
      row.type = "button";
      row.id = "msel-opt-" + i;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", "false");
      row.setAttribute("data-index", String(i));
      var words = (titled && o.getAttribute("data-row")) || o.text, deep = /^\u2003*/.exec(words)[0].length;
      row.textContent = words.slice(deep).replace(/ ·/g, "\u00a0·");
      if (deep) row.style.setProperty("--deep", deep);
      if (i === chosen) row.className = "on";
      if (o.disabled) row.disabled = true;
      list.appendChild(row);
      items.push(row);
    });
    return { list: list, items: items };
  }
  function place(btn, list) {
    var r = btn.getBoundingClientRect(), gap = 4, margin = 8;
    list.style.minWidth = "min-content";
    list.style.width = Math.min(r.width, window.innerWidth - 2 * margin) + "px";
    list.style.left = Math.max(margin, Math.min(r.left, window.innerWidth - list.offsetWidth - margin)) + "px";
    var below = window.innerHeight - r.bottom - gap - margin, above = r.top - gap - margin;
    var h = list.offsetHeight;
    if (h <= below || below >= above) {
      list.style.top = (r.bottom + gap) + "px";
      list.style.maxHeight = Math.max(80, below) + "px";
    } else {
      list.style.maxHeight = Math.max(80, above) + "px";
      list.style.top = Math.max(margin, r.top - gap - list.offsetHeight) + "px";
    }
  }
  function keepAbove(btn, list) {
    var field = btn.closest(".field") || btn.parentNode, top = window.innerHeight - list.offsetHeight - 8;
    var r = field.getBoundingClientRect(), b = btn.getBoundingClientRect();
    if (b.bottom <= top) return;
    var need = Math.min(b.bottom - top, Math.max(0, r.top - 8));
    for (var el = btn.parentNode; el && el.nodeType === 1 && el !== document.body; el = el.parentNode) {
      var cs = getComputedStyle(el);
      if (/(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1) {
        var was = el.scrollTop;
        el.scrollTop = was + need;
        need -= el.scrollTop - was;
        if (need <= 0) return;
      }
    }
    if (need > 0) window.scrollBy(0, need);
  }
  function show(select) {
    if (open) close();
    var btn = buttons.get(select);
    if (!btn || btn.disabled) return;
    var sheet = !!(sheetQuery && sheetQuery.matches), scrim = null;
    var built = build(select, sheet && !!nameOf(btn)), list = built.list;
    if (sheet) {
      list.classList.add("sheet");
      var title = nameOf(btn);
      if (title) {
        var head = document.createElement("div");
        head.className = "head title";
        head.textContent = title.replace(/\s{0,9}\(required\)$/, "");
        list.insertBefore(head, list.firstChild);
      }
      scrim = document.createElement("div");
      scrim.className = "msel-scrim";
      scrim.addEventListener("pointerdown", function (e) { e.preventDefault(); });
      scrim.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); close(); });
      document.body.appendChild(scrim);
    }
    document.body.appendChild(list);
    if (!sheet) place(btn, list);
    else keepAbove(btn, list);
    if (Layers) Layers.edges(list);
    var over = btn.getBoundingClientRect().top;
    if (!sheet && list.getBoundingClientRect().top < over) list.style.top = Math.max(8, over - 4 - list.offsetHeight) + "px";
    var scrolled = [];
    for (var el = btn.parentNode; el && el.nodeType === 1; el = el.parentNode) {
      scrolled.push({ el: el, top: el.scrollTop, left: el.scrollLeft });
    }
    open = { select: select, btn: btn, list: list, scrim: scrim, items: built.items, active: -1, sheet: sheet,
             scrolled: scrolled, layer: null };
    if (Layers) { var mine = open; open.layer = Layers.open({ name: "select", close: function () { if (open === mine) close(true); } }); }
    btn.setAttribute("aria-expanded", "true");
    btn.setAttribute("aria-controls", list.id);
    var current = -1;
    built.items.forEach(function (row, n) { if (row.className === "on") current = n; });
    setActive(current >= 0 ? current : firstEnabled(0, 1), true);
    list.addEventListener("mousedown", function (e) { e.preventDefault(); });
    list.addEventListener("click", function (e) {
      var row = e.target.closest ? e.target.closest("[role=option]") : null;
      if (row && !row.disabled) pick(built.items.indexOf(row));
    });
    list.addEventListener("mousemove", function (e) {
      var row = e.target.closest ? e.target.closest("[role=option]") : null;
      if (row && !row.disabled) {
        var n = built.items.indexOf(row);
        if (n !== open.active) setActive(n, false);
      }
    });
  }
  var Layers = window.MtgLayers;
  function close(fromBack) {
    if (!open) return;
    var o = open;
    open = null;
    if (o.layer && !fromBack && Layers) Layers.release(o.layer);
    o.list.parentNode.removeChild(o.list);
    if (o.scrim) o.scrim.parentNode.removeChild(o.scrim);
    o.btn.setAttribute("aria-expanded", "false");
    o.btn.removeAttribute("aria-controls");
    o.btn.removeAttribute("aria-activedescendant");
  }
  function firstEnabled(from, step) {
    var items = open.items;
    for (var n = from; n >= 0 && n < items.length; n += step) if (!items[n].disabled) return n;
    return -1;
  }
  function setActive(n, scroll) {
    if (!open || n < 0 || n >= open.items.length) return;
    if (open.active >= 0) open.items[open.active].setAttribute("aria-selected", "false");
    open.active = n;
    var row = open.items[n];
    row.setAttribute("aria-selected", "true");
    open.btn.setAttribute("aria-activedescendant", row.id);
    if (scroll && row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
  }
  function move(step) {
    var n = firstEnabled(open.active + step, step);
    if (n >= 0) setActive(n, true);
  }
  function pick(n) {
    var o = open, row = o.items[n];
    if (!row) return;
    var idx = parseInt(row.getAttribute("data-index"), 10);
    close();
    if (o.select.selectedIndex !== idx) {
      o.select.selectedIndex = idx;
      o.select.dispatchEvent(new Event("input", { bubbles: true }));
      o.select.dispatchEvent(new Event("change", { bubbles: true }));
    }
    refresh(o.select);
    if (document.body.contains(o.btn)) o.btn.focus();
  }
  function typeAhead(ch) {
    var now = Date.now();
    typed = now - typedAt < 600 ? typed + ch : ch;
    typedAt = now;
    var items = open.items, start = open.active, q = typed.toLowerCase();
    if (q.length > 1 && /^(.)\1+$/.test(q)) q = q.charAt(0);
    var from = q.length === 1 ? start + 1 : Math.max(0, start);
    for (var k = 0; k < items.length; k++) {
      var n = (from + k) % items.length;
      if (!items[n].disabled && items[n].textContent.toLowerCase().indexOf(q) === 0) { setActive(n, true); return; }
    }
  }
  function onKey(e) {
    var btn = e.currentTarget, select = null;
    if (open && open.btn === btn) select = open.select;
    var key = e.key;
    if (!select) {
      if (key === "Enter" || key === " " || key === "ArrowDown" || key === "ArrowUp" || key === "Spacebar") {
        e.preventDefault();
        show(selects.get(btn));
      } else if (key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && key !== " ") {
        e.preventDefault();
        show(selects.get(btn));
        if (open) typeAhead(key);
      }
      return;
    }
    switch (key) {
      case "ArrowDown": e.preventDefault(); move(1); return;
      case "ArrowUp": e.preventDefault(); move(-1); return;
      case "Home": e.preventDefault(); setActive(firstEnabled(0, 1), true); return;
      case "End": e.preventDefault(); setActive(firstEnabled(open.items.length - 1, -1), true); return;
      case "PageDown": e.preventDefault(); setActive(Math.max(0, Math.min(open.items.length - 1, open.active + 10)), true); return;
      case "PageUp": e.preventDefault(); setActive(Math.max(0, open.active - 10), true); return;
      case "Enter": case " ": case "Spacebar": e.preventDefault(); if (open.active >= 0) pick(open.active); return;
      case "Escape": e.preventDefault(); e.stopPropagation(); close(); return;
      case "Tab": close(); return;
    }
    if (key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); typeAhead(key); }
  }
  document.addEventListener("pointerdown", function (e) {
    if (open && !open.sheet && !open.list.contains(e.target) && e.target !== open.btn && !open.btn.contains(e.target)) close();
  }, true);
  document.addEventListener("scroll", function (e) {
    if (!open || open.sheet || open.list.contains(e.target)) return;
    var el = e.target === document ? (document.scrollingElement || document.documentElement) : e.target;
    for (var i = 0; i < open.scrolled.length; i++) {
      var was = open.scrolled[i];
      if (was.el !== el) continue;
      if (Math.abs(el.scrollTop - was.top) > 1 || Math.abs(el.scrollLeft - was.left) > 1) close();
      return;
    }
  }, true);
  window.addEventListener("resize", function () { if (open) close(); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); close(); }
  }, true);
  document.addEventListener("change", function (e) {
    if (e.target && e.target.tagName === "SELECT") refresh(e.target);
  }, true);
  document.addEventListener("reset", function (e) {
    var form = e.target;
    setTimeout(function () { if (form.querySelectorAll) Array.prototype.forEach.call(form.querySelectorAll("select"), refresh); }, 0);
  });
  function typedIn(form) {
    return Array.prototype.some.call(form.elements, function (f) {
      return (f.tagName === "TEXTAREA" || /^(text|search|number|url|email|date)$/.test(f.type)) && f.value !== f.defaultValue;
    });
  }
  function ownChoice(select) {
    for (var i = 0; i < select.options.length; i++) if (select.options[i].defaultSelected) return i;
    return select.name && select.options.length ? 0 : select.selectedIndex;
  }
  window.addEventListener("pageshow", function (e) {
    var asked = new URLSearchParams(location.search);
    Array.prototype.forEach.call(document.querySelectorAll("select[data-msel]"), function (select) {
      var form = select.form;
      if (form && form.method === "get" && !typedIn(form) && !(e.persisted && asked.getAll(select.name).indexOf(select.value) >= 0))
        select.selectedIndex = ownChoice(select);
      refresh(select);
    });
  });
  document.addEventListener("focusin", function (e) {
    var btn = e.target && e.target.tagName === "SELECT" ? buttons.get(e.target) : null;
    if (btn && !btn.disabled) btn.focus();
  });

  function start() {
    scan(document.body);
    if (window.MutationObserver) {
      new MutationObserver(function (records) {
        records.forEach(function (rec) {
          Array.prototype.forEach.call(rec.addedNodes, function (n) { if (n.nodeType === 1) scan(n); });
        });
      }).observe(document.body, { childList: true, subtree: true });
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();

  window.MtgSelect = {
    refresh: refresh,
    enhance: scan,
    close: function () { close(false); },
    isOpen: function () { return !!open; }
  };
})();
