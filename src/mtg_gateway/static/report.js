"use strict";
(function () {
  var wait = document.querySelector("[data-changes-url]");
  if (wait) {
    fetch(wait.getAttribute("data-changes-url"), { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString("<div>" + html + "</div>", "text/html");
        var fresh = doc.body.firstChild.firstElementChild;
        if (fresh) wait.replaceWith(document.importNode(fresh, true)); else wait.remove();
      })
      .catch(function () { wait.remove(); });
  }
})();
(function () {
  var page = document.querySelector(".rv-page");
  var heads = page ? page.querySelectorAll(".ig-info > summary") : [];
  if (!heads.length || !window.ResizeObserver) return;
  var seen = "", due = false;
  function place() {
    due = false;
    var open = Array.prototype.filter.call(heads, function (h) { return h.getClientRects().length; });
    var now = open.map(function (h) { return h.clientWidth + " " + getComputedStyle(h).fontSize; }).join();
    if (now === seen) return;
    seen = now;
    page.classList.remove("meta-below");
    var below = open.some(function (h) {
      var count = h.querySelector(".n").getBoundingClientRect(), more = h.querySelector(".disc").getBoundingClientRect();
      return more.top >= count.bottom - 3;
    });
    if (below) page.classList.add("meta-below");
  }
  function later() {
    if (due) return;
    due = true;
    requestAnimationFrame(place);
  }
  var sizes = new ResizeObserver(later);
  Array.prototype.forEach.call(heads, function (h) { sizes.observe(h); });
  if (document.fonts) document.fonts.ready.then(function () { seen = ""; later(); });
})();
(function () {
  var Menu = window.MtgMenu, Card = window.MtgCardMenu;
  if (!Menu || !Card) return;
  var enc = encodeURIComponent;

  function rowOf(node) {
    var tr = node && node.closest ? node.closest(".rv-cards .tr[data-card]") : null;
    return tr && !tr.closest(".ctxmenu, .mtgbox, .cardview") ? tr : null;
  }
  function openCard(name, row) {
    var View = window.MtgCardView;
    if (View && View.openRead) {
      var sub = row.querySelector(".title .s");
      var search = document.createElement("a");
      search.className = "btn";
      search.href = "/cards?q=" + enc(name);
      search.append(Card.icon("search"), " Search cards");
      View.openRead({ name: name, img: "", type: sub ? sub.textContent : "" }, [search]);
      return;
    }
    Menu.whenClosed(function () { location.href = "/cards?q=" + enc(name); });
  }
  function openRowMenu(row, x, y) {
    var name = row.getAttribute("data-card");
    Card.open({
      name: name,
      onOpen: function () { openCard(name, row); },
      addHref: "/cards?q=" + enc(name),
      collect: true,
      watch: Card.enabled() ? { watched: false, onWatch: function () { Card.watch({ name: name }, { was: false }).catch(function () {}); } } : null,
      focusBack: row
    }, x, y);
  }
  Menu.bind(document, {
    itemOf: rowOf,
    skip: "a",
    button: ".rv-cards .kebab",
    open: openRowMenu
  });
  document.addEventListener("click", function (e) {
    var row = rowOf(e.target);
    if (!row || e.defaultPrevented || e.target.closest(".kebab, a, button")) return;
    e.preventDefault();
    openCard(row.getAttribute("data-card"), row);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    var row = rowOf(e.target);
    if (!row || e.target !== row) return;
    e.preventDefault();
    openCard(row.getAttribute("data-card"), row);
  });

})();
