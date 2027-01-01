(function () {
  "use strict";
  var back = document.querySelector("[data-busy-back]");
  if (!back) return;
  back.addEventListener("click", function () {
    try { sessionStorage.setItem("mtg_draft_back", String(Date.now())); } catch (e) {  }
    if (window.history.length > 1) window.history.back();
  });
})();
