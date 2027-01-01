(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var form = $("#searchform");
  var main = $("main");
  if (!form || !main) return;

  function columns(list) {
    if (list.classList.contains("list")) return 3;
    var cols = getComputedStyle(list).gridTemplateColumns.split(" ").filter(Boolean).length;
    return cols || 1;
  }
  function fit() {
    $$(".pre-grp").forEach(function (g) {
      var list = $("ul.decklist", g), b = $(".pre-all", g);
      if (!list || !b) return;
      var shown = $$("li:not([hidden])", list).length;
      b.hidden = !(g.classList.contains("open") || shown > columns(list));
    });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".pre-all") : null;
    if (!b) return;
    var g = b.closest(".pre-grp");
    var open = !g.classList.contains("open");
    g.classList.toggle("open", open);
    b.setAttribute("aria-expanded", open ? "true" : "false");
    b.textContent = open ? "Show fewer" : "Show all " + (b.getAttribute("data-n") || "");
    if (!open) g.scrollIntoView({ block: "nearest" });
  });
  window.addEventListener("resize", fit);
  fit();

  var q = $("#pre-q", form), count = $("#pre-count"), timer = null, ctrl = null;
  function area() { return $(".pre-grp") ? $(".pre-grp").parentNode : main; }
  function replace(d) {
    var old = $$(".pre-grp, .pre-none, .loadmore", main);
    var where = old.length ? old[0] : null;
    var tmp = document.createElement("div");
    tmp.innerHTML = d.html || "";
    old.forEach(function (n) { n.remove(); });
    var parent = where ? area() : main;
    while (tmp.firstChild) parent.appendChild(tmp.firstChild);
    if (count && d.count) count.textContent = d.count;
    fit();
  }
  function params() {
    var out = new URLSearchParams(new FormData(form));
    out.delete("sets"); out.delete("offset");
    return out;
  }
  var NOT_LOOKED_UP = "the precons could not be looked up";
  function notFound(x) {
    main.removeAttribute("aria-busy");
    var p = document.createElement("p"), box = document.createElement("div");
    p.className = "notice error pre-none";
    p.setAttribute("role", "alert");
    var said = window.MtgFetch ? window.MtgFetch.problem(x, NOT_LOOKED_UP) : { text: "No connection; " + NOT_LOOKED_UP + ".", actions: [] };
    p.textContent = said.text + (/Try again\.$/.test(said.text) || said.actions.length ? "" : " Try again.");
    said.actions.forEach(function (a) { p.appendChild(document.createTextNode(" ")); p.appendChild(a); });
    box.appendChild(p);
    replace({ html: box.innerHTML });
    if (count) count.textContent = "";
  }
  function refetch() {
    if (ctrl) ctrl.abort();
    ctrl = window.AbortController ? new AbortController() : null;
    var p = params();
    fetch("/precons/api/sets?" + p.toString(), { credentials: "same-origin", headers: { Accept: "application/json" }, signal: ctrl ? ctrl.signal : undefined })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || !d.ok) { notFound(d); return; }
        main.removeAttribute("aria-busy");
        replace(d);
        if (window.MtgLoadMore) window.MtgLoadMore.reset();
        var url = "/precons" + (p.toString() ? "?" + p.toString() : "");
        var P = window.MtgSearchPanel;
        if (P && P.address) P.address(url); else if (window.history && history.replaceState) history.replaceState(history.state, "", url);
      })
      .catch(function (e) {
        if (e && e.name === "AbortError") return;
        notFound(e instanceof TypeError && window.MtgFetch ? window.MtgFetch.noConnectionError(NOT_LOOKED_UP) : null);
      });
  }
  if (q) q.addEventListener("input", function () {
    clearTimeout(timer);
    main.setAttribute("aria-busy", "true");
    timer = setTimeout(refetch, 250);
  });

  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest(".loadmore [data-load-more]") : null;
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault();
    if (a.getAttribute("aria-busy") === "true") return;
    var wrap = a.closest(".loadmore");
    var href = a.getAttribute("href").replace(/^\/precons(\?|$)/, "/precons/api/sets$1");
    a.setAttribute("aria-busy", "true");
    fetch(href, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!wrap.isConnected) return;
        if (!d || !d.ok) throw new Error("failed");
        var tmp = document.createElement("div");
        tmp.innerHTML = d.html || "";
        var more = $(".loadmore", tmp);
        if (more) more.remove();
        var before = wrap;
        var first = tmp.firstElementChild;
        var have = $$(".pre-grp", main).length;
        var groups = $$(".pre-grp", tmp);
        if (groups.length > have) {
          groups.slice(have).forEach(function (g) { before.parentNode.insertBefore(g, before); });
        } else if (first && first.matches("section.pre-grp")) {
          var list = $(".pre-grp ul.decklist", main), add = $("ul.decklist", first);
          if (list && add) $$("li", add).forEach(function (li) { list.appendChild(li); });
        }
        if (more) wrap.parentNode.replaceChild(more, wrap); else wrap.remove();
        fit();
        if (window.MtgLoadMore) window.MtgLoadMore.loaded();
      })
      .catch(function (err) {
        if (!wrap.isConnected) return;
        a.removeAttribute("aria-busy");
        if (window.MtgLoadMore) window.MtgLoadMore.failed(err instanceof TypeError && window.MtgFetch ? window.MtgFetch.noConnectionError("nothing more could be loaded") : null);
        else {
          var p = $("p", wrap);
          if (!p) { p = document.createElement("p"); p.className = "muted"; wrap.appendChild(p); }
          p.textContent = "No connection; nothing more could be loaded. Try again.";
        }
      });
  });
})();
