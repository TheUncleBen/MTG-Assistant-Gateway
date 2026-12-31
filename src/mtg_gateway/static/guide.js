(function () {
  "use strict";
  var anchors = document.getElementById("guide-anchors");
  if (anchors && location.hash.length > 1) {
    var map = {};
    try { map = JSON.parse(anchors.textContent || "{}") || {}; } catch (e) { map = {}; }
    var id = location.hash.slice(1), owner = map[id];
    if (owner) location.replace("/guide/" + owner + (owner === id ? "" : "#" + id));
  }

  var input = document.getElementById("guide-q");
  var status = document.getElementById("guide-status");
  var results = document.getElementById("guide-results");
  if (input && status && results && window.fetch) {
    var src = input.getAttribute("data-search") || "/guide/search.json";
    var timer = null, seq = 0;
    var fixed = document.querySelector(".gstatic");
    function clear() {
      seq++;
      if (timer) clearTimeout(timer);
      results.hidden = true;
      results.textContent = "";
      status.textContent = "";
      if (fixed) fixed.hidden = false;
    }
    function row(h) {
      var li = document.createElement("li"), a = document.createElement("a");
      a.href = h.href;
      var t = document.createElement("span"); t.className = "t"; t.textContent = h.title;
      var w = document.createElement("span"); w.className = "where"; w.textContent = h.part;
      var snip = document.createElement("span"); snip.className = "snip";
      var at = h.word ? h.snippet.toLowerCase().indexOf(h.word) : -1;
      if (at < 0) snip.textContent = h.snippet;
      else {
        snip.appendChild(document.createTextNode(h.snippet.slice(0, at)));
        var mark = document.createElement("mark"); mark.textContent = h.snippet.slice(at, at + h.word.length);
        snip.appendChild(mark);
        snip.appendChild(document.createTextNode(h.snippet.slice(at + h.word.length)));
      }
      a.appendChild(t); a.appendChild(w); a.appendChild(snip);
      li.appendChild(a);
      return li;
    }
    function show(d) {
      results.textContent = "";
      var hits = d && d.hits ? d.hits : [];
      hits.forEach(function (h) { results.appendChild(row(h)); });
      results.hidden = !hits.length;
      if (fixed) fixed.hidden = true;
      status.textContent = hits.length
        ? hits.length + " topic" + (hits.length === 1 ? " matches" : "s match")
        : "Nothing in the guide matches that.";
    }
    function lookup() {
      var q = input.value.trim();
      if (!q) { clear(); return; }
      var mine = ++seq;
      fetch(src + "?q=" + encodeURIComponent(q), { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (mine === seq && d && d.ok) show(d); })
        .catch(function () {  });
    }
    input.addEventListener("input", function () {
      seq++;
      if (timer) clearTimeout(timer);
      timer = setTimeout(lookup, 180);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { input.value = ""; clear(); }
      if (e.key === "ArrowDown" && !results.hidden) {
        var first = results.querySelector("a");
        if (first) { e.preventDefault(); first.focus(); }
      }
    });
    results.addEventListener("keydown", function (e) {
      var links = Array.prototype.slice.call(results.querySelectorAll("a"));
      var i = links.indexOf(document.activeElement);
      if (e.key === "ArrowDown" && i >= 0 && i + 1 < links.length) { e.preventDefault(); links[i + 1].focus(); }
      if (e.key === "ArrowUp" && i > 0) { e.preventDefault(); links[i - 1].focus(); }
      if (e.key === "ArrowUp" && i === 0) { e.preventDefault(); input.focus(); }
      if (e.key === "Escape") { input.focus(); input.value = ""; clear(); }
    });
  }

  var drawer = document.querySelector("details.gnav");
  if (drawer && window.matchMedia) {
    var wide = window.matchMedia("(min-width: 900px)");
    function fit() { drawer.open = wide.matches; }
    fit();
    if (wide.addEventListener) wide.addEventListener("change", fit);
  }

  var side = document.querySelector(".gside");
  if (side) {
    function edges() {
      var over = side.scrollHeight > side.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(side).overflowY);
      side.classList.toggle("more-start", over && side.scrollTop > 0.5);
      side.classList.toggle("more-end", over && side.scrollTop + side.clientHeight < side.scrollHeight - 1);
    }
    var FADE = 24, moved = false;
    var here = side.querySelector("a[aria-current=page]");
    function clearOfFades() {
      if (moved || !here || side.scrollHeight <= side.clientHeight + 1 || !/auto|scroll/.test(getComputedStyle(side).overflowY)) return;
      var box = side.getBoundingClientRect(), r = here.getBoundingClientRect();
      var top = r.top - box.top - side.clientTop, bottom = top + r.height;
      if (bottom > side.clientHeight - FADE) side.scrollTop += bottom - (side.clientHeight - FADE);
      else if (top < FADE) side.scrollTop -= FADE - top;
    }
    ["wheel", "touchmove", "keydown", "pointerdown", "focusin"].forEach(function (n) {
      side.addEventListener(n, function () { moved = true; }, { passive: true });
    });
    function fitSide() { clearOfFades(); edges(); }
    side.addEventListener("scroll", edges, { passive: true });
    window.addEventListener("resize", fitSide);
    if (window.ResizeObserver) {
      var sizes = new ResizeObserver(fitSide);
      sizes.observe(side);
      Array.prototype.forEach.call(side.children, function (c) { sizes.observe(c); });
    } else fitSide();
  }

  var totop = document.querySelector(".gtop");
  if (totop) {
    var seen = false;
    function onScroll() {
      var want = window.scrollY > window.innerHeight;
      if (want !== seen) { seen = want; totop.classList.toggle("hide", !want); }
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }
})();
