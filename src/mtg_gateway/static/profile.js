(function () {
  "use strict";
  var acc = document.querySelector(".acc");
  if (!acc) return;
  var Menu = window.MtgMenu;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  function toast(text, opts) {
    if (Menu && Menu.toast) Menu.toast(text, opts);
    else if (opts && opts.error) alert(text);
  }

  function postForm(form) {
    var body = new URLSearchParams();
    $$("input, select", form).forEach(function (i) {
      if (i.type === "checkbox") body.append(i.name, i.checked ? "1" : "0");
      else if (i.name) body.append(i.name, i.value);
    });
    return window.MtgFetch.answer(form.getAttribute("action"), { method: "POST", body: body.toString(), form: true });
  }
  function revert(form) {
    var was = $("[name=was]", form), sw = $("input[type=checkbox]", form), sel = $("select", form);
    if (!was) return;
    if (sw) sw.checked = was.value === "1";
    if (sel) {
      sel.value = was.value;
      if (window.MtgSelect) window.MtgSelect.refresh(sel);
    }
  }
  function remember(form, sent) {
    var was = $("[name=was]", form);
    if (was) was.value = sent;
  }
  $$("form[data-saves]", acc).forEach(function (form) {
    form.addEventListener("submit", function (e) { e.preventDefault(); save(form); });
    form.addEventListener("change", function () { save(form); });
  });
  function asked(form) {
    return $$("input[type=hidden]", form).filter(function (i) { return ["csrf", "was", "shown"].indexOf(i.name) < 0; })
      .map(function (i) { return i.name + "=" + i.value; }).join("&");
  }
  function setting(form) {
    var sw = $("input[type=checkbox]", form), sel = $("select", form);
    return sw ? (sw.checked ? "1" : "0") : sel ? sel.value : "";
  }
  function stored(form) {
    return fetch(location.href, { credentials: "same-origin", cache: "no-store" }).then(function (r) { return r.ok ? r.text() : ""; }).then(function (html) {
      var doc = new DOMParser().parseFromString(html, "text/html");
      var same = $$("form[data-saves]", doc).filter(function (f) { return asked(f) === asked(form); })[0];
      return same ? setting(same) : null;
    }).catch(function () { return null; });
  }
  function failed(form, d, sent, free) {
    stored(form).then(function (now) {
      free();
      if (now !== null && now === sent) { remember(form, sent); toast("Saved on Archidekt.", { ok: true, ms: 5000 }); return; }
      revert(form);
      if (now === null && (d.lost || d.status >= 429)) {
        toast("Archidekt may have taken this change before it stopped answering. Reload this page before you try it again.", { error: true });
        return;
      }
      if (Menu && Menu.fail) Menu.fail(d, "Archidekt refused the change."); else toast(d.message || "Archidekt refused the change.", { error: true });
    });
  }
  function save(form) {
    if (form.getAttribute("aria-busy") === "true") return;
    var sent = setting(form), held = form.contains(document.activeElement) ? document.activeElement : null;
    var controls = $$("input, select, button", form).filter(function (i) { return i.type !== "hidden"; });
    function free() {
      form.removeAttribute("aria-busy");
      controls.forEach(function (i) { i.disabled = false; });
      var at = document.activeElement;
      if (held && held.isConnected && (!at || at === document.body)) held.focus({ preventScroll: true });
    }
    var going = postForm(form);
    form.setAttribute("aria-busy", "true");
    controls.forEach(function (i) { i.disabled = true; });
    going.then(function (d) {
      if (!d.ok) { failed(form, d, sent, free); return; }
      free();
      remember(form, sent);
      if (d.verified === false) toast(d.notice || "Sent to Archidekt, but the read-back didn't confirm the change.", { error: true });
      else toast(d.notice || "Saved on Archidekt.", { ok: true, ms: 5000 });
    });
  }

  var MAX_BYTES = 1000000;
  var box = $("#picture");
  if (box) {
    var file = $("#pr-file", box), pick = $("#pr-pick", box), use = $("#pr-use"), name = $("#pr-filename", box);
    var preview = $("#pr-preview", box), initial = preview ? preview.textContent : "";
    var err = $("#pr-err", box);
    var url = null;
    function complain(msg) {
      if (err) { err.textContent = msg; err.hidden = false; }
      else toast(msg, { error: true });
    }
    function reset(msg) {
      if (url) { try { URL.revokeObjectURL(url); } catch (e) {  } url = null; }
      if (preview) { preview.textContent = initial; }
      if (name) { name.hidden = false; name.textContent = msg || "No picture chosen yet"; }
      if (err) { err.hidden = true; err.textContent = ""; }
      if (use) use.disabled = true;
      if (file) file.value = "";
    }
    if (use) use.disabled = true;
    if (pick && file) {
      if (document.activeElement === file) pick.focus({ preventScroll: true });
      file.style.display = "none";
    }
    if (pick && file) pick.addEventListener("click", function () { file.click(); });
    if (file) file.addEventListener("change", function () {
      var f = file.files && file.files[0];
      if (!f) { reset(""); return; }
      if (["image/jpeg", "image/png"].indexOf(f.type) < 0) { reset(""); complain("Use a JPEG or PNG picture."); return; }
      if (f.size > MAX_BYTES) { reset(""); complain("The picture is larger than 1 MB, Archidekt's limit. Choose a smaller one."); return; }
      if (url) { try { URL.revokeObjectURL(url); } catch (e) {  } }
      url = URL.createObjectURL(f);
      if (err) { err.hidden = true; err.textContent = ""; }
      if (preview) {
        preview.textContent = "";
        var img = document.createElement("img");
        img.alt = "";
        img.src = url;
        preview.appendChild(img);
      }
      if (name) { name.hidden = false; name.textContent = f.name + " · " + Math.max(1, Math.round(f.size / 1024)) + " KB"; }
      if (use) use.disabled = false;
    });
    var form = $("#pr-pic-f", box);
    if (form) form.addEventListener("submit", function (e) {
      var f = file && file.files && file.files[0];
      if (!f || f.size > MAX_BYTES || ["image/jpeg", "image/png"].indexOf(f.type) < 0) {
        e.preventDefault();
        complain("Choose a JPEG or PNG up to 1 MB first.");
        return;
      }
      if (use) { use.disabled = true; use.setAttribute("aria-busy", "true"); }
    });
    box.addEventListener("click", function (e) {
      if (e.target.closest && e.target.closest("[data-cancel], .bx")) reset("");
    });
  }
})();
