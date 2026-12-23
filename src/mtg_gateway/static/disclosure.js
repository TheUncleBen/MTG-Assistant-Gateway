(function () {
  "use strict";
  var detail = document.querySelector("details[data-must-open]");
  var box = document.querySelector("input[name=accept_risk]");
  if (!detail || !box) return;

  function unlock() {
    box.disabled = false;
    detail.removeEventListener("toggle", onToggle);
  }

  function onToggle() {
    if (detail.open) unlock();
  }

  if (box.form) {
    box.form.addEventListener("submit", function (ev) {
      if (!box.disabled) return;
      ev.preventDefault();
      detail.querySelector("summary").focus();
    });
  }

  detail.open = false;
  box.checked = false;
  box.disabled = true;
  detail.addEventListener("toggle", onToggle);
})();
