(function () {
  "use strict";
  var icon = window.Bridge.icon;
  function magnify() {
    Array.prototype.forEach.call(document.querySelectorAll("input[type=search]"), function (inp) {
      if (inp.parentElement && inp.parentElement.classList.contains("srch")) return;
      var w = document.createElement("span");
      w.className = "srch";
      inp.parentNode.insertBefore(w, inp);
      w.appendChild(icon("search"));
      w.appendChild(inp);
      try {
        var cs = getComputedStyle(inp), cx = document.createElement("canvas").getContext("2d");
        cx.font = cs.font;
        var em = parseFloat(cs.fontSize) || 16;
        if (inp.placeholder) w.style.setProperty("--ph", (cx.measureText(inp.placeholder).width / em).toFixed(2) + "em");
      } catch (e) {  }
    });
  }
  function shortHints() {
    var fields = Array.prototype.filter.call(document.querySelectorAll("input[data-short-ph]"), function (f) {
      f.setAttribute("data-full-ph", f.getAttribute("data-full-ph") || f.placeholder);
      return true;
    });
    if (!fields.length) return;
    var cx = document.createElement("canvas").getContext("2d");
    function fit() {
      fields.forEach(function (f) {
        var cs = getComputedStyle(f), whole = f.getAttribute("data-full-ph");
        cx.font = cs.font;
        var room = f.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) -
          parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        if (!room) return;
        var want = cx.measureText(whole).width > room ? f.getAttribute("data-short-ph") : whole;
        if (f.placeholder !== want) f.placeholder = want;
      });
    }
    fit();
    if (window.ResizeObserver) { var ro = new ResizeObserver(fit); fields.forEach(function (f) { ro.observe(f); }); }
    window.addEventListener("resize", fit);
  }
  magnify();
  try { shortHints(); } catch (e) {  }
})();
