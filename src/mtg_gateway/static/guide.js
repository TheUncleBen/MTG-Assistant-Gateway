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
    var NOT_SEARCHED = "the guide could not be searched";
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
      var low = h.snippet.toLowerCase(), from = 0, at;
      while (h.word && (at = low.indexOf(h.word, from)) >= 0) {
        snip.appendChild(document.createTextNode(h.snippet.slice(from, at)));
        from = at + h.word.length;
        var mark = document.createElement("mark"); mark.textContent = h.snippet.slice(at, from);
        snip.appendChild(mark);
      }
      snip.appendChild(document.createTextNode(h.snippet.slice(from)));
      a.appendChild(t); a.appendChild(w); a.appendChild(snip);
      li.appendChild(a);
      return li;
    }
    function show(d) {
      results.textContent = "";
      var hits = d && d.hits ? d.hits : [];
      hits.forEach(function (h) { results.appendChild(row(h)); });
      results.hidden = !hits.length;
      results.scrollTop = 0;
      if (fixed) fixed.hidden = true;
      status.textContent = hits.length
        ? hits.length + " topic" + (hits.length === 1 ? " matches" : "s match")
        : "Nothing in the guide matches that.";
    }
    function notSearched(d) {
      var said = window.MtgFetch.problem(d, NOT_SEARCHED);
      clear();
      if (fixed) fixed.hidden = true;
      status.textContent = said.signedOut ? said.text
        : said.noConnection ? said.text + " Try again." : "The guide could not be searched. Try again.";
      said.actions.forEach(function (a) { status.appendChild(document.createTextNode(" ")); status.appendChild(a); });
    }
    function lookup() {
      var q = input.value.trim();
      if (!q) { clear(); return; }
      var mine = ++seq;
      window.MtgFetch.answer(src + "?q=" + encodeURIComponent(q), { reads: true, ownBusy: true, what: NOT_SEARCHED }).then(function (d) {
        if (mine !== seq) return;
        if (d.ok) show(d); else notSearched(d);
      });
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
    results.addEventListener("focusin", function (e) {
      if (!e.target.matches(":focus-visible") || !/auto|scroll/.test(getComputedStyle(results).overflowY)) return;
      var off = e.target.getBoundingClientRect().top - results.getBoundingClientRect().top - 24;
      if (off < 0 || e.target.offsetHeight > results.clientHeight - 48) results.scrollTop += off;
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
  if (drawer) {
    var fold = drawer.querySelector("summary"), was = null;
    function fit() {
      var beside = getComputedStyle(fold).display === "none";
      if (beside !== was) { was = beside; drawer.open = beside; }
    }
    fit();
    window.addEventListener("resize", fit);
    if (window.ResizeObserver) new ResizeObserver(fit).observe(drawer.parentElement);
  }

  var side = document.querySelector(".gside .gnav");
  if (side) {
    var found = document.querySelector(".gside .gresults");
    function edgesOf(e) {
      var over = e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY);
      e.classList.toggle("more-start", over && e.scrollTop > 0.5);
      e.classList.toggle("more-end", over && e.scrollTop + e.clientHeight < e.scrollHeight - 1);
    }
    function edges() { edgesOf(side); if (found) edgesOf(found); }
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
    if (found) {
      found.addEventListener("scroll", edges, { passive: true });
      new MutationObserver(edges).observe(found, { childList: true, attributes: true, attributeFilter: ["hidden"] });
    }
    window.addEventListener("resize", fitSide);
    if (window.ResizeObserver) {
      var sizes = new ResizeObserver(fitSide);
      sizes.observe(side);
      Array.prototype.forEach.call(side.children, function (c) { sizes.observe(c); });
    } else fitSide();
  }

  var totop = document.querySelector(".gtop");
  if (totop) {
    var seen = false, narrow = window.matchMedia("(max-width:599.98px)"), edge = window.scrollY, rising = false;
    function onScroll() {
      var most = document.documentElement.scrollHeight - window.innerHeight;
      var y = Math.max(0, Math.min(window.scrollY, most));
      edge = rising ? Math.min(edge, y) : Math.max(edge, y);
      if (Math.abs(y - edge) >= 24) { rising = y < edge; edge = y; }
      var want = y > window.innerHeight && (rising || !narrow.matches);
      if (want !== seen) { seen = want; totop.classList.toggle("hide", !want); }
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }
})();
