(function () {
  "use strict";
  var drawn = performance.getEntriesByType && performance.getEntriesByType("paint")[0];
  window.MtgStill = !drawn || performance.now() - drawn.startTime < 100;
  ["wheel", "touchstart", "pointerdown", "keydown", "popstate"].forEach(function (k) {
    window.addEventListener(k, function () { window.MtgStill = false; }, { capture: true, passive: true, once: true });
  });
})();
