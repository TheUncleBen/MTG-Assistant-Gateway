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
  var Menu = window.MtgMenu, Card = window.MtgCardMenu;
  if (!Menu || !Card) return;
  var enc = encodeURIComponent;

  function rowOf(node) {
    var tr = node && node.closest ? node.closest(".rv-cards .tr[data-card]") : null;
    return tr && !tr.closest(".ctxmenu, .mtgbox, .cardview") ? tr : null;
  }
  function openCard(name, row) {
    var View = window.MtgCardView;
    if (View && View.open) {
      var sub = row.querySelector(".title .s");
      var base = { name: name, img: "", type: sub ? sub.textContent : "", loading: !!View.text };
      var search = document.createElement("a");
      search.className = "btn";
      search.href = "/cards?q=" + enc(name);
      search.textContent = "Search cards";
      View.open(base, [search]);
      if (View.text) View.text(name).then(function (t) {
        var card = {};
        Object.keys(base).forEach(function (k) { card[k] = base[k]; });
        if (t) Object.keys(t).forEach(function (k) { if (t[k] || k === "faces") card[k] = t[k]; });
        delete card.loading;
        View.update(card, [search]);
      });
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
