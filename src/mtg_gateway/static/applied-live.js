"use strict";
(function () {
  var INTERVAL = 3000;
  var LIMIT = 3600 * 1000;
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

  function lives() { return Array.prototype.slice.call(document.querySelectorAll("[data-applied-live][id]")); }

  function patch(target, nodes) {
    var old = target.childNodes;
    if (old.length !== nodes.length) {
      target.replaceChildren.apply(target, nodes.map(function (n) { return document.importNode(n, true); }));
      return;
    }
    for (var i = 0; i < nodes.length; i++) {
      if (!old[i].isEqualNode(nodes[i])) target.replaceChild(document.importNode(nodes[i], true), old[i]);
    }
  }

  function poll() {
    timer = null;
    var cards = lives();
    if (!cards.length || Date.now() - started > LIMIT) return;
    if (document.visibilityState !== "visible") { schedule(); return; }
    ask(location.href, { credentials: "same-origin", headers: { "X-Requested-With": "fetch" }, cache: "no-store" })
      .then(function (html) {
        var doc = new DOMParser().parseFromString(html, "text/html");
        if (!cards.some(function (card) { return doc.getElementById(card.id); })) throw new Error("no answer");
        lost = 0;
        if (cards.some(function (card) {
          var fresh = doc.getElementById(card.id);
          return fresh && fresh.querySelector("form.guarded");
        })) { location.reload(); return; }
        cards.forEach(function (card) {
          var fresh = doc.getElementById(card.id);
          if (!fresh) { card.removeAttribute("data-applied-live"); return; }
          patch(card, Array.prototype.slice.call(fresh.childNodes));
          if (!fresh.hasAttribute("data-applied-live")) card.removeAttribute("data-applied-live");
        });
        if (doc.title) document.title = doc.title;
        if (lives().length) schedule();
      })
      .catch(function (error) {
        if (error && error.gone) return;
        lost++;
        schedule();
      });
  }

  function schedule() { if (!timer) timer = setTimeout(poll, wait()); }

  function atOnce() {
    if (!lost) return;
    lost = 0;
    clearTimeout(timer);
    timer = null;
  }

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState !== "visible" || !lives().length) return;
    atOnce();
    if (!timer) poll();
  });
  if (lives().length) schedule();
})();
