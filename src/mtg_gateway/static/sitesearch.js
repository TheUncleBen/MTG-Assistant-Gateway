(function () {
  "use strict";
  var btn = document.querySelector(".topbar .searchbtn");
  var form = document.querySelector(".topbar .topsearch");
  if (!btn || !form) return;
  var input = form.querySelector("input");
  var body = document.body;
  var Layers = window.MtgLayers, layer = null;
  function isOpen() { return body.classList.contains("search-open"); }
  function open() {
    body.classList.add("search-open");
    btn.setAttribute("aria-expanded", "true");
    if (!layer && Layers) layer = Layers.open({ name: "topsearch", close: function () { layer = null; close(true); } });
    setTimeout(function () { input.focus(); }, 0);
  }
  function close(refocus) {
    body.classList.remove("search-open");
    btn.setAttribute("aria-expanded", "false");
    var l = layer;
    layer = null;
    if (l && Layers) Layers.release(l);
    if (refocus) btn.focus();
  }
  btn.setAttribute("role", "button");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", form.id);
  btn.setAttribute("aria-label", "Search cards and decks");
  btn.addEventListener("click", function (e) {
    e.preventDefault();
    if (isOpen()) { close(true); return; }
    if (form.offsetParent !== null) { input.focus(); return; }
    open();
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && isOpen() && !input.value) { e.preventDefault(); close(true); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented || !isOpen() || input.value) return;
    var t = Layers && Layers.top();
    if (t && t.name !== "topsearch") return;
    e.preventDefault();
    close(true);
  });
  window.addEventListener("resize", function () { if (isOpen() && layer && !btn.getClientRects().length) close(false); });

  var hctx = document.createElement("canvas").getContext("2d"), fitting = false;
  function fold() {
    if (fitting) return;
    fitting = true;
    var was = body.classList.contains("search-fold");
    body.classList.remove("search-fold");
    var need = 0, room = 0;
    if (window.innerWidth >= 600 && form.getClientRects().length && !isOpen()) {
      var cs = getComputedStyle(input);
      hctx.font = cs.fontStyle + " " + cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
      need = hctx.measureText(input.getAttribute("data-ph-full") || input.getAttribute("placeholder") || "").width;
      room = input.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    }
    var on = need > 0 && room < need + (was ? 8 : 0);
    if (!on && was && isOpen()) on = true;
    body.classList.toggle("search-fold", on);
    if (!on && isOpen() && layer && !btn.getClientRects().length) close(false);
    fitting = false;
  }
  fold();
  var fq = false;
  function later() { if (fq) return; fq = true; requestAnimationFrame(function () { fq = false; fold(); }); }
  window.addEventListener("resize", later);
  if (window.ResizeObserver) new ResizeObserver(later).observe(document.querySelector(".topbar") || body);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);

  function typing(t) {
    if (!t || !t.tagName) return false;
    var tag = t.tagName.toLowerCase();
    if (tag === "input") return !/^(checkbox|radio|button|submit|reset|file|range|color)$/i.test(t.type || "text");
    return tag === "textarea" || tag === "select" || t.isContentEditable;
  }
  function layerOpen() {
    if (Layers && Layers.isOpen("topsearch")) return true;
    var shown = document.querySelectorAll(
      ".mtgbox[role=dialog], .ctxmenu[role=menu], dialog[open], .cardview.open, [aria-modal=true], " +
      "details.dd[open], details.pickm[open], .msel-list, .printpick.open, .addsheet.open");
    for (var i = 0; i < shown.length; i++) if (shown[i].getClientRects().length) return true;
    return false;
  }
  function focusSearch() {
    if (form.offsetParent !== null) { input.focus(); input.select(); return; }
    open();
  }
  function shortcuts() {
    var Box = window.MtgBox;
    if (!Box) return;
    var rows = [
      ["/", "Search cards and decks (Ctrl+K too)"],
      ["Esc", "Close the open menu or box"],
      ["Enter", "Open the highlighted suggestion, or the card whose exact name you typed; other text searches decks"],
      ["Shift+F10", "Open a card's menu on a deck page (the Menu key too)"],
      ["Ctrl+Z, Ctrl+Shift+Z", "Undo and redo a deck change on a deck page"],
      ["?", "This list"]
    ];
    var dl = document.createElement("dl");
    dl.className = "keys";
    rows.forEach(function (r) {
      var row = document.createElement("div"), dt = document.createElement("dt"),
        kbd = document.createElement("kbd"), dd = document.createElement("dd");
      kbd.textContent = r[0]; dt.appendChild(kbd); dd.textContent = r[1];
      row.appendChild(dt); row.appendChild(dd); dl.appendChild(row);
    });
    Box.open({ title: "Keyboard shortcuts", body: dl, actions: [Box.button("Close", "btn", null, { cancel: true })], returnFocus: document.activeElement });
  }
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.altKey || typing(e.target) || layerOpen()) return;
    var k = e.key;
    if ((k === "k" || k === "K") && (e.ctrlKey || e.metaKey) && !e.shiftKey) { e.preventDefault(); focusSearch(); return; }
    if (e.ctrlKey || e.metaKey) return;
    if (k === "/") { e.preventDefault(); focusSearch(); return; }
    if (k === "?") { e.preventDefault(); shortcuts(); }
  });
})();
