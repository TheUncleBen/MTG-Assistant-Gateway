(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var form = $("#searchform");
  if (!form) return;

  var nameBox = $("#s-name", form), under = $(".sp-name .under .uh", form) || $(".sp-name .under", form);
  var REF = /^\s*(?:(\d{1,12})|(?:https?:\/\/)?(?:www\.)?archidekt\.com\/decks\/(\d{1,12})(?:[/?#].*)?)\s*$/i;
  function deckRef(text) {
    var m = REF.exec(text || "");
    return m ? (m[1] || m[2]) : "";
  }
  var tpl = under ? under.innerHTML : "";
  function hintHtml(id) {
    if (tpl) {
      return tpl.replace(/Archidekt deck \d+/, "Archidekt deck " + id)
        .replace(/ref=\d+/, "ref=" + encodeURIComponent(id));
    }
    return "<div class='openhint'><span>Archidekt deck " + id + "</span>"
      + "<a class='btn btn-primary' href='/decks/open?ref=" + encodeURIComponent(id) + "'>Open this deck</a></div>";
  }
  function showHint() {
    if (!nameBox || !under) return;
    var id = deckRef(nameBox.value);
    if (!id) { under.innerHTML = ""; under.removeAttribute("data-ref"); return; }
    if (under.getAttribute("data-ref") === id) return;
    under.setAttribute("data-ref", id);
    under.innerHTML = hintHtml(id);
  }
  if (nameBox) {
    nameBox.addEventListener("input", showHint);
    form.addEventListener("submit", function (e) {
      var id = deckRef(nameBox.value);
      if (id && !/^\d+$/.test(nameBox.value.trim())) {
        e.preventDefault();
        location.href = "/decks/open?ref=" + encodeURIComponent(id);
      }
    });
  }

  var Panel = window.MtgSearchPanel;
  if (form.getAttribute("action") === "/search" && typeof fetch === "function" && window.history
      && typeof history.pushState === "function" && Panel && Panel.setForm) {
    var seq = 0, inflight = null, askedQ = null;
    function params() {
      var fd = new FormData(form), out = new URLSearchParams();
      fd.forEach(function (v, k) { if (k !== "page" && String(v) !== "") out.append(k, String(v)); });
      return out;
    }
    function setForm(p) { Panel.setForm(p); }
    function draw(url, push) {
      var mine = ++seq, results = $("#s-results");
      if (!results) { location.href = url; return; }
      var P0 = window.MtgSearchPanel, inPlace = !!(push && P0 && P0.isSheetOpen());
      if (inflight) { try { inflight.abort(); } catch (e) {  } }
      var ctl = typeof AbortController === "function" ? new AbortController() : null;
      inflight = ctl;
      var opts = { credentials: "same-origin", headers: { Accept: "text/html" } };
      if (ctl) opts.signal = ctl.signal;
      results.setAttribute("aria-busy", "true");
      fetch(url, opts)
        .then(function (r) { return r.ok ? r.text() : Promise.reject(new Error(String(r.status))); })
        .then(function (html) {
          if (mine !== seq) return;
          var doc = new DOMParser().parseFromString(html, "text/html");
          var fresh = $("#s-results", doc), count = $("#s-count", doc), own = $("#s-count");
          if (!fresh) throw new Error("no results");
          results.replaceWith(document.importNode(fresh, true));
          if (count && own) own.textContent = count.textContent;
          var bar = $(".rbar", form);
          if (bar) bar.classList.toggle("bare", !!$("#searchform .rbar.bare", doc));
          var P = window.MtgSearchPanel;
          if (push && P && (inPlace || P.isSheetOpen() || P.backPending())) P.address(url);
          else if (push) { history.pushState({ search: true }, "", url); if (P && P.showing) P.showing(); }
          if (window.MtgLoadMore) window.MtgLoadMore.reset();
          document.dispatchEvent(new CustomEvent("decks:loaded", { bubbles: true }));
        })
        .catch(function (err) {
          if (mine !== seq || (err && err.name === "AbortError")) return;
          location.href = url;
        });
    }
    form.addEventListener("submit", function (e) {
      if (e.defaultPrevented) return;
      e.preventDefault();
      var url = "/search?" + params().toString();
      var show = e.submitter && e.submitter.classList && e.submitter.classList.contains("sp-show");
      var P = window.MtgSearchPanel, q = params().toString(), changed = q !== askedQ;
      askedQ = q;
      if (show && P && P.isSheetOpen()) P.closeSheet(function () { if (changed) draw(url, true); });
      else draw(url, true);
    });
    function fromAddress() {
      setForm(new URLSearchParams(location.search));
      askedQ = params().toString();
      draw(location.pathname + location.search, false);
    }
    Panel.onAddress(fromAddress);
    askedQ = params().toString();
  }

  function countText(d, shownQuery, shown) {
    if (shownQuery.get("c") && shownQuery.get("cm") !== "atmost") {
      return shown + (shown === 1 ? " deck" : " decks");
    }
    if (typeof d.count !== "number") return "";
    return d.count >= 1000 ? "About " + d.count.toLocaleString() + " decks" : d.count + (d.count === 1 ? " deck" : " decks");
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest ? e.target.closest("#s-more [data-more]") : null;
    if (!btn || btn.disabled) return;
    var more = $("#s-more"), list = $("ul.decklist"), count = $("#s-count"), note = more && $("p", more);
    if (!more || !list) return;
    var qs = more.getAttribute("data-qs");
    var shownQuery = new URLSearchParams(qs === null ? location.search : qs);
    var page = parseInt(more.getAttribute("data-page") || "1", 10) + 1;
    var next = new URLSearchParams(shownQuery);
    next.set("page", String(page));
    btn.disabled = true;
    var saved = btn.textContent;
    btn.textContent = "Loading…";
    fetch("/search/api/decks?" + next.toString(), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!more.isConnected) return;
        if (!d || !d.ok) throw (d && typeof d === "object" ? d : new Error("failed"));
        list.insertAdjacentHTML("beforeend", d.html || "");
        more.setAttribute("data-page", String(d.page || page));
        var text = countText(d, shownQuery, list.children.length);
        if (count && text) count.textContent = text;
        btn.hidden = !d.has_more;
        if (note) note.hidden = !d.at_cap;
        more.hidden = !d.has_more && !d.at_cap;
        document.dispatchEvent(new CustomEvent("decks:loaded", { bubbles: true }));
        if (window.MtgLoadMore) window.MtgLoadMore.loaded();
      })
      .catch(function (err) {
        if (!more.isConnected) return;
        if (window.MtgLoadMore) window.MtgLoadMore.failed(err instanceof TypeError && window.MtgFetch ? window.MtgFetch.noConnectionError("nothing more could be loaded") : err && !(err instanceof Error) ? err : null);
        else if (note) { note.hidden = false; note.textContent = "No connection; nothing more could be loaded. Try again."; }
      })
      .then(function () { btn.disabled = false; btn.textContent = saved; });
  });
})();
