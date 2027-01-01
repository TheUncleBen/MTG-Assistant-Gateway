(function () {
  "use strict";
  var EVERY_MS = 5000;
  var CHECK_TIMEOUT_MS = 4000;
  var TRIES = 3;
  var KEY = "mtg-offline-reloads";
  var reloading = false;
  var timer = 0;

  function navType() {
    try {
      var nav = performance.getEntriesByType("navigation")[0];
      return nav ? nav.type : "";
    } catch (e) {
      return "";
    }
  }

  function triesSoFar() {
    try {
      var saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
      if (navType() === "reload" && saved && saved.href === location.href) return saved.n || 0;
      sessionStorage.removeItem(KEY);
    } catch (e) {}
    return 0;
  }

  var tries = triesSoFar();

  function reload() {
    if (reloading) return;
    reloading = true;
    clearTimeout(timer);
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ href: location.href, n: tries + 1 }));
    } catch (e) {}
    window.location.reload();
  }

  function later() {
    if (!reloading) timer = setTimeout(check, EVERY_MS);
  }

  function check() {
    if (reloading) return;
    if (document.hidden || typeof fetch !== "function") {
      later();
      return;
    }
    var ctl = typeof AbortController === "function" ? new AbortController() : null;
    var stop = ctl ? setTimeout(function () { ctl.abort(); }, CHECK_TIMEOUT_MS) : 0;
    fetch("/healthz", { cache: "no-store", credentials: "omit", signal: ctl ? ctl.signal : undefined })
      .then(function (r) { if (r.ok) reload(); }, function () {})
      .then(function () {
        clearTimeout(stop);
        later();
      });
  }

  if (tries >= TRIES) return;
  window.addEventListener("online", reload);
  later();
})();
