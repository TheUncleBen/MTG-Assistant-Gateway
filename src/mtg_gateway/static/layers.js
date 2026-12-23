(function () {
  "use strict";
  if (window.MtgLayers) return;
  var app = document.body.classList.contains("app");
  var native = window.MtgNative || null;
  var mode;
  if (app && native && typeof native.backKey === "function") mode = "key";
  else if (!app && typeof window.CloseWatcher === "function" && /Android/i.test(navigator.userAgent || "")) mode = "watcher";
  else mode = "history";
  var stack = [];
  var owned = false, pending = false, landing = false, waiting = [];
  function phoneLike() {
    return app || (window.matchMedia && (window.matchMedia("(max-width: 599.98px)").matches ||
      window.matchMedia("(max-width: 1279.98px) and ((pointer: coarse) or (hover: none))").matches));
  }
  function entries() { return mode === "history" && phoneLike(); }
  function wantsEntry() { return stack.some(function (l) { return l.entry; }); }
  function top() { return stack.length ? stack[stack.length - 1] : null; }
  function tell() {
    if (native && typeof native.layer === "function") { try { native.layer(stack.length > 0); } catch (e) {  } }
  }
  function pageState() {
    var s = history.state, out = {};
    if (s && typeof s === "object") for (var k in s) if (k !== "mtglayer") out[k] = s[k];
    return out;
  }
  function push() {
    var s = pageState();
    s.mtglayer = 1;
    try { history.pushState(s, ""); owned = true; } catch (e) { owned = false; }
  }
  function flush() {
    var list = waiting;
    waiting = [];
    list.forEach(function (go) { go(); });
  }
  function settled(go) {
    if (!pending) { go(); return; }
    waiting.push(go);
    setTimeout(function () {
      var at = waiting.indexOf(go);
      if (at >= 0) { waiting.splice(at, 1); go(); }
    }, 1500);
  }
  function drop(layer) {
    var at = stack.indexOf(layer);
    if (at < 0) return false;
    stack.splice(at, 1);
    if (layer.watcher) { try { layer.watcher.destroy(); } catch (e) {  } layer.watcher = null; }
    tell();
    return true;
  }
  function open(spec) {
    var layer = { name: (spec && spec.name) || "layer", close: spec.close, entry: !(spec && spec.entry === false), watcher: null };
    stack.push(layer);
    if (mode === "watcher") {
      try {
        var w = new window.CloseWatcher();
        w.onclose = function () { layer.watcher = null; fromBack(layer); };
        layer.watcher = w;
      } catch (e) { layer.watcher = null; }
    } else if (entries() && layer.entry && !owned) {
      if (!pending) push();
    }
    tell();
    return layer;
  }
  function release(layer, then) {
    if (!layer || !drop(layer)) { if (then) then(); return; }
    if (!owned || wantsEntry()) { if (then) then(); return; }
    owned = false;
    pending = true;
    if (then) settled(then);
    try { history.back(); } catch (e) { pending = false; flush(); }
  }
  function fromBack(layer) {
    if (!drop(layer)) return;
    layer.close(true);
  }
  function backKey() {
    var t = top();
    if (!t) return false;
    if (mode === "history") t.close(false); else fromBack(t);
    return true;
  }
  window.addEventListener("popstate", function (e) {
    if (pending) {
      pending = false;
      landing = true;
      setTimeout(function () { landing = false; }, 0);
      if (wantsEntry() && !owned && entries()) push();
      flush();
      return;
    }
    if (mode !== "history") return;
    if (owned) {
      owned = false;
      var t = top();
      if (t) fromBack(t);
      if (wantsEntry() && entries()) push();
      return;
    }
    if (e.state && e.state.mtglayer) {
      pending = true;
      try { history.back(); } catch (err) { pending = false; }
    }
  });
  if (history.state && history.state.mtglayer) {
    var kept = pageState();
    try { history.replaceState(Object.keys(kept).length ? kept : null, "", location.href); } catch (e) {  }
  }
  window.MtgLayers = {
    open: open, release: release, settled: settled, top: top, mode: mode,
    backPending: function () { return pending || landing; },
    inFlight: function () { return pending; },
    landing: function () { return landing; },
    isOpen: function (except) { return stack.some(function (l) { return l.name !== except; }); },
    backKey: backKey
  };
  window.MtgBackKey = backKey;
})();
