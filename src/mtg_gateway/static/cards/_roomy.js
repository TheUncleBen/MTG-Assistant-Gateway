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
    wordy();
  }
  function widest(name) {
    var most = 0, t, m, g = document.createRange(), nodes = document.createTreeWalker(name, 4), word = /[^\s]+/g;
    while ((t = nodes.nextNode())) while ((m = word.exec(t.nodeValue))) {
      g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
      Array.prototype.forEach.call(g.getClientRects(), function (q) { most = Math.max(most, q.width); });
    }
    return most;
  }
  function wordy() {
    var root = document.documentElement, names = document.querySelectorAll(".row > * > .name");
    if (!names.length) return;
    document.querySelectorAll(".row.wordy").forEach(function (row) { row.classList.remove("wordy"); });
    root.classList.add("wordlong");
    var rows = Array.prototype.map.call(names, function (name) {
      var row = name.parentElement.parentElement, look = getComputedStyle(row), word = widest(name);
      return [row, word > name.clientWidth + 1 &&
        word <= row.clientWidth - parseFloat(look.paddingLeft) - parseFloat(look.paddingRight)];
    });
    root.classList.remove("wordlong");
    rows.forEach(function (r) { if (r[1]) r[0].classList.add("wordy"); });
  }
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener("loadingdone", roomy);
  if (window.ResizeObserver) new ResizeObserver(roomy).observe(document.body);
  if (window.MutationObserver) new MutationObserver(roomy).observe(document.body, { childList: true, subtree: true });
})();
