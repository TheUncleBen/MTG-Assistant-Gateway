"use strict";
(function () {
  function flash(btn, text) {
    var label = btn.querySelector(".label") || btn;
    var old = label.textContent;
    label.textContent = text;
    btn.disabled = true;
    var live = document.getElementById(btn.getAttribute("data-copy") + "-status");
    if (live) live.textContent = text;
    setTimeout(function () { label.textContent = old; btn.disabled = false; if (live) live.textContent = ""; }, 1500);
  }
  var fits = document.querySelectorAll(".copyline textarea.fit");
  if (fits.length && !(window.CSS && CSS.supports && CSS.supports("field-sizing", "content"))) {
    var size = function () {
      Array.prototype.forEach.call(fits, function (t) {
        t.style.height = "auto";
        var cs = getComputedStyle(t);
        t.style.height = (t.scrollHeight + parseFloat(cs.borderTopWidth) + parseFloat(cs.borderBottomWidth)) + "px";
      });
    };
    size();
    window.addEventListener("resize", size);
    if (window.ResizeObserver) {
      var last = -1;
      new ResizeObserver(function () {
        var w = fits[0].clientWidth;
        if (w !== last) { last = w; size(); }
      }).observe(fits[0]);
    }
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest(".copybtn");
    if (!btn) return;
    var area = document.getElementById(btn.getAttribute("data-copy"));
    if (!area) return;
    var value = area.value !== undefined ? area.value : (area.getAttribute("data-value") || area.textContent);
    var done = function () { flash(btn, "Copied"); };
    var fail = function () {
      area.focus();
      if (area.select) area.select();
      else { var r = document.createRange(); r.selectNodeContents(area); var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }
      flash(btn, "Select and copy");
    };
    var temp = document.createElement("textarea");
    temp.value = value;
    temp.setAttribute("readonly", "");
    temp.style.position = "fixed";
    temp.style.top = "-1000px";
    document.body.appendChild(temp);
    temp.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (err) { ok = false; }
    temp.remove();
    btn.focus();
    if (ok) {
      done();
    } else if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(done, fail);
    } else {
      fail();
    }
  });
})();
