(function () {
  "use strict";
  if (window.MtgGuard) return;
  var forms = document.querySelectorAll("form.guarded");
  var dwell = (forms.length && parseInt(forms[0].getAttribute("data-dwell"), 10)) || 800;
  var settle = (forms.length && parseInt(forms[0].getAttribute("data-settle"), 10)) || 300;
  var since = null;
  var touched = null;
  var touchSeq = 0;
  var swallowSeq = -1;
  var unlockPending = false;
  var GUARDED = "form.guarded button[data-guard], .ui-box button[data-guard]";

  function active() {
    return document.visibilityState === "visible" && document.hasFocus();
  }

  function tabbed(b) {
    var f = b.form || b.closest("form.guarded");
    return !!f && f.matches("form.guarded[data-tab]");
  }

  function locked(b) {
    return tabbed(b) ? b.getAttribute("aria-disabled") === "true" : b.disabled;
  }

  function set(enabled) {
    var buttons = document.querySelectorAll(GUARDED);
    var hints = document.querySelectorAll("form.guarded .guard-hint, .ui-box .guard-hint");
    for (var i = 0; i < buttons.length; i++) {
      var why = buttons[i].getAttribute("data-wait");
      if (why && enabled) buttons[i].removeAttribute("aria-describedby");
      else if (why && !buttons[i].hasAttribute("aria-describedby")) buttons[i].setAttribute("aria-describedby", why);
      if (tabbed(buttons[i])) {
        if (enabled) buttons[i].removeAttribute("aria-disabled");
        else if (buttons[i].getAttribute("aria-disabled") !== "true") buttons[i].setAttribute("aria-disabled", "true");
      } else if (buttons[i].disabled === enabled) {
        buttons[i].disabled = !enabled;
      }
    }
    for (var j = 0; j < hints.length; j++) if (hints[j].hidden !== enabled) hints[j].hidden = enabled;
    if (enabled) unlocking(false);
  }
  function unlocking(on) {
    var f = document.querySelectorAll("form.guarded");
    for (var i = 0; i < f.length; i++) f[i].classList.toggle("unlocking", on);
  }

  function lock() {
    since = null;
    touched = null;
    unlocking(false);
    set(false);
  }

  function check() {
    if (!active()) {
      lock();
      return;
    }
    var now = performance.now();
    if (since === null) since = now;
    set(touched !== null && now - since >= dwell && now - touched >= settle);
  }

  function interacted(e) {
    if (!active()) return;
    if (since === null) since = performance.now();
    if (touched === null) {
      touched = performance.now();
      unlockPending = e.type === "touchstart" || (e.type === "pointerdown" && e.pointerType === "touch");
      if (unlockPending) unlocking(true);
    }
    if (e.type === "touchstart") {
      touchSeq += 1;
      if (unlockPending) {
        swallowSeq = touchSeq;
        unlockPending = false;
      }
    }
  }

  ["mousemove", "pointermove", "pointerdown", "touchstart", "touchmove", "wheel", "keydown"].forEach(function (type) {
    document.addEventListener(type, interacted, { capture: true, passive: true });
  });
  document.addEventListener(
    "mousedown",
    function (e) {
      var row = e.target instanceof Element ? e.target.closest("form.guarded .choice, .ui-box .acts") : null;
      if (!row) return;
      var control = e.target.closest("button, a[href], input, select, textarea");
      if (!control || (control.matches("button[data-guard]") && locked(control))) e.preventDefault();
    },
    true
  );
  document.addEventListener(
    "click",
    function (e) {
      var button = e.target instanceof Element ? e.target.closest(GUARDED) : null;
      if (button && locked(button)) {
        e.preventDefault();
        e.stopImmediatePropagation();
        return;
      }
      if (swallowSeq < 0 || swallowSeq !== touchSeq) return;
      if (!button) return;
      swallowSeq = -1;
      e.preventDefault();
      e.stopImmediatePropagation();
    },
    true
  );
  document.addEventListener(
    "submit",
    function (e) {
      var form = e.target;
      if (!(form instanceof HTMLFormElement) || !form.matches("form.guarded[data-tab]")) return;
      var by = e.submitter || form.querySelector("button[data-guard]");
      if (by && locked(by)) e.preventDefault();
    },
    true
  );
  window.addEventListener("blur", lock);
  window.addEventListener("pagehide", lock);
  window.addEventListener("focus", check);
  document.addEventListener("visibilitychange", check);
  window.MtgGuard = {
    restart: function () {
      var f = document.querySelectorAll("form.guarded[data-dwell]");
      if (f.length) {
        dwell = parseInt(f[f.length - 1].getAttribute("data-dwell"), 10) || dwell;
        settle = parseInt(f[f.length - 1].getAttribute("data-settle"), 10) || settle;
      }
      lock();
      check();
    }
  };
  var fitWidth = window.innerWidth;
  function jump(form, box, drawer) {
    var bar = form.querySelector(":scope > .choice-go");
    if (!drawer || !form.classList.contains("tall") || !box.querySelector("button[value=apply], button[data-box-open]")) {
      if (bar) bar.remove();
      return;
    }
    if (!bar) {
      var go = document.createElement("button");
      bar = document.createElement("div");
      bar.className = "choice-go";
      go.type = "button";
      go.className = "btn btn-plain";
      go.textContent = "Review and apply";
      go.addEventListener("click", function () {
        drawer.scrollTop += box.getBoundingClientRect().top - drawer.getBoundingClientRect().top - 16;
        box.tabIndex = -1;
        box.focus({ preventScroll: true });
      });
      bar.appendChild(go);
      form.insertBefore(bar, box);
      if (!drawer._jump) drawer.addEventListener("scroll", function () { drawer._jump(); }, { passive: true });
      drawer._jump = function () {
        bar.hidden = box.getBoundingClientRect().top < drawer.getBoundingClientRect().bottom - 24;
      };
    }
    drawer._jump();
  }
  function fitChoice(again) {
    var guarded = document.querySelectorAll(".apply form.guarded"), pinned = 0;
    for (var i = 0; i < guarded.length; i++) {
      var box = guarded[i].querySelector(".choice");
      if (!box) continue;
      var text = getComputedStyle(box).fontSize;
      if (again || (box._text && box._text !== text)) guarded[i].classList.remove("tall");
      box._text = text;
      var pos = getComputedStyle(box).position, room = 0, covers = false;
      var h = box.getBoundingClientRect().height;
      if (pos === "fixed") room = window.innerHeight;
      else if (pos === "sticky") {
        var drawer = box.closest(".ui-drawer");
        room = drawer ? drawer.clientHeight : window.innerHeight;
        var first = drawer && drawer.querySelector("ul.changes > li");
        if (first) {
          var top = drawer.getBoundingClientRect().top;
          var rowEnd = first.getBoundingClientRect().bottom - top + drawer.scrollTop;
          var pinTop = drawer.clientHeight - h - (parseFloat(getComputedStyle(box).bottom) || 0);
          covers = rowEnd > pinTop + 1;
        }
      }
      if (room && (h > room / 3 || covers)) guarded[i].classList.add("tall");
      var pane = box.closest(".ui-split.with-panel .ui-drawer");
      jump(guarded[i], box, pane && getComputedStyle(pane).overflowY === "auto" ? pane : null);
      if (pos === "fixed" && !guarded[i].classList.contains("tall")) pinned = Math.max(pinned, h);
    }
    var root = document.documentElement.style;
    if (pinned) root.setProperty("--choice-room", Math.ceil(pinned) + "px");
    else root.removeProperty("--choice-room");
  }
  fitChoice(false);
  window.addEventListener("load", function () { fitChoice(false); });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { fitChoice(false); });
  if (window.ResizeObserver) {
    var watcher = new ResizeObserver(function () { fitChoice(false); });
    var boxes = document.querySelectorAll(".apply form.guarded .choice");
    for (var b = 0; b < boxes.length; b++) {
      watcher.observe(boxes[b]);
      var dr = boxes[b].closest(".ui-drawer"), list = dr && dr.querySelector("ul.changes");
      if (list) watcher.observe(list);
    }
  }
  window.addEventListener("resize", function () {
    if (window.innerWidth === fitWidth) return;
    fitWidth = window.innerWidth;
    fitChoice(true);
  });
  lock();
  check();
  setInterval(check, 100);
})();
