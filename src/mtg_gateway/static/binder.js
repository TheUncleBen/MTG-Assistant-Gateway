"use strict";
(function () {
  var root = document.querySelector(".bn");
  if (!root) return;
  var main = root.querySelector(".bn-main");
  var bar = root.querySelector(".ui-bar");
  var selectBtn = root.querySelector(".bn-select");
  var Box = window.MtgBox;

  function rows() { return Array.prototype.slice.call(root.querySelectorAll(".bn-rows .bn-row")); }
  function ticked() { return rows().filter(function (r) { var t = r.querySelector(".bn-tick"); return t && t.checked; }); }
  function plural(n, word) { return n.toLocaleString("en-US") + " " + word + (n === 1 ? "" : "s"); }
  function money(v) { return "$" + Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function back() {
    var u = new URL(location.href);
    ["ok", "err", "m", "n", "undo", "t", "box", "from", "part", "gone", "read"].forEach(function (k) { u.searchParams.delete(k); });
    return u.pathname + u.search;
  }

  function selecting() { return root.classList.contains("selecting"); }
  function count() {
    var n = ticked().length;
    if (!bar) return;
    var c = bar.querySelector(".count .n");
    if (c) c.textContent = n.toLocaleString("en-US");
    else bar.querySelector(".count").textContent = n + " selected";
    bar.querySelectorAll("[data-bulk]").forEach(function (b) {
      if (b.getAttribute("data-bulk") !== "all") b.disabled = n === 0;
    });
  }
  function tickAll() {
    rows().forEach(function (r) { var t = r.querySelector(".bn-tick"); if (t) t.checked = true; r.classList.add("on"); });
    count();
  }
  function setSelecting(on) {
    root.classList.toggle("selecting", on);
    if (selectBtn) selectBtn.setAttribute("aria-pressed", on ? "true" : "false");
    if (bar) bar.hidden = !on;
    if (!on) rows().forEach(function (r) { var t = r.querySelector(".bn-tick"); if (t) t.checked = false; r.classList.remove("on"); });
    count();
  }
  if (selectBtn) selectBtn.addEventListener("click", function () { setSelecting(!selecting()); });
  root.addEventListener("change", function (e) {
    var t = e.target;
    if (t.classList && t.classList.contains("bn-tick")) {
      var row = t.closest(".bn-row");
      if (row) row.classList.toggle("on", t.checked);
      if (t.checked && !selecting()) setSelecting(true);
      count();
    }
    if (t.matches && t.matches("select[data-autosubmit]") && t.form) t.form.submit();
  });
  if (bar) {
    var x = bar.querySelector(".bn-cancel");
    if (x) x.addEventListener("click", function () { setSelecting(false); if (selectBtn) selectBtn.focus(); });
  }

  function fill(form, picked) {
    var keys = form.querySelector("input[name=keys]");
    if (keys) keys.value = picked.map(function (r) { return r.getAttribute("data-key"); }).join(" ");
    var sel = form.querySelector("input[name=sel]");
    if (sel) {
      var lines = [];
      picked.forEach(function (r) {
        try { lines = lines.concat(JSON.parse(r.getAttribute("data-rids") || "[]")); } catch (e) {  }
      });
      sel.value = lines.join("\n");
    }
  }
  function describe(kind, picked) {
    var watched = picked.filter(function (r) { return r.getAttribute("data-wid"); }).length;
    var owned = picked.filter(function (r) { return r.getAttribute("data-rids"); }).length;
    var n = picked.length;
    var fit = kind === "alerts" ? watched : kind === "tag" || kind === "remove" ? owned : n;
    if (n === 1 && fit === 1) return "“" + picked[0].querySelector(".nm").textContent + "”";
    if (kind === "alerts") {
      if (watched === n) return plural(n, "card") + " selected";
      return "Of the " + plural(n, "card") + " selected, " + watched.toLocaleString("en-US")
        + (watched === 1 ? " is watched and gets" : " are watched and get") + " these alerts. Watch the others first.";
    }
    if (kind === "tag" || kind === "remove") {
      if (owned === n) return plural(n, "card") + " selected";
      return "Of the " + plural(n, "card") + " selected, you own " + owned.toLocaleString("en-US")
        + ". Cards you only want are left out.";
    }
    return plural(n, "card") + " selected";
  }
  var ONE = { "Keep them": "Keep it", "Price alerts for the selected cards": "Price alert for this card", "Price alerts": "Price alert" };
  function sayOne(box, one) {
    var swap = function (at, now, put) {
      if (!at.hasAttribute("data-many")) at.setAttribute("data-many", now);
      var many = at.getAttribute("data-many");
      put(one ? at.getAttribute("data-one") || ONE[many] || many : many);
    };
    box.querySelectorAll("[data-one], button[data-cancel], h2").forEach(function (at) {
      swap(at, at.textContent, function (t) { at.textContent = t; });
    });
    if (box.hasAttribute("aria-label")) swap(box, box.getAttribute("aria-label"), function (t) { box.setAttribute("aria-label", t); });
  }
  var KINDS = { alert_drop: "drop", alert_rise: "rise", alert_pct: "pct", alert_above: "above", alert_below: "below" };
  function alertsFill(box, picked) {
    var all = picked.filter(function (r) { return r.getAttribute("data-wid"); }).map(function (r) {
      try { return JSON.parse(r.getAttribute("data-alerts") || "{}"); } catch (e) { return {}; }
    });
    var seen = {}, mixed = false;
    Object.keys(KINDS).forEach(function (name) {
      var field = box.querySelector("input[name=" + name + "]"), kind = KINDS[name];
      var values = all.map(function (a) { return a[kind] == null ? "" : String(a[kind]); });
      var same = values.every(function (v) { return v === values[0]; });
      if (!field) return;
      if (!field.hasAttribute("data-empty")) field.setAttribute("data-empty", field.placeholder);
      field.value = same && values.length ? values[0] : "";
      field.placeholder = same ? field.getAttribute("data-empty") : "Different";
      if (same) seen[kind] = field.value;
      else mixed = true;
    });
    box.querySelector("input[name=seen]").value = JSON.stringify(seen);
    var note = box.querySelector("[data-mixed]");
    if (note) note.hidden = !mixed;
    var own = picked.length && picked.every(function (r) { return r.getAttribute("data-wid") && !r.getAttribute("data-uses"); });
    box.querySelector("input[name=mode][value=" + (own ? "own" : "defaults") + "]").checked = true;
  }
  function listFill(box, picked) {
    var pick = box.querySelector("select[name=list]"), typed = box.querySelector("input[name=new_list]");
    if (!pick) return;
    var lists = picked.map(function (r) { return r.getAttribute("data-list") || ""; });
    var out = pick.querySelector("option[value='-']");
    if (out) out.hidden = out.disabled = !lists.some(Boolean);
    pick.value = lists.every(function (l) { return l === lists[0]; }) ? lists[0] : "";
    if (pick.selectedIndex < 0) pick.value = "";
    if (typed) typed.value = "";
    var moves = lists.length === 1 && lists[0], title = box.querySelector("h2");
    box.setAttribute("data-go", moves ? "Move to list" : "Add to list");
    if (title) title.textContent = box.getAttribute("data-go");
    listShow(box);
  }
  function listShow(box) {
    var pick = box.querySelector("select[name=list]"), typed = box.querySelector("input[name=new_list]");
    var go = box.querySelector("button[type=submit]");
    pick.required = !(typed && typed.value.trim());
    if (!go) return;
    var words = go.querySelector("[data-words]") || go;
    var out = pick.required && pick.value === "-";
    words.textContent = out ? pick.options[pick.selectedIndex].textContent : box.getAttribute("data-go") || "Add to list";
  }
  var listBox = document.getElementById("bn-list");
  if (listBox) ["change", "input"].forEach(function (on) { listBox.addEventListener(on, function () { listShow(listBox); }); });
  function openBox(kind, picked, from) {
    var box = document.getElementById("bn-" + kind);
    if (!box || !picked.length) return;
    var form = box.querySelector("form");
    if (form) fill(form, picked);
    box.querySelectorAll(".bn-count").forEach(function (p) { p.textContent = describe(kind, picked); });
    sayOne(box, picked.length === 1);
    if (kind === "alerts") { alertsFill(box, picked); alertsShow(box); }
    if (kind === "list") listFill(box, picked);
    if (Box && Box.openElement) Box.openElement(box, { returnFocus: from || null });
  }
  function post(action, picked) {
    var f = document.createElement("form");
    f.method = "post";
    f.action = "/binder";
    var add = function (k, v) { var i = document.createElement("input"); i.type = "hidden"; i.name = k; i.value = v; f.appendChild(i); };
    add("csrf", root.getAttribute("data-csrf") || "");
    add("action", action);
    var number = root.querySelector("input[name=save_id]");
    if (number) add("save_id", number.value);
    add("back", back());
    add("keys", picked.map(function (r) { return r.getAttribute("data-key"); }).join(" "));
    document.body.appendChild(f);
    f.submit();
  }
  function act(kind, picked, from) {
    if (kind === "watch" || kind === "unwatch") post(kind, picked);
    else openBox(kind, picked, from);
  }
  if (bar) bar.addEventListener("click", function (e) {
    var b = e.target.closest("[data-bulk]");
    if (!b) return;
    var kind = b.getAttribute("data-bulk");
    var dd = b.closest("details");
    if (dd) dd.open = false;
    if (kind === "all") {
      tickAll();
      var rest = main.querySelector(".bn-more a[data-from]");
      if (rest) load(rest, true);
      return;
    }
    act(kind, ticked(), b);
  });

  function alertsShow(box) {
    var own = box.querySelector("input[name=mode][value=own]");
    var fields = box.querySelector(".bn-own");
    if (fields) fields.hidden = !(own && own.checked);
    var ex = box.querySelector(".bn-example");
    if (!ex) return;
    if (!own || !own.checked) { ex.textContent = ""; return; }
    var num = function (n) { var v = parseFloat((box.querySelector("input[name=" + n + "]") || {}).value); return v > 0 ? v : null; };
    var floor = parseFloat(root.getAttribute("data-floor") || "0") || 0;
    var added = 10, drop = num("alert_drop"), rise = num("alert_rise"), said = [];
    if (drop !== null) { var u = Math.min(added * (1 - drop / 100), added - floor); if (u > 0) said.push("under\u00a0" + money(u)); }
    var below = num("alert_below"), above = num("alert_above"), over = [];
    if (below !== null) said = ["under\u00a0" + money(said.length ? Math.max(u, below) : below)];
    if (rise !== null) over.push(Math.max(added * (1 + rise / 100), added + floor));
    if (above !== null) over.push(above);
    if (over.length) said.push("over\u00a0" + money(Math.min.apply(Math, over)));
    if (!said.length && num("alert_pct") !== null) { ex.textContent = ""; return; }
    ex.textContent = "A card added at " + money(added) + ": " + (said.length ? "alert " + said.join(" or ") + "." : "no alert.");
  }
  var alertsBox = document.getElementById("bn-alerts");
  if (alertsBox) {
    alertsBox.addEventListener("change", function () { alertsShow(alertsBox); });
    alertsBox.addEventListener("input", function () { alertsShow(alertsBox); });
    alertsShow(alertsBox);
  }

  function button(text, fn, look, mark) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "btn" + (look ? " " + look : "");
    if (mark && window.MtgMenu) b.appendChild(window.MtgMenu.icon(mark));
    b.appendChild(document.createTextNode(text));
    b.addEventListener("click", function () { if (window.MtgCardView) window.MtgCardView.close(); fn(b); });
    return b;
  }
  root.addEventListener("click", function (e) {
    var open = e.target.closest(".bn-open");
    if (!open) return;
    var row = open.closest(".bn-row");
    if (!row) return;
    if (selecting()) {
      var t = row.querySelector(".bn-tick");
      if (t) { t.checked = !t.checked; row.classList.toggle("on", t.checked); count(); }
      return;
    }
    if (!window.MtgCardView) return;
    var acts = [];
    if (row.getAttribute("data-wid")) {
      acts.push(button("Price alert…", function () { openBox("alerts", [row], open); }, "", "bell"));
    }
    acts.push(button(row.getAttribute("data-list") ? "Move to list…" : "Add to list…", function () { openBox("list", [row], open); }, "", row.getAttribute("data-list") ? "moveto" : "list"));
    if (row.getAttribute("data-wid")) acts.push(button("Stop watching", function () { post("unwatch", [row]); }, "btn-outline-danger", "eye-off"));
    else if (row.getAttribute("data-sid")) acts.push(button("Watch", function () { post("watch", [row]); }, "", "eye"));
    window.MtgCardView.open(window.MtgCardView.fromElement(row), acts);
  });

  function ridsOf(row) {
    try { return JSON.parse(row.getAttribute("data-rids") || "[]").map(function (line) { return parseInt(line, 10); }); } catch (e) { return []; }
  }
  var stopped = root.querySelector("[data-left]"), leftOver = stopped ? JSON.parse(stopped.getAttribute("data-left")).map(function (line) { return parseInt(line, 10); }) : [];
  function tickLeft() {
    if (!leftOver.length) return;
    rows().forEach(function (r) {
      var mine = ridsOf(r), t = r.querySelector(".bn-tick");
      if (!t || !mine.some(function (rid) { return leftOver.indexOf(rid) >= 0; })) return;
      t.checked = true;
      r.classList.add("on");
      leftOver = leftOver.filter(function (rid) { return mine.indexOf(rid) < 0; });
    });
    setSelecting(true);
    var more = leftOver.length ? main.querySelector(".bn-more a[data-from]") : null;
    if (more) more.click();
    else leftOver = [];
  }
  if (main) main.addEventListener("click", function (e) {
    var a = e.target.closest(".bn-more a[data-from]");
    if (!a) return;
    e.preventDefault();
    load(a, false);
  });
  function load(a, all) {
    if (all) a.setAttribute("data-all", "1");
    if (a.getAttribute("aria-busy") === "true") return;
    a.setAttribute("aria-busy", "true");
    var u = new URL(a.href, location.href);
    u.searchParams.set("part", "rows");
    if (all) u.searchParams.set("rows", "all");
    fetch(u.toString(), { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw r;
      var left = parseInt(r.headers.get("X-More") || "0", 10) || 0;
      return r.text().then(function (html) { return { html: html, left: left }; });
    }).then(function (x) {
      var list = main.querySelector(".bn-rows");
      var before = list.children.length;
      list.insertAdjacentHTML("beforeend", x.html);
      var first = list.children[before];
      var from = parseInt(a.getAttribute("data-from"), 10) + (list.children.length - before);
      if (x.left > 0) {
        a.setAttribute("data-from", String(from));
        var next = new URL(a.href, location.href);
        next.searchParams.set("from", String(from));
        a.href = next.pathname + next.search;
        a.textContent = "Load " + Math.min(x.left, 60).toLocaleString("en-US") + " more";
        a.removeAttribute("aria-busy");
      } else {
        a.parentNode.remove();
      }
      var ticking = a.hasAttribute("data-all") && selecting();
      if (first && !leftOver.length && !all) { var f = first.querySelector(".bn-open"); if (f) f.focus(); }
      count();
      tickLeft();
      if (window.MtgLoadMore) window.MtgLoadMore.loaded();
      if (!ticking) { a.removeAttribute("data-all"); return; }
      tickAll();
      if (x.left > 0 && !all) { load(a, true); return; }
      a.removeAttribute("data-all");
      if (x.left > 0 && window.MtgMenu) window.MtgMenu.toast("The first " + plural(from, "card") + " of " + (from + x.left).toLocaleString("en-US") + " are selected.");
    }).catch(function (x) {
      a.removeAttribute("aria-busy");
      a.removeAttribute("data-all");
      if (window.MtgLoadMore) window.MtgLoadMore.failed(x);
    });
  }

  var reading = root.querySelector(".bn-reading"), asks = 0;
  function read() {
    fetch("/binder?part=reading", { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (d) {
        asks = 0;
        if (d.reading) { setTimeout(read, 2000); return; }
        if (!selecting() && !(Box && Box.current && Box.current()) && !(document.activeElement && document.activeElement.matches("input, select, textarea"))) { location.replace(back()); return; }
        reading.setAttribute("data-read", "1");
        reading.textContent = "Your binder was read. Reload the page to see its cards.";
      }).catch(function () { asks += 1; setTimeout(read, Math.min(15000, 2000 * (asks + 1))); });
  }
  if (reading) setTimeout(read, 1000);

  var Menu = window.MtgMenu;
  if (Menu) document.querySelectorAll(".bn-listmenu").forEach(function (listMenu) { Menu.bind(listMenu, {
    button: "summary",
    itemOf: function (n) { return n.closest("summary"); },
    open: function (opener, x, y) {
      var name = listMenu.getAttribute("data-name");
      var item = function (word, icon, id, look) {
        return Menu.item(word, icon, function () { Box.openElement(document.getElementById(id), { returnFocus: opener }); }, look);
      };
      Menu.open({ head: name, label: "List: " + name, focusBack: opener, items: [
        item("Rename list…", "edit", "bn-rename"), Menu.sep(), item("Delete list…", "trash", "bn-delete", { danger: true })
      ] }, x, y);
    }
  }); });

  count();
  tickLeft();
})();
