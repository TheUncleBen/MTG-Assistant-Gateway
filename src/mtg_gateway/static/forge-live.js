"use strict";
(function () {
  var INTERVAL = 5000;
  var RESEARCH_INTERVAL = 2000;
  var LIMIT = 5 * 3600 * 1000;
  var started = Date.now();
  var timer = null;
  var PARTS = [
    { sel: "#rv-progress", field: "progress_html" },
    { sel: ".forge", field: "forge_html" },
    { sel: "#rv-solo-forge", field: "forge_solo_html" }
  ];

  function live() { return document.querySelector("[data-forge-live]"); }

  function imported(nodes) {
    return Array.prototype.map.call(nodes, function (n) { return document.importNode(n, true); });
  }

  function sameShell(a, b) {
    if (a.nodeType !== 1 || b.nodeType !== 1 || a.tagName !== b.tagName) return false;
    if (a.attributes.length !== b.attributes.length) return false;
    for (var i = 0; i < b.attributes.length; i++) {
      if (a.getAttribute(b.attributes[i].name) !== b.attributes[i].value) return false;
    }
    return true;
  }

  function patch(target, nodes) {
    var old = target.childNodes;
    if (old.length !== nodes.length) {
      target.replaceChildren.apply(target, imported(nodes));
      return;
    }
    for (var i = 0; i < nodes.length; i++) {
      if (old[i].isEqualNode(nodes[i])) continue;
      if (sameShell(old[i], nodes[i])) patch(old[i], Array.prototype.slice.call(nodes[i].childNodes));
      else target.replaceChild(document.importNode(nodes[i], true), old[i]);
    }
  }

  function swapSection(sel, html) {
    var card = document.querySelector(sel + "[data-forge-live]");
    if (!card || typeof html !== "string" || !html) return false;
    var doc = new DOMParser().parseFromString("<div>" + html + "</div>", "text/html");
    var fresh = doc.querySelector(sel);
    if (!fresh) return false;
    patch(card, Array.prototype.slice.call(fresh.childNodes));
    if (!fresh.hasAttribute("data-forge-live")) card.removeAttribute("data-forge-live");
    card.hidden = fresh.hidden;
    return fresh.hasAttribute("data-forge-live");
  }

  function swapStatus(html) {
    var shown = document.getElementById("rep-status");
    if (!shown || typeof html !== "string") return;
    var doc = new DOMParser().parseFromString("<div>" + html + "</div>", "text/html");
    patch(shown, Array.prototype.slice.call(doc.body.firstChild.childNodes));
  }

  function refreshMarkdown() {
    var area = document.getElementById("rep-md");
    var more = document.getElementById("forge-more");
    if (!area && !more) return;
    fetch(location.href, { credentials: "same-origin", cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        var md = doc.getElementById("rep-md");
        if (area && md) area.value = md.value;
        var button = doc.getElementById("forge-more");
        if (more && button) more.replaceWith(document.importNode(button, true));
      })
      .catch(function () {  });
  }

  function tick() {
    timer = null;
    var card = live();
    if (!card || Date.now() - started > LIMIT) return;
    if (document.hidden) return;
    var rid = card.getAttribute("data-report-id");
    if (!rid) return;
    fetch("/api/v1/reports/" + encodeURIComponent(rid) + "/forge", {
      credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" }
    })
      .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
      .then(function (data) {
        if (!data || data.ok !== true) return;
        if (document.querySelector("[data-research]")) {
          if (data.research === "running") { schedule(); return; }
          location.reload();
          return;
        }
        var still = false;
        PARTS.forEach(function (p) { if (swapSection(p.sel, data[p.field])) still = true; });
        swapStatus(data.status_html);
        if (still || live()) schedule(); else refreshMarkdown();
      })
      .catch(function () {  });
  }

  function schedule() {
    if (!timer) timer = setTimeout(tick, document.querySelector("[data-research]") ? RESEARCH_INTERVAL : INTERVAL);
  }

  document.addEventListener("visibilitychange", function () { if (!document.hidden && live()) schedule(); });
  if (live()) schedule();

  var pair = document.querySelector("[data-pair-live]");
  if (pair) {
    var ids = [pair.getAttribute("data-pair-0"), pair.getAttribute("data-pair-1")].filter(Boolean);
    var seen = null;
    var pairTick = function () {
      if (document.hidden || Date.now() - started > LIMIT) { setTimeout(pairTick, INTERVAL); return; }
      Promise.all(ids.map(function (rid) {
        return fetch("/api/v1/reports/" + encodeURIComponent(rid) + "/forge", {
          credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" }
        }).then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); });
      })).then(function (all) {
        var sig = all.map(function (d) {
          var f = (d && d.forge) || {};
          return [d && d.state, f.games_done || 0].join(":");
        }).join("|");
        if (seen !== null && sig !== seen) { location.reload(); return; }
        seen = sig;
        if (all.some(function (d) { return d && d.live; })) setTimeout(pairTick, INTERVAL);
      }).catch(function () {  });
    };
    setTimeout(pairTick, INTERVAL);
  }
})();
