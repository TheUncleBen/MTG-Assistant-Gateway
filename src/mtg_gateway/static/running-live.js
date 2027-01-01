"use strict";
(function () {
  var INTERVAL = 5000;
  var LIMIT = 5 * 3600 * 1000;
  var started = Date.now();
  var timer = null;
  var SLOWEST = 60000;
  var ANSWER_MS = 20000;
  var lost = 0;

  function ask(url, options) {
    var stop = window.AbortController ? new AbortController() : null;
    var late = stop ? setTimeout(function () { stop.abort(); }, ANSWER_MS) : null;
    if (stop) options.signal = stop.signal;
    return fetch(url, options).then(function (r) {
      if (r.redirected || (r.status >= 400 && r.status < 500 && r.status !== 408 && r.status !== 429)) {
        var gone = new Error("gone");
        gone.gone = true;
        throw gone;
      }
      if (!r.ok) throw new Error(String(r.status));
      return r.text();
    }).then(function (text) {
      clearTimeout(late);
      return text;
    }, function (error) {
      clearTimeout(late);
      throw error;
    });
  }

  function wait() { return Math.min(SLOWEST, INTERVAL * Math.pow(2, lost)); }

  function mark() { return document.querySelector("[data-running-live]"); }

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
      target.replaceChildren.apply(target, nodes.map(function (n) { return document.importNode(n, true); }));
      return;
    }
    for (var i = 0; i < nodes.length; i++) {
      if (old[i].isEqualNode(nodes[i])) continue;
      if (sameShell(old[i], nodes[i])) patch(old[i], Array.prototype.slice.call(nodes[i].childNodes));
      else target.replaceChild(document.importNode(nodes[i], true), old[i]);
    }
  }

  function tick() {
    timer = null;
    var el = mark();
    if (!el || Date.now() - started > LIMIT || document.hidden) return;
    var q = "shape=" + encodeURIComponent(el.getAttribute("data-running-live") || "home") +
      "&ids=" + encodeURIComponent(el.getAttribute("data-ids") || "");
    var deck = el.getAttribute("data-deck-id");
    if (deck) q += "&deck_id=" + encodeURIComponent(deck);
    ask("/history/running?" + q, {
      credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" }
    })
      .then(function (text) {
        var data = JSON.parse(text);
        if (!data || data.ok !== true || typeof data.html !== "string") throw new Error("no answer");
        lost = 0;
        var doc = new DOMParser().parseFromString("<div>" + data.html + "</div>", "text/html");
        var fresh = doc.body.firstChild.firstElementChild;
        if (!fresh) { el.remove(); return; }
        if (sameShell(el, fresh)) patch(el, Array.prototype.slice.call(fresh.childNodes));
        else el.replaceWith(document.importNode(fresh, true));
        if (data.live) schedule();
      })
      .catch(function (error) {
        if (error && error.gone) return;
        lost++;
        schedule();
      });
  }

  function schedule() { if (!timer) timer = setTimeout(tick, wait()); }

  function atOnce() {
    if (!lost) return;
    lost = 0;
    clearTimeout(timer);
    timer = null;
  }

  document.addEventListener("visibilitychange", function () {
    if (document.hidden || !mark()) return;
    atOnce();
    schedule();
  });
  if (mark()) schedule();
})();
