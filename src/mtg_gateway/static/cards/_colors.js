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
  var MORE = { T: "tap", Q: "untap", S: "snow", E: "energy", P: "Phyrexian" };
  function disc(sym) {
    var parts = sym.toUpperCase().split("/"), ink = parts.filter(function (c) { return NAMES[c]; });
    var d = el("span", (ink[0] || "N") + (sym.length > 1 ? " wide" : "") + (ink[1] ? " split" : ""), parts[0] === "T" ? "\u21b7" : parts[0] === "Q" ? "\u21b6" : parts.join("/"));
    if (ink[1]) d.style.background = "linear-gradient(135deg, var(--pip-" + ink[0] + ") 50%, var(--pip-" + ink[1] + ") 50%)";
    return d;
  }
  function named(sym) {
    return sym.toUpperCase().split("/").map(function (c) { return NAMES[c] || MORE[c] || c; }).join(" or ");
  }
  B.mana = function (node, text) {
    var run = /(\(?)((?:\{[^{}\s]+\})+)([.,:;)]*)/g, said = String(text == null ? "" : text), from = 0, m;
    node.replaceChildren();
    while ((m = run.exec(said))) {
      if (m.index > from) node.append(said.slice(from, m.index));
      var whole = el("span", "mana", m[1]), p = el("span", "pips"), syms = m[2].slice(1, -1).split("}{");
      syms.forEach(function (s) { p.appendChild(disc(s)); });
      p.setAttribute("role", "img");
      p.setAttribute("aria-label", syms.map(named).join(", "));
      whole.append(p, m[3]); node.appendChild(whole);
      from = m.index + m[0].length;
    }
    if (from < said.length) node.append(said.slice(from));
    return node;
  };
})();
