"use strict";
(function () {
  var form = document.getElementById("npf");
  if (!form) return;
  var box = form.closest(".ui-box");
  var name = form.querySelector("#np-name"), kw = form.querySelector("#np-kw");
  var count = document.getElementById("np-name-c");
  function say(text) {
    var b = window.MtgBox && window.MtgBox.current();
    if (b && b.panel === box) { b.note(text, true); return; }
    var n = box.querySelector(".boxnote");
    if (n) { n.hidden = !text; n.textContent = text; }
  }
  function recount() { if (count && name) count.textContent = name.value.length + "\u00a0/\u00a0120"; }
  if (name) name.addEventListener("input", recount);
  recount();
  form.addEventListener("submit", function (e) {
    var bad = name && !name.value.trim() ? "Give the package a name." : kw && !kw.value.trim() ? "Give it at least one keyword." : "";
    if (bad) {
      e.preventDefault();
      var at = name && !name.value.trim() ? name : kw, b = window.MtgBox && window.MtgBox.current();
      if (b && b.panel === box) b.fieldError(at, bad); else { say(bad); at.focus(); }
      return;
    }
    say("");
    var go = document.querySelector("[form=npf][data-busy-label]");
    if (go && !go.hasAttribute("aria-busy")) {
      if (window.MtgHold) window.MtgHold(go);
      go.setAttribute("aria-busy", "true");
      go.disabled = true;
      var node = null;
      for (var i = go.childNodes.length - 1; i >= 0; i--) if (go.childNodes[i].nodeType === 3 && go.childNodes[i].textContent.trim()) { node = go.childNodes[i]; break; }
      if (node) node.textContent = " " + go.getAttribute("data-busy-label");
    }
  });
})();
