"use strict";
(function () {
  var UNLOCK_MS = 1100;

  function strip(card) {
    ["form.guarded .choice, form.guarded .guard-hint, noscript, script, a.btn", "p:empty"].forEach(function (sel) {
      var gone = card.querySelectorAll(sel);
      for (var i = 0; i < gone.length; i++) gone[i].parentNode.removeChild(gone[i]);
    });
    var h = card.querySelector("h2");
    if (h) { var p = document.createElement("p"); p.className = "deck"; p.innerHTML = "<strong></strong>"; p.firstChild.textContent = h.textContent; h.parentNode.replaceChild(p, h); }
    card.removeAttribute("id");
    card.className = "undo-look";
    return card;
  }

  function open(form) {
    var body = new URLSearchParams(new FormData(form));
    var opener = form.querySelector("button");
    var busyBefore = opener && opener.disabled;
    if (opener) opener.disabled = true;
    fetch(form.getAttribute("action") || location.href, {
      method: "POST", body: body, credentials: "same-origin",
      headers: { "X-Requested-With": "fetch", "Content-Type": "application/x-www-form-urlencoded" }
    }).then(function (r) {
      if (!r.ok || r.redirected) throw new Error("no preview");
      return r.text();
    }).then(function (html) {
      var doc = new DOMParser().parseFromString(html, "text/html");
      var card = doc.getElementById("undo-confirm");
      if (!card || !window.MtgBox) throw new Error("no preview");
      var lock = card.querySelector(".guard-hint svg");
      var node = document.importNode(strip(card), true);
      var guarded = node.querySelector("form.guarded");
      var actions = [window.MtgBox.button(guarded ? "Not now" : "Close", "btn", null, { cancel: true })];
      if (guarded) {
        var ok = window.MtgBox.button("Undo: put the deck back", "primary", function () {
          var act = document.createElement("input");
          act.type = "hidden"; act.name = "action"; act.value = "undo";
          guarded.appendChild(act);
          ok.disabled = true;
          guarded.submit();
        });
        ok.disabled = true;
        ok.setAttribute("data-gate-off", "");
        var hint = document.createElement("p");
        hint.id = "undo-lock";
        hint.className = "muted small guard-hint";
        if (lock) hint.appendChild(document.importNode(lock, true));
        var words = document.createElement("span");
        words.className = "t";
        words.textContent = "Locked for a moment: it opens by itself.";
        hint.appendChild(words);
        node.appendChild(hint);
        ok.setAttribute("aria-describedby", hint.id);
        setTimeout(function () {
          ok.disabled = false;
          ok.removeAttribute("data-gate-off");
          ok.removeAttribute("aria-describedby");
          hint.style.visibility = "hidden";
        }, UNLOCK_MS);
        actions.push(ok);
      }
      window.MtgBox.open({ title: "Undo this change?", body: node, actions: actions, wide: "brief", returnFocus: opener });
    }).catch(function () {
      form.removeAttribute("data-undo-box");
      form.submit();
    }).finally(function () {
      if (opener) opener.disabled = !!busyBefore;
    });
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form || !form.hasAttribute || !form.hasAttribute("data-undo-box")) return;
    if (!window.fetch || !window.DOMParser || !window.MtgBox) return;
    e.preventDefault();
    open(form);
  });
})();
