(function () {
  "use strict";
  document.addEventListener("click", function (ev) {
    var more = ev.target.closest && ev.target.closest(".act-table .c-more");
    if (!more) return;
    var row = more.closest(".tr");
    var body = row && row.querySelector(".more-body");
    if (!body) return;
    ev.preventDefault();
    var open = body.hidden;
    body.hidden = !open;
    row.classList.toggle("open", open);
    more.setAttribute("aria-expanded", open ? "true" : "false");
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== " ") return;
    var more = ev.target.closest && ev.target.closest(".act-table .c-more");
    if (!more) return;
    ev.preventDefault();
    more.click();
  });
})();
