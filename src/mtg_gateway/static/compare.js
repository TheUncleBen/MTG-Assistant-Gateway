(function () {
  "use strict";
  var tiles = document.querySelector(".ui-widgets");
  function levelLabels() {
    var all = Array.prototype.slice.call(tiles.querySelectorAll(":scope > .wdg > .lab")), rows = [];
    all.forEach(function (l) { l.style.removeProperty("--lab-h"); });
    all.forEach(function (l) {
      var r = l.getBoundingClientRect(), row = rows.filter(function (x) { return Math.abs(x.top - r.top) < 2; })[0];
      if (!row) rows.push(row = { top: r.top, high: 0, all: [] });
      row.high = Math.max(row.high, r.height);
      row.all.push(l);
    });
    rows.forEach(function (row) {
      row.all.forEach(function (l) { l.style.setProperty("--lab-h", row.high + "px"); });
    });
  }
  if (tiles && window.ResizeObserver) new ResizeObserver(levelLabels).observe(tiles);
  var paste = document.querySelector(".cmp-form details.fold");
  if (paste) {
    var other = document.getElementById("cmp-with"), list = paste.querySelector("textarea"), held = "";
    paste.addEventListener("toggle", function () {
      if (paste.open) {
        held = other.value || held;
        other.value = "";
      } else if (!list.value.trim() && !other.value) other.value = held;
    });
    other.addEventListener("input", function () {
      if (other.value.trim() && paste.open) paste.open = false;
    });
    list.addEventListener("input", function () {
      if (!list.value.trim() || !other.value) return;
      held = other.value;
      other.value = "";
    });
    list.form.addEventListener("submit", function () {
      if (!list.value.trim() && !other.value) other.value = held;
      list.disabled = !!other.value.trim();
    });
    window.addEventListener("pageshow", function () { list.disabled = false; });
  }
  var box = document.querySelector(".cmp-mine [data-pick-src]");
  if (box && typeof fetch === "function") {
    var head = document.querySelector(".cmp-mine [data-pick-head]");
    var done = function () { box.classList.remove("skeleton"); box.removeAttribute("aria-busy"); };
    fetch(box.getAttribute("data-pick-src"), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error(String(r.status))); })
      .then(function (data) {
        if (!data || !data.ok || typeof data.html !== "string") throw new Error("bad answer");
        done();
        if (data.html) { box.outerHTML = data.html; return; }
        if (head) head.remove();
        box.remove();
      })
      .catch(function () {
        done();
        box.textContent = "";
        var p = document.createElement("p");
        p.className = "ui-hint";
        p.textContent = "Your decks could not be read from Archidekt just now. ";
        var again = document.createElement("button");
        again.type = "button";
        again.className = "btn";
        again.textContent = "Try again";
        again.addEventListener("click", function () { window.location.reload(); });
        p.appendChild(again);
        box.appendChild(p);
      });
  }
  var CardView = window.MtgCardView;
  if (!CardView) return;
  document.addEventListener("click", function (e) {
    var node = e.target.closest ? e.target.closest(".cardlink[data-card]") : null;
    if (!node) return;
    e.preventDefault();
    CardView.open(CardView.fromElement(node), []);
  });
})();
