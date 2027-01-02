(function () {
  "use strict";
  var forms = document.querySelectorAll("form.wform");
  for (var f = 0; f < forms.length; f++) wire(forms[f]);

  document.addEventListener("mtg:rejected", function (e) {
    var pid = e.detail && e.detail.proposal_id;
    if (!pid) return;
    var sel = "form.wform input[name=pick][value='" + (window.CSS && CSS.escape ? CSS.escape(pid) : pid) + "']";
    var pick = document.querySelector(sel);
    var row = pick ? pick.closest("li.wrow") : null;
    if (!row) return;
    var form = pick.form;
    row.parentNode.removeChild(row);
    var left = form ? form.querySelectorAll("li.wrow").length : 0;
    var nb = form && form.classList.contains("ybox") ? document.querySelector(".banner .soc.prop .nb") : null;
    if (nb) {
      if (left) nb.textContent = String(left);
      else { var said = nb.nextElementSibling; nb.remove(); if (said) said.remove(); }
    }
    if (form) form.dispatchEvent(new Event("change", { bubbles: true }));
  });

  var table = document.querySelector(".pr-table"), seen = "", due = false;
  function place() {
    due = false;
    var cs = getComputedStyle(table), subs = table.querySelectorAll(".tr .sub");
    var now = [table.clientWidth, cs.fontSize, subs.length].join(" ");
    if (now === seen || !table.clientWidth) return;
    seen = now;
    var was = table.classList.contains("when-below");
    if (was) table.classList.remove("when-below");
    var below = Array.prototype.some.call(subs, function (s) {
      var when = s.querySelector(":scope > .ui-when"), who = when && when.previousElementSibling;
      if (!who || !who.getClientRects().length) return false;
      return when.getBoundingClientRect().top >= who.getBoundingClientRect().bottom - 3;
    });
    if (below) table.classList.add("when-below");
  }
  function later() {
    if (due) return;
    due = true;
    requestAnimationFrame(place);
  }
  if (table && window.ResizeObserver) {
    new ResizeObserver(later).observe(table);
    if (document.fonts) document.fonts.ready.then(function () { seen = ""; later(); });
  }

  function wire(form) {
    var bar = form.querySelector(".wbar, .ui-bar");
    if (!bar) return;
    var count = bar.querySelector(".count");
    var clear = bar.querySelector("button.clear");
    var acts = bar.querySelectorAll("button[name=action]");

    function picks() {
      return form.querySelectorAll("input[name=pick]");
    }

    function update() {
      var all = picks();
      var n = 0;
      for (var i = 0; i < all.length; i++) if (all[i].checked) n++;
      var decks = {};
      for (var d = 0; d < all.length; d++) {
        var row = all[d].closest(".tr");
        if (row) row.classList.toggle("sel", all[d].checked);
        var g = all[d].getAttribute("data-group");
        if (all[d].checked && g && g !== "untied") decks[g] = 1;
      }
      var nd = Object.keys(decks).length;
      for (var j = 0; j < acts.length; j++) {
        var long = acts[j].hasAttribute("data-long");
        var short = acts[j].getAttribute("data-label") + (n ? " " + n : "");
        acts[j].textContent = short;
        if (long && n) {
          var h = acts[j].offsetHeight;
          acts[j].textContent = short + (n === 1 ? " change" : " changes");
          if (acts[j].offsetHeight > h + 2) acts[j].textContent = short;
        }
        acts[j].disabled = n === 0;
      }
      if (n) bar.removeAttribute("data-none");
      else bar.setAttribute("data-none", "");
      var on = n && bar.classList.contains("ui-bar") && nd ? " on " + nd + (nd === 1 ? " deck" : " decks") : "";
      if (count) count.textContent = n ? n + " checked" + on : "Check the changes to apply or reject";
      if (clear) clear.hidden = n === 0;
      var boxes = form.querySelectorAll("input.all[data-all]");
      for (var k = 0; k < boxes.length; k++) {
        var mine = rowsOf(boxes[k].getAttribute("data-all"));
        var on = 0;
        for (var m = 0; m < mine.length; m++) if (mine[m].checked) on++;
        boxes[k].checked = mine.length > 0 && on === mine.length;
        boxes[k].indeterminate = on > 0 && on < mine.length;
      }
    }

    function rowsOf(group) {
      var out = [];
      var all = picks();
      for (var i = 0; i < all.length; i++) if (group === "*" || all[i].getAttribute("data-group") === group) out.push(all[i]);
      return out;
    }

    form.addEventListener("change", function (e) {
      var t = e.target;
      if (t && t.classList && t.classList.contains("all")) {
        var mine = rowsOf(t.getAttribute("data-all"));
        for (var i = 0; i < mine.length; i++) mine[i].checked = t.checked;
      }
      update();
    });
    if (clear) {
      clear.addEventListener("click", function () {
        var all = form.querySelectorAll("input[type=checkbox]");
        for (var i = 0; i < all.length; i++) {
          all[i].checked = false;
          all[i].indeterminate = false;
        }
        update();
      });
    }
    var apply = bar.querySelector("button[name=action][value=apply]");
    if (apply && window.MtgBox && window.MtgGuard && window.fetch && window.FormData && window.URLSearchParams) {
      apply.setAttribute("data-asks", "1");
      apply.addEventListener("click", function (e) {
        if (e.defaultPrevented || apply.disabled) return;
        e.preventDefault();
        var body = new URLSearchParams(new FormData(form));
        body.set("action", "apply");
        body.set("box", "1");
        apply.disabled = true;
        apply.setAttribute("data-busy", "");
        var done = function () { apply.removeAttribute("data-busy"); update(); };
        fetch(form.getAttribute("action") || "/proposals/select", {
          method: "POST", body: body, credentials: "same-origin", headers: { Accept: "application/json" }
        }).then(function (r) { return r.json(); }).then(function (out) {
          if (!out || !out.ok || !out.box) {
            if (out && out.message) { done(); alertNote(out.message); return; }
            return fallback();
          }
          var old = document.getElementById("apply-box");
          if (old) old.remove();
          var holder = document.createElement("div");
          holder.innerHTML = out.box;
          var box = holder.firstElementChild;
          document.body.appendChild(box);
          window.MtgBox.openElement(box, { returnFocus: apply });
          window.MtgGuard.restart();
          done();
        }).catch(function () { fallback(); });
      });
    }
    function fallback() {
      var act = document.createElement("input");
      act.type = "hidden"; act.name = "action"; act.value = "apply";
      form.appendChild(act);
      form.submit();
    }
    function alertNote(text) {
      var note = bar.querySelector(".boxnote") || document.createElement("p");
      note.className = "notice error boxnote";
      note.setAttribute("role", "alert");
      note.textContent = text;
      if (!note.parentNode) bar.appendChild(note);
    }
    var reject = bar.querySelector("button[name=action][value=reject]");
    var asking = null;
    if (reject && window.MtgBox) {
      reject.setAttribute("data-asks", "1");
      reject.addEventListener("click", function (e) {
        if (e.defaultPrevented || reject.disabled || form.querySelector("input[name=sure]")) return;
        e.preventDefault();
        var n = 0, all = picks(), fromApp = false;
        for (var i = 0; i < all.length; i++) {
          if (!all[i].checked) continue;
          n++;
          fromApp = fromApp || all[i].hasAttribute("data-app");
        }
        if (!n) return;
        var body = document.createElement("div");
        var note = document.createElement("p");
        note.textContent = "Nothing is sent to Archidekt. A rejected change can't be brought back; it would have to be proposed again.";
        body.appendChild(note);
        var lab = document.createElement("label");
        lab.className = "reason";
        lab.setAttribute("for", "reject-reason");
        lab.textContent = "Reason (optional)";
        var why = document.createElement("textarea");
        why.id = "reject-reason";
        why.name = "reason";
        why.rows = 2;
        why.maxLength = 500;
        if (fromApp) why.placeholder = "Your assistant sees this";
        lab.appendChild(why);
        body.appendChild(lab);
        asking = window.MtgBox.confirm({
          title: n === 1 ? "Reject this change?" : "Reject " + n + " changes?",
          body: body,
          ok: n === 1 ? "Reject" : "Reject " + n,
          cancel: n === 1 ? "Keep it" : "Keep them",
          danger: true,
          returnFocus: reject,
          focus: "cancel",
          onClose: function () { asking = null; },
          onOk: function (box) {
            var sure = document.createElement("input");
            sure.type = "hidden";
            sure.name = "sure";
            sure.value = "1";
            form.appendChild(sure);
            var reason = document.createElement("input");
            reason.type = "hidden";
            reason.name = "reason";
            reason.value = why.value.trim();
            form.appendChild(reason);
            var act = document.createElement("input");
            act.type = "hidden";
            act.name = "action";
            act.value = "reject";
            form.appendChild(act);
            box.busy(true);
            form.submit();
            return true;
          }
        });
      });
    }
    window.addEventListener("pageshow", function () {
      var left = form.querySelectorAll("input[name=sure], input[name=reason], input[type=hidden][name=action]");
      for (var i = 0; i < left.length; i++) left[i].remove();
      if (asking) asking.close();
      if (apply) apply.removeAttribute("data-busy");
      update();
      setTimeout(update, 0);
    });
    update();
  }
})();
