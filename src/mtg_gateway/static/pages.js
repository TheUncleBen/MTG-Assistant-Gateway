(function () {
  "use strict";
  if (location.pathname === "/account" && location.hash.length > 1 && document.querySelector(".yhub"))
    location.replace("/account/details" + location.hash);
  var list = document.querySelector(".ydetails[data-section-pages]");
  if (list && location.pathname === "/account/details" && location.hash.length > 1) {
    var part = location.hash.slice(1), pages = {};
    try { pages = JSON.parse(list.getAttribute("data-section-pages")) || {}; } catch (e) { pages = {}; }
    if (pages[part]) location.replace(pages[part] + location.hash);
  }
  document.addEventListener("click", function (e) {
    var a = e.target && e.target.closest ? e.target.closest("[data-history-back]") : null;
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    if (window.history.length > 1) {
      e.preventDefault();
      window.history.back();
    }
  });
  function gate(btn) {
    var box = document.getElementById(btn.getAttribute("data-enabled-by"));
    if (!box) return;
    var sync = function () { btn.disabled = !box.checked; };
    box.addEventListener("change", sync);
    sync();
  }
  var gated = document.querySelectorAll("[data-enabled-by]");
  for (var i = 0; i < gated.length; i++) gate(gated[i]);
  document.addEventListener("submit", function (e) {
    var form = e.target, btn = e.submitter;
    if (!form || !window.fetch || e.defaultPrevented) return;
    var action = form.getAttribute("action");
    if (action !== "/theme" && action !== "/layout") return;
    if (form.getAttribute("data-sent") || !btn || !btn.name) return;
    e.preventDefault();
    var data = new URLSearchParams(new FormData(form));
    data.set(btn.name, btn.value);
    fetch(action, { method: "POST", body: data, credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.ok) throw new Error("not saved");
        location.replace(location.pathname + location.search);
      })
      .catch(function () {
        var keep = document.createElement("input");
        keep.type = "hidden"; keep.name = btn.name; keep.value = btn.value;
        form.appendChild(keep);
        form.setAttribute("data-sent", "1");
        form.submit();
      });
  });
})();
