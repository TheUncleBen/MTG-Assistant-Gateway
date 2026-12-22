"use strict";
// Export page: the Copy buttons put the matching list on the clipboard. Works in the app's
// WebView and in browsers; falls back to selecting the text when the clipboard is refused.
(function () {
  // Only the label text changes, so the button keeps its icon; the result is also announced
  // through the live region next to the button (aria-describedby).
  function flash(btn, text) {
    var label = btn.querySelector(".label") || btn;
    var old = label.textContent;
    label.textContent = text;
    btn.disabled = true;
    var live = document.getElementById(btn.getAttribute("data-copy") + "-status");
    if (live) live.textContent = text;
    setTimeout(function () { label.textContent = old; btn.disabled = false; if (live) live.textContent = ""; }, 1500);
  }
  // a one-line copy box (setup_hub.copy_field) as tall as its value: an address too long for the
  // line wraps and shows whole (loop pass 1, P3.2). A browser that sizes it by CSS
  // (field-sizing) needs nothing here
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
    // a text box holds its value; a one-line value drawn as code (setup_hub.copy_field) keeps it
    // whole in data-value, its <wbr> break chances never copied
    var value = area.value !== undefined ? area.value : (area.getAttribute("data-value") || area.textContent);
    var done = function () { flash(btn, "Copied"); };
    var fail = function () {
      area.focus();
      if (area.select) area.select();
      else { var r = document.createRange(); r.selectNodeContents(area); var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }
      flash(btn, "Select and copy");
    };
    // execCommand first, inside the press: it works in the app's WebView, where the async
    // clipboard may be refused (the same order as Play on EDHPlay in deck.js); the async API is
    // the fallback for browsers that dropped execCommand.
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
