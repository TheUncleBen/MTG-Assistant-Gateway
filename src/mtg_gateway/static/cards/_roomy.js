(function () {
  "use strict";
  var WORDS_NEED_EM = 7.5, TILE_EDGES = 12;
  function roomy() {
    var grids = Array.prototype.map.call(document.querySelectorAll(".grid"), function (grid) {
      var words = grid.querySelector(".tile .cap"), tracks = getComputedStyle(grid).gridTemplateColumns.split(" ");
      return [grid, !!words && !grid.matches(".list, .one") && tracks.length > 1 &&
        parseFloat(tracks[0]) - TILE_EDGES < WORDS_NEED_EM * parseFloat(getComputedStyle(words).fontSize)];
    });
    grids.forEach(function (g) { g[0].classList.toggle("roomy", g[1]); });
  }
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", roomy);
  window.Bridge.watch(roomy);
  if (window.MutationObserver) new MutationObserver(roomy).observe(document.body, { childList: true, subtree: true });
})();
