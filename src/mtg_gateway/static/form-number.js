"use strict";
(function () {
  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) return;
    document.querySelectorAll("input[name=save_id]").forEach(function (i) {
      i.value = i.value.slice(0, 8) + window.MtgFetch.saveId();
    });
  });
})();
