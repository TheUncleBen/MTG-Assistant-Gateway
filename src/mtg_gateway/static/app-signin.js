(function () {
  "use strict";
  var box = document.getElementById("app-signin");
  if (box) {
    var go = function () {
      var n = window.MtgNative;
      if (!n || typeof n.signInWithBrowser !== "function") return false;
      n.signInWithBrowser(box.getAttribute("data-next") || "/", box.getAttribute("data-fresh") === "1");
      return true;
    };
    go();
    document.getElementById("app-signin-go").addEventListener("click", go);
  }
  var back = document.getElementById("app-return");
  if (back && back.getAttribute("data-auto") === "1") {
    var key = "mtg-app-return", once = back.getAttribute("data-once") || "";
    var tried = false;
    try { tried = window.sessionStorage.getItem(key) === once; window.sessionStorage.setItem(key, once); } catch (e) {  }
    if (!tried) window.location.href = back.getAttribute("href");
  }
})();
