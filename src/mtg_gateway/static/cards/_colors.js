(function () {
  "use strict";
  var B = window.Bridge, el = B.el;
  var NAMES = { W: "white", U: "blue", B: "black", R: "red", G: "green", C: "colorless" };
  B.colors = function (letters, named) {
    var shown = Object.keys(NAMES).filter(function (c) { return letters.indexOf(c) >= 0; });
    if (!shown.length) { if (!named) return null; shown = ["C"]; }
    var p = el("span", "pips");
    shown.forEach(function (c) { p.appendChild(el("span", c, c)); });
    p.setAttribute("role", "img");
    p.setAttribute("aria-label", (named ? "" : "Colors: ") + shown.map(function (c) { return NAMES[c]; }).join(", "));
    return p;
  };
})();
